from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core import rate_limit as module
from app.core.errors import AppError
from app.database.base import Base
from app.database.models import RateCounter


@pytest.fixture
async def factory(monkeypatch):
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(module, "session_scope", session_factory)
    yield session_factory
    await engine.dispose()


async def test_limit_allows_then_blocks(factory) -> None:
    assert await module._consume_shared("chat:user:a", 2, window=60)
    assert await module._consume_shared("chat:user:a", 2, window=60)
    assert not await module._consume_shared("chat:user:a", 2, window=60)


async def test_new_window_starts_from_zero(factory, monkeypatch) -> None:
    now = 1_700_000_000.0
    monkeypatch.setattr(module.time, "time", lambda: now)
    assert await module._consume_shared("chat:user:a", 1, window=60)
    assert not await module._consume_shared("chat:user:a", 1, window=60)
    monkeypatch.setattr(module.time, "time", lambda: now + 60)
    assert await module._consume_shared("chat:user:a", 1, window=60)


async def test_window_cleanup_removes_expired_rows(factory, monkeypatch) -> None:
    now = 1_700_000_000.0
    monkeypatch.setattr(module.time, "time", lambda: now)
    await module._consume_shared("chat:user:a", 10, window=60)
    monkeypatch.setattr(module.time, "time", lambda: now + 120)
    await module._consume_shared("chat:user:b", 10, window=60)
    async with factory() as session:
        rows = (await session.execute(select(RateCounter))).scalars().all()
    assert all(row.expires_at >= int(now + 120) for row in rows)


async def test_local_fallback_blocks() -> None:
    limiter = module.SlidingWindowLimiter()
    assert limiter.check("key", 2, 60) == 1
    assert limiter.check("key", 2, 60) == 0
    with pytest.raises(AppError) as error:
        limiter.check("key", 2, 60)
    assert error.value.status_code == 429
