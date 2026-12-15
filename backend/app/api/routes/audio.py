"""Audio transcription, speech synthesis, catalogue and voice endpoints.

Audio uploads are validated from their bytes, sent to one explicitly selected
hosted provider, and discarded from process memory after the response. Audio
bytes are never logged, stored, or used as a chat-completions input. A
transcript is only persisted when the signed-in user explicitly asks for it.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import get_audio_router
from app.audio.interfaces import AudioTask, SpeechRequest, TranscriptionRequest
from app.audio.router import AudioRouter
from app.audio.validation import SUPPORTED_FORMATS, inspect_audio, normalise_filename
from app.auth.deps import AuthUser, user_if_present, user_required
from app.core.concurrency import acquire_lease, release_lease, start_renewal
from app.core.config import get_settings
from app.core.errors import AppError, ProviderError
from app.core.rate_limit import enforce_rate
from app.database.models import AudioTranscription, Profile
from app.database.session import persistence_available, session_scope
from app.schemas.audio import (
    SpeechSynthesisRequest,
    TranscriptionListResponse,
    TranscriptionResponse,
    TranscriptionSummary,
    TranscriptSegmentResponse,
)

logger = logging.getLogger("emberline.audio.routes")
router = APIRouter(prefix="/api/v1/audio", tags=["audio"])


def _task(value: str | None) -> AudioTask | None:
    if value is None or value == "":
        return None
    try:
        return AudioTask(value)
    except ValueError as exc:
        raise AppError(
            "invalid_audio_task", "Use task=transcription or task=speech.", 400
        ) from exc


def _guest_scope(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    return hashlib.sha256(host.encode("utf-8")).hexdigest()[:24]


@asynccontextmanager
async def _audio_slot(request: Request, user: AuthUser | None) -> AsyncIterator[None]:
    settings = get_settings()
    leases: list[str] = []
    renewals = []
    try:
        if user:
            lease = await acquire_lease(
                f"audio:user:{user.id}",
                settings.audio_max_concurrent_per_user,
                user.id,
                settings.audio_lease_seconds,
            )
            if lease is None:
                raise AppError(
                    "too_many_audio_requests",
                    "You already have the maximum number of audio requests running.",
                    429,
                )
            leases.append(lease)
        else:
            lease = await acquire_lease(
                f"audio:guest:{_guest_scope(request)}",
                1,
                None,
                settings.audio_lease_seconds,
            )
            if lease is None:
                raise AppError(
                    "too_many_audio_requests", "Audio processing is busy. Try again.", 429
                )
            leases.append(lease)
        global_lease = await acquire_lease(
            "audio:global",
            settings.audio_global_concurrent,
            None,
            settings.audio_lease_seconds,
        )
        if global_lease is None:
            raise AppError("audio_busy", "Audio processing is busy. Try again.", 503)
        leases.append(global_lease)
        for lease in leases:
            renewals.append(await start_renewal(lease, settings.audio_lease_seconds))
        yield
    finally:
        for task in renewals:
            task.cancel()
        for lease in leases:
            await release_lease(lease)


def _iso(value) -> str:
    return value.isoformat() if value is not None else ""


async def _persist_transcript(
    user: AuthUser,
    *,
    text: str,
    model: str,
    provider: str,
    language: str | None,
    duration_ms: int | None,
    size_bytes: int,
) -> str | None:
    if not persistence_available():
        return None
    try:
        async with session_scope() as session:
            if await session.get(Profile, user.id) is None:
                session.add(Profile(id=user.id, email=user.email))
                await session.flush()
            row = AudioTranscription(
                user_id=user.id,
                transcript=text,
                model=model,
                provider=provider,
                language=language,
                duration_ms=duration_ms,
                size_bytes=size_bytes,
            )
            session.add(row)
            await session.commit()
            return row.id
    except Exception:  # noqa: BLE001 - persistence failure must not lose the transcript
        logger.warning("audio_transcript_persist_failed")
        return None


def _history_user(user: AuthUser | None) -> AuthUser | None:
    if user is not None:
        return user
    if get_settings().supabase_configured:
        raise AppError(
            "auth_required", "Sign in to view stored transcripts.", 401
        )
    return None


@router.get("/models")
async def audio_models(
    request: Request,
    task: str | None = Query(default=None, max_length=24),
    preference: str = Query(default="balanced", max_length=24),
    cost: str = Query(default="balanced", max_length=24),
    user: AuthUser | None = Depends(user_if_present),
    audio: AudioRouter = Depends(get_audio_router),
) -> dict[str, object]:
    await enforce_rate(request, user.id if user else None, "hub")
    selected = _task(task)
    payload = audio.public_payload(selected)
    payload["recommendations"] = [
        item.as_dict()
        for item in audio.recommendations(
            selected, execution_preference=preference, cost_preference=cost
        )
    ] if selected else []
    payload["preference"] = {"execution": preference, "cost": cost}
    return payload


@router.get("/voices")
async def audio_voices(
    request: Request,
    model: str = Query(min_length=1, max_length=200),
    refresh: bool = False,
    user: AuthUser | None = Depends(user_if_present),
    audio: AudioRouter = Depends(get_audio_router),
) -> dict[str, object]:
    await enforce_rate(request, user.id if user else None, "hub")
    voices = await audio.voices(model, refresh=refresh)
    return {"model": model, "voices": [voice.as_dict() for voice in voices]}


@router.post("/transcriptions", response_model=TranscriptionResponse)
async def create_transcription(
    request: Request,
    file: UploadFile = File(...),
    model: str | None = Form(default=None, max_length=200),
    language: str | None = Form(default=None, max_length=16),
    prompt: str | None = Form(default=None, max_length=1000),
    persist: bool = Form(default=False),
    user: AuthUser | None = Depends(user_if_present),
    audio: AudioRouter = Depends(get_audio_router),
) -> TranscriptionResponse:
    await enforce_rate(request, user.id if user else None, "audio")
    settings = get_settings()
    max_bytes = max(1, settings.audio_max_upload_mb) * 1024 * 1024
    try:
        data = await file.read(max_bytes + 1)
    finally:
        # Close the framework-managed upload file (and its SpooledTemporaryFile
        # if the multipart parser spooled it) on every outcome, including an
        # aborted or rejected upload.
        await file.close()
    if len(data) > max_bytes:
        raise AppError(
            "audio_too_large",
            f"Audio must be {settings.audio_max_upload_mb} MB or smaller.",
            413,
        )
    inspection = inspect_audio(
        data,
        declared_mime=file.content_type,
        filename=file.filename,
        settings=settings,
    )
    if language is not None:
        language = language.strip() or None
        if language and not all(part.isalnum() or part in "-_" for part in language):
            raise AppError("language_invalid", "The language code is not valid.", 422)
    selected_model = (model or settings.audio_default_transcription_model).strip()
    try:
        async with _audio_slot(request, user):
            result = await audio.transcribe(
                TranscriptionRequest(
                    data=data,
                    mime=inspection.mime,
                    filename=normalise_filename(file.filename, inspection.format),
                    model=selected_model,
                    language=language,
                    prompt=prompt,
                    duration_ms=inspection.duration_ms,
                )
            )
    except (ProviderError, AppError):
        raise
    except Exception:  # noqa: BLE001 - never expose internal detail
        logger.warning("audio_transcription_failed")
        raise AppError(
            "audio_transcription_failed", "Transcription failed. Try again.", 502
        ) from None
    finally:
        # ``data`` is a local byte string. Dropping the references here makes
        # the default no-retention behaviour explicit.
        data = b""

    text = result.text.strip()
    if not text:
        raise AppError("empty_transcription", "No speech was detected.", 422)
    if len(text) > 200_000:
        raise AppError("transcription_too_large", "The transcript is too large to return.", 502)
    record_id = None
    if persist and user is not None:
        record_id = await _persist_transcript(
            user,
            text=text,
            model=selected_model or result.model,
            provider=result.provider,
            language=result.language,
            duration_ms=result.duration_ms or inspection.duration_ms,
            size_bytes=inspection.size_bytes,
        )
    return TranscriptionResponse(
        id=record_id,
        persisted=record_id is not None,
        text=text,
        model=selected_model or result.model,
        provider=result.provider,
        language=result.language,
        duration_ms=result.duration_ms or inspection.duration_ms,
        segments=[
            TranscriptSegmentResponse(
                text=segment.text, start_ms=segment.start_ms, end_ms=segment.end_ms
            )
            for segment in result.segments
        ],
    )


@router.get("/transcriptions", response_model=TranscriptionListResponse)
async def list_transcriptions(
    limit: int = Query(default=20, ge=1, le=50),
    user: AuthUser | None = Depends(user_if_present),
) -> TranscriptionListResponse:
    history_user = _history_user(user)
    if history_user is None or not persistence_available():
        return TranscriptionListResponse(persistence_enabled=False, items=[])
    async with session_scope() as session:
        rows = (
            await session.execute(
                select(AudioTranscription)
                .where(AudioTranscription.user_id == history_user.id)
                .order_by(AudioTranscription.created_at.desc())
                .limit(limit)
            )
        ).scalars().all()
    return TranscriptionListResponse(
        persistence_enabled=True,
        items=[
            TranscriptionSummary(
                id=row.id,
                text=row.transcript,
                model=row.model,
                provider=row.provider,
                language=row.language,
                duration_ms=row.duration_ms,
                size_bytes=row.size_bytes,
                created_at=row.created_at,
            )
            for row in rows
        ],
    )


@router.get("/transcriptions/{transcription_id}", response_model=TranscriptionSummary)
async def get_transcription(
    transcription_id: str,
    user: AuthUser = Depends(user_required),
) -> TranscriptionSummary:
    if not persistence_available():
        raise AppError(
            "persistence_not_configured",
            "Transcript history is not configured on the server.",
            503,
        )
    async with session_scope() as session:
        row = await session.get(AudioTranscription, transcription_id)
        if row is None or row.user_id != user.id:
            raise AppError("transcript_not_found", "Transcript not found.", 404)
        return TranscriptionSummary(
            id=row.id,
            text=row.transcript,
            model=row.model,
            provider=row.provider,
            language=row.language,
            duration_ms=row.duration_ms,
            size_bytes=row.size_bytes,
            created_at=row.created_at,
        )


@router.delete("/transcriptions/{transcription_id}", status_code=204)
async def delete_transcription(
    transcription_id: str,
    user: AuthUser = Depends(user_required),
) -> Response:
    if not persistence_available():
        raise AppError(
            "persistence_not_configured",
            "Transcript history is not configured on the server.",
            503,
        )
    async with session_scope() as session:
        row = await session.get(AudioTranscription, transcription_id)
        if row is None or row.user_id != user.id:
            raise AppError("transcript_not_found", "Transcript not found.", 404)
        await session.delete(row)
        await session.commit()
    return Response(status_code=204)


@router.post("/speech")
async def create_speech(
    payload: SpeechSynthesisRequest,
    request: Request,
    user: AuthUser | None = Depends(user_if_present),
    audio: AudioRouter = Depends(get_audio_router),
) -> Response:
    await enforce_rate(request, user.id if user else None, "speech")
    settings = get_settings()
    selected_model = (payload.model or settings.audio_default_speech_model).strip()
    try:
        async with _audio_slot(request, user):
            result = await audio.synthesize(
                SpeechRequest(
                    text=payload.text,
                    model=selected_model,
                    voice=payload.voice,
                    language=payload.language,
                    output_format=payload.output_format,
                    style=payload.style,
                )
            )
    except (ProviderError, AppError):
        raise
    except Exception:  # noqa: BLE001
        logger.warning("audio_speech_failed")
        raise AppError("audio_speech_failed", "Speech generation failed. Try again.", 502) from None
    headers = {
        "Content-Disposition": 'inline; filename="emberline-speech.wav"',
        "Cache-Control": "no-store",
        "X-Audio-Model": selected_model or result.model,
        "X-Audio-Provider": result.provider,
        "X-Content-Type-Options": "nosniff",
    }
    if result.duration_ms is not None:
        headers["X-Audio-Duration-Ms"] = str(result.duration_ms)
    return Response(content=result.data, media_type=result.mime, headers=headers)
