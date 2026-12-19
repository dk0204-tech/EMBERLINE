"""Durable rate limiting.

With a database configured, each request increments an atomic per-minute
counter in PostgreSQL. With no database, a process-local window is used so
local development and tests still work. Limits are never reported as shared
when they are not.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections import defaultdict, deque

from fastapi import Request
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.config import get_settings
from app.core.errors import AppError
from app.database.models import RateCounter
from app.database.session import persistence_available, session_scope

logger = logging.getLogger("emberline.rate_limit")


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


class SlidingWindowLimiter:
    """Fallback limiter. One instance per API worker."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window: float = 60.0) -> int:
        now = time.monotonic()
        bucket = self._hits[key]
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if len(bucket) >= limit:
            retry = max(1, int(window - (now - bucket[0])))
            raise AppError(
                "rate_limited",
                f"Too many requests. Try again in {retry} seconds.",
                429,
            )
        bucket.append(now)
        return limit - len(bucket)

    def clear(self) -> None:
        self._hits.clear()


limiter = SlidingWindowLimiter()


def _identity(request: Request, user_id: str | None) -> tuple[str, str]:
    """Return a stable bucket identity. IPs are hashed, never stored raw."""
    if user_id:
        return "user", user_id
    host = request.client.host if request.client else "unknown"
    digest = hashlib.sha256(host.encode("utf-8")).hexdigest()[:24]
    return "ip", digest


def client_key(request: Request, user_id: str | None, kind: str) -> str:
    scope, identity = _identity(request, user_id)
    return f"{kind}:{scope}:{identity}"


def _limit_for(kind: str, user_id: str | None) -> int:
    settings = get_settings()
    limit = settings.user_rate_limit_per_minute if user_id else settings.guest_rate_limit_per_minute
    if kind == "images":
        limit = min(limit, settings.image_rate_limit_per_minute)
    elif kind == "ocr":
        limit = min(limit, settings.ocr_rate_limit_per_minute)
    elif kind == "audio":
        # Audio uploads are expensive and carry private recordings. They get a
        # dedicated, stricter bucket instead of sharing the chat allowance.
        limit = min(limit, max(1, settings.audio_rate_limit_per_minute))
    elif kind == "speech":
        limit = min(limit, max(1, settings.audio_speech_rate_limit_per_minute))
    elif kind == "refresh":
        # Forced provider refreshes cause outbound work, so they are stricter
        # than ordinary reads and never inherit the full chat allowance.
        limit = min(limit, max(1, settings.refresh_rate_limit_per_minute))
    elif kind == "hub":
        # Hub discovery is public metadata, but it still calls an external
        # service. Keep its own bucket instead of sharing chat's allowance.
        limit = min(limit, max(1, settings.hub_rate_limit_per_minute))
    elif kind == "web_search":
        # Live web research spends provider credits and outbound requests, so
        # it has its own stricter bucket instead of sharing chat's allowance.
        limit = min(limit, max(1, settings.web_search_rate_limit_per_minute))
    return limit


async def _consume_shared(bucket: str, limit: int, window: int = 60) -> bool:
    window_start = int(time.time() // window) * window
    expires = window_start + window
    # Include the window in the key so a new minute starts from zero instead of
    # accumulating against the same row forever.
    bucket = f"{bucket}:{window_start}"
    async with session_scope() as session:
        dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
        values = {"bucket": bucket, "count": 1, "expires_at": expires}
        if dialect == "sqlite":
            statement = (
                sqlite_insert(RateCounter)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=[RateCounter.bucket],
                    set_={"count": RateCounter.count + 1, "expires_at": expires},
                )
                .returning(RateCounter.count)
            )
        else:
            statement = (
                pg_insert(RateCounter)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=[RateCounter.bucket],
                    set_={"count": RateCounter.count + 1, "expires_at": expires},
                )
                .returning(RateCounter.count)
            )
        count = (await session.execute(statement)).scalar_one()
        await session.commit()
        # Opportunistic cleanup; cheap and bounded.
        if count == 1:
            await session.execute(delete(RateCounter).where(RateCounter.expires_at < window_start))
            await session.commit()
    return int(count) <= limit


async def enforce_rate(request: Request, user_id: str | None, kind: str = "chat") -> None:
    limit = _limit_for(kind, user_id)
    key = client_key(request, user_id, kind)
    if persistence_available():
        try:
            allowed = await _consume_shared(key, limit)
            if not allowed:
                raise AppError(
                    "rate_limited",
                    "Too many requests from this account. Please wait a minute and try again.",
                    429,
                )
            return
        except AppError:
            raise
        except Exception:  # noqa: BLE001 - keep serving if accounting is down
            logger.exception("shared_rate_limit_failed; using local limiter")
    limiter.check(key, limit)
