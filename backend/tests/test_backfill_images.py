"""Regression tests for the legacy image backfill script.

Covers the fail-closed verification contract: empty tracking tables,
untracked images, failed uploads, mismatched hashes, incorrect byte sizes and
already-verified records must all be detected by --verify, which re-downloads
every object from its recorded storage_path instead of trusting earlier runs.
"""

from __future__ import annotations

import base64
import hashlib
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import bindparam, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.database.base import Base
from app.database.models import GeneratedImage, ImageBackfill
from app.storage.supabase import SupabaseStorage
from scripts import backfill_images

USER = "11111111-1111-1111-1111-111111111111"
BUCKET = "generated-images"
IMG_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
IMG_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
# JPEG magic bytes so sniff_image accepts the payload during --apply.
RAW = b"\xff\xd8\xff\xe0legacy-image-payload-for-backfill"


def legacy_payload(raw: bytes = RAW) -> str:
    return base64.b64encode(raw).decode("ascii")


def digest(raw: bytes = RAW) -> str:
    return hashlib.sha256(raw).hexdigest()


def default_path(image_id: str) -> str:
    return f"{USER}/{image_id}.jpg"


def make_settings() -> Settings:
    return Settings(
        _env_file=None,
        supabase_url="https://project.supabase.co",
        supabase_anon_key="anon",
        supabase_service_role_key="service",
        supabase_storage_bucket=BUCKET,
        database_url="sqlite+aiosqlite://",
    )


