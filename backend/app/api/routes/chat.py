from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import time
import uuid
from contextlib import aclosing

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_router, get_storage
from app.auth.deps import AuthUser, user_optional, user_required
from app.core.config import get_settings
from app.core.errors import AppError, ProviderError
from app.core.image_validation import inspect_image
from app.core.rate_limit import enforce_rate
from app.database.models import UsageRecord
from app.database.session import persistence_available, session_scope
from app.providers.base import ChatTurn
from app.providers.router import ModelRouter
from app.runtime.adapters import prepare_chat
from app.runtime.contracts import error_category_for
from app.schemas.chat import ChatRequest, StopRequest
from app.services.chat import (
    DEFAULT_SYSTEM_PROMPT,
    cancel_generation,
    cancellations,
    finish_generation,
    is_cancelled,
    new_request_id,
    register_generation,
    sse,
)
from app.services.context import build_context, estimate_tokens
from app.services.conversations import save_turn
from app.services.document_index import build_document_context, search_chunks
from app.storage.supabase import SupabaseStorage

logger = logging.getLogger("emberline.chat")
router = APIRouter(tags=["chat"])

# Only transient provider failures may use the explicit opt-in fallback.
# Auth failures, capability mismatches, bad requests and internal errors never
# switch to a different provider (and never trigger an unexpected paid call).
_TRANSIENT_FALLBACK_CODES = {
    "provider_timeout",
    "hf_timeout",
    "provider_rate_limited",
    "provider_unavailable",
    "hf_stream_interrupted",
}


async def _document_context(
    user: AuthUser | None, payload: ChatRequest
) -> tuple[str, list[dict[str, object]], str]:
    if not user or not payload.document_ids or not persistence_available():
        return "", [], "none"
    question = payload.messages[-1].content
    try:
        async with session_scope() as session:
            hits, method = await search_chunks(
                session,
                user.id,
                question,
                payload.document_ids,
                limit=get_settings().retrieval_chunks,
            )
            if not hits:
                return "", [], "no_match"
            context = build_document_context(hits, method)
            sources = [
                {
                    "document_id": hit.document_id,
                    "filename": hit.filename,
                    "page": hit.page,
                    "score": round(hit.score, 3),
                }
                for hit in hits
            ]
            return context, sources, method
    except Exception:  # noqa: BLE001 - retrieval must not break chat
        logger.exception("document_retrieval_failed")
        return "", [], "error"


async def _record_usage(user_id: str | None, provider: str, model: str) -> None:
    if not user_id or not persistence_available():
        return
    try:
        async with session_scope() as session:
            session.add(UsageRecord(user_id=user_id, kind="chat", provider=provider, model=model))
            await session.commit()
    except Exception:  # noqa: BLE001
        logger.exception("chat_usage_record_failed")


async def _store_attachments(
    user: AuthUser, turn: ChatTurn, storage: SupabaseStorage
) -> list[dict[str, object]]:
    saved: list[dict[str, object]] = []
    if not storage.configured:
        return saved
    for image in turn.images[:4]:
        try:
            raw = base64.b64decode(image.data, validate=True)
            mime, _, _ = inspect_image(raw)
            suffix = {"image/png": "png", "image/webp": "webp", "image/gif": "gif"}.get(mime, "jpg")
            path = f"{user.id}/chat/{uuid.uuid4()}.{suffix}"
            stored = await storage.upload(user.id, path, raw, mime)
            saved.append({"mime": mime, "path": stored})
        except (binascii.Error, AppError, ValueError):
            logger.warning("chat_attachment_store_failed")
    return saved


