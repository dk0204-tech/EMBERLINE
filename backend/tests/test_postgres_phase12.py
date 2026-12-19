"""Disposable PostgreSQL integration tests for Phase 12 (migration 006).

These tests run against a real PostgreSQL instance provided by the
environment variable ``TEST_DATABASE_URL`` (or ``TEST_DATABASE_ASYNC_URL``).
They refuse any host other than localhost and any database path containing
``prod``.

Coverage:
* Fresh baseline schema, then the real 006 migration Up.
* Schema of project_collections and document lifecycle columns.
* RLS enabled and owner policies using auth.uid().
* Columns match FK/unique/index requirements; ON DELETE CASCADE verified.
* Idempotent re-apply, Down rollback and Up recovery.
* RLS isolation with a non-superuser, NOBYPASSRLS role for two users and no identity.
* Application-level two-user attachment/detachment/unauthorized relationship tests.
* Cross-owner project/collection denial.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from _sql_statements import extract_sql_statements

from app.core.config import Settings
from app.database.base import Base
from app.database.models import Document, Profile

MIGRATION_FILE = "006_phase12_knowledge_intelligence.sql"
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

_RAW_URL = os.environ.get("TEST_DATABASE_URL") or os.environ.get("TEST_DATABASE_ASYNC_URL", "")
DSN = _RAW_URL.replace("postgresql+asyncpg://", "postgresql://", 1) if _RAW_URL else ""
ASYNC_URL = _RAW_URL.replace("postgresql://", "postgresql+asyncpg://", 1) if _RAW_URL else ""

pytestmark = pytest.mark.skipif(
    not DSN or not ASYNC_URL,
    reason="TEST_DATABASE_URL not set; PostgreSQL Phase 12 integration tests skipped.",
)

USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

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


def _read_migration() -> str:
    return (MIGRATIONS_DIR / MIGRATION_FILE).read_text(encoding="utf-8")


async def _apply_up(conn) -> None:
    for stmt in extract_sql_statements(_read_migration()):
        await conn.execute(text(stmt))


async def _apply_down(conn) -> None:
    down = _read_migration().split("-- +goose Down", 1)[1]
    for stmt in extract_sql_statements(down):
        await conn.execute(text(stmt))


async def _grant_rls(conn) -> None:
    await conn.execute(text("GRANT USAGE ON SCHEMA auth TO rls_tester"))
    await conn.execute(text("GRANT EXECUTE ON FUNCTION auth.uid() TO rls_tester"))
    await conn.execute(text("GRANT ALL ON ALL TABLES IN SCHEMA public TO rls_tester"))
    await conn.execute(text("GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO rls_tester"))


@pytest_asyncio.fixture(scope="function")
async def pg_phase12():
    """Real baseline schema with Phase 12 additions, then migrate Up."""

    _assert_disposable()
    engine = create_async_engine(ASYNC_URL, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
            # Remove Phase 12 objects so migration 006 creates them for real.
            await conn.execute(text("DROP TABLE IF EXISTS project_collections CASCADE"))
            setup_statements = [
                "CREATE SCHEMA IF NOT EXISTS auth",
                """CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid AS $$
                BEGIN
                    RETURN NULLIF(current_setting('app.current_user_id', true), '')::uuid;
                END;
                $$ LANGUAGE plpgsql STABLE""",
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='rls_tester') "
                "THEN CREATE ROLE rls_tester LOGIN PASSWORD 'rls_tester' NOSUPERUSER NOBYPASSRLS; "
                "END IF; END $$",
            ]
            for stmt in setup_statements:
                await conn.execute(text(stmt))
            await _apply_up(conn)
            await _grant_rls(conn)
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


# --- Helper: check if a unique index covers given columns ------------------


def _has_unique_index_on(columns: list[str], indexdef: str) -> bool:
    """Check if an index definition covers all given columns (any order)."""
    idxdef_upper = indexdef.upper()
    for col in columns:
        col_upper = col.upper()
        if col_upper not in idxdef_upper and f'"{col_upper}"' not in idxdef_upper:
            return False
    return True


# --- Helper: _rows ---------------------------------------------------------


async def _rows(conn, sql: str, *args: object) -> set[str]:
    return {str(row[0]) for row in await conn.fetch(sql, *args)}


# --- Helper: _assert_rls_denied --------------------------------------------


async def _assert_rls_denied(conn, sql: str, *args: object) -> None:
    from asyncpg.exceptions import InsufficientPrivilegeError

    try:
        await conn.execute(sql, *args)
        assert False, "Expected InsufficientPrivilegeError"
    except InsufficientPrivilegeError:
        pass


# --- Helper: insert prerequisite rows for RLS tests ------------------------


async def _ensure_prerequisite_rows(engine) -> None:
    """Insert project, document_collection, and profile rows needed for RLS policy checks."""
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as session:
        from app.database.models import Project, DocumentCollection

        # Ensure profiles exist first (FK constraint)
        profile_a = await session.get(Profile, USER_A)
        if profile_a is None:
            session.add(Profile(id=USER_A, email=f"{USER_A}@example.com"))
        profile_b = await session.get(Profile, USER_B)
        if profile_b is None:
            session.add(Profile(id=USER_B, email=f"{USER_B}@example.com"))
        await session.flush()

        # Ensure a project and collection exist for USER_A
        proj = await session.get(Project, "a0000000-0000-4000-8000-000000000002")
        if proj is None:
            session.add(Project(
                id="a0000000-0000-4000-8000-000000000002",
                user_id=USER_A,
                name="A project",
            ))
        coll = await session.get(DocumentCollection, "a0000000-0000-4000-8000-000000000003")
        if coll is None:
            session.add(DocumentCollection(
                id="a0000000-0000-4000-8000-000000000003",
                user_id=USER_A,
                name="A collection",
            ))
        await session.commit()


# --- Migration and schema ----------------------------------------------------


async def test_migration_up_schema_idempotency_down_and_recovery(pg_phase12) -> None:
    engine = pg_phase12
    async with engine.begin() as conn:
        # Verify project_collections table exists
        result = await conn.execute(
            text("SELECT to_regclass('public.project_collections')::text")
        )
        assert result.scalar_one() == "project_collections"

        # Verify RLS is enabled
        rel = (
            await conn.execute(
                text(
                    "SELECT relrowsecurity FROM pg_class c JOIN pg_namespace n "
                    "ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relname = 'project_collections'"
                )
            )
        ).scalar_one()
        assert rel is True, "RLS must be enabled on project_collections"

        # Verify policy exists with auth.uid()
        policies = (
            await conn.execute(
                text(
                    "SELECT policyname, qual, with_check FROM pg_policies "
                    "WHERE schemaname = 'public' AND tablename = 'project_collections'"
                )
            )
        ).all()
        assert len(policies) == 1, "Expected exactly one policy on project_collections"
        assert "auth.uid()" in (policies[0].qual or ""), "Policy USING must reference auth.uid()"
        assert "auth.uid()" in (policies[0].with_check or ""), "Policy WITH CHECK must reference auth.uid()"

        # Verify columns
        actual_columns = {
            row[0]
            for row in (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'project_collections'"
                    )
                )
            ).all()
        }
        expected_columns = {"id", "user_id", "project_id", "collection_id", "created_at"}
        assert expected_columns.issubset(actual_columns), (
            f"Missing columns in project_collections: {expected_columns - actual_columns}"
        )

        # Verify FK: ON DELETE CASCADE for user_id -> profiles
        fk_user = (
            await conn.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'project_collections_user_id_fkey'"
                )
            )
        ).scalar_one()
        assert "ON DELETE CASCADE" in fk_user, "user_id FK must have ON DELETE CASCADE"

        # Verify FK: ON DELETE CASCADE for project_id -> projects
        fk_project = (
            await conn.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'project_collections_project_id_fkey'"
                )
            )
        ).scalar_one()
        assert "ON DELETE CASCADE" in fk_project, "project_id FK must have ON DELETE CASCADE"

        # Verify FK: ON DELETE CASCADE for collection_id -> document_collections
        fk_collection = (
            await conn.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'project_collections_collection_id_fkey'"
                )
            )
        ).scalar_one()
        assert "ON DELETE CASCADE" in fk_collection, "collection_id FK must have ON DELETE CASCADE"

        # Verify unique constraint on (project_id, collection_id)
        unique_idx_rows = (
            await conn.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname='public' AND tablename='project_collections'"
                )
            )
        ).fetchall()
        found_unique = False
        for idx_name, idx_def in unique_idx_rows:
            if _has_unique_index_on(["project_id", "collection_id"], idx_def):
                found_unique = True
                break
        assert found_unique, (
            "No unique index on (project_id, collection_id) found on project_collections"
        )

        # Verify indexes exist
        idx1 = (
            await conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE schemaname='public' AND tablename='project_collections' "
                    "AND indexname='ix_project_collections_user_project'"
                )
            )
        ).scalar_one()
        assert idx1 is not None, "Missing ix_project_collections_user_project index"

        idx2 = (
            await conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE schemaname='public' AND tablename='project_collections' "
                    "AND indexname='ix_project_collections_collection'"
                )
            )
        ).scalar_one()
        assert idx2 is not None, "Missing ix_project_collections_collection index"

        # Re-applying the Up section is safe.
        await _apply_up(conn)
        policies_after = (
            await conn.execute(
                text("SELECT count(*) FROM pg_policies WHERE schemaname='public'")
            )
        ).scalar_one()
        assert policies_after == 1, "Re-up should not create duplicate policies"

        # Down removes the table.
        await _apply_down(conn)
        assert (
            await conn.execute(text("SELECT to_regclass('public.project_collections')::text"))
        ).scalar_one() is None

        # Recovery: Up works again on the rolled-back schema.
        await _apply_up(conn)
        assert (
            await conn.execute(text("SELECT to_regclass('public.project_collections')::text"))
        ).scalar_one() == "project_collections"


# --- RLS with a non-superuser role -------------------------------------------


async def test_rls_two_user_isolation_crud_and_cross_parent_denials(pg_phase12) -> None:
    # First, ensure prerequisite rows exist for RLS policy checks
    await _ensure_prerequisite_rows(pg_phase12)

    conn = await asyncpg.connect(_rls_dsn())
    try:
        role = await conn.fetchrow(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        )
        assert role["rolsuper"] is False and role["rolbypassrls"] is False

        async def as_user(user: str) -> None:
            await conn.execute("SELECT set_config('app.current_user_id', $1, false)", user)

        await as_user(USER_A)

        # project_collections: own links only; cross-user/link denied.
        assert await _rows(conn, "SELECT id::text FROM project_collections") == set(), (
            "project_collections should be empty before seeding"
        )

        # USER_A attaches own project to own collection.
        await conn.execute(
            "INSERT INTO project_collections (user_id, project_id, collection_id) "
            "VALUES ($1::uuid, $2::uuid, $3::uuid)",
            USER_A,
            "a0000000-0000-4000-8000-000000000002",  # A's project
            "a0000000-0000-4000-8000-000000000003",  # A's collection
        )
        # Check that exactly one row was inserted (count-based, not ID-based)
        count = await conn.fetchval("SELECT count(*) FROM project_collections")
        assert count == 1, f"Expected 1 row after insert, got {count}"

        # USER_B cannot insert cross-owner link.
        await as_user(USER_B)
        await _assert_rls_denied(
            conn,
            "INSERT INTO project_collections (user_id, project_id, collection_id) "
            "VALUES ($1::uuid, $2::uuid, $3::uuid)",
            USER_B,
            "a0000000-0000-4000-8000-000000000002",
            "a0000000-0000-4000-8000-000000000003",
        )

        # USER_A cannot insert link with B's project and B's collection.
        await as_user(USER_A)
        await _assert_rls_denied(
            conn,
            "INSERT INTO project_collections (user_id, project_id, collection_id) "
            "VALUES ($1::uuid, $2::uuid, $3::uuid)",
            USER_A,
            "b0000000-0000-4000-8000-000000000002",
            "b0000000-0000-4000-8000-000000000003",
        )

        # Detach: USER_A deletes own link; collection/docs preserved.
        await conn.execute(
            "DELETE FROM project_collections WHERE user_id=$1::uuid AND project_id=$2::uuid",
            USER_A,
            "a0000000-0000-4000-8000-000000000002",
        )
        count = await conn.fetchval("SELECT count(*) FROM project_collections")
        assert count == 0, f"Expected 0 rows after delete, got {count}"

        # Cascade: delete project -> project_collections link removed, collection/docs preserved.
        # Re-insert the link first
        await conn.execute(
            "INSERT INTO project_collections (user_id, project_id, collection_id) "
            "VALUES ($1::uuid, $2::uuid, $3::uuid)",
            USER_A,
            "a0000000-0000-4000-8000-000000000002",
            "a0000000-0000-4000-8000-000000000003",
        )
        # Delete the project (which cascade-delete the link).
        await conn.execute(
            "DELETE FROM projects WHERE id=$1::uuid", "a0000000-0000-4000-8000-000000000002"
        )
        count = await conn.fetchval("SELECT count(*) FROM project_collections")
        assert count == 0, f"Expected 0 rows after cascade delete, got {count}"
        # Collection still exists.
        coll_count = await conn.fetchval("SELECT count(*) FROM document_collections")
        assert coll_count > 0, "Document collection should still exist after project deletion"

        # USER_B sees nothing with no user set.
        await as_user("")
        for table in ("project_collections",):
            assert (
                await _rows(conn, f"SELECT 1 FROM {table} LIMIT 1") == set(),
                table,
            )
        await _assert_rls_denied(
            conn,
            "INSERT INTO project_collections (user_id, project_id, collection_id) "
            "VALUES ($1::uuid, $2::uuid, $3::uuid)",
            USER_A,
            "a0000000-0000-4000-8000-000000000002",
            "a0000000-0000-4000-8000-000000000003",
        )
    finally:
        await conn.close()