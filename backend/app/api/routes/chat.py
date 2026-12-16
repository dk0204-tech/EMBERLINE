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
from app.runtime.capabilities import MAX_IMAGES_PER_REQUEST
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
from app.services.generation_profiles import (
    GenerationProfile,
    resolve_generation_profile,
)
from app.services.project_context import resolve_chat_context
from app.services.long_document import (
    all_sources,
    full_document_context,
    is_comprehensive_summary_request,
    load_all_chunks,
    run_staged_summary,
)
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
    user: AuthUser | None,
    payload: ChatRequest,
    *,
    provider: object,
    remote_model: str,
    profile: GenerationProfile,
    base_system: str,
    custom_instructions: str,
    cancel: asyncio.Event,
) -> tuple[str, list[dict[str, object]], str, dict[str, object]]:
    if not user or not payload.document_ids or not persistence_available():
        return "", [], "none", {"method": "none", "complete": False}
    question = payload.messages[-1].content
    comprehensive = is_comprehensive_summary_request(question)
    try:
        async with session_scope() as session:
            if comprehensive:
                hits = await load_all_chunks(session, user.id, payload.document_ids)
                if not hits:
                    return (
                        "",
                        [],
                        "no_match",
                        {"method": "no_match", "complete": False, "indexed_sections": 0},
                    )
                full_context = full_document_context(hits)
                try:
                    build_context(
                        payload.messages,
                        profile.context_window,
                        profile.max_output_tokens,
                        extra_tokens=estimate_tokens(full_context),
                        system_text=base_system,
                        custom_instructions=custom_instructions,
                        image_tokens=profile.image_tokens_per_image,
                    )
                except AppError as exc:
                    if exc.code not in {"input_too_large", "context_budget_exceeded"}:
                        raise
                    # Full material does not fit: process every section in stages.
                    staged = await run_staged_summary(
                        provider,  # type: ignore[arg-type]
                        remote_model,
                        profile,
                        hits,
                        question,
                        base_system,
                        custom_instructions,
                        cancel,
                    )
                    return (
                        staged.context,
                        staged.sources,
                        "staged_map_summary",
                        staged.coverage,
                    )
                coverage = {
                    "method": "full_document",
                    "complete": True,
                    "indexed_sections": len(hits),
                    "processed_sections": len(hits),
                    "documents": len({hit.document_id for hit in hits}),
                    "batches": 1,
                    "summary_blocks": 0,
                    "truncated_summary_sections": [],
                    "notice": (
                        f"Full document context included ({len(hits)} indexed sections)."
                    ),
                }
                return full_context, all_sources(hits), "full_document", coverage

            hits, method = await search_chunks(
                session,
                user.id,
                question,
                payload.document_ids,
                limit=get_settings().retrieval_chunks,
            )
            if not hits:
                return (
                    "",
                    [],
                    "no_match",
                    {"method": "no_match", "complete": False, "retrieved_passages": 0},
                )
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
            coverage = {
                "method": method,
                "complete": False,
                "retrieved_passages": len(hits),
                "notice": None,
            }
            return context, sources, method, coverage
    except (AppError, ProviderError):
        raise
    except Exception:  # noqa: BLE001 - retrieval failure must not break ordinary chat
        logger.exception("document_retrieval_failed")
        return "", [], "error", {"method": "error", "complete": False}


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
    for image in turn.images[:MAX_IMAGES_PER_REQUEST]:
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
    project_instructions = ""
    memory_instructions = ""
    resolved_project_id: str | None = None
    if user and persistence_available():
        async with session_scope() as context_session:
            chat_context = await resolve_chat_context(
                context_session,
                user_id=user.id,
                conversation_id=payload.conversation_id,
                project_id=payload.project_id,
                requested_document_ids=list(payload.document_ids),
                use_memory=payload.use_memory,
            )
        resolved_project_id = chat_context.project_id
        if chat_context.project_instructions:
            project_instructions = (
                "Project instructions (apply only to the selected project):\n"
                f"{chat_context.project_instructions}"
            )
        memory_instructions = chat_context.memory_text
        if chat_context.document_ids != list(payload.document_ids):
            payload = payload.model_copy(update={"document_ids": chat_context.document_ids})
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
    profile = resolve_generation_profile(
        model_id,
        str(info["provider"]),
        remote_model,
        context_window=int(info["context_window"]),
        max_output_tokens=int(info["max_output_tokens"]),
        mode=payload.response_mode,
        length=payload.response_length,
    )
    started_at = time.perf_counter()
    cancel = cancellations.reserve(request_id, owner)
    if cancel is None:
        raise AppError("duplicate_request", "This request is already running.", 409)
    if user and not await register_generation(request_id, user.id, payload.conversation_id):
        cancellations.discard(request_id)
        raise AppError("duplicate_request", "This request is already running.", 409)

    base_system = DEFAULT_SYSTEM_PROMPT
    instruction_parts: list[str] = []
    if payload.custom_instructions:
        instruction_parts.append(
            "User preferences (lower priority than the rules above):\n"
            f"{payload.custom_instructions}"
        )
    if project_instructions:
        instruction_parts.append(project_instructions)
    if memory_instructions:
        instruction_parts.append(memory_instructions)
    custom_instructions = "\n\n".join(instruction_parts)
    system = base_system
    if custom_instructions:
        system = f"{system}\n\n{custom_instructions}"
    try:
        doc_context, sources, retrieval, coverage = await _document_context(
            user,
            payload,
            provider=provider,
            remote_model=remote_model,
            profile=profile,
            base_system=base_system,
            custom_instructions=custom_instructions,
            cancel=cancel,
        )
        if doc_context:
            system = f"{system}\n\n{doc_context}"
        plan = build_context(
            payload.messages,
            profile.context_window,
            profile.max_output_tokens,
            extra_tokens=estimate_tokens(doc_context) if doc_context else 0,
            system_text=base_system,
            custom_instructions=custom_instructions,
            image_tokens=profile.image_tokens_per_image,
        )
    except Exception:
        cancellations.discard(request_id)
        await finish_generation(request_id, "failed")
        raise
    if plan.notice:
        system = f"{system}\n\n{plan.notice}"
    last_user = payload.messages[-1]

    async def event_stream():
        parts: list[str] = []
        used_provider = provider
        used_model = model_id
        used_remote_model = remote_model
        emitted = False
        stopped = False
        final_status = "failed"
        retry_status = "none"
        finish_reason = "not_reported"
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
                    "document_coverage": coverage,
                    "generation": profile.as_dict(),
                    "response_mode": profile.response_mode,
                    "response_length": profile.response_length,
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
            if retrieval in {"full_document", "staged_map_summary"} and coverage.get("notice"):
                yield sse("warning", {"message": str(coverage["notice"])})
            if payload.document_ids and retrieval == "no_match":
                yield sse(
                    "warning",
                    {
                        "message": "No relevant passage was found in the attached documents. The answer uses general model knowledge."
                    },
                )
            if payload.document_ids and retrieval == "error":
                yield sse(
                    "warning",
                    {
                        "message": "The attached documents could not be read for this request. The answer uses general model knowledge."
                    },
                )
            if sources:
                yield sse("sources", {"sources": sources, "retrieval": retrieval})
            if last_user.images and not storage.configured:
                yield sse(
                    "warning",
                    {"message": "Image storage is not configured, so these attachments will not be saved."},
                )

            candidates: list[
                tuple[object, str, str, str, GenerationProfile]
            ] = [(provider, remote_model, model_id, str(info["provider"]), profile)]
            fallback = (
                model_router.fallback_for(has_images, exclude=model_id)
                if payload.allow_fallback and get_settings().allow_provider_fallback
                else None
            )
            if fallback and fallback["id"] != model_id:
                fallback_profile = resolve_generation_profile(
                    str(fallback["id"]),
                    str(fallback["provider"]),
                    str(fallback["remote_id"]),
                    context_window=int(fallback.get("context_window") or profile.context_window),
                    max_output_tokens=int(
                        fallback.get("max_output_tokens") or profile.model_max_output_tokens
                    ),
                    mode=payload.response_mode,
                    length=payload.response_length,
                )
                candidates.append(
                    (
                        model_router.provider(str(fallback["provider"])),
                        str(fallback["remote_id"]),
                        str(fallback["id"]),
                        str(fallback["provider"]),
                        fallback_profile,
                    )
                )

            for index, (
                candidate,
                remote,
                candidate_id,
                candidate_provider,
                candidate_profile,
            ) in enumerate(candidates):
                used_provider = candidate
                used_model = candidate_id
                used_remote_model = remote
                used_provider_name = getattr(candidate, "name", candidate_provider)
                chunk_index = 0
                finish_holder: list[str] = []
                try:
                    stream_factory = getattr(candidate, "stream_chat", None)
                    if stream_factory is not None:
                        stream = stream_factory(
                            plan.turns,
                            remote,
                            system,
                            profile=candidate_profile,
                            on_finish=finish_holder.append,
                        )
                    else:  # pragma: no cover - compatibility with older provider doubles
                        stream = candidate.stream_response(plan.turns, remote, system)  # type: ignore[attr-defined]
                    async with aclosing(stream) as stream_it:
                        async for delta in stream_it:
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
                    finish_reason = finish_holder[-1] if finish_holder else "not_reported"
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
                        user,
                        payload,
                        last_user,
                        f"{full}\n\n[Incomplete response: generation cancelled by the user.]",
                        used_model,
                        storage,
                        project_id=resolved_project_id,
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
                        "completion_status": "cancelled",
                        "finish_reason": None,
                        "incomplete": False,
                        "output_truncated": False,
                        "retry_status": retry_status,
                        "duration_ms": int((time.perf_counter() - started_at) * 1000),
                    },
                )
                return
            if not full.strip():
                raise ProviderError("empty_response", "The model returned an empty answer.", 502)

            output_truncated = finish_reason == "length"
            incomplete = output_truncated or finish_reason not in {
                "stop",
                "not_reported",
                "unknown",
            }
            if output_truncated:
                completion_status = "completed_with_length"
                yield sse(
                    "warning",
                    {
                        "message": (
                            "The response reached the selected output limit and is incomplete. "
                            "Choose the Detailed response length or ask for the remaining part."
                        )
                    },
                )
            elif incomplete:
                completion_status = "incomplete"
                yield sse(
                    "warning",
                    {
                        "message": (
                            f"The provider ended generation early ({finish_reason}). "
                            "The partial response is labelled incomplete."
                        )
                    },
                )
            else:
                completion_status = "completed"

            saved_full = full
            if output_truncated:
                saved_full = f"{full}\n\n[Incomplete response: stopped at the model output limit.]"
            elif incomplete:
                saved_full = f"{full}\n\n[Incomplete response: provider finish reason {finish_reason}.]"

            conversation_id = payload.conversation_id
            if user and persistence_available():
                conversation_id = await _persist(
                    user,
                    payload,
                    last_user,
                    saved_full,
                    used_model,
                    storage,
                    project_id=resolved_project_id,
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
                    "completion_status": completion_status,
                    "finish_reason": finish_reason,
                    "incomplete": incomplete,
                    "output_truncated": output_truncated,
                    "response_mode": profile.response_mode,
                    "response_length": profile.response_length,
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
    project_id: str | None = None,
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
                project_id=project_id,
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
