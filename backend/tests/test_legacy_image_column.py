"""The application must not depend on generated_images.image_base64.

Migration 0004 drops the legacy column once the backfill is verified. These
tests prove that (a) the ORM no longer maps the column, (b) the image-history
endpoint still serves legacy payloads while the column exists, and (c) after
the column is dropped the same endpoints and writes keep working.
"""

from __future__ import annotations

import base64

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.auth.deps import AuthUser, user_required
from app.database.base import Base
from app.database.legacy_image import read_legacy_image_base64
from app.database.models import GeneratedImage
from app.database.session import get_session
from app.main import app
from app.storage.supabase import SupabaseStorage

AUTH_USER = AuthUser(
    id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", email="a@example.com", access_token="a"
)
IMAGE_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
NEW_IMAGE_ID = "dddddddd-dddd-dddd-dddd-dddddddddddd"
LEGACY_PAYLOAD = base64.b64encode(b"\xff\xd8\xff\xe0legacy-image-bytes").decode("ascii")


def test_model_no_longer_maps_legacy_column() -> None:
    assert not hasattr(GeneratedImage, "image_base64")
    assert "image_base64" not in GeneratedImage.__table__.c
    # New storage metadata columns are mapped so backfill checks can compare.
    assert "storage_sha256" in GeneratedImage.__table__.c
    assert "storage_bytes" in GeneratedImage.__table__.c


@pytest.fixture
async def legacy_env(settings, monkeypatch: pytest.MonkeyPatch):
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Simulate the pre-0004 schema: the legacy column still exists.
        await conn.exec_driver_sql("alter table generated_images add column image_base64 text")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[user_required] = lambda: AUTH_USER
    app.state.storage = SupabaseStorage(settings)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, factory
    app.dependency_overrides.clear()
    await engine.dispose()


async def test_history_serves_legacy_payload_then_survives_column_drop(legacy_env) -> None:
    client, factory = legacy_env

    # Seed a completed image that only exists as legacy base64.
    async with factory() as session:
        session.add(
            GeneratedImage(
                id=IMAGE_ID,
                user_id=AUTH_USER.id,
                prompt="a warm amber orb",
                model="flux",
                status="completed",
            )
        )
        await session.commit()
        await session.execute(
            text("update generated_images set image_base64 = :b"), {"b": LEGACY_PAYLOAD}
        )
        await session.commit()

    # While the column exists, history serves the legacy payload unchanged.
    response = await client.get("/api/v1/images/history")
    assert response.status_code == 200
    images = response.json()["images"]
    assert len(images) == 1
    assert images[0]["id"] == IMAGE_ID
    assert images[0]["image_base64"] == LEGACY_PAYLOAD
    assert images[0]["image_url"] is None
    assert images[0]["stored"] is False

    async with factory() as session:
        assert await read_legacy_image_base64(session, IMAGE_ID) == LEGACY_PAYLOAD

    # Migration 0004 runs: the legacy column disappears.
    async with factory() as session:
        await session.execute(text("alter table generated_images drop column image_base64"))
        await session.commit()

    # The application no longer depends on the column: same endpoint still
    # answers 200 (previously the ORM SELECT itself would have failed).
    response = await client.get("/api/v1/images/history")
    assert response.status_code == 200
    assert response.json()["images"] == []

    # The transitional read degrades to None instead of raising.
    async with factory() as session:
        assert await read_legacy_image_base64(session, IMAGE_ID) is None

    # New rows can still be written without the column.
    async with factory() as session:
        session.add(
            GeneratedImage(
                id=NEW_IMAGE_ID,
                user_id=AUTH_USER.id,
                prompt="a second orb",
                model="flux",
                status="completed",
                storage_path=f"{AUTH_USER.id}/{NEW_IMAGE_ID}.jpg",
            )
        )
        await session.commit()
    response = await client.get("/api/v1/images/history")
    assert response.status_code == 200
    # No signed URL from unconfigured test storage, no legacy column: the row
    # is simply omitted rather than crashing the endpoint.
    assert response.json()["images"] == []
