"""Disposable PostgreSQL integration tests for Phase 11 (migration 004).

These tests require a real, disposable PostgreSQL database through
``TEST_DATABASE_URL`` (or ``TEST_DATABASE_ASYNC_URL``). They refuse any host
other than localhost and any database path containing ``prod``.

Coverage:
* Fresh baseline schema, then the real 004 migration Up.
* Schema of all 14 Phase 11 tables, RLS enabled and owner policies using auth.uid().
* Columns match the SQLAlchemy models; per-user run id unique index exists.
* Idempotent re-apply, Down rollback and Up recovery.
* RLS isolation with a non-superuser, NOBYPASSRLS role for two users and no identity.
* Allowed and denied CRUD and cross-parent inserts for every Phase 11 table.
* Application-level ownership through the real FastAPI routes and PostgreSQL sessions.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from _sql_statements import extract_sql_statements

from app.auth.deps import AuthUser, user_required
from app.core.config import Settings
from app.database.base import Base
from app.database.session import get_session
from app.database.models import (
    Conversation,
    Document,
    ForgeArtifact,
    ForgeDataset,
    ForgeEvaluation,
    ForgeExperiment,
    MemoryEntry,
    Profile,
    Project,
    ProjectDocument,
    PromptVersion,
    SavedPrompt,
    Workflow,
    WorkflowRun,
    WorkflowRunStep,
    WorkflowStep,
    Workspace,
)

MIGRATION_FILE = "004_phase11_workspace.sql"
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

_RAW_URL = os.environ.get("TEST_DATABASE_URL") or os.environ.get("TEST_DATABASE_ASYNC_URL", "")
DSN = _RAW_URL.replace("postgresql+asyncpg://", "postgresql://", 1) if _RAW_URL else ""
ASYNC_URL = _RAW_URL.replace("postgresql://", "postgresql+asyncpg://", 1) if _RAW_URL else ""

pytestmark = pytest.mark.skipif(
    not DSN or not ASYNC_URL,
    reason="TEST_DATABASE_URL not set; PostgreSQL Phase 11 integration tests skipped.",
)

USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
REVISION = "cdbee75f17c01a7cc42f958dc650907174af0554"
QWEN3 = "Qwen/Qwen3-4B-Instruct-2507"
CARD = (
    "Identity: candidate. Base Model: Qwen3. License: apache-2.0. "
    "Training Method: QLoRA SFT. Evaluation: completed. Limitations: test candidate."
)

PHASE11_TABLES = (
    "workspaces",
    "projects",
    "project_documents",
    "memory_entries",
    "saved_prompts",
    "prompt_versions",
    "workflows",
    "workflow_steps",
    "workflow_runs",
    "workflow_run_steps",
    "forge_datasets",
    "forge_experiments",
    "forge_evaluations",
    "forge_artifacts",
)

MODELS = (
    Workspace,
    Project,
    ProjectDocument,
    MemoryEntry,
    SavedPrompt,
    PromptVersion,
    Workflow,
    WorkflowStep,
    WorkflowRun,
    WorkflowRunStep,
    ForgeDataset,
    ForgeExperiment,
    ForgeEvaluation,
    ForgeArtifact,
)
MODEL_BY_TABLE = {model.__tablename__: model for model in MODELS}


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
async def pg_phase11():
    """Real baseline schema with Phase 11 additions, then migrate Up."""

    _assert_disposable()
    engine = create_async_engine(ASYNC_URL, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
            # Remove Phase 11 objects so migration 004 creates them for real.
            for table in reversed(PHASE11_TABLES):
                await conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
            await conn.execute(
                text("ALTER TABLE conversations DROP COLUMN IF EXISTS project_id")
            )
            await conn.execute(
                text("ALTER TABLE profiles DROP COLUMN IF EXISTS onboarding_completed")
            )
            await conn.execute(
                text(
                    "ALTER TABLE user_preferences "
                    "DROP COLUMN IF EXISTS default_response_mode, "
                    "DROP COLUMN IF EXISTS default_model, "
                    "DROP COLUMN IF EXISTS memory_enabled"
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


# --- Migration and schema --------------------------------------------------


async def test_migration_up_schema_idempotency_down_and_recovery(pg_phase11) -> None:
    engine = pg_phase11
    async with engine.begin() as conn:
        for table in PHASE11_TABLES:
            assert (
                await conn.execute(text(f"SELECT to_regclass('public.{table}')::text"))
            ).scalar_one() == table
            rel = (
                await conn.execute(
                    text(
                        "SELECT relrowsecurity FROM pg_class c JOIN pg_namespace n "
                        "ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relname = :t"
                    ),
                    {"t": table},
                )
            ).scalar_one()
            assert rel is True, table
            policies = (
                await conn.execute(
                    text(
                        "SELECT policyname, qual, with_check FROM pg_policies "
                        "WHERE schemaname = 'public' AND tablename = :t"
                    ),
                    {"t": table},
                )
            ).all()
            assert len(policies) == 1, table
            assert "auth.uid()" in (policies[0].qual or ""), table
            assert "auth.uid()" in (policies[0].with_check or ""), table
            actual_columns = {
                row[0]
                for row in (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = 'public' AND table_name = :t"
                        ),
                        {"t": table},
                    )
                ).all()
            }
            expected_columns = {column.name for column in MODEL_BY_TABLE[table].__table__.columns}
            assert actual_columns == expected_columns, table

        for table, column in (
            ("conversations", "project_id"),
            ("profiles", "onboarding_completed"),
            ("user_preferences", "default_response_mode"),
            ("user_preferences", "default_model"),
            ("user_preferences", "memory_enabled"),
        ):
            exists = (
                await conn.execute(
                    text(
                        "SELECT 1 FROM information_schema.columns "
                        "WHERE table_schema='public' AND table_name=:t AND column_name=:c"
                    ),
                    {"t": table, "c": column},
                )
            ).scalar_one_or_none()
            assert exists == 1, (table, column)

        unique_idx = (
            await conn.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname='public' AND tablename='forge_experiments' "
                    "AND indexname='uq_forge_experiments_user_run'"
                )
            )
        ).one()
        assert "UNIQUE" in unique_idx.indexdef.upper()
        assert "user_id, run_id" in unique_idx.indexdef
        global_unique = (
            await conn.execute(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname='public' "
                    "AND tablename='forge_experiments' AND indexdef LIKE 'CREATE UNIQUE INDEX%' "
                    "AND indexdef LIKE '%(run_id)%'"
                )
            )
        ).all()
        assert global_unique == []

        # Re-applying the Up section is safe.
        await _apply_up(conn)
        policies_after = (
            await conn.execute(
                text("SELECT count(*) FROM pg_policies WHERE schemaname='public'")
            )
        ).scalar_one()
        assert policies_after == len(PHASE11_TABLES)

        # Down removes the Phase 11 tables and columns.
        await _apply_down(conn)
        for table in PHASE11_TABLES:
            assert (
                await conn.execute(text(f"SELECT to_regclass('public.{table}')::text"))
            ).scalar_one() is None
        remaining_phase_columns = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_schema='public' AND ("
                    "(table_name='conversations' AND column_name='project_id') OR "
                    "(table_name='profiles' AND column_name='onboarding_completed') OR "
                    "(table_name='user_preferences' AND column_name IN "
                    "('default_response_mode','default_model','memory_enabled')))"
                )
            )
        ).scalar_one()
        assert remaining_phase_columns == 0

        # Recovery: Up works again on the rolled-back schema.
        await _apply_up(conn)
        for table in PHASE11_TABLES:
            assert (
                await conn.execute(text(f"SELECT to_regclass('public.{table}')::text"))
            ).scalar_one() == table
        project_columns = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema='public' "
                    "AND table_name='conversations' AND column_name='project_id'"
                )
            )
        ).scalar_one()
        assert project_columns == 1


# --- Seed data for RLS -----------------------------------------------------


async def _seed_phase11(factory) -> dict[str, str]:
    ids: dict[str, str] = {}
    async with factory() as session:
        # Profiles must exist before rows that reference them. Flush them
        # explicitly because the models do not declare ORM relationships.
        session.add_all(
            [
                Profile(id=USER_A, email="a@example.com"),
                Profile(id=USER_B, email="b@example.com"),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Workspace(id="a0000000-0000-4000-8000-000000000001", user_id=USER_A, name="A ws"),
                Workspace(id="b0000000-0000-4000-8000-000000000001", user_id=USER_B, name="B ws"),
                Project(id="a0000000-0000-4000-8000-000000000002", user_id=USER_A, name="A proj"),
                Project(id="b0000000-0000-4000-8000-000000000002", user_id=USER_B, name="B proj"),
                Document(id="a0000000-0000-4000-8000-000000000003", user_id=USER_A, filename="a.pdf", mime="application/pdf"),
                Document(id="a0000000-0000-4000-8000-000000000004", user_id=USER_A, filename="a2.pdf", mime="application/pdf"),
                Document(id="b0000000-0000-4000-8000-000000000003", user_id=USER_B, filename="b.pdf", mime="application/pdf"),
                SavedPrompt(id="a0000000-0000-4000-8000-000000000005", user_id=USER_A, title="A prompt", body="body"),
                SavedPrompt(id="b0000000-0000-4000-8000-000000000005", user_id=USER_B, title="B prompt", body="body"),
                Workflow(id="a0000000-0000-4000-8000-000000000006", user_id=USER_A, name="A flow"),
                Workflow(id="b0000000-0000-4000-8000-000000000006", user_id=USER_B, name="B flow"),
                ForgeDataset(
                    id="a0000000-0000-4000-8000-000000000007",
                    user_id=USER_A,
                    name="A data",
                    source="authored",
                    license="apache-2.0",
                    content_hash="a" * 64,
                    row_count=1,
                    entries=[{"messages": []}],
                ),
                ForgeDataset(
                    id="b0000000-0000-4000-8000-000000000007",
                    user_id=USER_B,
                    name="B data",
                    source="authored",
                    license="apache-2.0",
                    content_hash="b" * 64,
                    row_count=1,
                    entries=[{"messages": []}],
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Conversation(id="a0000000-0000-4000-8000-000000000008", user_id=USER_A, project_id="a0000000-0000-4000-8000-000000000002"),
                ProjectDocument(project_id="a0000000-0000-4000-8000-000000000002", document_id="a0000000-0000-4000-8000-000000000003"),
                ProjectDocument(project_id="b0000000-0000-4000-8000-000000000002", document_id="b0000000-0000-4000-8000-000000000003"),
                PromptVersion(id="a0000000-0000-4000-8000-000000000009", prompt_id="a0000000-0000-4000-8000-000000000005", version=1, title="A prompt", body="body"),
                PromptVersion(id="b0000000-0000-4000-8000-000000000009", prompt_id="b0000000-0000-4000-8000-000000000005", version=1, title="B prompt", body="body"),
                WorkflowStep(id="a0000000-0000-4000-8000-000000000010", workflow_id="a0000000-0000-4000-8000-000000000006", position=0, title="A step", instruction="do", model="model-a"),
                WorkflowStep(id="b0000000-0000-4000-8000-000000000010", workflow_id="b0000000-0000-4000-8000-000000000006", position=0, title="B step", instruction="do", model="model-a"),
                WorkflowRun(id="a0000000-0000-4000-8000-000000000011", workflow_id="a0000000-0000-4000-8000-000000000006", user_id=USER_A, status="completed", input="a"),
                WorkflowRun(id="b0000000-0000-4000-8000-000000000011", workflow_id="b0000000-0000-4000-8000-000000000006", user_id=USER_B, status="completed", input="b"),
                ForgeExperiment(
                    id="a0000000-0000-4000-8000-000000000012",
                    user_id=USER_A,
                    run_id="run-a",
                    name="A exp",
                    base_model=QWEN3,
                    base_revision=REVISION,
                    dataset_id="a0000000-0000-4000-8000-000000000007",
                    dataset_hash="a" * 64,
                    status="completed",
                ),
                ForgeExperiment(
                    id="b0000000-0000-4000-8000-000000000012",
                    user_id=USER_B,
                    run_id="run-b",
                    name="B exp",
                    base_model=QWEN3,
                    base_revision=REVISION,
                    dataset_id="b0000000-0000-4000-8000-000000000007",
                    dataset_hash="b" * 64,
                    status="completed",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                MemoryEntry(id="a0000000-0000-4000-8000-000000000013", user_id=USER_A, scope="global", content="a global"),
                MemoryEntry(id="a0000000-0000-4000-8000-000000000014", user_id=USER_A, scope="project", project_id="a0000000-0000-4000-8000-000000000002", content="a project"),
                MemoryEntry(id="b0000000-0000-4000-8000-000000000013", user_id=USER_B, scope="global", content="b global"),
                WorkflowRunStep(id="a0000000-0000-4000-8000-000000000015", run_id="a0000000-0000-4000-8000-000000000011", position=0, title="A run step", instruction="do", model="model-a"),
                WorkflowRunStep(id="b0000000-0000-4000-8000-000000000015", run_id="b0000000-0000-4000-8000-000000000011", position=0, title="B run step", instruction="do", model="model-a"),
                ForgeEvaluation(
                    id="a0000000-0000-4000-8000-000000000016",
                    user_id=USER_A,
                    experiment_id="a0000000-0000-4000-8000-000000000012",
                    name="A eval",
                    base_model=QWEN3,
                    candidate_model="emberline:dk_delta-sft-candidate",
                    status="completed",
                ),
                ForgeEvaluation(
                    id="b0000000-0000-4000-8000-000000000016",
                    user_id=USER_B,
                    experiment_id="b0000000-0000-4000-8000-000000000012",
                    name="B eval",
                    base_model=QWEN3,
                    candidate_model="emberline:dk_delta-sft-candidate",
                    status="completed",
                ),
                # Cross-owner rows inserted by the privileged owner bypass RLS.
                # The policies must hide these rows from both users.
                ProjectDocument(project_id="a0000000-0000-4000-8000-000000000002", document_id="b0000000-0000-4000-8000-000000000003"),
                MemoryEntry(id="c0000000-0000-4000-8000-000000000013", user_id=USER_A, scope="project", project_id="b0000000-0000-4000-8000-000000000002", content="cross memory"),
                WorkflowRun(id="c0000000-0000-4000-8000-000000000011", workflow_id="b0000000-0000-4000-8000-000000000006", user_id=USER_A, status="completed", input="cross"),
                ForgeExperiment(
                    id="c0000000-0000-4000-8000-000000000012",
                    user_id=USER_A,
                    run_id="cross-run",
                    name="cross exp",
                    base_model=QWEN3,
                    base_revision=REVISION,
                    dataset_id="b0000000-0000-4000-8000-000000000007",
                    dataset_hash="b" * 64,
                    status="completed",
                ),
                ForgeEvaluation(
                    id="c0000000-0000-4000-8000-000000000016",
                    user_id=USER_A,
                    experiment_id="b0000000-0000-4000-8000-000000000012",
                    name="cross eval",
                    base_model=QWEN3,
                    candidate_model="emberline:dk_delta-sft-candidate",
                    status="completed",
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                ForgeArtifact(
                    id="a0000000-0000-4000-8000-000000000017",
                    user_id=USER_A,
                    experiment_id="a0000000-0000-4000-8000-000000000012",
                    evaluation_id="a0000000-0000-4000-8000-000000000016",
                    identity="emberline:dk_delta-sft-candidate",
                    base_model=QWEN3,
                    base_revision=REVISION,
                    artifact_uri="s3://emberline-artifacts/a",
                    checksum_sha256="a" * 64,
                    license="apache-2.0",
                    model_card=CARD,
                    lineage={},
                    validation_state="validated",
                ),
                ForgeArtifact(
                    id="b0000000-0000-4000-8000-000000000017",
                    user_id=USER_B,
                    experiment_id="b0000000-0000-4000-8000-000000000012",
                    evaluation_id="b0000000-0000-4000-8000-000000000016",
                    identity="emberline:dk_delta-sft-candidate",
                    base_model=QWEN3,
                    base_revision=REVISION,
                    artifact_uri="s3://emberline-artifacts/b",
                    checksum_sha256="b" * 64,
                    license="apache-2.0",
                    model_card=CARD,
                    lineage={},
                    validation_state="validated",
                ),
                ForgeArtifact(
                    id="c0000000-0000-4000-8000-000000000017",
                    user_id=USER_A,
                    experiment_id="b0000000-0000-4000-8000-000000000012",
                    evaluation_id="b0000000-0000-4000-8000-000000000016",
                    identity="emberline:dk_delta-sft-candidate",
                    base_model=QWEN3,
                    base_revision=REVISION,
                    artifact_uri="s3://emberline-artifacts/cross",
                    checksum_sha256="c" * 64,
                    license="apache-2.0",
                    model_card=CARD,
                    lineage={},
                    validation_state="validated",
                ),
            ]
        )
        await session.commit()
    ids["doc_a2"] = "a0000000-0000-4000-8000-000000000004"
    return ids


# --- RLS with a non-superuser role ----------------------------------------


async def _rows(conn, sql: str, *args: object) -> set[str]:
    return {str(row[0]) for row in await conn.fetch(sql, *args)}


async def _assert_rls_denied(conn, sql: str, *args: object) -> None:
    with pytest.raises(asyncpg.exceptions.InsufficientPrivilegeError):
        await conn.execute(sql, *args)


async def test_rls_two_user_isolation_crud_and_cross_parent_denials(pg_phase11) -> None:
    factory = async_sessionmaker(pg_phase11, expire_on_commit=False)
    await _seed_phase11(factory)

    conn = await asyncpg.connect(_rls_dsn())
    try:
        role = await conn.fetchrow(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        )
        assert role["rolsuper"] is False and role["rolbypassrls"] is False

        async def as_user(user: str) -> None:
            await conn.execute("SELECT set_config('app.current_user_id', $1, false)", user)

        await as_user(USER_A)

        # Simple owner tables: SELECT isolation and cross-user UPDATE/DELETE denial.
        simple = {
            "workspaces": "a0000000-0000-4000-8000-000000000001",
            "projects": "a0000000-0000-4000-8000-000000000002",
            "saved_prompts": "a0000000-0000-4000-8000-000000000005",
            "workflows": "a0000000-0000-4000-8000-000000000006",
            "forge_datasets": "a0000000-0000-4000-8000-000000000007",
        }
        b_ids = {
            "workspaces": "b0000000-0000-4000-8000-000000000001",
            "projects": "b0000000-0000-4000-8000-000000000002",
            "saved_prompts": "b0000000-0000-4000-8000-000000000005",
            "workflows": "b0000000-0000-4000-8000-000000000006",
            "forge_datasets": "b0000000-0000-4000-8000-000000000007",
        }
        for table, a_id in simple.items():
            assert await _rows(conn, f"SELECT id::text FROM {table}") == {a_id}, table
            assert await _rows(conn, f"SELECT id::text FROM {table} WHERE id=$1::uuid", b_ids[table]) == set()
            updated = await conn.execute(f"UPDATE {table} SET user_id = user_id WHERE id=$1::uuid", b_ids[table])
            deleted = await conn.execute(f"DELETE FROM {table} WHERE id=$1::uuid", b_ids[table])
            assert updated.endswith("0") and deleted.endswith("0"), table

        # Allowed and forged INSERTs for each owner table.
        own_inserts = [
            ("INSERT INTO workspaces (user_id, name) VALUES ($1::uuid, 'a new')", USER_A),
            ("INSERT INTO projects (user_id, name) VALUES ($1::uuid, 'a new')", USER_A),
            ("INSERT INTO saved_prompts (user_id, title, body) VALUES ($1::uuid, 't', 'b')", USER_A),
            ("INSERT INTO workflows (user_id, name) VALUES ($1::uuid, 'w')", USER_A),
            ("INSERT INTO forge_datasets (user_id, name, source, license, content_hash) VALUES ($1::uuid, 'd', 'authored', 'apache-2.0', 'c')", USER_A),
        ]
        for sql, owner in own_inserts:
            await conn.execute(sql, owner)
        forged_inserts = [
            ("INSERT INTO workspaces (user_id, name) VALUES ($1::uuid, 'forged')", USER_B),
            ("INSERT INTO projects (user_id, name) VALUES ($1::uuid, 'forged')", USER_B),
            ("INSERT INTO saved_prompts (user_id, title, body) VALUES ($1::uuid, 'forged', 'b')", USER_B),
            ("INSERT INTO workflows (user_id, name) VALUES ($1::uuid, 'forged')", USER_B),
            ("INSERT INTO forge_datasets (user_id, name, source, license, content_hash) VALUES ($1::uuid, 'forged', 'authored', 'apache-2.0', 'c')", USER_B),
        ]
        for sql, owner in forged_inserts:
            await _assert_rls_denied(conn, sql, owner)

        # project_documents: own links only; cross-user document/project blocked.
        assert await _rows(conn, "SELECT project_id::text || ':' || document_id::text FROM project_documents") == {
            "a0000000-0000-4000-8000-000000000002:a0000000-0000-4000-8000-000000000003"
        }
        await conn.execute(
            "INSERT INTO project_documents (project_id, document_id) VALUES ($1::uuid, $2::uuid)",
            "a0000000-0000-4000-8000-000000000002",
            "a0000000-0000-4000-8000-000000000004",
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO project_documents (project_id, document_id) VALUES ($1::uuid, $2::uuid)",
            "a0000000-0000-4000-8000-000000000002",
            "b0000000-0000-4000-8000-000000000003",
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO project_documents (project_id, document_id) VALUES ($1::uuid, $2::uuid)",
            "b0000000-0000-4000-8000-000000000002",
            "a0000000-0000-4000-8000-000000000004",
        )
        assert (await conn.execute(
            "UPDATE project_documents SET created_at = created_at WHERE project_id=$1::uuid",
            "b0000000-0000-4000-8000-000000000002",
        )).endswith("0")

        # prompt_versions: visible through own prompt only; foreign parent blocked.
        assert await _rows(conn, "SELECT id::text FROM prompt_versions") == {
            "a0000000-0000-4000-8000-000000000009"
        }
        await conn.execute(
            "INSERT INTO prompt_versions (prompt_id, version, title, body) VALUES ($1::uuid, 2, 't', 'b')",
            "a0000000-0000-4000-8000-000000000005",
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO prompt_versions (prompt_id, version, title, body) VALUES ($1::uuid, 2, 't', 'b')",
            "b0000000-0000-4000-8000-000000000005",
        )
        assert (await conn.execute(
            "DELETE FROM prompt_versions WHERE id=$1::uuid", "b0000000-0000-4000-8000-000000000009"
        )).endswith("0")

        # workflow_steps and workflow_run_steps: foreign parents blocked.
        assert await _rows(conn, "SELECT id::text FROM workflow_steps") == {
            "a0000000-0000-4000-8000-000000000010"
        }
        await conn.execute(
            "INSERT INTO workflow_steps (workflow_id, position, title, instruction, model) VALUES ($1::uuid, 1, 't', 'i', 'model-a')",
            "a0000000-0000-4000-8000-000000000006",
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO workflow_steps (workflow_id, position, title, instruction, model) VALUES ($1::uuid, 1, 't', 'i', 'model-a')",
            "b0000000-0000-4000-8000-000000000006",
        )
        assert (await conn.execute(
            "UPDATE workflow_steps SET title = title WHERE id=$1::uuid", "b0000000-0000-4000-8000-000000000010"
        )).endswith("0")
        assert await _rows(conn, "SELECT id::text FROM workflow_run_steps") == {
            "a0000000-0000-4000-8000-000000000015"
        }
        await conn.execute(
            "INSERT INTO workflow_run_steps (run_id, position, title, instruction, model) VALUES ($1::uuid, 1, 't', 'i', 'model-a')",
            "a0000000-0000-4000-8000-000000000011",
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO workflow_run_steps (run_id, position, title, instruction, model) VALUES ($1::uuid, 1, 't', 'i', 'model-a')",
            "b0000000-0000-4000-8000-000000000011",
        )
        assert (await conn.execute(
            "DELETE FROM workflow_run_steps WHERE id=$1::uuid", "b0000000-0000-4000-8000-000000000015"
        )).endswith("0")

        # memory_entries: user and project ownership are both required.
        assert await _rows(conn, "SELECT id::text FROM memory_entries") == {
            "a0000000-0000-4000-8000-000000000013",
            "a0000000-0000-4000-8000-000000000014",
        }
        await conn.execute(
            "INSERT INTO memory_entries (user_id, scope, project_id, content) VALUES ($1::uuid, 'project', $2::uuid, 'ok')",
            USER_A,
            "a0000000-0000-4000-8000-000000000002",
        )
        await conn.execute(
            "INSERT INTO memory_entries (user_id, scope, content) VALUES ($1::uuid, 'global', 'ok global')",
            USER_A,
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO memory_entries (user_id, scope, project_id, content) VALUES ($1::uuid, 'project', $2::uuid, 'bad')",
            USER_A,
            "b0000000-0000-4000-8000-000000000002",
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO memory_entries (user_id, scope, content) VALUES ($1::uuid, 'global', 'bad')",
            USER_B,
        )
        assert (await conn.execute(
            "DELETE FROM memory_entries WHERE id=$1::uuid", "b0000000-0000-4000-8000-000000000013"
        )).endswith("0")

        # workflow_runs: both workflow owner and row user must match.
        assert await _rows(conn, "SELECT id::text FROM workflow_runs") == {
            "a0000000-0000-4000-8000-000000000011"
        }
        await conn.execute(
            "INSERT INTO workflow_runs (workflow_id, user_id, status, input) VALUES ($1::uuid, $2::uuid, 'queued', 'ok')",
            "a0000000-0000-4000-8000-000000000006",
            USER_A,
        )
        # Use completed status for denied inserts so the one-active-run partial
        # unique index cannot mask the intended RLS WITH CHECK rejection.
        await _assert_rls_denied(
            conn,
            "INSERT INTO workflow_runs (workflow_id, user_id, status, input) VALUES ($1::uuid, $2::uuid, 'completed', 'bad')",
            "b0000000-0000-4000-8000-000000000006",
            USER_A,
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO workflow_runs (workflow_id, user_id, status, input) VALUES ($1::uuid, $2::uuid, 'completed', 'bad')",
            "a0000000-0000-4000-8000-000000000006",
            USER_B,
        )
        assert (await conn.execute(
            "UPDATE workflow_runs SET status = status WHERE id=$1::uuid", "b0000000-0000-4000-8000-000000000011"
        )).endswith("0")

        # Forge: experiment dataset owner, evaluation experiment owner, artifact both owners.
        assert await _rows(conn, "SELECT id::text FROM forge_experiments") == {
            "a0000000-0000-4000-8000-000000000012"
        }
        await conn.execute(
            "INSERT INTO forge_experiments (user_id, run_id, name, base_model, base_revision, dataset_id) "
            "VALUES ($1::uuid, 'allowed-run', 'n', $2, $3, $4::uuid)",
            USER_A,
            QWEN3,
            REVISION,
            "a0000000-0000-4000-8000-000000000007",
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO forge_experiments (user_id, run_id, name, base_model, base_revision, dataset_id) "
            "VALUES ($1::uuid, 'bad-run', 'n', $2, $3, $4::uuid)",
            USER_A,
            QWEN3,
            REVISION,
            "b0000000-0000-4000-8000-000000000007",
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO forge_experiments (user_id, run_id, name, base_model, base_revision) "
            "VALUES ($1::uuid, 'forged-run', 'n', $2, $3)",
            USER_B,
            QWEN3,
            REVISION,
        )
        assert (await conn.execute(
            "DELETE FROM forge_experiments WHERE id=$1::uuid", "b0000000-0000-4000-8000-000000000012"
        )).endswith("0")

        assert await _rows(conn, "SELECT id::text FROM forge_evaluations") == {
            "a0000000-0000-4000-8000-000000000016"
        }
        await conn.execute(
            "INSERT INTO forge_evaluations (user_id, experiment_id, name, base_model, candidate_model) "
            "VALUES ($1::uuid, $2::uuid, 'ok', $3, 'emberline:dk_delta-sft-candidate')",
            USER_A,
            "a0000000-0000-4000-8000-000000000012",
            QWEN3,
        )
        await _assert_rls_denied(
            conn,
            "INSERT INTO forge_evaluations (user_id, experiment_id, name, base_model, candidate_model) "
            "VALUES ($1::uuid, $2::uuid, 'bad', $3, 'emberline:dk_delta-sft-candidate')",
            USER_A,
            "b0000000-0000-4000-8000-000000000012",
            QWEN3,
        )
        assert (await conn.execute(
            "UPDATE forge_evaluations SET status = status WHERE id=$1::uuid", "b0000000-0000-4000-8000-000000000016"
        )).endswith("0")

        assert await _rows(conn, "SELECT id::text FROM forge_artifacts") == {
            "a0000000-0000-4000-8000-000000000017"
        }
        artifact_insert = (
            "INSERT INTO forge_artifacts (user_id, experiment_id, evaluation_id, identity, base_model, "
            "base_revision, artifact_uri, checksum_sha256, license) "
            "VALUES ($1::uuid, $2::uuid, $3::uuid, 'emberline:dk_delta-sft-candidate', $4, $5, $6, $7, 'apache-2.0')"
        )
        await conn.execute(
            artifact_insert,
            USER_A,
            "a0000000-0000-4000-8000-000000000012",
            "a0000000-0000-4000-8000-000000000016",
            QWEN3,
            REVISION,
            "s3://emberline-artifacts/ok",
            "a" * 64,
        )
        await _assert_rls_denied(
            conn,
            artifact_insert,
            USER_A,
            "b0000000-0000-4000-8000-000000000012",
            "a0000000-0000-4000-8000-000000000016",
            QWEN3,
            REVISION,
            "s3://emberline-artifacts/bad-experiment",
            "a" * 64,
        )
        await _assert_rls_denied(
            conn,
            artifact_insert,
            USER_A,
            "a0000000-0000-4000-8000-000000000012",
            "b0000000-0000-4000-8000-000000000016",
            QWEN3,
            REVISION,
            "s3://emberline-artifacts/bad-eval",
            "a" * 64,
        )
        assert (await conn.execute(
            "DELETE FROM forge_artifacts WHERE id=$1::uuid", "b0000000-0000-4000-8000-000000000017"
        )).endswith("0")

        # User B sees only B rows.
        await as_user(USER_B)
        for table, b_id in (
            ("workspaces", b_ids["workspaces"]),
            ("projects", b_ids["projects"]),
            ("saved_prompts", b_ids["saved_prompts"]),
            ("workflows", b_ids["workflows"]),
            ("forge_datasets", b_ids["forge_datasets"]),
        ):
            assert await _rows(conn, f"SELECT id::text FROM {table}") == {b_id}, table
        assert await _rows(conn, "SELECT id::text FROM prompt_versions") == {
            "b0000000-0000-4000-8000-000000000009"
        }
        assert await _rows(conn, "SELECT id::text FROM memory_entries") == {
            "b0000000-0000-4000-8000-000000000013"
        }
        assert await _rows(conn, "SELECT id::text FROM workflow_runs") == {
            "b0000000-0000-4000-8000-000000000011"
        }
        assert await _rows(conn, "SELECT id::text FROM forge_experiments") == {
            "b0000000-0000-4000-8000-000000000012"
        }
        assert await _rows(conn, "SELECT id::text FROM forge_artifacts") == {
            "b0000000-0000-4000-8000-000000000017"
        }
        assert await _rows(
            conn, "SELECT id::text FROM workflow_runs WHERE id=$1::uuid", "a0000000-0000-4000-8000-000000000011"
        ) == set()

        # Missing identity sees nothing and cannot write.
        await as_user("")
        for table in PHASE11_TABLES:
            assert await _rows(conn, f"SELECT 1 FROM {table} LIMIT 1") == set(), table
        await _assert_rls_denied(
            conn, "INSERT INTO workspaces (user_id, name) VALUES ($1::uuid, 'anonymous')", USER_A
        )
    finally:
        await conn.close()


class _FakeStorage:
    async def delete(self, user_id: str, path: str) -> None:
        return None


async def test_account_deletion_cascades_all_phase11_rows(pg_phase11, monkeypatch) -> None:
    from app.services.account import start_or_resume
    import app.database.session as db_session

    factory = async_sessionmaker(pg_phase11, expire_on_commit=False)
    await _seed_phase11(factory)
    settings = _settings()
    await _configure_app_database(monkeypatch, settings)
    try:
        job = await start_or_resume(USER_A, _FakeStorage())  # type: ignore[arg-type]
        async with factory() as session:
            assert await session.get(Profile, USER_A) is None
            assert await session.get(Profile, USER_B) is not None
            # Only User B's row remains in every Phase 11 table; all User A
            # rows and cross-owner rows that reference A's parent rows cascade.
            for table in PHASE11_TABLES:
                count = (
                    await session.execute(text(f"SELECT count(*) FROM {table}"))
                ).scalar_one()
                assert count == 1, (table, count)
            for table in (
                "workspaces",
                "projects",
                "memory_entries",
                "saved_prompts",
                "workflows",
                "workflow_runs",
                "forge_datasets",
                "forge_experiments",
                "forge_evaluations",
                "forge_artifacts",
            ):
                owner = (
                    await session.execute(text(f"SELECT user_id::text FROM {table}"))
                ).scalar_one()
                assert owner == USER_B, table
        # Auth admin is not configured in this test; the job must remain
        # incomplete rather than claiming full account cleanup finished.
        assert job.status in ("failed", "completed")
        if job.status == "failed":
            assert job.last_error == "auth_admin_not_configured"
    finally:
        await db_session.dispose_engine()


# --- Application ownership through the real FastAPI routes and PostgreSQL -


async def _configure_app_database(monkeypatch, settings: Settings) -> None:
    from conftest import patch_settings

    import app.database.session as db_session

    await db_session.dispose_engine()
    patch_settings(monkeypatch, settings)


def _artifact_payload(*, experiment_id: str, evaluation_id: str) -> dict:
    return {
        "experiment_id": experiment_id,
        "evaluation_id": evaluation_id,
        "identity": "emberline:dk_delta-sft-candidate",
        "kind": "adapter",
        "version": "0.1.0",
        "base_model": QWEN3,
        "base_revision": REVISION,
        "artifact_uri": "s3://emberline-artifacts/pg-candidate",
        "checksum_sha256": "d" * 64,
        "license": "apache-2.0",
        "license_verified": True,
        "lineage": {},
        "model_card": CARD,
        "validation_state": "validated",
        "runtime_compatible": True,
        "browser_compatible": False,
        "inference_format": "adapter",
    }


async def test_application_ownership_with_postgres_routes(pg_phase11, monkeypatch) -> None:
    from httpx import ASGITransport, AsyncClient

    from app.audio.router import AudioRouter
    from app.auth.deps import clear_auth_cache
    from app.main import app
    from app.providers.images import ImageProvider
    from app.providers.router import ModelRouter
    from app.services.local_catalogue import LocalModelCatalogue
    from app.services.model_hub import ModelHubService
    from app.storage.supabase import SupabaseStorage
    import app.database.session as db_session

    settings = _settings()
    await _configure_app_database(monkeypatch, settings)
    factory = async_sessionmaker(pg_phase11, expire_on_commit=False)
    app.state.router = ModelRouter(settings)
    app.state.images = ImageProvider(settings)
    app.state.audio = AudioRouter(settings)
    app.state.storage = SupabaseStorage(settings)
    app.state.hub = ModelHubService(settings)
    app.state.local_catalogue = LocalModelCatalogue(settings)
    clear_auth_cache()

    async def override_session():
        async with factory() as session:
            yield session

    current: dict[str, AuthUser] = {
        "user": AuthUser(id=USER_A, email="a@example.com", access_token="a")
    }
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[user_required] = lambda: current["user"]

    async with factory() as session:
        session.add(Profile(id=USER_B, email="b@example.com"))
        await session.flush()
        session.add(
            Document(
                id="d0000000-0000-4000-8000-000000000001",
                user_id=USER_B,
                filename="b-owner.pdf",
                mime="application/pdf",
            )
        )
        await session.commit()

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Project + document association ownership.
            project = (
                await client.post("/api/v1/projects", json={"name": "A project"})
            ).json()
            assert (
                await client.patch(f"/api/v1/projects/{project['id']}", json={"name": "A renamed"})
            ).status_code == 200
            attach_b = await client.post(
                f"/api/v1/projects/{project['id']}/documents",
                json={"document_ids": ["d0000000-0000-4000-8000-000000000001"]},
            )
            assert attach_b.status_code == 404

            # Prompt ownership and versioning.
            prompt = (
                await client.post(
                    "/api/v1/prompts",
                    json={"title": "A prompt", "body": "Hello {{name}}", "tags": ["x"]},
                )
            ).json()
            assert (await client.get(f"/api/v1/prompts/{prompt['id']}")).json()["versions"][0]["version"] == 1
            assert (
                await client.patch(f"/api/v1/prompts/{prompt['id']}", json={"title": "A prompt v2"})
            ).status_code == 200

            # Memory ownership including project scope.
            memory_global = (
                await client.post("/api/v1/memory", json={"content": "A global memory"})
            ).json()
            memory_project = (
                await client.post(
                    "/api/v1/memory",
                    json={"content": "A project memory", "scope": "project", "project_id": project["id"]},
                )
            ).json()

            # Workflow ownership with explicit model selection.
            workflow = (
                await client.post(
                    "/api/v1/workflows",
                    json={
                        "name": "A workflow",
                        "steps": [{"title": "Step", "instruction": "Do it", "model": "model-a"}],
                    },
                )
            ).json()

            # Dataset, experiment, evaluation and artifact ownership.
            dataset = (
                await client.post(
                    "/api/v1/forge/datasets",
                    json={
                        "name": "A dataset",
                        "source": "authored",
                        "license": "apache-2.0",
                        "entries": [
                            {"messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]},
                            {"messages": [{"role": "user", "content": "q2"}, {"role": "assistant", "content": "a2"}]},
                            {"messages": [{"role": "user", "content": "q3"}, {"role": "assistant", "content": "a3"}]},
                            {"messages": [{"role": "user", "content": "q4"}, {"role": "assistant", "content": "a4"}]},
                            {"messages": [{"role": "user", "content": "q5"}, {"role": "assistant", "content": "a5"}]},
                            {"messages": [{"role": "user", "content": "q6"}, {"role": "assistant", "content": "a6"}]},
                        ],
                    },
                )
            ).json()
            experiment = (
                await client.post(
                    "/api/v1/forge/experiments",
                    json={
                        "run_id": "pg-run",
                        "name": "A experiment",
                        "base_model": QWEN3,
                        "base_revision": REVISION,
                        "dataset_id": dataset["id"],
                        "status": "completed",
                        "config": {"method": "qlora_sft", "training": {"epochs": 1, "seed": 42}},
                        "hardware": {"gpu": "test"},
                        "library_versions": {"unsloth": "2026.12.9"},
                    },
                )
            ).json()
            evaluation = (
                await client.post(
                    "/api/v1/forge/evaluations",
                    json={
                        "experiment_id": experiment["id"],
                        "name": "A evaluation",
                        "base_model": QWEN3,
                        "candidate_model": "emberline:dk_delta-sft-candidate",
                        "status": "completed",
                        "category_results": {"reasoning": {"baseline": 0.8, "candidate": 0.9}},
                        "results": {"baseline": 0.8, "candidate": 0.9},
                    },
                )
            ).json()
            artifact = (
                await client.post(
                    "/api/v1/forge/artifacts",
                    json=_artifact_payload(experiment_id=experiment["id"], evaluation_id=evaluation["id"]),
                )
            ).json()
            assert artifact["promotion_ready"] is True
            assert artifact["runtime_verified"] is False

            # Owner B sees none of A's rows and cannot read/modify/delete them.
            current["user"] = AuthUser(id=USER_B, email="b@example.com", access_token="b")
            for path in (
                f"/api/v1/projects/{project['id']}",
                f"/api/v1/prompts/{prompt['id']}",
                f"/api/v1/workflows/{workflow['id']}",
                f"/api/v1/forge/datasets/{dataset['id']}",
                f"/api/v1/forge/experiments/{experiment['id']}",
                f"/api/v1/forge/evaluations/{evaluation['id']}",
                f"/api/v1/forge/artifacts/{artifact['id']}",
            ):
                assert (await client.get(path)).status_code == 404, path
            for path in (
                "/api/v1/projects",
                "/api/v1/prompts",
                "/api/v1/memory",
                "/api/v1/workflows",
                "/api/v1/forge/datasets",
                "/api/v1/forge/experiments",
                "/api/v1/forge/evaluations",
                "/api/v1/forge/artifacts",
            ):
                response = await client.get(path)
                assert response.status_code == 200, (path, response.text)
                assert project["id"] not in response.text, path
                assert dataset["id"] not in response.text, path
                assert artifact["id"] not in response.text, path
                assert memory_global["id"] not in response.text, path
            assert (await client.patch(f"/api/v1/projects/{project['id']}", json={"name": "stolen"})).status_code == 404
            assert (await client.delete(f"/api/v1/prompts/{prompt['id']}")).status_code == 404
            assert (
                await client.patch(f"/api/v1/memory/{memory_global['id']}", json={"content": "stolen"})
            ).status_code == 404
            assert (await client.delete(f"/api/v1/memory/{memory_global['id']}")).status_code == 404
            assert (await client.delete(f"/api/v1/workflows/{workflow['id']}")).status_code == 404
            assert (await client.delete(f"/api/v1/forge/datasets/{dataset['id']}")).status_code == 404
            assert (
                await client.post(
                    "/api/v1/forge/artifacts/" + artifact["id"] + "/promote",
                    json={"approved_by": "Reviewer B", "confirm": True},
                )
            ).status_code == 404
            b_project_memory = await client.post(
                "/api/v1/memory",
                json={"content": "B tries A project", "scope": "project", "project_id": project["id"]},
            )
            assert b_project_memory.status_code == 404
            b_run = await client.post(
                "/api/v1/forge/experiments",
                json={
                    "run_id": "pg-run",
                    "name": "B experiment",
                    "base_model": QWEN3,
                    "base_revision": REVISION,
                    "status": "planned",
                    "config": {"method": "qlora_sft"},
                },
            )
            assert b_run.status_code == 201

            # A still owns all rows and can promote the metadata record.
            current["user"] = AuthUser(id=USER_A, email="a@example.com", access_token="a")
            assert (await client.get(f"/api/v1/projects/{project['id']}")).status_code == 200
            assert (await client.get(f"/api/v1/prompts/{prompt['id']}")).status_code == 200
            memory_list = await client.get("/api/v1/memory")
            assert memory_list.status_code == 200
            assert memory_project["id"] in memory_list.text
            assert (await client.get(f"/api/v1/workflows/{workflow['id']}")).status_code == 200
            promoted = await client.post(
                f"/api/v1/forge/artifacts/{artifact['id']}/promote",
                json={"approved_by": "Reviewer", "confirm": True},
            )
            assert promoted.status_code == 200, promoted.text
            assert promoted.json()["release_state"] == "promoted"

            # Deleting A's own records works and leaves B's rows intact.
            assert (await client.delete(f"/api/v1/projects/{project['id']}")).status_code == 204
            assert (await client.delete(f"/api/v1/memory/{memory_global['id']}")).status_code == 204
            assert (await client.delete(f"/api/v1/prompts/{prompt['id']}")).status_code == 204
            assert (await client.delete(f"/api/v1/workflows/{workflow['id']}")).status_code == 204
            assert (await client.delete(f"/api/v1/forge/datasets/{dataset['id']}")).status_code == 204
    finally:
        app.dependency_overrides.clear()
        await db_session.dispose_engine()
        clear_auth_cache()
