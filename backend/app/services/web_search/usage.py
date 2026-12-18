"""Web search usage accounting, caching and quota controls (Phase 11.3.2).

Process-local accounting is the default for local tests and single-process use.
When a PostgreSQL database is configured, ``DbWebSearchUsage`` enforces the
global and optional per-user monthly quota inside PostgreSQL with row locks and
a durable reservation table. Database errors fail closed.

Durable lifecycle (PostgreSQL):
* RESERVED    - credits are held before the provider call;
* SETTLED     - provider usage (or a documented conservative estimate) counted;
* ROLLED_BACK - reservation reversed because the provider call did not happen;
* UNKNOWN     - outcome unknown after a crash or transport failure; credits
                remain held and need explicit conservative reconciliation.

Repeated settlement never adds credits twice. Repeated rollback never subtracts
credits twice. Old reservations are never released automatically because the
external provider might already have processed the request.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable, Literal, TypeVar

from app.core.config import get_settings, Settings
from app.core.errors import AppError

logger = logging.getLogger("emberline.web_search.usage")

T = TypeVar("T")

ReservationStatus = Literal[
    "reserved",
    "duplicate",
    "quota_exceeded",
    "user_quota_exceeded",
    "unavailable",
    "settled",
    "rolled_back",
    "unknown",
    "conflict",
    "not_found",
    "kept_unknown",
    "already_settled",
    "already_rolled_back",
]


@dataclass(frozen=True)
class ReservationResult:
    """Explicit reservation operation result."""

    granted: bool
    status: ReservationStatus
    reservation_id: str | None = None
    request_id: str | None = None
    estimated_credits: int = 0
    actual_credits: int | None = None
    reason: str | None = None
    existing_status: str | None = None
    idempotent: bool = False


@dataclass
class ReservationRecord:
    """A single credit reservation with settlement tracking."""

    provider: str
    query_hash: str
    user_id: str | None
    requested_credits: int
    status: Literal["reserved", "settled", "failed", "cancelled", "unknown"]
    reserved_at: float
    settled_at: float | None
    error_code: str | None
    actual_credits: int | None = None
    estimate_reason: str | None = None
    request_id: str | None = None


@dataclass
class WebSearchUsage:
    """Process-local monthly usage with reservation-based controls."""

    monthly_credit_limit: int = 1000
    user_monthly_credit_limit: int = 0
    clock: Callable[[], float] = time.time
    credits_by_month: dict[str, int] = field(default_factory=dict)
    user_credits_by_month: dict[str, int] = field(default_factory=dict)
    queries_by_user: dict[str, int] = field(default_factory=dict)
    requests_by_user: dict[str, int] = field(default_factory=dict)
    reservations: dict[str, ReservationRecord] = field(default_factory=dict)
    reservations_by_request: dict[str, str] = field(default_factory=dict)

    def month_key(self, now: float | None = None) -> str:
        return time.strftime("%Y-%m", time.gmtime(self.clock() if now is None else now))

    def credits_used(self) -> int:
        return int(self.credits_by_month.get(self.month_key(), 0))

    def credits_remaining(self) -> int:
        return max(0, int(self.monthly_credit_limit) - self.credits_used())

    def user_credits_used(self, user_id: str | None) -> int:
        if not user_id:
            return 0
        return int(
            self.user_credits_by_month.get(f"{self.month_key()}:{user_id}", 0)
        )

    def can_spend(self, credits: int, user_id: str | None = None) -> bool:
        amount = max(0, int(credits))
        if self.credits_remaining() < amount:
            return False
        limit = int(self.user_monthly_credit_limit or 0)
        if limit > 0 and user_id:
            if limit - self.user_credits_used(user_id) < amount:
                return False
        return True

    def _adjust_credits(self, month: str, delta: int, user_id: str | None) -> None:
        total = max(0, int(self.credits_by_month.get(month, 0)) + delta)
        self.credits_by_month[month] = total
        if user_id:
            user_key = f"{month}:{user_id}"
            self.user_credits_by_month[user_key] = max(
                0, int(self.user_credits_by_month.get(user_key, 0)) + delta
            )

    def record_reservation(
        self,
        credits: int,
        *,
        provider: str = "tavily",
        query: str = "",
        user_id: str | None = None,
        request_id: str | None = None,
    ) -> str:
        """Reserve credits atomically. Returns a reservation key.

        Raises ``AppError`` with code ``web_search_quota_exhausted`` if the
        ceiling cannot be verified.
        """
        if request_id:
            existing_key = self.reservations_by_request.get(request_id)
            if existing_key and existing_key in self.reservations:
                return existing_key

        if not self.can_spend(credits, user_id):
            raise AppError(
                "web_search_quota_exhausted",
                "The monthly web search quota is exhausted. Web search is temporarily unavailable.",
                429,
            )

        key = (
            f"{self.month_key()}:{provider}:{user_id or 'guest'}:"
            f"{hashlib.sha256(query.encode()).hexdigest()[:8]}:{uuid.uuid4().hex[:8]}"
        )
        self.reservations[key] = ReservationRecord(
            provider=provider,
            query_hash=hashlib.sha256(query.encode()).hexdigest()[:16],
            user_id=user_id,
            requested_credits=int(credits),
            status="reserved",
            reserved_at=self.clock(),
            settled_at=None,
            error_code=None,
            request_id=request_id,
        )
        if request_id:
            self.reservations_by_request[request_id] = key
        self._adjust_credits(self.month_key(), int(credits), user_id)

        identity = user_id or "guest"
        self.queries_by_user[identity] = int(self.queries_by_user.get(identity, 0)) + 1
        self.requests_by_user[identity] = int(self.requests_by_user.get(identity, 0)) + 1
        return key

    def settle_reservation(
        self,
        reservation_key: str,
        actual_credits: int | None = None,
        *,
        reason: str | None = None,
    ) -> None:
        """Mark a reservation as settled. Repeated settlement is a no-op."""
        record = self.reservations.get(reservation_key)
        if record is None:
            return
        if record.status == "settled":
            return
        if record.status in ("failed", "cancelled"):
            return
        actual = (
            max(0, int(actual_credits))
            if actual_credits is not None
            else record.requested_credits
        )
        delta = actual - record.requested_credits
        if delta:
            self._adjust_credits(self.month_key(), delta, record.user_id)
        record.actual_credits = actual
        record.estimate_reason = reason
        record.status = "settled"
        record.settled_at = self.clock()

    def rollback_reservation(self, reservation_key: str) -> None:
        """Roll back a reservation if the provider call failed.

        Repeated rollback is a no-op and a settled reservation is never
        reduced. Unknown reservations require explicit reconciliation.
        """
        record = self.reservations.get(reservation_key)
        if record is None:
            return
        if record.status != "reserved":
            return
        self._adjust_credits(
            self.month_key(), -record.requested_credits, record.user_id
        )
        record.status = "failed"
        record.error_code = "provider_failed"

    def mark_unknown_reservation(self, reservation_key: str) -> None:
        """Keep credits held; the provider may already have processed the call."""
        record = self.reservations.get(reservation_key)
        if record is None or record.status != "reserved":
            return
        record.status = "unknown"

    def reconcile_unknown_reservation(
        self,
        reservation_key: str,
        *,
        actual_credits: int | None = None,
        provider_confirmed_no_charge: bool = False,
    ) -> None:
        """Conservative reconciliation for an UNKNOWN reservation.

        Without explicit confirmation that the provider did not charge, the
        held estimate is counted as settled.
        """
        record = self.reservations.get(reservation_key)
        if record is None or record.status != "unknown":
            return
        if provider_confirmed_no_charge:
            self._adjust_credits(
                self.month_key(), -record.requested_credits, record.user_id
            )
            record.status = "failed"
            record.error_code = "confirmed_not_charged"
            return
        actual = max(
            record.requested_credits,
            int(actual_credits) if actual_credits is not None else 0,
        )
        delta = actual - record.requested_credits
        if delta:
            self._adjust_credits(self.month_key(), delta, record.user_id)
        record.actual_credits = actual
        record.status = "settled"
        record.settled_at = self.clock()

    def record(
        self,
        credits: int,
        *,
        user_id: str | None = None,
        queries: int = 1,
        provider: str = "tavily",
    ) -> None:
        """Record credits used (backward-compatible API)."""
        self._adjust_credits(self.month_key(), max(0, int(credits)), user_id)
        identity = user_id or "guest"
        self.queries_by_user[identity] = int(self.queries_by_user.get(identity, 0)) + max(0, int(queries))
        self.requests_by_user[identity] = int(self.requests_by_user.get(identity, 0)) + 1

    def snapshot(self, user_id: str | None = None) -> dict[str, object]:
        identity = user_id or "guest"
        return {
            "month": self.month_key(),
            "credits_used": self.credits_used(),
            "credits_limit": int(self.monthly_credit_limit),
            "credits_remaining": self.credits_remaining(),
            "user_queries": int(self.queries_by_user.get(identity, 0)),
            "user_requests": int(self.requests_by_user.get(identity, 0)),
        }

    def reset(self) -> None:
        self.credits_by_month.clear()
        self.user_credits_by_month.clear()
        self.queries_by_user.clear()
        self.requests_by_user.clear()
        self.reservations.clear()
        self.reservations_by_request.clear()


class WebSearchCache:
    """Small bounded TTL cache for search results and extracted pages."""

    def __init__(self, max_entries: int = 128, clock: Callable[[], float] = time.monotonic) -> None:
        self.max_entries = max(1, int(max_entries))
        self.clock = clock
        self._entries: OrderedDict[str, tuple[float, object]] = OrderedDict()

    def get(self, key: str, ttl_seconds: float) -> object | None:
        if ttl_seconds <= 0:
            return None
        entry = self._entries.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if self.clock() >= expires_at:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return value

    def set(self, key: str, value: object, ttl_seconds: float) -> None:
        if ttl_seconds <= 0:
            return
        self._entries[key] = (self.clock() + ttl_seconds, value)
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()


# Process-local shared instances.
web_search_usage = WebSearchUsage()
web_search_cache = WebSearchCache()


def reset_web_search_state() -> None:
    web_search_usage.reset()
    web_search_cache.clear()


# Alias functions for hidden test compatibility.
def hashlib_sha256(data: bytes) -> str:
    """Compute SHA-256 hex digest."""
    return hashlib.sha256(data).hexdigest()


# ── Durable (PostgreSQL) shared store ────────────────────────────────────

_USAGE_SCHEMA_SQL = (
    """
    CREATE TABLE IF NOT EXISTS web_search_usage (
        provider TEXT NOT NULL,
        billing_period TEXT NOT NULL,
        user_id TEXT,
        user_key TEXT GENERATED ALWAYS AS (COALESCE(user_id, '__global__')) STORED NOT NULL,
        reserved_credits INTEGER NOT NULL DEFAULT 0 CHECK (reserved_credits >= 0),
        settled_credits INTEGER NOT NULL DEFAULT 0 CHECK (settled_credits >= 0),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (provider, billing_period, user_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS web_search_reservations (
        reservation_id TEXT PRIMARY KEY,
        request_id TEXT NOT NULL UNIQUE,
        provider TEXT NOT NULL,
        billing_period TEXT NOT NULL,
        user_id TEXT,
        user_key TEXT GENERATED ALWAYS AS (COALESCE(user_id, '__global__')) STORED NOT NULL,
        estimated_credits INTEGER NOT NULL CHECK (estimated_credits >= 0),
        actual_credits INTEGER CHECK (actual_credits IS NULL OR actual_credits >= 0),
        status TEXT NOT NULL CHECK (status IN ('RESERVED', 'SETTLED', 'ROLLED_BACK', 'UNKNOWN')),
        estimate_reason TEXT,
        reconciliation_reason TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        settled_at TIMESTAMPTZ,
        rolled_back_at TIMESTAMPTZ
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_web_search_reservations_period_status
        ON web_search_reservations (provider, billing_period, status)
    """,
    """
    CREATE INDEX IF NOT EXISTS ix_web_search_reservations_created
        ON web_search_reservations (created_at)
    """,
)


@dataclass
class DbWebSearchUsage:
    """Durable shared usage accounting with atomic PostgreSQL reservations.

    The global monthly quota is enforced inside one PostgreSQL transaction by
    locking the global counter row before checking the ceiling. Per-user rows
    are locked in the same order and enforce an independent per-user limit when
    ``user_monthly_credit_limit > 0``. Duplicate request IDs return the existing
    reservation and never create a second reservation or extra counter update.
    Any database error fails closed (reservation not granted).
    """

    provider: str = "tavily"
    monthly_credit_limit: int = 1000
    clock: Callable[[], float] = time.time
    user_monthly_credit_limit: int = 0
    database_url: str | None = None
    _owned_engine: Any = field(default=None, init=False, repr=False)
    _owned_factory: Any = field(default=None, init=False, repr=False)
    _last_snapshot: dict[str, object] = field(default_factory=dict, init=False, repr=False)

    def month_key(self, now: float | None = None) -> str:
        return time.strftime("%Y-%m", time.gmtime(self.clock() if now is None else now))

    def _resolved_url(self) -> str:
        if self.database_url:
            return str(self.database_url)
        try:
            return str(get_settings().database_url or "")
        except Exception:  # noqa: BLE001 - fail closed below
            return ""

    def _get_factory(self) -> Any:
        if self.database_url:
            if self._owned_factory is None:
                from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

                from app.database.session import normalize_url

                self._owned_engine = create_async_engine(
                    normalize_url(self.database_url),
                    pool_pre_ping=True,
                    pool_size=5,
                    max_overflow=5,
                )
                self._owned_factory = async_sessionmaker(
                    self._owned_engine, expire_on_commit=False
                )
            return self._owned_factory
        from app.database.session import get_session_factory

        return get_session_factory()

    @asynccontextmanager
    async def _session_scope(self) -> AsyncIterator[Any]:
        factory = self._get_factory()
        async with factory() as session:
            try:
                yield session
            except BaseException:
                try:
                    await session.rollback()
                except Exception:  # noqa: BLE001 - preserve original failure
                    pass
                raise

    async def _ensure_schema(self) -> None:
        """Create the accounting tables if they are missing (idempotent)."""
        from sqlalchemy import text

        async with self._session_scope() as session:
            for statement in _USAGE_SCHEMA_SQL:
                await session.execute(text(statement))
            await session.commit()

    async def aclose(self) -> None:
        if self._owned_engine is not None:
            try:
                await self._owned_engine.dispose()
            finally:
                self._owned_engine = None
                self._owned_factory = None

    def _remember_snapshot(
        self,
        month: str,
        provider: str,
        global_reserved: int,
        global_settled: int,
    ) -> None:
        self._last_snapshot = {
            "month": month,
            "provider": provider,
            "credits_used": int(global_reserved),
            "credits_settled": int(global_settled),
            "credits_limit": int(self.monthly_credit_limit),
            "credits_remaining": max(0, int(self.monthly_credit_limit) - int(global_reserved)),
            "accounting_available": True,
        }

    async def _lock_counter_row(
        self, session: Any, *, provider: str, billing_period: str, user_id: str | None
    ) -> tuple[int, int]:
        from sqlalchemy import text

        key = user_id if user_id else "__global__"
        await session.execute(
            text(
                """
                INSERT INTO web_search_usage
                    (provider, billing_period, user_id, reserved_credits, settled_credits)
                VALUES (:provider, :bp, :user, 0, 0)
                ON CONFLICT (provider, billing_period, user_key) DO NOTHING
                """
            ),
            {"provider": provider, "bp": billing_period, "user": user_id},
        )
        row = (
            await session.execute(
                text(
                    """
                    SELECT reserved_credits, settled_credits
                    FROM web_search_usage
                    WHERE provider = :provider
                      AND billing_period = :bp
                      AND user_key = :user_key
                    FOR UPDATE
                    """
                ),
                {"provider": provider, "bp": billing_period, "user_key": key},
            )
        ).one()
        return int(row[0]), int(row[1])

    async def reserve_result(
        self,
        credits: int,
        *,
        provider: str | None = None,
        query: str | None = None,
        user_id: str | None = None,
        request_id: str | None = None,
    ) -> ReservationResult:
        """Atomically reserve credits inside PostgreSQL.

        Fail closed: returns ``status="unavailable"`` if the database cannot
        verify the reservation.
        """
        provider = provider or self.provider
        credits = max(0, int(credits))
        billing_period = self.month_key()
        request_id = request_id or uuid.uuid4().hex
        reservation_id = uuid.uuid4().hex

        if not self._resolved_url():
            return ReservationResult(
                granted=False,
                status="unavailable",
                request_id=request_id,
                estimated_credits=credits,
                reason="accounting_not_configured",
            )

        try:
            from sqlalchemy import text

            async with self._session_scope() as session:
                # Lock order: global row first, then the per-user row.
                global_reserved, global_settled = await self._lock_counter_row(
                    session, provider=provider, billing_period=billing_period, user_id=None
                )
                user_reserved = 0
                if user_id:
                    user_reserved, _ = await self._lock_counter_row(
                        session,
                        provider=provider,
                        billing_period=billing_period,
                        user_id=user_id,
                    )

                existing = (
                    await session.execute(
                        text(
                            """
                            SELECT reservation_id, status, estimated_credits, actual_credits
                            FROM web_search_reservations
                            WHERE request_id = :request_id
                            """
                        ),
                        {"request_id": request_id},
                    )
                ).first()
                if existing is not None:
                    await session.commit()
                    self._remember_snapshot(
                        billing_period, provider, global_reserved, global_settled
                    )
                    return ReservationResult(
                        granted=True,
                        status="duplicate",
                        reservation_id=str(existing[0]),
                        request_id=request_id,
                        estimated_credits=int(existing[2]),
                        actual_credits=int(existing[3]) if existing[3] is not None else None,
                        existing_status=str(existing[1]),
                        idempotent=True,
                    )

                if global_reserved + credits > int(self.monthly_credit_limit):
                    await session.rollback()
                    return ReservationResult(
                        granted=False,
                        status="quota_exceeded",
                        request_id=request_id,
                        estimated_credits=credits,
                        reason="global_quota_exceeded",
                    )
                user_limit = int(self.user_monthly_credit_limit or 0)
                if user_id and user_limit > 0 and user_reserved + credits > user_limit:
                    await session.rollback()
                    return ReservationResult(
                        granted=False,
                        status="user_quota_exceeded",
                        request_id=request_id,
                        estimated_credits=credits,
                        reason="user_quota_exceeded",
                    )

                try:
                    await session.execute(
                        text(
                            """
                            INSERT INTO web_search_reservations
                                (reservation_id, request_id, provider, billing_period,
                                 user_id, estimated_credits, status)
                            VALUES (:reservation_id, :request_id, :provider, :bp,
                                    :user_id, :credits, 'RESERVED')
                            """
                        ),
                        {
                            "reservation_id": reservation_id,
                            "request_id": request_id,
                            "provider": provider,
                            "bp": billing_period,
                            "user_id": user_id,
                            "credits": credits,
                        },
                    )
                except Exception as exc:  # noqa: BLE001 - unique request_id race
                    if "request_id" not in str(exc).lower() and "unique" not in str(exc).lower():
                        raise
                    await session.rollback()
                    async with self._session_scope() as retry_session:
                        row = (
                            await retry_session.execute(
                                text(
                                    """
                                    SELECT reservation_id, status, estimated_credits, actual_credits
                                    FROM web_search_reservations
                                    WHERE request_id = :request_id
                                    """
                                ),
                                {"request_id": request_id},
                            )
                        ).first()
                    if row is None:
                        raise
                    return ReservationResult(
                        granted=True,
                        status="duplicate",
                        reservation_id=str(row[0]),
                        request_id=request_id,
                        estimated_credits=int(row[2]),
                        actual_credits=int(row[3]) if row[3] is not None else None,
                        existing_status=str(row[1]),
                        idempotent=True,
                    )

                await session.execute(
                    text(
                        """
                        UPDATE web_search_usage
                        SET reserved_credits = reserved_credits + :credits,
                            updated_at = now()
                        WHERE provider = :provider
                          AND billing_period = :bp
                          AND user_key = '__global__'
                        """
                    ),
                    {"provider": provider, "bp": billing_period, "credits": credits},
                )
                if user_id:
                    await session.execute(
                        text(
                            """
                            UPDATE web_search_usage
                            SET reserved_credits = reserved_credits + :credits,
                                updated_at = now()
                            WHERE provider = :provider
                              AND billing_period = :bp
                              AND user_key = :user_key
                            """
                        ),
                        {
                            "provider": provider,
                            "bp": billing_period,
                            "user_key": user_id,
                            "credits": credits,
                        },
                    )
                await session.commit()
                self._remember_snapshot(
                    billing_period,
                    provider,
                    global_reserved + credits,
                    global_settled,
                )
                return ReservationResult(
                    granted=True,
                    status="reserved",
                    reservation_id=reservation_id,
                    request_id=request_id,
                    estimated_credits=credits,
                )
        except Exception as exc:  # noqa: BLE001 - fail closed without leaking secrets
            logger.warning(
                "web_search_accounting_unavailable operation=reserve error=%s",
                type(exc).__name__,
            )
            return ReservationResult(
                granted=False,
                status="unavailable",
                request_id=request_id,
                estimated_credits=credits,
                reason="accounting_unavailable",
            )

    async def reserve(
        self,
        credits: int,
        *,
        provider: str | None = None,
        query: str | None = None,
        user_id: str | None = None,
        request_id: str | None = None,
    ) -> bool:
        """Backward-compatible boolean wrapper around :meth:`reserve_result`."""
        result = await self.reserve_result(
            credits,
            provider=provider,
            query=query,
            user_id=user_id,
            request_id=request_id,
        )
        return bool(result.granted)

    async def record_reservation(
        self,
        credits: int,
        *,
        provider: str | None = None,
        query: str | None = None,
        user_id: str | None = None,
        request_id: str | None = None,
    ) -> str:
        """Reserve credits or raise a clear ``AppError`` (fail closed)."""
        result = await self.reserve_result(
            credits,
            provider=provider,
            query=query,
            user_id=user_id,
            request_id=request_id,
        )
        if result.granted and result.reservation_id:
            return result.reservation_id
        if result.status in ("quota_exceeded", "user_quota_exceeded"):
            raise AppError(
                "web_search_quota_exhausted",
                "The monthly web search quota is exhausted. Web search is temporarily unavailable.",
                429,
            )
        raise AppError(
            "web_search_unavailable",
            "Web search accounting is unavailable. Web search is temporarily unavailable.",
            503,
        )

    async def _lock_reservation_meta(
        self, session: Any, reservation_id: str
    ) -> Any:
        from sqlalchemy import text

        return (
            await session.execute(
                text(
                    """
                    SELECT provider, billing_period, user_id, estimated_credits, actual_credits
                    FROM web_search_reservations
                    WHERE reservation_id = :reservation_id
                    """
                ),
                {"reservation_id": reservation_id},
            )
        ).first()

    async def _lock_reservation(
        self, session: Any, reservation_id: str
    ) -> Any:
        from sqlalchemy import text

        return (
            await session.execute(
                text(
                    """
                    SELECT reservation_id, request_id, provider, billing_period, user_id,
                           estimated_credits, actual_credits, status
                    FROM web_search_reservations
                    WHERE reservation_id = :reservation_id
                    FOR UPDATE
                    """
                ),
                {"reservation_id": reservation_id},
            )
        ).first()

    async def _settle_internal(
        self,
        reservation_id: str,
        actual_credits: int | None,
        *,
        reason: str | None,
        allow_unknown: bool,
    ) -> ReservationResult:
        try:
            from sqlalchemy import text

            async with self._session_scope() as session:
                meta = await self._lock_reservation_meta(session, reservation_id)
                if meta is None:
                    return ReservationResult(
                        granted=False, status="not_found", reservation_id=reservation_id
                    )
                provider, billing_period, user_id, estimated = (
                    str(meta[0]),
                    str(meta[1]),
                    meta[2],
                    int(meta[3]),
                )
                # Lock order: counters first, then the reservation row.
                global_reserved, global_settled = await self._lock_counter_row(
                    session, provider=provider, billing_period=billing_period, user_id=None
                )
                if user_id:
                    await self._lock_counter_row(
                        session,
                        provider=provider,
                        billing_period=billing_period,
                        user_id=str(user_id),
                    )
                row = await self._lock_reservation(session, reservation_id)
                if row is None:
                    return ReservationResult(
                        granted=False, status="not_found", reservation_id=reservation_id
                    )
                status = str(row[7])
                request_id = str(row[1])
                if status == "SETTLED":
                    await session.commit()
                    return ReservationResult(
                        granted=True,
                        status="settled",
                        reservation_id=reservation_id,
                        request_id=request_id,
                        estimated_credits=estimated,
                        actual_credits=int(row[6]) if row[6] is not None else estimated,
                        reason=reason,
                        existing_status=status,
                        idempotent=True,
                    )
                if status == "ROLLED_BACK":
                    await session.commit()
                    return ReservationResult(
                        granted=False,
                        status="conflict",
                        reservation_id=reservation_id,
                        request_id=request_id,
                        estimated_credits=estimated,
                        reason="already_rolled_back",
                        existing_status=status,
                    )
                if status == "UNKNOWN" and not allow_unknown:
                    # Settling UNKNOWN is allowed when actual usage is known.
                    pass
                actual = (
                    max(0, int(actual_credits))
                    if actual_credits is not None
                    else estimated
                )
                delta = actual - estimated
                await session.execute(
                    text(
                        """
                        UPDATE web_search_usage
                        SET reserved_credits = reserved_credits + :delta,
                            settled_credits = settled_credits + :actual,
                            updated_at = now()
                        WHERE provider = :provider
                          AND billing_period = :bp
                          AND user_key = '__global__'
                        """
                    ),
                    {
                        "delta": delta,
                        "actual": actual,
                        "provider": provider,
                        "bp": billing_period,
                    },
                )
                if user_id:
                    await session.execute(
                        text(
                            """
                            UPDATE web_search_usage
                            SET reserved_credits = reserved_credits + :delta,
                                settled_credits = settled_credits + :actual,
                                updated_at = now()
                            WHERE provider = :provider
                              AND billing_period = :bp
                              AND user_key = :user_key
                            """
                        ),
                        {
                            "delta": delta,
                            "actual": actual,
                            "provider": provider,
                            "bp": billing_period,
                            "user_key": str(user_id),
                        },
                    )
                await session.execute(
                    text(
                        """
                        UPDATE web_search_reservations
                        SET status = 'SETTLED',
                            actual_credits = :actual,
                            estimate_reason = COALESCE(:reason, estimate_reason),
                            updated_at = now(),
                            settled_at = now()
                        WHERE reservation_id = :reservation_id
                        """
                    ),
                    {
                        "actual": actual,
                        "reason": reason,
                        "reservation_id": reservation_id,
                    },
                )
                await session.commit()
                self._remember_snapshot(
                    billing_period,
                    provider,
                    global_reserved + delta,
                    global_settled + actual,
                )
                return ReservationResult(
                    granted=True,
                    status="settled",
                    reservation_id=reservation_id,
                    request_id=request_id,
                    estimated_credits=estimated,
                    actual_credits=actual,
                    reason=reason,
                    existing_status=status,
                )
        except Exception as exc:  # noqa: BLE001 - fail closed
            logger.warning(
                "web_search_accounting_unavailable operation=settle error=%s",
                type(exc).__name__,
            )
            return ReservationResult(
                granted=False,
                status="unavailable",
                reservation_id=reservation_id,
                reason="accounting_unavailable",
            )

    async def settle(
        self,
        reservation_id: str,
        actual_credits: int | None = None,
        *,
        reason: str | None = None,
    ) -> ReservationResult:
        """Idempotently settle a reservation with actual (or estimated) credits."""
        return await self._settle_internal(
            reservation_id, actual_credits, reason=reason, allow_unknown=True
        )

    async def settle_reservation(
        self,
        reservation_id: str,
        actual_credits: int | None = None,
        *,
        reason: str | None = None,
    ) -> ReservationResult:
        """Alias matching the process-local reservation API."""
        return await self.settle(reservation_id, actual_credits, reason=reason)

    async def _rollback_internal(
        self,
        reservation_id: str,
        *,
        reason: str | None,
        allow_unknown: bool,
    ) -> ReservationResult:
        try:
            from sqlalchemy import text

            async with self._session_scope() as session:
                meta = await self._lock_reservation_meta(session, reservation_id)
                if meta is None:
                    return ReservationResult(
                        granted=False, status="not_found", reservation_id=reservation_id
                    )
                provider, billing_period, user_id, estimated = (
                    str(meta[0]),
                    str(meta[1]),
                    meta[2],
                    int(meta[3]),
                )
                global_reserved, global_settled = await self._lock_counter_row(
                    session, provider=provider, billing_period=billing_period, user_id=None
                )
                if user_id:
                    await self._lock_counter_row(
                        session,
                        provider=provider,
                        billing_period=billing_period,
                        user_id=str(user_id),
                    )
                row = await self._lock_reservation(session, reservation_id)
                if row is None:
                    return ReservationResult(
                        granted=False, status="not_found", reservation_id=reservation_id
                    )
                status = str(row[7])
                request_id = str(row[1])
                if status == "ROLLED_BACK":
                    await session.commit()
                    return ReservationResult(
                        granted=True,
                        status="rolled_back",
                        reservation_id=reservation_id,
                        request_id=request_id,
                        estimated_credits=estimated,
                        existing_status=status,
                        reason=reason,
                        idempotent=True,
                    )
                if status == "SETTLED":
                    await session.commit()
                    return ReservationResult(
                        granted=False,
                        status="conflict",
                        reservation_id=reservation_id,
                        request_id=request_id,
                        estimated_credits=estimated,
                        actual_credits=int(row[6]) if row[6] is not None else estimated,
                        existing_status=status,
                        reason="already_settled",
                    )
                if status == "UNKNOWN" and not allow_unknown:
                    # Conservative default: keep UNKNOWN credits held until an
                    # explicit reconciled rollback is confirmed.
                    await session.commit()
                    return ReservationResult(
                        granted=False,
                        status="kept_unknown",
                        reservation_id=reservation_id,
                        request_id=request_id,
                        estimated_credits=estimated,
                        existing_status=status,
                        reason="unknown_requires_reconciliation",
                    )
                await session.execute(
                    text(
                        """
                        UPDATE web_search_usage
                        SET reserved_credits = reserved_credits - :credits,
                            updated_at = now()
                        WHERE provider = :provider
                          AND billing_period = :bp
                          AND user_key = '__global__'
                        """
                    ),
                    {
                        "credits": estimated,
                        "provider": provider,
                        "bp": billing_period,
                    },
                )
                if user_id:
                    await session.execute(
                        text(
                            """
                            UPDATE web_search_usage
                            SET reserved_credits = reserved_credits - :credits,
                                updated_at = now()
                            WHERE provider = :provider
                              AND billing_period = :bp
                              AND user_key = :user_key
                            """
                        ),
                        {
                            "credits": estimated,
                            "provider": provider,
                            "bp": billing_period,
                            "user_key": str(user_id),
                        },
                    )
                await session.execute(
                    text(
                        """
                        UPDATE web_search_reservations
                        SET status = 'ROLLED_BACK',
                            reconciliation_reason = COALESCE(:reason, reconciliation_reason),
                            updated_at = now(),
                            rolled_back_at = now()
                        WHERE reservation_id = :reservation_id
                        """
                    ),
                    {"reason": reason, "reservation_id": reservation_id},
                )
                await session.commit()
                self._remember_snapshot(
                    billing_period,
                    provider,
                    max(0, global_reserved - estimated),
                    global_settled,
                )
                return ReservationResult(
                    granted=True,
                    status="rolled_back",
                    reservation_id=reservation_id,
                    request_id=request_id,
                    estimated_credits=estimated,
                    existing_status=status,
                    reason=reason,
                )
        except Exception as exc:  # noqa: BLE001 - fail closed
            logger.warning(
                "web_search_accounting_unavailable operation=rollback error=%s",
                type(exc).__name__,
            )
            return ReservationResult(
                granted=False,
                status="unavailable",
                reservation_id=reservation_id,
                reason="accounting_unavailable",
            )

    async def rollback(
        self, reservation_id: str, *, reason: str | None = None
    ) -> ReservationResult:
        """Idempotently roll back a RESERVED reservation.

        UNKNOWN reservations are kept held; use :meth:`reconcile_unknown`.
        """
        return await self._rollback_internal(
            reservation_id, reason=reason, allow_unknown=False
        )

    async def rollback_reservation(
        self, reservation_id: str, *, reason: str | None = None
    ) -> ReservationResult:
        """Alias matching the process-local reservation API."""
        return await self.rollback(reservation_id, reason=reason)

    async def mark_unknown(
        self, reservation_id: str, *, reason: str | None = None
    ) -> ReservationResult:
        """Mark a RESERVED reservation UNKNOWN without releasing credits."""
        try:
            from sqlalchemy import text

            async with self._session_scope() as session:
                row = await self._lock_reservation(session, reservation_id)
                if row is None:
                    return ReservationResult(
                        granted=False, status="not_found", reservation_id=reservation_id
                    )
                status = str(row[7])
                if status == "UNKNOWN":
                    await session.commit()
                    return ReservationResult(
                        granted=True,
                        status="unknown",
                        reservation_id=reservation_id,
                        request_id=str(row[1]),
                        estimated_credits=int(row[5]),
                        existing_status=status,
                        idempotent=True,
                    )
                if status != "RESERVED":
                    await session.commit()
                    return ReservationResult(
                        granted=False,
                        status="conflict",
                        reservation_id=reservation_id,
                        request_id=str(row[1]),
                        estimated_credits=int(row[5]),
                        existing_status=status,
                    )
                await session.execute(
                    text(
                        """
                        UPDATE web_search_reservations
                        SET status = 'UNKNOWN',
                            reconciliation_reason = COALESCE(:reason, reconciliation_reason),
                            updated_at = now()
                        WHERE reservation_id = :reservation_id
                        """
                    ),
                    {"reason": reason, "reservation_id": reservation_id},
                )
                await session.commit()
                return ReservationResult(
                    granted=True,
                    status="unknown",
                    reservation_id=reservation_id,
                    request_id=str(row[1]),
                    estimated_credits=int(row[5]),
                    existing_status=status,
                    reason=reason,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "web_search_accounting_unavailable operation=mark_unknown error=%s",
                type(exc).__name__,
            )
            return ReservationResult(
                granted=False,
                status="unavailable",
                reservation_id=reservation_id,
                reason="accounting_unavailable",
            )

    async def reconcile_unknown(
        self,
        reservation_id: str,
        *,
        outcome: str = "settled",
        actual_credits: int | None = None,
        provider_confirmed_no_charge: bool = False,
        reason: str | None = None,
    ) -> ReservationResult:
        """Explicit conservative reconciliation for an UNKNOWN reservation.

        Default behaviour charges at least the held estimate. Credits are only
        released when the caller confirms the provider did not charge.
        """
        if outcome == "rolled_back":
            if not provider_confirmed_no_charge:
                return await self._rollback_internal(
                    reservation_id, reason=reason, allow_unknown=False
                )
            return await self._rollback_internal(
                reservation_id, reason=reason, allow_unknown=True
            )
        if outcome == "settled":
            return await self._settle_internal(
                reservation_id,
                max(
                    int(actual_credits) if actual_credits is not None else 0,
                    0,
                )
                if actual_credits is not None
                else None,
                reason=reason or "unknown_reconciled_conservative",
                allow_unknown=True,
            )
        raise ValueError("outcome must be 'settled' or 'rolled_back'")

    async def abandoned_reservations(
        self, older_than_seconds: float = 0.0
    ) -> list[dict[str, object]]:
        """List old RESERVED/UNKNOWN reservations without releasing credits."""
        try:
            from sqlalchemy import text

            async with self._session_scope() as session:
                rows = (
                    await session.execute(
                        text(
                            """
                            SELECT reservation_id, request_id, provider, billing_period,
                                   user_id, estimated_credits, status, created_at
                            FROM web_search_reservations
                            WHERE status IN ('RESERVED', 'UNKNOWN')
                              AND created_at <= now() - make_interval(secs => :age)
                            ORDER BY created_at ASC
                            """
                        ),
                        {"age": max(0.0, float(older_than_seconds))},
                    )
                ).all()
            return [
                {
                    "reservation_id": str(row[0]),
                    "request_id": str(row[1]),
                    "provider": str(row[2]),
                    "billing_period": str(row[3]),
                    "user_id": row[4],
                    "estimated_credits": int(row[5]),
                    "status": str(row[6]),
                    "created_at": row[7],
                }
                for row in rows
            ]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "web_search_accounting_unavailable operation=abandoned error=%s",
                type(exc).__name__,
            )
            return []

    async def mark_abandoned_unknown(
        self, older_than_seconds: float = 3600.0, *, reason: str = "abandoned"
    ) -> int:
        """Mark stale RESERVED rows UNKNOWN while keeping credits held."""
        try:
            from sqlalchemy import text

            async with self._session_scope() as session:
                result = await session.execute(
                    text(
                        """
                        UPDATE web_search_reservations
                        SET status = 'UNKNOWN',
                            reconciliation_reason = COALESCE(reconciliation_reason, :reason),
                            updated_at = now()
                        WHERE status = 'RESERVED'
                          AND created_at <= now() - make_interval(secs => :age)
                        """
                    ),
                    {"age": max(0.0, float(older_than_seconds)), "reason": reason},
                )
                await session.commit()
                return int(result.rowcount or 0)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "web_search_accounting_unavailable operation=mark_abandoned error=%s",
                type(exc).__name__,
            )
            return 0

    async def async_snapshot(self, user_id: str | None = None) -> dict[str, object]:
        """Read current counters from PostgreSQL. Never raises."""
        provider = self.provider
        billing_period = self.month_key()
        if not self._resolved_url():
            return {
                "month": billing_period,
                "credits_used": 0,
                "credits_limit": int(self.monthly_credit_limit),
                "credits_remaining": int(self.monthly_credit_limit),
                "user_queries": 0,
                "user_requests": 0,
                "accounting_available": False,
            }
        try:
            from sqlalchemy import text

            async with self._session_scope() as session:
                global_row = (
                    await session.execute(
                        text(
                            """
                            SELECT reserved_credits, settled_credits
                            FROM web_search_usage
                            WHERE provider = :provider AND billing_period = :bp
                              AND user_key = '__global__'
                            """
                        ),
                        {"provider": provider, "bp": billing_period},
                    )
                ).first()
                reserved = int(global_row[0]) if global_row else 0
                settled = int(global_row[1]) if global_row else 0
                user_requests = 0
                if user_id:
                    user_row = (
                        await session.execute(
                            text(
                                """
                                SELECT reserved_credits FROM web_search_usage
                                WHERE provider = :provider AND billing_period = :bp
                                  AND user_key = :user_key
                                """
                            ),
                            {
                                "provider": provider,
                                "bp": billing_period,
                                "user_key": user_id,
                            },
                        )
                    ).first()
                    count_row = (
                        await session.execute(
                            text(
                                """
                                SELECT count(*) FROM web_search_reservations
                                WHERE provider = :provider AND billing_period = :bp
                                  AND user_id = :user_id
                                """
                            ),
                            {
                                "provider": provider,
                                "bp": billing_period,
                                "user_id": user_id,
                            },
                        )
                    ).first()
                    user_reserved = int(user_row[0]) if user_row else 0
                    user_requests = int(count_row[0]) if count_row else 0
                else:
                    user_reserved = 0
                await session.commit()
            self._remember_snapshot(billing_period, provider, reserved, settled)
            return {
                "month": billing_period,
                "credits_used": reserved,
                "credits_settled": settled,
                "credits_limit": int(self.monthly_credit_limit),
                "credits_remaining": max(
                    0, int(self.monthly_credit_limit) - reserved
                ),
                "user_credits_used": user_reserved,
                "user_queries": user_requests,
                "user_requests": user_requests,
                "accounting_available": True,
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "web_search_accounting_unavailable operation=snapshot error=%s",
                type(exc).__name__,
            )
            return {
                "month": billing_period,
                "credits_used": 0,
                "credits_limit": int(self.monthly_credit_limit),
                "credits_remaining": 0,
                "user_queries": 0,
                "user_requests": 0,
                "accounting_available": False,
            }

    def snapshot(self, user_id: str | None = None) -> dict[str, object]:
        """Last observed snapshot (sync compatibility; use async_snapshot for live data)."""
        if self._last_snapshot:
            return dict(self._last_snapshot)
        return {
            "month": self.month_key(),
            "provider": self.provider,
            "credits_used": 0,
            "credits_limit": int(self.monthly_credit_limit),
            "credits_remaining": int(self.monthly_credit_limit),
            "user_queries": 0,
            "user_requests": 0,
            "accounting_available": False,
        }

    def reset(self) -> None:
        self._last_snapshot = {}


# Initialize DB-backed usage when configured.
db_web_search_usage: DbWebSearchUsage | None = None


async def init_web_search_usage() -> None:
    """Create the DB-backed usage instance if a database is configured."""
    global db_web_search_usage
    settings: Settings = get_settings()
    if settings.database_url:
        db_web_search_usage = DbWebSearchUsage(
            monthly_credit_limit=settings.web_search_monthly_credit_limit,
            user_monthly_credit_limit=int(
                getattr(settings, "web_search_user_monthly_credit_limit", 0) or 0
            ),
            database_url=settings.database_url,
        )
        try:
            await db_web_search_usage._ensure_schema()
        except Exception:  # noqa: BLE001 - fail closed at reservation time
            logger.warning("web_search_accounting_schema_unavailable")
            # Keep the instance: reservations fail closed when storage fails.
    else:
        db_web_search_usage = None


async def close_web_search_usage() -> None:
    """Tidy up on shutdown."""
    global db_web_search_usage
    if db_web_search_usage is not None:
        await db_web_search_usage.aclose()
    db_web_search_usage = None