@router.post("/api/v1/chat/stream")
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    user: AuthUser | None = Depends(user_optional),
    model_router: ModelRouter = Depends(get_router),
    storage: SupabaseStorage = Depends(get_storage),
):
    await enforce_rate(request, user.id if user else None, "chat")
    has_images = any(turn.images for turn in payload.messages)
    request_id = payload.request_id or new_request_id()
    owner = user.id if user else None
    prepared = prepare_chat(
        model_router,
        request_id=request_id,
        model_id=payload.model,
        messages=payload.messages,
        document_ids=list(payload.document_ids),
        user_id=owner,
        allow_fallback=payload.allow_fallback,
    )
    info = prepared.info
    model_id = str(info["id"])
    provider = model_router.provider(str(info["provider"]))
    remote_model = str(info["remote_id"])
    diagnostics = prepared.diagnostics
    started_at = time.perf_counter()
    cancel = cancellations.reserve(request_id, owner)
    if cancel is None:
        raise AppError("duplicate_request", "This request is already running.", 409)
    if user and not await register_generation(request_id, user.id, payload.conversation_id):
        cancellations.discard(request_id)
        raise AppError("duplicate_request", "This request is already running.", 409)

    system = DEFAULT_SYSTEM_PROMPT
    if payload.custom_instructions:
        system = (
            f"{system}\n\nUser preferences (lower priority than the rules above):\n"
            f"{payload.custom_instructions}"
        )
    doc_context, sources, retrieval = await _document_context(user, payload)
    if doc_context:
        system = f"{system}\n\n{doc_context}"

    plan = build_context(
        payload.messages,
        int(info["context_window"]),
        int(info["max_output_tokens"]),
        extra_tokens=estimate_tokens(doc_context) if doc_context else 0,
    )
    if plan.notice:
        system = f"{system}\n\n{plan.notice}"
    last_user = plan.turns[-1] if plan.turns else payload.messages[-1]

    async def event_stream():
        parts: list[str] = []
        used_provider = provider
        used_model = model_id
        used_remote_model = remote_model
        emitted = False
        stopped = False
        final_status = "failed"
        retry_status = "none"
        used_provider_name = provider.name
        try:
            yield sse(
                "meta",
                {
                    "request_id": request_id,
                    "model": model_id,
                    "provider": provider.name,
                    "vision": has_images,
                    "context": plan.metadata,
                    "retrieval": retrieval,
                    "identity": model_id,
                    "provider_model": remote_model,
                    "task": diagnostics.task,
                    "input_modalities": list(diagnostics.input_modalities),
                    "output_modality": diagnostics.output_modality,
                    "resolution_source": diagnostics.resolution_source,
                    "plan": list(prepared.plan),
                },
            )
            if plan.notice:
                yield sse("warning", {"message": plan.notice})
            if payload.document_ids and retrieval == "no_match":
                yield sse(
                    "warning",
                    {
                        "message": "No relevant passage was found in the attached documents. The answer uses general model knowledge."
                    },
                )
            if sources:
                yield sse("sources", {"sources": sources, "retrieval": retrieval})
            if last_user.images and not storage.configured:
                yield sse(
                    "warning",
                    {"message": "Image storage is not configured, so these attachments will not be saved."},
                )

            candidates: list[tuple[object, str, str, str]] = [
                (provider, remote_model, model_id, str(info["provider"]))
            ]
            fallback = (
                model_router.fallback_for(has_images, exclude=model_id)
                if payload.allow_fallback and get_settings().allow_provider_fallback
                else None
            )
            if fallback and fallback["id"] != model_id:
                candidates.append(
                    (
                        model_router.provider(str(fallback["provider"])),
                        str(fallback["remote_id"]),
                        str(fallback["id"]),
                        str(fallback["provider"]),
                    )
                )

            for index, (candidate, remote, candidate_id, candidate_provider) in enumerate(candidates):
                used_provider = candidate
                used_model = candidate_id
                used_remote_model = remote
                used_provider_name = getattr(candidate, "name", candidate_provider)
                chunk_index = 0
                try:
                    async with aclosing(
                        candidate.stream_response(plan.turns, remote, system)  # type: ignore[attr-defined]
                    ) as stream:
                        async for delta in stream:
                            if cancel.is_set():
                                stopped = True
                                break
                            chunk_index += 1
                            if chunk_index % 12 == 0:
                                if await request.is_disconnected():
                                    stopped = True
                                    break
                                if await is_cancelled(request_id):
                                    stopped = True
                                    break
                            emitted = True
                            parts.append(delta)
                            yield sse("delta", {"text": delta})
                    break
                except ProviderError as exc:
                    if (
                        emitted
                        or index == len(candidates) - 1
                        or exc.code not in _TRANSIENT_FALLBACK_CODES
                    ):
                        raise
                    retry_status = "attempted"
                    yield sse(
                        "warning",
                        {
                            "message": (
                                f"{candidate_provider} did not respond ({exc.code}). "
                                f"Trying {candidates[index + 1][3]}."
                            )
                        },
                    )
                    yield sse(
                        "provider",
                        {
                            "provider": candidates[index + 1][3],
                            "model": candidates[index + 1][2],
                        },
                    )

            full = "".join(parts)
            if stopped:
                conversation_id = payload.conversation_id
                if user and full.strip() and persistence_available():
                    conversation_id = await _persist(
                        user, payload, last_user, full, used_model, storage
                    )
                final_status = "cancelled"
                yield sse(
                    "done",
                    {
                        "text": full,
                        "stopped": True,
                        "conversation_id": conversation_id,
                        "model": used_model,
                        "provider": used_provider_name,
                        "provider_model": used_remote_model,
                        "identity": used_model,
                        "cancellation_status": "client_requested",
                        "retry_status": retry_status,
                        "duration_ms": int((time.perf_counter() - started_at) * 1000),
                    },
                )
                return
            if not full.strip():
                raise ProviderError("empty_response", "The model returned an empty answer.", 502)

            conversation_id = payload.conversation_id
            if user and persistence_available():
                conversation_id = await _persist(
                    user, payload, last_user, full, used_model, storage
                )
                if conversation_id is None:
                    yield sse(
                        "warning",
                        {"message": "The answer could not be saved to your account."},
                    )
            await _record_usage(
                user.id if user else None,
                getattr(used_provider, "name", str(info["provider"])),
                used_model,
            )
            final_status = "completed"
            yield sse(
                "done",
                {
                    "text": full,
                    "conversation_id": conversation_id,
                    "model": used_model,
                    "provider": used_provider_name,
                    "provider_model": used_remote_model,
                    "identity": used_model,
                    "task": diagnostics.task,
                    "input_modalities": list(diagnostics.input_modalities),
                    "output_modality": diagnostics.output_modality,
                    "resolution_source": diagnostics.resolution_source,
                    "retry_status": retry_status,
                    "cancellation_status": "none",
                    "duration_ms": int((time.perf_counter() - started_at) * 1000),
                },
            )
        except (ProviderError, AppError) as exc:
            category = error_category_for(exc.code).value
            yield sse(
                "error",
                {"code": exc.code, "message": exc.message, "category": category},
            )
        except asyncio.CancelledError:
            logger.info("client_disconnected request=%s", request_id)
            raise
        except Exception:  # noqa: BLE001
            logger.exception("chat_stream_failed request=%s", request_id)
            yield sse(
                "error",
                {
                    "code": "internal_error",
                    "message": "The assistant failed. Please try again.",
                    "category": "internal",
                },
            )
        finally:
            cancellations.discard(request_id)
            await finish_generation(request_id, final_status)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-Request-ID": request_id,
        },
    )


async def _persist(
    user: AuthUser,
    payload: ChatRequest,
    last_user: ChatTurn,
    full: str,
    model_id: str,
    storage: SupabaseStorage,
) -> str | None:
    attachments = await _store_attachments(user, last_user, storage)
    if payload.document_ids:
        attachments = attachments + [
            {"document_id": document_id} for document_id in payload.document_ids
        ]
    try:
        async with session_scope() as session:
            return await save_turn(
                session,
                user.id,
                user.email,
                payload.conversation_id,
                last_user.content,
                full,
                model_id,
                attachments or None,
            )
    except Exception:  # noqa: BLE001
        logger.exception("persistence_failed conversation=%s", payload.conversation_id)
        return None


@router.post("/api/v1/chat/stop")
async def chat_stop(
    payload: StopRequest,
    user: AuthUser = Depends(user_required),
) -> dict[str, bool]:
    local = cancellations.stop(payload.request_id, user.id)
    shared = await cancel_generation(payload.request_id, user.id)
    if not local and not shared:
        raise AppError("generation_not_found", "This generation is not running.", 404)
    return {"stopped": True}
