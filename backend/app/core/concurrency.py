"""Image-generation leases.

Each reservation has its own UUID. Releasing is by lease id, so an expired job
can never release a newer job's slot. Acquisition is serialized per scope with
a PostgreSQL advisory lock (or a process lock on SQLite).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid

from sqlalchemy import delete, func, select, text

from app.database.models import ImageLease
from app.database.session import persistence_available, session_scope

logger = logging.getLogger("emberline.concurrency")

_local_locks: dict[str, asyncio.Lock] = {}


def _lock(scope: str) -> asyncio.Lock:
    return _local_locks.setdefault(scope, asyncio.Lock())


async def acquire_lease(
    scope: str, limit: int, user_id: str | None = None, ttl_seconds: int = 240
) -> str | None:
    """Return a lease id, or None when the scope is full."""
    if limit <= 0:
        return None
    lease_id = str(uuid.uuid4())
    now = int(time.time())
    if not persistence_available():
        # Local fallback is per process; the API reports this as degraded.
        lock = _lock(scope)
        async with lock:
            active = [key for key, expiry in _local.items() if key.startswith(f"{scope}:") and expiry > now]
            if len(active) >= limit:
                return None
            _local[f"{scope}:{lease_id}"] = now + ttl_seconds
        return lease_id
    async with _lock(scope), session_scope() as session:
        dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
        if dialect == "postgresql":
            await session.execute(
                text("select pg_advisory_xact_lock(hashtext(:scope))"), {"scope": scope}
            )
        await session.execute(
            delete(ImageLease).where(ImageLease.scope == scope, ImageLease.expires_at <= now)
        )
        count = int(
            (
                await session.execute(
                    select(func.count()).select_from(ImageLease).where(ImageLease.scope == scope)
                )
            ).scalar_one()
        )
        if count >= limit:
            await session.rollback()
            return None
        session.add(
            ImageLease(
                lease_id=lease_id,
                scope=scope,
                user_id=user_id,
                expires_at=now + ttl_seconds,
            )
        )
        await session.commit()
        return lease_id


async def renew_lease(lease_id: str, ttl_seconds: int = 240) -> bool:
    if not persistence_available():
        now = int(time.time())
        for key in list(_local):
            if key.endswith(f":{lease_id}"):
                _local[key] = now + ttl_seconds
                return True
        return False
    async with session_scope() as session:
        lease = await session.get(ImageLease, lease_id)
        if lease is None:
            return False
        lease.expires_at = int(time.time()) + ttl_seconds
        await session.commit()
        return True


async def release_lease(lease_id: str) -> None:
    if not persistence_available():
        for key in list(_local):
            if key.endswith(f":{lease_id}"):
                _local.pop(key, None)
        return
    async with session_scope() as session:
        await session.execute(delete(ImageLease).where(ImageLease.lease_id == lease_id))
        await session.commit()


async def start_renewal(lease_id: str, ttl_seconds: int) -> asyncio.Task[None]:
    async def loop() -> None:
        try:
            while True:
                await asyncio.sleep(max(15, ttl_seconds // 3))
                if not await renew_lease(lease_id, ttl_seconds):
                    return
        except asyncio.CancelledError:
            return

    return asyncio.create_task(loop())


_local: dict[str, int] = {}


def reset_local() -> None:
    _local.clear()
    _local_locks.clear()


def limiter_mode() -> str:
    return "shared" if persistence_available() else "local"
