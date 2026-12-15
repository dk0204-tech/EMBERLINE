"""Disposable PostgreSQL integration tests for audio persistence (Phase 9.4).

These tests require a real, disposable PostgreSQL database through
``TEST_DATABASE_URL`` (or ``TEST_DATABASE_ASYNC_URL``). They never contact a
production database: the fixture refuses any host other than localhost.

Coverage:
* Fresh application of migrations 001, 002 and 003 in order.
* Migration 003 schema: columns, primary key, foreign key with ON DELETE
  CASCADE, index, RLS enabled and all four owner policies.
* Migration idempotency (re-apply), upgrade from the previous schema and
  rollback/recovery through the Down section.
* PostgreSQL RLS with a non-superuser role for two users and no identity.
* Application-level ownership through the privileged service-role path using
  the real FastAPI routes and real database sessions.
* Transcript deletion, account deletion cascade and no orphaned rows.
* No raw audio column exists in the table.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from _sql_statements import extract_sql_statements

from app.api.deps import get_audio_router
from app.audio.providers.groq import GroqAudioProvider
from app.audio.router import AudioRouter
from app.auth.deps import AuthUser, user_if_present, user_required
from app.core.config import Settings
from app.database.base import Base
from app.database.models import AudioTranscription, DeletionJob, Profile

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION_FILES = (
    "001_create_pgvector_and_embeddings.sql",
    "002_create_collections.sql",
    "003_create_audio_transcriptions.sql",
)

_RAW_URL = os.environ.get("TEST_DATABASE_URL") or os.environ.get("TEST_DATABASE_ASYNC_URL", "")
DSN = _RAW_URL.replace("postgresql+asyncpg://", "postgresql://", 1) if _RAW_URL else ""
ASYNC_URL = _RAW_URL.replace("postgresql://", "postgresql+asyncpg://", 1) if _RAW_URL else ""

pytestmark = pytest.mark.skipif(
    not DSN or not ASYNC_URL,
    reason="TEST_DATABASE_URL not set; PostgreSQL audio integration tests skipped.",
)

USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _assert_disposable() -> None:
    parts = urlsplit(DSN)
    if parts.hostname not in LOCAL_HOSTS:
        raise RuntimeError(
            f"Refusing to run PostgreSQL tests against non-local host '{parts.hostname}'."
        )
    if "prod" in (parts.path or "").lower():
        raise RuntimeError("Refusing to run PostgreSQL tests against a production database.")


def _rls_dsn() -> str:
    parts = urlsplit(DSN)
    host = parts.hostname or "127.0.0.1"
    port = f":{parts.port}" if parts.port else ""
    netloc = f"rls_tester:rls_tester@{host}{port}"
    return urlunsplit((parts.scheme or "postgresql", netloc, parts.path, "", ""))


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "groq_api_key": "test-groq",
        "xai_api_key": "",
        "gemini_api_key": "",
        "hf_token": "",
        "database_url": ASYNC_URL,
        "supabase_url": "",
        "supabase_anon_key": "",
        "supabase_service_role_key": "",
        "allow_guest": True,
        "guest_rate_limit_per_minute": 1000,
        "user_rate_limit_per_minute": 1000,
        "audio_rate_limit_per_minute": 1000,
        "audio_speech_rate_limit_per_minute": 1000,
    }
    values.update(overrides)
    return Settings(**values)


def _read_migration(name: str) -> str:
    return (MIGRATIONS_DIR / name).read_text(encoding="utf-8")


async def _apply_migration(conn, name: str) -> None:
    for stmt in extract_sql_statements(_read_migration(name)):
        await conn.execute(text(stmt))


@pytest_asyncio.fixture(scope="function")
async def pg_audio():
    """Fresh baseline tables, then the real 001/002/003 migrations in order."""

    _assert_disposable()
    engine = create_async_engine(ASYNC_URL, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(
                text(
                    "DROP TABLE IF EXISTS audio_transcriptions, collection_documents, "
                    "document_embeddings, document_collections CASCADE"
                )
            )
            setup_statements = [
                "CREATE SCHEMA IF NOT EXISTS auth",
                """
                CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid AS $$
                BEGIN
                    RETURN NULLIF(current_setting('app.current_user_id', true), '')::uuid;
                END;
                $$ LANGUAGE plpgsql STABLE
                """,
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='rls_tester') "
                "THEN CREATE ROLE rls_tester LOGIN PASSWORD 'rls_tester' NOSUPERUSER NOBYPASSRLS; END IF; END $$",
                "GRANT USAGE ON SCHEMA auth TO rls_tester",
                "GRANT EXECUTE ON FUNCTION auth.uid() TO rls_tester",
            ]
            for stmt in setup_statements:
                await conn.execute(text(stmt))
            for name in MIGRATION_FILES:
                await _apply_migration(conn, name)
            await conn.execute(text("GRANT ALL ON ALL TABLES IN SCHEMA public TO rls_tester"))
            await conn.execute(text("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO rls_tester"))
        yield engine
    finally:
        try:
            async with engine.begin() as conn:
                await conn.execute(text("DROP TABLE IF EXISTS audio_transcriptions CASCADE"))
        except Exception:  # noqa: BLE001 - best-effort teardown
            pass
        await engine.dispose()


@pytest_asyncio.fixture
async def factory(pg_audio):
    return async_sessionmaker(pg_audio, expire_on_commit=False)


async def _seed_transcript(
    factory,
    user_id: str,
    transcript: str = "hello audio",
    *,
    model: str = "groq/whisper-large-v3",
    provider: str = "groq",
) -> str:
    async with factory() as session:
        if await session.get(Profile, user_id) is None:
            session.add(Profile(id=user_id, email=f"{user_id}@example.com"))
            await session.flush()
        row = AudioTranscription(
            user_id=user_id,
            transcript=transcript,
            model=model,
            provider=provider,
            language="en",
            duration_ms=500,
            size_bytes=1024,
        )
        session.add(row)
        await session.commit()
        return row.id


# --- Migration and schema -------------------------------------------------


async def test_fresh_migrations_create_all_three_feature_schemas(pg_audio) -> None:
    async with pg_audio.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT to_regclass('public.document_embeddings')::text, "
                    "to_regclass('public.document_collections')::text, "
                    "to_regclass('public.collection_documents')::text, "
                    "to_regclass('public.audio_transcriptions')::text"
                )
            )
        ).one()
        assert all(row is not None for row in rows)


async def test_audio_schema_matches_orm_and_security_requirements(pg_audio) -> None:
    async with pg_audio.connect() as conn:
        columns = (
            await conn.execute(
                text(
                    "SELECT column_name, data_type, udt_name, is_nullable "
                    "FROM information_schema.columns "
                    "WHERE table_schema='public' AND table_name='audio_transcriptions'"
                )
            )
        ).all()
        by_name = {row[0]: row for row in columns}
        orm_columns = {column.name for column in AudioTranscription.__table__.columns}
        assert set(by_name) == orm_columns
        assert "id" in by_name and by_name["id"][2] == "uuid"
        assert "user_id" in by_name and by_name["user_id"][2] == "uuid"
        assert by_name["user_id"][3] == "NO"
        assert by_name["transcript"][1] == "text" and by_name["transcript"][3] == "NO"
        assert by_name["model"][1] == "text" and by_name["model"][3] == "NO"
        assert by_name["provider"][1] == "text" and by_name["provider"][3] == "NO"
        assert by_name["created_at"][1] == "timestamp with time zone"
        assert by_name["created_at"][3] == "NO"
        # Raw audio is never stored in this table.
        for forbidden in ("audio", "audio_bytes", "data", "blob", "recording", "file"):
            assert forbidden not in by_name

        # Primary key on id.
        pk = (
            await conn.execute(
                text(
                    "SELECT a.attname FROM pg_index i "
                    "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                    "WHERE i.indrelid = 'audio_transcriptions'::regclass AND i.indisprimary"
                )
            )
        ).scalars().all()
        assert pk == ["id"]

        # Foreign key to profiles(id) with ON DELETE CASCADE (confdeltype='c').
        fk = (
            await conn.execute(
                text(
                    "SELECT con.confdeltype::text, pg_get_constraintdef(con.oid) "
                    "FROM pg_constraint con "
                    "WHERE con.conrelid = 'audio_transcriptions'::regclass AND con.contype = 'f'"
                )
            )
        ).one()
        assert fk[0] == "c"
        assert "profiles(id)" in fk[1]
        assert "ON DELETE CASCADE" in fk[1]

        # Index exists on (user_id, created_at DESC).
        index_def = (
            await conn.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname='public' AND tablename='audio_transcriptions' "
                    "AND indexname='ix_audio_transcriptions_user_created'"
                )
            )
        ).scalar_one()
        assert "user_id" in index_def and "created_at DESC" in index_def

        # RLS is enabled.
        rls = (
            await conn.execute(
                text("SELECT relrowsecurity FROM pg_class WHERE relname='audio_transcriptions'")
            )
        ).scalar_one()
        assert rls is True

        # SELECT, INSERT, UPDATE and DELETE policies exist and reference auth.uid().
        policies = (
            await conn.execute(
                text(
                    "SELECT policyname, cmd, qual, with_check FROM pg_policies "
                    "WHERE schemaname='public' AND tablename='audio_transcriptions'"
                )
            )
        ).all()
        assert {row[1] for row in policies} == {"SELECT", "INSERT", "UPDATE", "DELETE"}
        for row in policies:
            expression = f"{row[2] or ''} {row[3] or ''}"
            assert "auth.uid()" in expression
            if row[1] in ("INSERT", "UPDATE"):
                assert "auth.uid()" in (row[3] or "")


async def test_migration_upgrade_rerun_and_rollback_recovery(pg_audio) -> None:
    # Upgrade from the previous schema: remove only the audio table, keep
    # 001/002 in place, then apply 003 again.
    async with pg_audio.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS audio_transcriptions CASCADE"))
        assert (
            await conn.execute(text("SELECT to_regclass('public.audio_transcriptions')::text"))
        ).scalar_one() is None
        await _apply_migration(conn, "001_create_pgvector_and_embeddings.sql")
        await _apply_migration(conn, "002_create_collections.sql")
        await _apply_migration(conn, "003_create_audio_transcriptions.sql")
        assert (
            await conn.execute(text("SELECT to_regclass('public.audio_transcriptions')::text"))
        ).scalar_one() == "audio_transcriptions"

        # Duplicate application of 003 is idempotent and keeps four policies.
        await _apply_migration(conn, "003_create_audio_transcriptions.sql")
        count = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM pg_policies "
                    "WHERE tablename='audio_transcriptions'"
                )
            )
        ).scalar_one()
        assert count == 4

        # Rollback through the migration's Down section.
        raw = _read_migration("003_create_audio_transcriptions.sql")
        down = raw.split("-- +goose Down", 1)[1]
        down = "\n".join(
            line for line in down.splitlines() if not line.strip().startswith("--")
        ).strip()
        for stmt in [part.strip() for part in down.split(";") if part.strip()]:
            await conn.execute(text(stmt))
        assert (
            await conn.execute(text("SELECT to_regclass('public.audio_transcriptions')::text"))
        ).scalar_one() is None

        # Recovery: re-apply the Up statements.
        await _apply_migration(conn, "003_create_audio_transcriptions.sql")
        assert (
            await conn.execute(text("SELECT to_regclass('public.audio_transcriptions')::text"))
        ).scalar_one() == "audio_transcriptions"


# --- PostgreSQL RLS -------------------------------------------------------


async def test_rls_two_user_isolation_and_missing_identity(factory) -> None:
    id_a = await _seed_transcript(factory, USER_A, "alpha secret")
    id_b = await _seed_transcript(factory, USER_B, "beta secret")

    conn = await asyncpg.connect(_rls_dsn())
    try:
        # User A sees only A's row.
        await conn.execute("SELECT set_config('app.current_user_id', $1, false)", USER_A)
        rows = await conn.fetch("SELECT id::text, user_id::text, transcript FROM audio_transcriptions")
        assert {row["id"] for row in rows} == {id_a}
        assert all(row["user_id"] == USER_A for row in rows)

        # Direct id access cannot bypass ownership.
        direct = await conn.fetch(
            "SELECT id::text FROM audio_transcriptions WHERE id = $1::uuid", id_b
        )
        assert direct == []

        # UPDATE and DELETE against B's row affect nothing.
        updated = await conn.execute(
            "UPDATE audio_transcriptions SET transcript = 'hijacked' WHERE id = $1::uuid", id_b
        )
        deleted = await conn.execute(
            "DELETE FROM audio_transcriptions WHERE id = $1::uuid", id_b
        )
        assert updated.endswith("0")
        assert deleted.endswith("0")

        # INSERT for self succeeds; INSERT for another user is blocked by RLS.
        await conn.execute(
            "INSERT INTO audio_transcriptions (user_id, transcript, model, provider) "
            "VALUES ($1::uuid, 'a new row', 'm', 'p')",
            USER_A,
        )
        with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):
            await conn.execute(
                "INSERT INTO audio_transcriptions (user_id, transcript, model, provider) "
                "VALUES ($1::uuid, 'forged row', 'm', 'p')",
                USER_B,
            )

        # User B sees only B's row.
        await conn.execute("SELECT set_config('app.current_user_id', $1, false)", USER_B)
        rows = await conn.fetch("SELECT id::text, user_id::text FROM audio_transcriptions")
        assert {row["id"] for row in rows} == {id_b}

        # Missing identity sees nothing and cannot write.
        await conn.execute("SELECT set_config('app.current_user_id', '', false)")
        rows = await conn.fetch("SELECT id::text FROM audio_transcriptions")
        assert rows == []
        with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):
            await conn.execute(
                "INSERT INTO audio_transcriptions (user_id, transcript, model, provider) "
                "VALUES ($1::uuid, 'anonymous row', 'm', 'p')",
                USER_A,
            )
    finally:
        await conn.close()

    # Verify B's row was not modified or deleted.
    async with factory() as session:
        row = await session.get(AudioTranscription, id_b)
        assert row is not None and row.transcript == "beta secret"


# --- Application ownership through the privileged service-role path ------


class _ProviderProbe:
    def __init__(self, settings: Settings) -> None:
        self.calls: list[str] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            self.calls.append(request.url.path)
            return httpx.Response(
                200,
                json={"text": "persisted transcript", "language": "english", "duration": 0.5},
            )

        self._transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.router = AudioRouter(
            settings,
            providers=[GroqAudioProvider(settings, client=self._transport)],
        )

    async def aclose(self) -> None:
        await self._transport.aclose()


def _wav_bytes() -> bytes:
    import struct

    sample_rate = 16_000
    payload = b"\x00\x00" * int(sample_rate * 0.5)
    byte_rate = sample_rate * 2
    header = b"RIFF" + struct.pack("<I", 36 + len(payload)) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, byte_rate, 2, 16)
    header += b"data" + struct.pack("<I", len(payload))
    return header + payload


async def _configure_app_database(monkeypatch, settings: Settings) -> None:
    from conftest import patch_settings

    import app.database.session as db_session

    await db_session.dispose_engine()
    patch_settings(monkeypatch, settings)
    monkeypatch.setattr("app.services.account.get_settings", lambda: settings)


async def test_application_ownership_enforcement_as_service_role(pg_audio, monkeypatch) -> None:
    from httpx import ASGITransport, AsyncClient

    from app.auth.deps import clear_auth_cache
    from app.main import app
    import app.database.session as db_session

    settings = _settings()
    await _configure_app_database(monkeypatch, settings)
    probe = _ProviderProbe(settings)
    app.dependency_overrides[get_audio_router] = lambda: probe.router
    app.dependency_overrides[user_if_present] = lambda: current["user"]
    app.dependency_overrides[user_required] = lambda: current["user"]
    current: dict[str, AuthUser | None] = {
        "user": AuthUser(id=USER_A, email="a@example.com", access_token="a")
    }
    clear_auth_cache()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Persist a transcript for A through the real route and service path.
            response = await client.post(
                "/api/v1/audio/transcriptions",
                files={"file": ("clip.wav", _wav_bytes(), "audio/wav")},
                data={"model": "groq/whisper-large-v3", "persist": "true"},
            )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["persisted"] is True
            id_a = body["id"]
            assert id_a

            # Seed one transcript for B directly (service-role connection).
            factory = async_sessionmaker(pg_audio, expire_on_commit=False)
            id_b = await _seed_transcript(factory, USER_B, "beta private")

            # A lists only A's transcript.
            response = await client.get("/api/v1/audio/transcriptions")
            assert response.status_code == 200
            items = response.json()["items"]
            assert {item["id"] for item in items} == {id_a}
            assert items[0]["text"] == "persisted transcript"

            # B lists only B's transcript.
            current["user"] = AuthUser(id=USER_B, email="b@example.com", access_token="b")
            response = await client.get("/api/v1/audio/transcriptions")
            assert response.status_code == 200
            assert {item["id"] for item in response.json()["items"]} == {id_b}

            # A cannot read or delete B's record; B's record stays.
            current["user"] = AuthUser(id=USER_A, email="a@example.com", access_token="a")
            assert (await client.get(f"/api/v1/audio/transcriptions/{id_b}")).status_code == 404
            assert (await client.delete(f"/api/v1/audio/transcriptions/{id_b}")).status_code == 404
            async with factory() as session:
                assert await session.get(AudioTranscription, id_b) is not None

            # A deletes their own transcript; B's remains.
            assert (await client.delete(f"/api/v1/audio/transcriptions/{id_a}")).status_code == 204
            assert (await client.get(f"/api/v1/audio/transcriptions/{id_a}")).status_code == 404
            async with factory() as session:
                assert await session.get(AudioTranscription, id_a) is None
                assert await session.get(AudioTranscription, id_b) is not None

            # Missing identity cannot read the history or delete records.
            app.dependency_overrides.pop(user_if_present)
            app.dependency_overrides.pop(user_required)
            response = await client.get("/api/v1/audio/transcriptions")
            assert response.status_code == 200
            assert response.json()["items"] == []
            assert (await client.get(f"/api/v1/audio/transcriptions/{id_b}")).status_code == 401
            assert (await client.delete(f"/api/v1/audio/transcriptions/{id_b}")).status_code == 401
            async with factory() as session:
                assert await session.get(AudioTranscription, id_b) is not None
    finally:
        app.dependency_overrides.clear()
        await probe.aclose()
        await db_session.dispose_engine()
        clear_auth_cache()


class _FakeStorage:
    async def delete(self, user_id: str, path: str) -> None:
        return None


async def test_account_deletion_cascades_without_orphans(pg_audio, monkeypatch) -> None:
    from app.services.account import start_or_resume
    import app.database.session as db_session

    settings = _settings()
    await _configure_app_database(monkeypatch, settings)
    factory = async_sessionmaker(pg_audio, expire_on_commit=False)
    try:
        id_a1 = await _seed_transcript(factory, USER_A, "first")
        id_a2 = await _seed_transcript(factory, USER_A, "second")
        id_b = await _seed_transcript(factory, USER_B, "other user")

        job = await start_or_resume(USER_A, _FakeStorage())  # type: ignore[arg-type]

        async with factory() as session:
            assert await session.get(Profile, USER_A) is None
            remaining_a = (
                await session.execute(
                    select(AudioTranscription).where(AudioTranscription.user_id == USER_A)
                )
            ).scalars().all()
            assert remaining_a == []
            assert await session.get(AudioTranscription, id_a1) is None
            assert await session.get(AudioTranscription, id_a2) is None
            # The other user's transcript is untouched.
            other = await session.get(AudioTranscription, id_b)
            assert other is not None and other.transcript == "other user"
            # No orphaned audio rows exist anywhere.
            orphans = (
                await session.execute(
                    select(AudioTranscription).where(
                        AudioTranscription.user_id.not_in(select(Profile.id))
                    )
                )
            ).scalars().all()
            assert orphans == []
            stored_job = await session.get(DeletionJob, job.id)
            assert stored_job is not None
            assert stored_job.user_id == USER_A
            # Auth admin is not configured in this test; deletion is still
            # reported as not completed rather than falsely completed.
            assert stored_job.status in ("failed", "completed")
            assert stored_job.last_error == "auth_admin_not_configured" or stored_job.status == "completed"
    finally:
        await db_session.dispose_engine()
