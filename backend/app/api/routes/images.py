from __future__ import annotations

import base64
import hashlib
import logging
import re
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_image_provider, get_storage
from app.auth.deps import AuthUser, user_optional, user_required
from app.core.concurrency import acquire_lease, release_lease, start_renewal
from app.core.config import get_settings
from app.core.errors import AppError, ProviderError
from app.core.rate_limit import enforce_rate
from app.database.legacy_image import read_legacy_image_base64
from app.database.models import GeneratedImage, Profile, UsageRecord
from app.database.session import get_session, persistence_available, session_scope
from app.providers.images import ImageProvider
from app.runtime.adapters import ImageGenerationAdapter
from app.schemas.documents import (
    ImageGenerateRequest,
    ImageGenerateResponse,
    ImageHistoryResponse,
)
from app.storage.supabase import SupabaseStorage

logger = logging.getLogger("emberline.images")
router = APIRouter(prefix="/api/v1/images", tags=["images"])

KEY_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{8,120}$")
STALE_PENDING_SECONDS = 600
_guest_inflight: dict[str, tuple[float, str]] = {}


def _response(
    *,
    image_id: str,
    prompt: str,
    mime: str,
    width: int,
    height: int,
    model: str,
    provider: str,
    status: str,
    created: str,
    url: str | None = None,
    data: bytes | None = None,
    legacy_base64: str | None = None,
) -> ImageGenerateResponse:
    encoded = legacy_base64 or (
        base64.b64encode(data).decode("ascii") if data else None
    )
    return ImageGenerateResponse(
        id=image_id,
        prompt=prompt,
        image_base64=encoded,
        image_url=url,
        stored=bool(url),
        mime=mime,
        width=width,
        height=height,
        model=model,
        provider=provider,
        status=status,
        created_at=created,
    )


def fingerprint(prompt: str, aspect_ratio: str) -> str:
    return hashlib.sha256(f"{prompt}\n{aspect_ratio}".encode("utf-8")).hexdigest()


