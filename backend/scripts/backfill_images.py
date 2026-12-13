"""Idempotent image backfill from generated_images.image_base64 into Storage.

Dry-run is the default behaviour. The script never overwrites an existing
object, records every result in image_backfill, and verifies byte size and
SHA-256 before marking a row verified.

`--verify` never trusts an earlier run: for every legacy image it re-downloads
the object from the *recorded* storage_path (never a reconstructed one) and
independently compares SHA-256 and byte size against both the image_backfill
record and the generated_images storage metadata. Untracked, skipped, failed
or disagreeing rows are reported as failures so the run exits non-zero and
migration 0004's fail-closed guard blocks the drop.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

sys.path.insert(0, ".")

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import sniff_image  # noqa: E402
from app.database.legacy_image import (  # noqa: E402
    legacy_column_available,
    read_legacy_image_base64,
)
from app.database.models import GeneratedImage, ImageBackfill  # noqa: E402
from app.database.session import session_scope  # noqa: E402
from app.storage.supabase import SupabaseStorage  # noqa: E402

_HEX = frozenset("0123456789abcdef")


@dataclass
class Result:
    scanned: int = 0
    copied: int = 0
    verified: int = 0
    skipped: int = 0
    failed: int = 0


def _valid_digest(value: str | None) -> bool:
    return bool(value) and len(value) == 64 and set(value) <= _HEX


async def _load_record(session: AsyncSession, image_id: str) -> ImageBackfill | None:
    return (
        await session.execute(select(ImageBackfill).where(ImageBackfill.image_id == image_id))
    ).scalar_one_or_none()


async def verify_legacy_image(
    session: AsyncSession,
    storage: SupabaseStorage,
    row: GeneratedImage,
    record: ImageBackfill | None,
) -> ImageBackfill:
    """Raise unless this legacy image is provably safe to drop.

    Nothing is trusted from earlier runs: the stored object is downloaded
    again from the recorded storage_path and compared against the recorded
    SHA-256 and byte size, the generated_images metadata must agree with the
    backfill record, and the legacy payload itself must match both.

    Returns the validated record so the caller may re-affirm its status.
    """
    if record is None:
        raise RuntimeError("no image_backfill record tracks this legacy image")
    if record.status != "verified":
        raise RuntimeError(
            f"backfill status is {record.status!r}; only 'verified' rows may be dropped"
        )
    if not record.storage_path:
        raise RuntimeError("backfill record has no storage_path")
    if not _valid_digest(record.sha256):
        raise RuntimeError("backfill record has no valid sha256 digest")
    if not record.bytes or record.bytes <= 0:
        raise RuntimeError("backfill record has no valid byte size")
    if row.storage_path != record.storage_path:
        raise RuntimeError("generated_images.storage_path disagrees with the backfill record")
    if row.storage_sha256 != record.sha256:
        raise RuntimeError("generated_images.storage_sha256 disagrees with the backfill record")
    if row.storage_bytes != record.bytes:
        raise RuntimeError("generated_images.storage_bytes disagrees with the backfill record")

    # Independent download from the recorded path, not a reconstructed one.
    downloaded = await storage.download(row.user_id, record.storage_path)
    if downloaded is None:
        raise RuntimeError(
            f"stored object is missing at recorded path {record.storage_path}"
        )
    if hashlib.sha256(downloaded).hexdigest() != record.sha256:
        raise RuntimeError("stored object SHA-256 does not match the backfill record")
    if len(downloaded) != record.bytes:
        raise RuntimeError("stored object byte size does not match the backfill record")

    legacy = await read_legacy_image_base64(session, row.id)
    if legacy is None:
        raise RuntimeError("legacy image payload is unavailable")
    raw = base64.b64decode(legacy, validate=True)
    if hashlib.sha256(raw).hexdigest() != record.sha256:
        raise RuntimeError("legacy image payload does not match the recorded SHA-256")
    if len(raw) != record.bytes:
        raise RuntimeError("legacy image payload does not match the recorded byte size")
    return record


async def copy_legacy_image(
    session: AsyncSession,
    storage: SupabaseStorage,
    row: GeneratedImage,
    record: ImageBackfill | None,
) -> None:
    """Upload one legacy payload, verify the stored bytes and record the result."""
    legacy = await read_legacy_image_base64(session, row.id)
    if legacy is None:
        raise RuntimeError("legacy image payload is unavailable")
    raw = base64.b64decode(legacy, validate=True)
    mime = sniff_image(raw)
    digest = hashlib.sha256(raw).hexdigest()
    path = f"{row.user_id}/{row.id}.jpg"
    stored = await storage.upload_if_absent(row.user_id, path, raw, mime)
    downloaded = await storage.download(row.user_id, stored)
    if downloaded != raw:
        raise RuntimeError("upload verification failed: stored object differs from legacy bytes")
    now = datetime.now(timezone.utc)
    if record is None:
        session.add(
            ImageBackfill(
                image_id=row.id,
                status="verified",
                storage_path=stored,
                sha256=digest,
                bytes=len(raw),
                attempts=1,
                updated_at=now,
            )
        )
    else:
        record.status = "verified"
        record.storage_path = stored
        record.sha256 = digest
        record.bytes = len(raw)
        record.error = None
        record.updated_at = now
    row.storage_path = stored
    row.storage_sha256 = digest
    row.storage_bytes = len(raw)


async def mark_verified(record: ImageBackfill) -> None:
    record.status = "verified"
    record.error = None
    record.updated_at = datetime.now(timezone.utc)


async def record_failure(session: AsyncSession, image_id: str, error: Exception) -> None:
    """Persist a failed attempt so migration 0004's guard sees it."""
    message = str(error)[:400]
    record = await _load_record(session, image_id)
    now = datetime.now(timezone.utc)
    if record is None:
        session.add(
            ImageBackfill(
                image_id=image_id,
                status="failed",
                error=message,
                attempts=1,
                updated_at=now,
            )
        )
    else:
        record.status = "failed"
        record.error = message
        record.attempts = (record.attempts or 0) + 1
        record.updated_at = now


