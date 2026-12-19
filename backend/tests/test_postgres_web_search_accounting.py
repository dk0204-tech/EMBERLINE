"""Disposable PostgreSQL integration tests for Phase 11.3.2 accounting.

Require POSTGRES 16 through TEST_DATABASE_URL (or TEST_DATABASE_ASYNC_URL).
The suite is skipped when no disposable database is configured. It refuses any
host other than localhost and any database path containing ``prod``.

Coverage:
* Migration 005 Up, idempotent re-apply, Down and Up recovery.
* Concurrent global reservations across two independent workers/connections.
* Concurrent per-user reservations with independent user quotas.
* Duplicate request IDs create one reservation and one counter update.
* Settlement idempotency and rollback idempotency.
* Crash-like abandoned reservations are held, marked UNKNOWN, and reconciled
  conservatively without automatic release.
* Database-unavailable behaviour fails closed.
* Two workers cannot jointly exceed the configured global quota.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from _sql_statements import extract_sql_statements

from app.core.config import Settings
from app.core.errors import AppError
from app.services.web_search.base import WebSearchProvider
from app.services.web_search.service import WebResearchService
from app.services.web_search.types import (
    ExtractItem,
    ExtractResponse,
    SearchResponse,
    SearchResultItem,
    WebSearchQuery,
)
from app.services.web_search.usage import (
    DbWebSearchUsage,
    WebSearchCache,
)

MIGRATION_FILE = "005_web_search_accounting.sql"
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

_RAW_URL = os.environ.get("TEST_DATABASE_URL") or os.environ.get("TEST_DATABASE_ASYNC_URL", "")
DSN = _RAW_URL.replace("postgresql+asyncpg://", "postgresql://", 1) if _RAW_URL else ""
ASYNC_URL = _RAW_URL.replace("postgresql://", "postgresql+asyncpg://", 1) if _RAW_URL else ""

pytestmark = pytest.mark.skipif(
    not DSN or not ASYNC_URL,
    reason="TEST_DATABASE_URL not set; PostgreSQL web-search accounting tests skipped.",
)

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
CLOCK = 1_767_225_600.0  # 2026-01-01T00:00:00Z
BILLING_PERIOD = "2026-01"


def _assert_disposable() -> None:
    parts = urlsplit(DSN)
    if parts.hostname not in LOCAL_HOSTS:
        raise RuntimeError(
            f"Refusing to run PostgreSQL tests against non-local host '{parts.hostname}'."
        )
    if "prod" in (parts.path or "").lower():
        raise RuntimeError("Refusing to run PostgreSQL tests against a production database.")


def _read_migration() -> str:
    return (MIGRATIONS_DIR / MIGRATION_FILE).read_text(encoding="utf-8")


async def _apply_up(conn) -> None:
    from sqlalchemy import text

    for stmt in extract_sql_statements(_read_migration()):
        await conn.execute(text(stmt))


async def _apply_down(conn) -> None:
    from sqlalchemy import text

    down = _read_migration().split("-- +goose Down", 1)[1]
    for stmt in extract_sql_statements(down):
        await conn.execute(text(stmt))


@pytest.fixture
async def pg_web():
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    _assert_disposable()
    engine = create_async_engine(ASYNC_URL, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            from sqlalchemy import text

            await conn.execute(text("DROP TABLE IF EXISTS web_search_reservations"))
            await conn.execute(text("DROP TABLE IF EXISTS web_search_usage"))
            await _apply_up(conn)
        yield engine
    finally:
        async with engine.begin() as conn:
            from sqlalchemy import text

            await conn.execute(text("DROP TABLE IF EXISTS web_search_reservations"))
            await conn.execute(text("DROP TABLE IF EXISTS web_search_usage"))
        await engine.dispose()


def _usage(**overrides) -> DbWebSearchUsage:
    values = dict(
        monthly_credit_limit=10,
        user_monthly_credit_limit=0,
        clock=lambda: CLOCK,
        database_url=ASYNC_URL,
    )
    values.update(overrides)
    return DbWebSearchUsage(**values)


# --- Migrations ------------------------------------------------------------


async def test_migration_up_idempotent_down_and_up(pg_web) -> None:
    from sqlalchemy import text

    async with pg_web.begin() as conn:
        for table in ("web_search_usage", "web_search_reservations"):
            exists = (
                await conn.execute(text(f"SELECT to_regclass('public.{table}')::text"))
            ).scalar_one()
            assert exists == table
        rls_rows = (
            await conn.execute(
                text(
                    "SELECT relname, relrowsecurity FROM pg_class "
                    "WHERE relnamespace='public'::regnamespace "
                    "AND relname IN ('web_search_usage','web_search_reservations')"
                )
            )
        ).all()
        assert {row[0] for row in rls_rows if row[1]} == {
            "web_search_usage",
            "web_search_reservations",
        }
        # Conventional primary key on generated normalized user key.
        column = (
            await conn.execute(
                text(
                    "SELECT column_name, is_generated, generation_expression "
                    "FROM information_schema.columns WHERE table_schema='public' "
                    "AND table_name='web_search_usage' AND column_name='user_key'"
                )
            )
        ).one()
        assert column[0] == "user_key"
        assert str(column[1]).upper() in {"ALWAYS", "YES", "TRUE"}
        assert "COALESCE" in str(column[2]).upper()
        pk = (
            await conn.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid='public.web_search_usage'::regclass AND contype='p'"
                )
            )
        ).scalar_one()
        assert "provider" in pk and "billing_period" in pk and "user_key" in pk
        assert "COALESCE" not in pk.upper()

        await _apply_up(conn)  # idempotent
        assert (
            await conn.execute(
                text("SELECT count(*) FROM information_schema.tables WHERE table_schema='public' "
                     "AND table_name IN ('web_search_usage','web_search_reservations')")
            )
        ).scalar_one() == 2

        await _apply_down(conn)
        for table in ("web_search_usage", "web_search_reservations"):
            assert (
                await conn.execute(text(f"SELECT to_regclass('public.{table}')::text"))
            ).scalar_one() is None

        await _apply_up(conn)
        for table in ("web_search_usage", "web_search_reservations"):
            assert (
                await conn.execute(text(f"SELECT to_regclass('public.{table}')::text"))
            ).scalar_one() == table


async def test_rls_denies_non_owner_roles(pg_web) -> None:
    import asyncpg
    from sqlalchemy import text

    owner = _usage()
    try:
        reservation = await owner.reserve_result(2, request_id="rls-owner-1")
        assert reservation.granted is True
        before = await owner.async_snapshot()
        assert before["credits_used"] == 2
    finally:
        await owner.aclose()

    async with pg_web.begin() as conn:
        await conn.execute(
            text(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles "
                "WHERE rolname='web_search_rls_tester') THEN CREATE ROLE "
                "web_search_rls_tester LOGIN PASSWORD 'web_search_rls_tester' "
                "NOSUPERUSER NOBYPASSRLS; END IF; END $$"
            )
        )
        await conn.execute(text("GRANT USAGE ON SCHEMA public TO web_search_rls_tester"))
        await conn.execute(
            text(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON web_search_usage, "
                "web_search_reservations TO web_search_rls_tester"
            )
        )

    parts = urlsplit(DSN)
    role_dsn = (
        f"postgresql://web_search_rls_tester:web_search_rls_tester@"
        f"{parts.hostname}:{parts.port or 5432}{parts.path}"
    )
    attacker = await asyncpg.connect(role_dsn)
    try:
        # RLS default-deny hides rows and blocks writes even after table grants.
        assert await attacker.fetch("SELECT * FROM web_search_usage") == []
        assert await attacker.fetch("SELECT * FROM web_search_reservations") == []
        assert (
            await attacker.execute(
                "UPDATE web_search_usage SET reserved_credits = 0"
            )
            == "UPDATE 0"
        )
        assert await attacker.execute("DELETE FROM web_search_usage") == "DELETE 0"
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await attacker.execute(
                "INSERT INTO web_search_usage (provider, billing_period, user_id) "
                "VALUES ('tavily', '2026-01', NULL)"
            )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await attacker.execute(
                "INSERT INTO web_search_reservations "
                "(reservation_id, request_id, provider, billing_period, user_id, "
                "estimated_credits) VALUES ('r1', 'req-rls', 'tavily', '2026-01', NULL, 1)"
            )
    finally:
        await attacker.close()

    # The owning backend role still reads the protected row and counters.
    owner_check = _usage()
    try:
        after = await owner_check.async_snapshot()
        assert after["credits_used"] == 2
        assert after["credits_remaining"] == 8
    finally:
        await owner_check.aclose()


# --- Global atomicity across connections --------------------------------


async def test_concurrent_global_reservations_never_exceed_ceiling(pg_web) -> None:
    worker_a = _usage(monthly_credit_limit=10)
    worker_b = _usage(monthly_credit_limit=10)
    try:
        async def reserve(worker: DbWebSearchUsage, index: int):
            return await worker.reserve_result(
                3, request_id=f"global-{index}", provider="tavily"
            )

        results = await asyncio.gather(
            *[reserve(worker_a if i % 2 == 0 else worker_b, i) for i in range(10)]
        )
        granted = [r for r in results if r.granted]
        denied = [r for r in results if not r.granted]
        assert len(granted) == 3
        assert all(r.status == "quota_exceeded" for r in denied)
        snapshot = await worker_a.async_snapshot()
        assert snapshot["credits_used"] == 9
        assert snapshot["credits_remaining"] == 1
        assert snapshot["credits_used"] <= 10
    finally:
        await worker_a.aclose()
        await worker_b.aclose()


async def test_two_workers_cannot_jointly_exceed_global_quota(pg_web) -> None:
    worker_a = _usage(monthly_credit_limit=5)
    worker_b = _usage(monthly_credit_limit=5)
    try:
        async def one(worker: DbWebSearchUsage, rid: str):
            return await worker.reserve_result(4, request_id=rid)

        results = await asyncio.gather(one(worker_a, "w-a"), one(worker_b, "w-b"))
        assert [r.granted for r in results].count(True) == 1
        assert [r.granted for r in results].count(False) == 1
        snap_a = await worker_a.async_snapshot()
        snap_b = await worker_b.async_snapshot()
        assert snap_a["credits_used"] == snap_b["credits_used"] == 4
    finally:
        await worker_a.aclose()
        await worker_b.aclose()


# --- Per-user quotas ------------------------------------------------------


async def test_concurrent_per_user_quotas_are_independent(pg_web) -> None:
    usage = _usage(monthly_credit_limit=100, user_monthly_credit_limit=5)
    try:
        results = await asyncio.gather(
            *[
                usage.reserve_result(
                    3, request_id=f"user-a-{i}", user_id="user-a"
                )
                for i in range(5)
            ]
        )
        assert sum(1 for r in results if r.granted) == 1
        assert any(r.status == "user_quota_exceeded" for r in results if not r.granted)

        other = await usage.reserve_result(3, request_id="user-b-1", user_id="user-b")
        assert other.granted is True
        snap_a = await usage.async_snapshot("user-a")
        assert snap_a["user_credits_used"] == 3
        global_snap = await usage.async_snapshot()
        assert global_snap["credits_used"] == 6
    finally:
        await usage.aclose()


# --- Duplicate request IDs and idempotency --------------------------------


async def test_duplicate_request_id_creates_one_reservation(pg_web) -> None:
    usage = _usage(monthly_credit_limit=20)
    try:
        first = await usage.reserve_result(4, request_id="same-request")
        second = await usage.reserve_result(4, request_id="same-request")
        assert first.granted is True and first.status == "reserved"
        assert second.granted is True and second.status == "duplicate"
        assert second.reservation_id == first.reservation_id
        snapshot = await usage.async_snapshot()
        assert snapshot["credits_used"] == 4
        from sqlalchemy import text

        async with usage._session_scope() as session:
            count = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM web_search_reservations "
                        "WHERE request_id='same-request'"
                    )
                )
            ).scalar_one()
        assert count == 1
    finally:
        await usage.aclose()


async def test_settlement_and_rollback_are_idempotent(pg_web) -> None:
    usage = _usage(monthly_credit_limit=20)
    try:
        reserved = await usage.reserve_result(5, request_id="settle-1")
        settled_one = await usage.settle(reserved.reservation_id, 3)
        settled_two = await usage.settle(reserved.reservation_id, 3)
        assert settled_one.status == settled_two.status == "settled"
        assert settled_one.idempotent is False
        assert settled_two.idempotent is True
        snapshot = await usage.async_snapshot()
        assert snapshot["credits_used"] == 3
        assert snapshot["credits_settled"] == 3

        # Rollback after settlement must not subtract credits.
        conflict = await usage.rollback(reserved.reservation_id)
        assert conflict.granted is False
        assert conflict.status == "conflict"
        assert (await usage.async_snapshot())["credits_used"] == 3

        reserved_two = await usage.reserve_result(5, request_id="rollback-1")
        rolled_one = await usage.rollback(reserved_two.reservation_id)
        rolled_two = await usage.rollback(reserved_two.reservation_id)
        assert rolled_one.status == rolled_two.status == "rolled_back"
        assert rolled_two.idempotent is True
        assert (await usage.async_snapshot())["credits_used"] == 3

        # Late settlement after rollback must not double count.
        late = await usage.settle(reserved_two.reservation_id, 5)
        assert late.status == "conflict"
        assert (await usage.async_snapshot())["credits_used"] == 3
    finally:
        await usage.aclose()


# --- Crash recovery / UNKNOWN reconciliation ------------------------------


async def test_abandoned_reservations_are_not_auto_released(pg_web) -> None:
    from sqlalchemy import text

    usage = _usage(monthly_credit_limit=20)
    try:
        reserved = await usage.reserve_result(4, request_id="crash-1")
        # Simulate a crashed worker: only the RESERVED row exists.
        async with usage._session_scope() as session:
            await session.execute(
                text(
                    "UPDATE web_search_reservations "
                    "SET created_at = now() - interval '2 hours' "
                    "WHERE reservation_id = :rid"
                ),
                {"rid": reserved.reservation_id},
            )
            await session.commit()

        abandoned = await usage.abandoned_reservations(older_than_seconds=3600)
        assert [row["reservation_id"] for row in abandoned] == [reserved.reservation_id]
        snapshot = await usage.async_snapshot()
        assert snapshot["credits_used"] == 4  # still held, never auto-released

        # Marking stale rows UNKNOWN keeps credits held.
        changed = await usage.mark_abandoned_unknown(older_than_seconds=3600)
        assert changed == 1
        assert (await usage.async_snapshot())["credits_used"] == 4
        # Plain rollback on UNKNOWN is conservative and keeps credits held.
        kept = await usage.rollback(reserved.reservation_id)
        assert kept.status == "kept_unknown"
        assert (await usage.async_snapshot())["credits_used"] == 4
        # Reconcile rolled_back without provider confirmation keeps UNKNOWN.
        kept_again = await usage.reconcile_unknown(
            reserved.reservation_id, outcome="rolled_back"
        )
        assert kept_again.status == "kept_unknown"
        assert (await usage.async_snapshot())["credits_used"] == 4
        # Default conservative settlement counts at least the estimate.
        settled = await usage.reconcile_unknown(reserved.reservation_id, outcome="settled")
        assert settled.status == "settled"
        assert settled.actual_credits == 4
        snapshot_after = await usage.async_snapshot()
        assert snapshot_after["credits_used"] == 4
        assert snapshot_after["credits_settled"] == 4

        # An explicitly confirmed no-charge reconciliation releases credits.
        other = await usage.reserve_result(5, request_id="crash-2")
        await usage.mark_unknown(other.reservation_id)
        released = await usage.reconcile_unknown(
            other.reservation_id,
            outcome="rolled_back",
            provider_confirmed_no_charge=True,
        )
        assert released.status == "rolled_back"
        assert (await usage.async_snapshot())["credits_used"] == 4
    finally:
        await usage.aclose()


# --- Database unavailable fails closed ------------------------------------


async def test_database_unavailable_fails_closed() -> None:
    usage = DbWebSearchUsage(
        monthly_credit_limit=10,
        database_url="postgresql+asyncpg://127.0.0.1:1/nonexistent",
    )
    try:
        result = await usage.reserve_result(1, request_id="unavailable-1")
        assert result.granted is False
        assert result.status == "unavailable"
        with pytest.raises(AppError) as error:
            await usage.record_reservation(1, request_id="unavailable-2")
        assert error.value.code == "web_search_unavailable"
        snap = await usage.async_snapshot()
        assert snap["accounting_available"] is False
        assert snap["credits_remaining"] == 0
    finally:
        await usage.aclose()


async def test_service_fails_closed_when_accounting_unavailable() -> None:
    class CountingProvider(WebSearchProvider):
        name = "tavily"
        configured = True

        def __init__(self) -> None:
            self.searches = 0

        async def search(self, query: WebSearchQuery) -> SearchResponse:
            self.searches += 1
            return SearchResponse(query=query.query, credits=1)

        async def extract(self, urls, *, query, extract_depth, timeout_seconds) -> ExtractResponse:
            return ExtractResponse(items=(), credits=0)

    provider = CountingProvider()
    usage = DbWebSearchUsage(
        monthly_credit_limit=10,
        database_url="postgresql+asyncpg://127.0.0.1:1/nonexistent",
    )
    settings = Settings(
        _env_file=None,
        database_url="",
        tavily_api_key="tvly-test-secret-key-1234",
        web_search_enabled=True,
        guest_rate_limit_per_minute=1000,
        user_rate_limit_per_minute=1000,
    )
    try:
        service = WebResearchService(
            settings, provider=provider, usage=usage, cache=WebSearchCache()
        )
        result = await service.research(query="latest news")
        assert result.status == "unavailable"
        assert provider.searches == 0
    finally:
        await usage.aclose()