def guest_identity(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    return hashlib.sha256(f"img:{host}".encode("utf-8")).hexdigest()[:24]


async def _existing_response(
    row: GeneratedImage, user: AuthUser, storage: SupabaseStorage
) -> ImageGenerateResponse:
    if row.status in ("pending", "processing"):
        created = row.created_at
        age = (datetime.now(timezone.utc) - created).total_seconds() if created else 0
        if age < STALE_PENDING_SECONDS:
            raise AppError("generation_in_progress", "This generation is already running.", 409)
        async with session_scope() as session:
            stale = await session.get(GeneratedImage, row.id)
            if stale is not None:
                stale.status = "failed"
                stale.error = "stale_reservation"
                await session.commit()
        raise AppError(
            "generation_failed_before",
            "The earlier request did not finish. Try again with the same key.",
            409,
        )
    if row.status == "completed":
        if row.storage_path:
            url = await storage.signed_url(user.id, row.storage_path)
            if url:
                return _response(
                    image_id=row.id,
                    prompt=row.prompt,
                    mime=row.mime,
                    width=row.width,
                    height=row.height,
                    model=row.model,
                    provider=row.provider,
                    status=row.status,
                    created=row.created_at.isoformat(),
                    url=url,
                )
        # Transitional fallback: serve the legacy payload while the staged
        # column still exists; returns None once migration 0004 drops it.
        async with session_scope() as session:
            legacy = await read_legacy_image_base64(session, row.id)
        if legacy:
            return _response(
                image_id=row.id,
                prompt=row.prompt,
                mime=row.mime,
                width=row.width,
                height=row.height,
                model=row.model,
                provider=row.provider,
                status=row.status,
                created=row.created_at.isoformat(),
                legacy_base64=legacy,
            )
    raise AppError(
        "generation_failed_before",
        "The earlier request with this key did not complete. Use a new key.",
        409,
    )


async def _reserve(
    image_id: str,
    user: AuthUser,
    payload: ImageGenerateRequest,
    idempotency_key: str | None,
    digest: str,
) -> GeneratedImage:
    async with session_scope() as session:
        if await session.get(Profile, user.id) is None:
            session.add(Profile(id=user.id, email=user.email))
            await session.flush()
        row = GeneratedImage(
            id=image_id,
            user_id=user.id,
            prompt=payload.prompt,
            model=get_settings().cloudflare_image_model,
            provider="cloudflare",
            status="pending",
            idempotency_key=idempotency_key,
            request_fingerprint=digest,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row


async def _load_existing(user_id: str, key: str) -> GeneratedImage | None:
    async with session_scope() as session:
        return (
            await session.execute(
                select(GeneratedImage).where(
                    GeneratedImage.user_id == user_id,
                    GeneratedImage.idempotency_key == key,
                )
            )
        ).scalar_one_or_none()


async def _mark_failed(image_id: str | None, message: str) -> None:
    if not image_id or not persistence_available():
        return
    try:
        async with session_scope() as session:
            row = await session.get(GeneratedImage, image_id)
            if row is not None:
                row.status = "failed"
                row.error = message[:400]
                row.completed_at = datetime.now(timezone.utc)
                await session.commit()
    except Exception:  # noqa: BLE001 - never mask the provider error
        logger.exception("image_failure_record_failed")


async def _record_usage(user_id: str, model: str) -> None:
    if not persistence_available():
        return
    try:
        async with session_scope() as session:
            session.add(
                UsageRecord(user_id=user_id, kind="image", provider="cloudflare", model=model)
            )
            await session.commit()
    except Exception:  # noqa: BLE001
        logger.exception("image_usage_record_failed")


@router.post("/generate", response_model=ImageGenerateResponse)
async def generate_image(
    payload: ImageGenerateRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: AuthUser | None = Depends(user_optional),
    provider: ImageProvider = Depends(get_image_provider),
    storage: SupabaseStorage = Depends(get_storage),
) -> ImageGenerateResponse:
    await enforce_rate(request, user.id if user else None, "images")
    if idempotency_key and not KEY_PATTERN.match(idempotency_key):
        raise AppError("invalid_idempotency_key", "The Idempotency-Key header is not valid.")
    digest = fingerprint(payload.prompt, payload.aspect_ratio)
    can_persist = bool(user and persistence_available())
    guest_ip = guest_identity(request)
    guest_key = f"{guest_ip}:{idempotency_key}" if idempotency_key else None

    if guest_key:
        now = time.monotonic()
        previous = _guest_inflight.get(guest_key)
        if previous and now - previous[0] < STALE_PENDING_SECONDS:
            raise AppError("generation_in_progress", "This generation is already running.", 409)
        _guest_inflight[guest_key] = (now, "running")

    if user and can_persist and idempotency_key:
        existing = await _load_existing(user.id, idempotency_key)
        if existing is not None:
            if existing.request_fingerprint and existing.request_fingerprint != digest:
                raise AppError(
                    "idempotency_key_reused",
                    "This idempotency key was already used for a different prompt.",
                    409,
                )
            return await _existing_response(existing, user, storage)

    settings = get_settings()
    leases: list[str] = []
    renewals = []
    slot_user = f"images:user:{user.id}" if user else None
    try:
        if slot_user:
            lease = await acquire_lease(
                slot_user, settings.max_concurrent_generations_per_user, user.id, settings.image_lease_seconds
            )
            if lease is None:
                raise AppError(
                    "too_many_generations",
                    "You already have the maximum number of image generations running.",
                    429,
                )
            leases.append(lease)
        else:
            global_lease = await acquire_lease(
                "images:global", settings.global_concurrent_generations, None, settings.image_lease_seconds
            )
            if global_lease is None:
                raise AppError("too_many_generations", "Image generation is busy. Try again.", 429)
            leases.append(global_lease)
            ip_lease = await acquire_lease(
                f"images:guest:{guest_ip}",
                settings.guest_concurrent_generations_per_ip,
                None,
                settings.image_lease_seconds,
            )
            if ip_lease is None:
                raise AppError("too_many_generations", "Image generation is busy. Try again.", 429)
            leases.append(ip_lease)
        for lease in leases:
            renewals.append(await start_renewal(lease, settings.image_lease_seconds))
    except Exception:
        for lease in leases:
            await release_lease(lease)
        if guest_key:
            _guest_inflight.pop(guest_key, None)
        raise

    image_id = str(uuid.uuid4())
    created = datetime.now(timezone.utc).isoformat()
    record_id: str | None = None
    stored_path: str | None = None
    signed: str | None = None

    try:
        if can_persist and user:
            try:
                await _reserve(image_id, user, payload, idempotency_key, digest)
                record_id = image_id
            except IntegrityError:
                existing = await _load_existing(user.id, idempotency_key or "")
                if existing is None:
                    raise AppError(
                        "generation_reservation_failed",
                        "The generation could not be reserved. Try again.",
                        503,
                    ) from None
                return await _existing_response(existing, user, storage)

        # Route through the unified runtime adapter: it enforces explicit
        # user initiation and keeps Cloudflare's provider implementation intact.
        image, _runtime = await ImageGenerationAdapter(provider).generate(
            payload.prompt, payload.aspect_ratio, user_initiated=True
        )

        if record_id and user and storage.configured:
            suffix = {"image/png": "png", "image/webp": "webp"}.get(image.mime, "jpg")
            path = f"{user.id}/{image_id}.{suffix}"
            try:
                stored_path = await storage.upload(user.id, path, image.data, image.mime)
                signed = await storage.signed_url(user.id, stored_path)
            except AppError as exc:
                logger.warning("image_storage_failed code=%s", exc.code)
                stored_path = None
                signed = None

        if record_id and user:
            async with session_scope() as session:
                row = await session.get(GeneratedImage, record_id)
                if row is not None:
                    row.mime = image.mime
                    row.width = image.width
                    row.height = image.height
                    row.completed_at = datetime.now(timezone.utc)
                    if stored_path:
                        row.status = "completed"
                        row.storage_path = stored_path
                        row.error = None
                    else:
                        # Keep a truthful record for retry, but no gallery entry.
                        row.status = "failed"
                        row.error = "storage_unavailable"
                    await session.commit()
            record_id = None

        if user:
            await _record_usage(user.id, image.model)

        return _response(
            image_id=image_id,
            prompt=payload.prompt,
            mime=image.mime,
            width=image.width,
            height=image.height,
            model=image.model,
            provider="cloudflare",
            status="completed",
            created=created,
            url=signed,
            data=None if signed else image.data,
        )
    except (ProviderError, AppError) as exc:
        await _mark_failed(record_id, exc.message)
        raise
    except Exception:  # noqa: BLE001
        await _mark_failed(record_id, "generation_failed")
        logger.exception("image_generation_failed")
        raise AppError("image_generation_failed", "Image generation failed. Try again.", 502) from None
    finally:
        for task in renewals:
            task.cancel()
        for lease in leases:
            await release_lease(lease)
        if guest_key:
            _guest_inflight.pop(guest_key, None)


@router.get("/history", response_model=ImageHistoryResponse)
async def image_history(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
    storage: SupabaseStorage = Depends(get_storage),
) -> ImageHistoryResponse:
    rows = await session.execute(
        select(GeneratedImage)
        .where(GeneratedImage.user_id == user.id, GeneratedImage.status == "completed")
        .order_by(GeneratedImage.created_at.desc())
        .limit(24)
    )
    # Materialise the rows before any legacy read: reading the staged column
    # may roll this session back once migration 0004 has dropped it, which
    # would expire the ORM instances still waiting to be processed.
    entries = [
        (
            row.id,
            row.prompt,
            row.mime,
            row.width,
            row.height,
            row.model,
            row.provider,
            row.status,
            row.created_at.isoformat(),
            row.storage_path,
        )
        for row in rows.scalars().all()
    ]
    images: list[ImageGenerateResponse] = []
    for image_id, prompt, mime, width, height, model, provider, status, created, storage_path in entries:
        if storage_path:
            url = await storage.signed_url(user.id, storage_path)
            if url:
                images.append(
                    _response(
                        image_id=image_id,
                        prompt=prompt,
                        mime=mime,
                        width=width,
                        height=height,
                        model=model,
                        provider=provider,
                        status=status,
                        created=created,
                        url=url,
                    )
                )
                continue
        # Transitional fallback: serve the legacy payload while the staged
        # column still exists; returns None once migration 0004 drops it.
        legacy = await read_legacy_image_base64(session, image_id)
        if legacy:
            images.append(
                _response(
                    image_id=image_id,
                    prompt=prompt,
                    mime=mime,
                    width=width,
                    height=height,
                    model=model,
                    provider=provider,
                    status=status,
                    created=created,
                    legacy_base64=legacy,
                )
            )
    return ImageHistoryResponse(images=images)


@router.delete("/{image_id}", status_code=204)
async def delete_image(
    image_id: str,
    user: AuthUser = Depends(user_required),
    storage: SupabaseStorage = Depends(get_storage),
) -> None:
    async with session_scope() as session:
        row = await session.get(GeneratedImage, image_id)
        if row is None or row.user_id != user.id:
            raise AppError("image_not_found", "Image not found.", 404)
        if row.storage_path:
            await storage.delete(user.id, row.storage_path)
        await session.delete(row)
        await session.commit()