async def run(apply: bool, verify: bool) -> Result:
    settings = get_settings()
    storage = SupabaseStorage(settings)
    result = Result()
    if not settings.database_configured or not storage.configured:
        raise SystemExit("DATABASE_URL and private Supabase Storage are required.")
    try:
        async with session_scope() as session:
            if not await legacy_column_available(session):
                print(
                    "legacy column generated_images.image_base64 no longer exists; "
                    "nothing to backfill or verify"
                )
                return result
            image_ids = (
                await session.execute(
                    select(GeneratedImage.id).where(
                        text("generated_images.image_base64 is not null"),
                    )
                )
            ).scalars().all()
        # Each image is processed in its own session: rolling a failed row back
        # must not expire the state of the rows that follow it.
        for image_id in image_ids:
            async with session_scope() as session:
                row = await session.get(GeneratedImage, image_id)
                if row is None:
                    continue
                result.scanned += 1
                record = await _load_record(session, image_id)
                if not apply and not verify:
                    legacy = await read_legacy_image_base64(session, image_id)
                    tracked = record.status if record else "untracked"
                    print(
                        f"dry-run image={image_id} user={row.user_id} "
                        f"tracked={tracked} bytes={len(legacy or '')}"
                    )
                    continue
                try:
                    if verify:
                        # Never skip: previously verified rows are re-checked too.
                        validated = await verify_legacy_image(session, storage, row, record)
                        await mark_verified(validated)
                        result.verified += 1
                    elif record is not None and record.status in ("verified", "skipped"):
                        result.skipped += 1
                        continue
                    else:
                        await copy_legacy_image(session, storage, row, record)
                        result.copied += 1
                    await session.commit()
                except Exception as exc:  # noqa: BLE001 - record and continue
                    await session.rollback()
                    result.failed += 1
                    await record_failure(session, image_id, exc)
                    await session.commit()
                    print(f"failed image={image_id}: {exc}", file=sys.stderr)
    finally:
        await storage.aclose()
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="copy legacy images into Storage")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="re-download every tracked object and verify SHA-256 and byte size",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="list rows without changing anything (overrides --apply/--verify)",
    )
    args = parser.parse_args()
    mode_apply = args.apply and not args.dry_run
    mode_verify = args.verify and not args.dry_run
    result = asyncio.run(run(apply=mode_apply, verify=mode_verify))
    print(result)
    if result.failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