class ObjectStore:
    """In-memory bucket served through the real SupabaseStorage HTTP client."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.downloads: list[str] = []
        self.uploads: list[str] = []
        self.fail_uploads = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and "/object/authenticated/" in path:
            key = path.split(f"/object/authenticated/{BUCKET}/", 1)[1]
            self.downloads.append(key)
            if key not in self.objects:
                return httpx.Response(404, json={"statusCode": "404", "error": "Not Found"})
            return httpx.Response(200, content=self.objects[key])
        if request.method == "POST" and f"/object/{BUCKET}/" in path:
            if self.fail_uploads:
                return httpx.Response(500, json={"error": "storage exploded"})
            key = path.split(f"/object/{BUCKET}/", 1)[1]
            self.uploads.append(key)
            self.objects[key] = request.content
            return httpx.Response(200, json={"Key": key})
        raise AssertionError(f"unexpected storage request: {request.method} {path}")


class BackfillEnv:
    def __init__(self, factory, store: ObjectStore) -> None:
        self.factory = factory
        self.store = store


@pytest.fixture
async def backfill_env(monkeypatch: pytest.MonkeyPatch):
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Simulate the pre-0004 schema: the model no longer maps the legacy
        # column, but the production database still has it during the transition.
        await conn.exec_driver_sql("alter table generated_images add column image_base64 text")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def scope():
        async with factory() as session:
            yield session

    settings = make_settings()
    store = ObjectStore()
    client = httpx.AsyncClient(transport=httpx.MockTransport(store.handler))

    def make_storage(_settings: Settings) -> SupabaseStorage:
        return SupabaseStorage(_settings, client=client)

    monkeypatch.setattr(backfill_images, "get_settings", lambda: settings)
    monkeypatch.setattr(backfill_images, "session_scope", scope)
    monkeypatch.setattr(backfill_images, "SupabaseStorage", make_storage)

    yield BackfillEnv(factory, store)
    await client.aclose()
    await engine.dispose()


async def add_image(env: BackfillEnv, image_id: str, payload: str | None) -> None:
    """Insert a completed image, optionally carrying a legacy base64 payload."""
    async with env.factory() as session:
        session.add(
            GeneratedImage(
                id=image_id,
                user_id=USER,
                prompt="a warm amber orb",
                model="flux",
                status="completed",
            )
        )
        await session.commit()
        if payload is not None:
            stmt = text(
                "update generated_images set image_base64 = :b where id = :i"
            ).bindparams(bindparam("i", type_=GeneratedImage.__table__.c.id.type))
            await session.execute(stmt, {"b": payload, "i": image_id})
            await session.commit()


async def add_record(
    env: BackfillEnv,
    image_id: str,
    *,
    status: str = "verified",
    storage_path: str | None = None,
    sha: str | None = None,
    size: int | None = None,
    error: str | None = None,
    attempts: int = 1,
) -> None:
    async with env.factory() as session:
        session.add(
            ImageBackfill(
                image_id=image_id,
                status=status,
                storage_path=storage_path,
                sha256=sha,
                bytes=size,
                error=error,
                attempts=attempts,
                updated_at=datetime.now(timezone.utc),
            )
        )
        await session.commit()


async def set_storage_metadata(
    env: BackfillEnv, image_id: str, *, path: str | None, sha: str | None, size: int | None
) -> None:
    async with env.factory() as session:
        row = await session.get(GeneratedImage, image_id)
        assert row is not None
        row.storage_path = path
        row.storage_sha256 = sha
        row.storage_bytes = size
        await session.commit()


async def get_image(env: BackfillEnv, image_id: str) -> GeneratedImage:
    async with env.factory() as session:
        row = await session.get(GeneratedImage, image_id)
        assert row is not None
        return row


async def get_record(env: BackfillEnv, image_id: str) -> ImageBackfill | None:
    async with env.factory() as session:
        return (
            await session.execute(
                select(ImageBackfill).where(ImageBackfill.image_id == image_id)
            )
        ).scalar_one_or_none()


async def seed_verified(
    env: BackfillEnv, image_id: str, *, path: str | None = None, payload: bytes = RAW
) -> str:
    """Fully consistent legacy row + verified tracking record + stored object."""
    path = path or default_path(image_id)
    await add_image(env, image_id, legacy_payload(payload))
    await set_storage_metadata(env, image_id, path=path, sha=digest(payload), size=len(payload))
    await add_record(
        env, image_id, status="verified", storage_path=path, sha=digest(payload), size=len(payload)
    )
    env.store.objects[path] = payload
    return path


async def test_verify_fails_when_tracking_table_is_empty(backfill_env: BackfillEnv) -> None:
    """A completely empty image_backfill table must not pass the guard."""
    await add_image(backfill_env, IMG_A, legacy_payload())

    result = await backfill_images.run(apply=False, verify=True)

    assert result.scanned == 1
    assert result.verified == 0
    assert result.failed == 1
    record = await get_record(backfill_env, IMG_A)
    assert record is not None
    assert record.status == "failed"
    assert "no image_backfill record" in (record.error or "")
    assert backfill_env.store.downloads == []


async def test_verify_fails_for_untracked_image(backfill_env: BackfillEnv) -> None:
    """One untracked legacy image fails even when other rows are tracked."""
    await seed_verified(backfill_env, IMG_A)
    await add_image(backfill_env, IMG_B, legacy_payload())

    result = await backfill_images.run(apply=False, verify=True)

    assert result.scanned == 2
    assert result.verified == 1
    assert result.failed == 1
    record_b = await get_record(backfill_env, IMG_B)
    assert record_b is not None and record_b.status == "failed"
    # The tracked image was independently re-downloaded, not skipped.
    assert default_path(IMG_A) in backfill_env.store.downloads


async def test_verify_rechecks_previously_verified_record(
    backfill_env: BackfillEnv,
) -> None:
    """--verify re-downloads already-verified rows from their recorded path."""
    recorded = f"{USER}/archive/legacy-{IMG_A}.jpg"  # deliberately not the default path
    await seed_verified(backfill_env, IMG_A, path=recorded)

    result = await backfill_images.run(apply=False, verify=True)

    assert result.verified == 1
    assert result.failed == 0
    # The object was fetched from the recorded storage_path; a reconstructed
    # default path would have 404'd and failed the run.
    assert backfill_env.store.downloads == [recorded]
    assert default_path(IMG_A) not in backfill_env.store.downloads
    record = await get_record(backfill_env, IMG_A)
    assert record is not None and record.status == "verified"


async def test_verify_fails_on_hash_mismatch(backfill_env: BackfillEnv) -> None:
    path = await seed_verified(backfill_env, IMG_A)
    backfill_env.store.objects[path] = b"\xff\xd8\xff\xedcorrupted-object-bytes"

    result = await backfill_images.run(apply=False, verify=True)

    assert result.verified == 0
    assert result.failed == 1
    record = await get_record(backfill_env, IMG_A)
    assert record is not None and record.status == "failed"
    assert "SHA-256" in (record.error or "")


async def test_verify_fails_on_incorrect_byte_size(backfill_env: BackfillEnv) -> None:
    """A tampered byte size is caught even when the SHA-256 still matches."""
    path = await seed_verified(backfill_env, IMG_A)
    wrong_size = len(RAW) + 7
    async with backfill_env.factory() as session:
        record = await session.get(ImageBackfill, IMG_A)
        row = await session.get(GeneratedImage, IMG_A)
        assert record is not None and row is not None
        # Tampered consistently on both sides so only the size check can fire.
        record.bytes = wrong_size
        row.storage_bytes = wrong_size
        await session.commit()

    result = await backfill_images.run(apply=False, verify=True)

    assert path in backfill_env.store.downloads
    assert result.verified == 0
    assert result.failed == 1
    record = await get_record(backfill_env, IMG_A)
    assert record is not None and record.status == "failed"
    assert "byte size" in (record.error or "")


async def test_verify_fails_when_database_metadata_disagrees(
    backfill_env: BackfillEnv,
) -> None:
    await seed_verified(backfill_env, IMG_A)
    async with backfill_env.factory() as session:
        row = await session.get(GeneratedImage, IMG_A)
        assert row is not None
        row.storage_sha256 = "0" * 64
        await session.commit()

    result = await backfill_images.run(apply=False, verify=True)

    assert result.verified == 0
    assert result.failed == 1
    record = await get_record(backfill_env, IMG_A)
    assert record is not None and record.status == "failed"
    assert "storage_sha256 disagrees" in (record.error or "")


async def test_skipped_record_with_legacy_data_cannot_bypass(
    backfill_env: BackfillEnv,
) -> None:
    """A 'skipped' row that still carries legacy data must fail verification."""
    path = default_path(IMG_A)
    await add_image(backfill_env, IMG_A, legacy_payload())
    await add_record(
        backfill_env,
        IMG_A,
        status="skipped",
        storage_path=path,
        sha=digest(),
        size=len(RAW),
    )
    backfill_env.store.objects[path] = RAW

    result = await backfill_images.run(apply=False, verify=True)

    assert result.verified == 0
    assert result.failed == 1
    record = await get_record(backfill_env, IMG_A)
    assert record is not None and record.status == "failed"
    assert "skipped" in (record.error or "")


async def test_verify_fails_when_stored_object_is_missing(backfill_env: BackfillEnv) -> None:
    await seed_verified(backfill_env, IMG_A)
    backfill_env.store.objects.clear()

    result = await backfill_images.run(apply=False, verify=True)

    assert result.verified == 0
    assert result.failed == 1
    record = await get_record(backfill_env, IMG_A)
    assert record is not None and record.status == "failed"
    assert "missing at recorded path" in (record.error or "")


async def test_apply_copies_then_verify_confirms(backfill_env: BackfillEnv) -> None:
    await add_image(backfill_env, IMG_A, legacy_payload())

    applied = await backfill_images.run(apply=True, verify=False)

    assert applied.copied == 1
    assert applied.failed == 0
    path = default_path(IMG_A)
    assert backfill_env.store.objects[path] == RAW
    record = await get_record(backfill_env, IMG_A)
    assert record is not None
    assert record.status == "verified"
    assert record.storage_path == path
    assert record.sha256 == digest()
    assert record.bytes == len(RAW)
    row = await get_image(backfill_env, IMG_A)
    assert row.storage_path == path
    assert row.storage_sha256 == digest()
    assert row.storage_bytes == len(RAW)

    # Independent re-verification passes and re-downloads the object.
    backfill_env.store.downloads.clear()
    verified = await backfill_images.run(apply=False, verify=True)
    assert verified.verified == 1
    assert verified.failed == 0
    assert path in backfill_env.store.downloads

    # Applying again leaves the already-verified row alone (idempotent).
    again = await backfill_images.run(apply=True, verify=False)
    assert again.skipped == 1
    assert again.copied == 0


async def test_failed_upload_is_recorded_as_failure(backfill_env: BackfillEnv) -> None:
    await add_image(backfill_env, IMG_A, legacy_payload())
    backfill_env.store.fail_uploads = True

    applied = await backfill_images.run(apply=True, verify=False)

    assert applied.copied == 0
    assert applied.failed == 1
    record = await get_record(backfill_env, IMG_A)
    assert record is not None and record.status == "failed"
    assert record.error  # the storage error is surfaced for the operator

    # Verification refuses the row as well: no silent bypass after a failure.
    verified = await backfill_images.run(apply=False, verify=True)
    assert verified.verified == 0
    assert verified.failed == 1


async def test_dry_run_changes_nothing(backfill_env: BackfillEnv) -> None:
    await add_image(backfill_env, IMG_A, legacy_payload())

    result = await backfill_images.run(apply=False, verify=False)

    assert result.scanned == 1
    assert result.copied == 0
    assert result.verified == 0
    assert result.failed == 0
    assert backfill_env.store.downloads == []
    assert backfill_env.store.uploads == []
    assert await get_record(backfill_env, IMG_A) is None


async def test_script_exits_cleanly_after_legacy_column_is_dropped(
    backfill_env: BackfillEnv,
) -> None:
    """Once migration 0004 has run, the script reports nothing to do."""
    await seed_verified(backfill_env, IMG_A)
    async with backfill_env.factory() as session:
        await session.execute(text("alter table generated_images drop column image_base64"))
        await session.commit()

    result = await backfill_images.run(apply=True, verify=False)

    assert result.scanned == 0
    assert result.copied == 0
    assert result.failed == 0
