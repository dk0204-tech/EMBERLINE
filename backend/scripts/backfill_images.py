"""Idempotent image backfill from generated_images.image_base64 into Storage.

Dry-run is the default behaviour. The script never overwrites an existing
object, records every result in image_backfill, and verifies byte size and
SHA-256 before marking a row verified.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import sys
from dataclasses import dataclass

sys.path.insert(0, ".")

from sqlalchemy import select, text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import sniff_image  # noqa: E402
from app.database.models import GeneratedImage  # noqa: E402
from app.database.session import session_scope  # noqa: E402
from app.storage.supabase import SupabaseStorage  # noqa: E402


@dataclass
class Result:
    scanned: int = 0
    copied: int = 0
    verified: int = 0
    skipped: int = 0
    failed: int = 0


async def run(apply: bool, verify: bool) -> Result:
    settings = get_settings()
    storage = SupabaseStorage(settings)
    result = Result()
    if not settings.database_configured or not storage.configured:
        raise SystemExit("DATABASE_URL and private Supabase Storage are required.")
    try:
        async with session_scope() as session:
            rows = (
                await session.execute(
                    select(GeneratedImage).where(
                        GeneratedImage.image_base64.is_not(None),
                        GeneratedImage.status == "completed",
                    )
                )
            ).scalars().all()
            for row in rows:
                result.scanned += 1
                existing = (
                    await session.execute(
                        text("select status from public.image_backfill where image_id = :id"),
                        {"id": row.id},
                    )
                ).scalar_one_or_none()
                if verify and existing == "verified":
                    result.verified += 1
                    continue
                if not apply and not verify:
                    print(f"dry-run image={row.id} user={row.user_id} bytes={len(row.image_base64 or '')}")
                    continue
                if existing in ("verified", "skipped"):
                    result.skipped += 1
                    continue
                try:
                    raw = base64.b64decode(row.image_base64 or "", validate=True)
                    mime = sniff_image(raw)
                    digest = hashlib.sha256(raw).hexdigest()
                    path = f"{row.user_id}/{row.id}.jpg"
                    if verify:
                        downloaded = await storage.download(row.user_id, path)
                        if downloaded is None or hashlib.sha256(downloaded).hexdigest() != digest:
                            raise RuntimeError("stored object does not match expected hash")
                        await session.execute(
                            text(
                                "update public.image_backfill set status='verified', updated_at=now() "
                                "where image_id=:id"
                            ),
                            {"id": row.id},
                        )
                        result.verified += 1
                    else:
                        stored = await storage.upload_if_absent(row.user_id, path, raw, mime)
                        downloaded = await storage.download(row.user_id, stored)
                        if downloaded != raw:
                            raise RuntimeError("upload verification failed")
                        await session.execute(
                            text(
                                "insert into public.image_backfill "
                                "(image_id,status,storage_path,sha256,bytes,attempts,updated_at) "
                                "values (:id,'verified',:path,:sha,:bytes,1,now()) "
                                "on conflict (image_id) do update set status='verified', "
                                "storage_path=excluded.storage_path, sha256=excluded.sha256, "
                                "bytes=excluded.bytes, error=null, updated_at=now()"
                            ),
                            {"id": row.id, "path": stored, "sha": digest, "bytes": len(raw)},
                        )
                        await session.execute(
                            text(
                                "update public.generated_images set storage_path=:path, "
                                "storage_sha256=:sha, storage_bytes=:bytes where id=:id"
                            ),
                            {"path": stored, "sha": digest, "bytes": len(raw), "id": row.id},
                        )
                        result.copied += 1
                    await session.commit()
                except Exception as exc:  # noqa: BLE001 - record and continue
                    await session.rollback()
                    result.failed += 1
                    await session.execute(
                        text(
                            "insert into public.image_backfill "
                            "(image_id,status,error,attempts,updated_at) "
                            "values (:id,'failed',:error,1,now()) "
                            "on conflict (image_id) do update set status='failed', "
                            "error=excluded.error, attempts=image_backfill.attempts+1, updated_at=now()"
                        ),
                        {"id": row.id, "error": str(exc)[:400]},
                    )
                    await session.commit()
                    print(f"failed image={row.id}: {exc}", file=sys.stderr)
    finally:
        await storage.aclose()
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="copy and verify objects")
    parser.add_argument("--verify", action="store_true", help="verify copied objects only")
    parser.add_argument("--dry-run", action="store_true", help="list rows without changes")
    args = parser.parse_args()
    mode_apply = args.apply and not args.dry_run
    result = asyncio.run(run(apply=mode_apply, verify=args.verify))
    print(result)
    if result.failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
