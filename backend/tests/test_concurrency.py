from __future__ import annotations

import pytest

from app.core import concurrency as module


@pytest.fixture(autouse=True)
def local_mode(monkeypatch):
    module.reset_local()
    monkeypatch.setattr(module, "persistence_available", lambda: False)
    yield
    module.reset_local()


async def test_leases_enforce_limit_and_release_exact_lease() -> None:
    first = await module.acquire_lease("images:user-a", 1)
    assert first
    assert await module.acquire_lease("images:user-a", 1) is None
    await module.release_lease(first)
    second = await module.acquire_lease("images:user-a", 1)
    assert second and second != first


async def test_expired_lease_does_not_block_and_old_release_is_harmless(monkeypatch) -> None:
    now = 1_700_000_000
    monkeypatch.setattr(module.time, "time", lambda: now)
    old = await module.acquire_lease("images:user-b", 1, ttl_seconds=60)
    assert old
    monkeypatch.setattr(module.time, "time", lambda: now + 120)
    new = await module.acquire_lease("images:user-b", 1, ttl_seconds=60)
    assert new and new != old
    await module.release_lease(old)
    assert await module.acquire_lease("images:user-b", 1) is None
    await module.release_lease(new)


async def test_renewal_extends_lease(monkeypatch) -> None:
    now = 1_700_000_000
    monkeypatch.setattr(module.time, "time", lambda: now)
    lease = await module.acquire_lease("images:user-c", 1, ttl_seconds=60)
    assert lease
    monkeypatch.setattr(module.time, "time", lambda: now + 50)
    assert await module.renew_lease(lease, 60)
    monkeypatch.setattr(module.time, "time", lambda: now + 100)
    assert await module.acquire_lease("images:user-c", 1) is None
    await module.release_lease(lease)


async def test_duplicate_release_is_safe() -> None:
    lease = await module.acquire_lease("images:user-d", 1)
    assert lease
    await module.release_lease(lease)
    await module.release_lease(lease)
    assert await module.acquire_lease("images:user-d", 1)


async def test_scopes_are_independent() -> None:
    assert await module.acquire_lease("images:user-e", 1)
    assert await module.acquire_lease("images:user-f", 1)
