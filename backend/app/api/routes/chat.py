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
from app.providers.embeddings import EmbeddingService
from app.providers.router import ModelRouter
from app.runtime.adapters import prepare_chat
from app.runtime.capabilities import MAX_IMAGES_PER_REQUEST
from app.runtime.contracts import error_category_for
from app.schemas.chat import (
    ChatRequest,
    StopRequest,
    WebContextRequest,
    WebContextResponse,
)
from app.services.product_identity import deterministic_identity_response
from app.services.confidentiality import (
    REFUSAL_MESSAGE,
    assess_disclosure_request,
    redact_secrets,
)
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
from app.services.context import build_context, estimate_tokens, estimate_turn
from app.services.conversations import save_turn
from app.services.document_index import build_document_context, search_chunks
from app.services.retrieval import retrieve
from app.services.generation_profiles import (
    GenerationProfile,
    resolve_generation_profile,
)
from app.services.project_context import resolve_chat_context
from app.services.web_search.service import (
    WebDecision,
    WebResearchService,
    _FAILURE_MESSAGES,
    build_web_system_context,
    resolve_web_decision,
)
from app.services.web_search.types import WebResearchResult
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
    project_id: str | None = None,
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

            settings = get_settings()
            service = EmbeddingService(settings)
            hybrid_ready = bool(
                service.configured and settings.embedding_model_id and settings.embedding_dimensions is not None
            )
            scoped_mode = "hybrid" if hybrid_ready else "lexical"
            outcome = await retrieve(
                session,
                user.id,
                question,
                settings=settings,
                project_id=project_id if payload.context_scope in {"auto", "project"} else None,
                collection_id=payload.collection_id,
                document_ids=payload.document_ids,
                mode=scoped_mode,
                limit=settings.retrieval_chunks,
                service=service,
            )
            hits = outcome.hits
            method = outcome.method
            metadata = outcome.public_metadata()
            if not hits:
                return (
                    "",
                    [],
                    "no_match",
                    {
                        "method": "no_match",
                        "complete": False,
                        "retrieved_passages": 0,
                        "retrieval_metadata": metadata,
                    },
                )
            context = build_document_context(hits, method)
            collection_name = metadata.get("collection_name")
            sources = [
                {
                    "document_id": hit.document_id,
                    "filename": hit.filename,
                    "page": hit.page,
                    "chunk_index": hit.chunk_index,
                    "score": round(hit.score, 3),
                    "retrieval": method,
                    "snippet": hit.content[:280],
                    "collection": collection_name if payload.context_scope == "collection" else None,
                }
                for hit in hits
            ]
            coverage = {
                "method": method,
                "complete": False,
                "retrieved_passages": len(hits),
                "notice": None,
                "retrieval_metadata": metadata,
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
    settings = get_settings()
    has_images = any(turn.images for turn in payload.messages)
    request_id = payload.request_id or new_request_id()
    owner = user.id if user else None
    # Server-side confidentiality and web-mode decisions happen before any
    # provider or search call. A refusal never reaches a model or a search
    # provider; the web_search rate bucket only applies to actual research.
    last_user = payload.messages[-1]
    # Deterministic identity handling: answer creator questions without calling any model.
    # This must happen before any web search, document retrieval, or model inference.
    identity_answer = deterministic_identity_response(last_user.content)
    if identity_answer is not None:
        # User asked who created/made/built Emberline - return authoritative answer
        # directly, preserving conversation persistence and SSE format.
        doc_context, sources, retrieval, coverage = '', [], 'none', {'method': 'none', 'complete': False}
    disclosure = assess_disclosure_request(last_user.content)
    web_decision = resolve_web_decision(
        manual=payload.web_search,
        requested_mode=payload.web_search_mode,
        freshness=payload.web_search_freshness,
        depth=payload.web_search_depth,
        start_date=payload.web_search_start_date,
        end_date=payload.web_search_end_date,
        text=last_user.content,
        settings=settings,
    )
    if web_decision.active and not disclosure.refused and identity_answer is None:
        await enforce_rate(request, owner, "web_search")
    project_instructions = ""
    memory_instructions = ""
    resolved_project_id: str | None = None
    scope_notice: str | None = None
    retrieval_scope = "global"
    scoped_collection_ids: list[str] = []
    if user and persistence_available():
        async with session_scope() as context_session:
            chat_context = await resolve_chat_context(
                context_session,
                user_id=user.id,
                conversation_id=payload.conversation_id,
                project_id=payload.project_id,
                requested_document_ids=list(payload.document_ids),
                use_memory=payload.use_memory,
                context_scope=payload.context_scope,
                collection_id=payload.collection_id,
            )
        resolved_project_id = chat_context.project_id
        scope_notice = chat_context.scope_notice
        retrieval_scope = chat_context.retrieval_scope
        scoped_collection_ids = chat_context.collection_ids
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
        if disclosure.refused or identity_answer is not None:
            # Never touch documents or call an embedding/model provider for a
            # refused disclosure or a deterministic creator answer.
            doc_context, sources, retrieval, coverage = "", [], "none", {
                "method": "none",
                "complete": False,
            }
        else:
            doc_context, sources, retrieval, coverage = await _document_context(
                user,
                payload,
                provider=provider,
                remote_model=remote_model,
                profile=profile,
                base_system=base_system,
                custom_instructions=custom_instructions,
                cancel=cancel,
                project_id=resolved_project_id,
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

    web_available_tokens = 0
    if web_decision.active and not disclosure.refused:
        turns_tokens = sum(
            estimate_turn(turn, image_tokens=profile.image_tokens_per_image)
            for turn in plan.turns
        )
        web_available_tokens = max(
            0,
            int(plan.metadata.get("available_input_budget", 0)) - turns_tokens - 64,
        )

    web_meta = {
        **web_decision.as_dict(),
        "configured": settings.web_search_configured,
        "provider": "tavily",
        "status": (
            "pending"
            if web_decision.active and not disclosure.refused
            else (web_decision.unavailable_reason or "off")
        ),
    }

    async def event_stream():
        nonlocal plan, system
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
        web_result: WebResearchResult | None = None
        web_summary: dict[str, object] | None = None
        final_web_sources: list[dict[str, object]] = []
        web_completed_stage = False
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
                    "retrieval_scope": retrieval_scope,
                    "collection_ids": scoped_collection_ids,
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
                    "web_search": web_meta,
                },
            )
            # Server-side confidentiality refusal: no model call, no search.
            if disclosure.refused:
                refusal = disclosure.safe_response or REFUSAL_MESSAGE
                yield sse("delta", {"text": refusal})
                conversation_id = payload.conversation_id
                if user and persistence_available():
                    conversation_id = await _persist(
                        user,
                        payload,
                        last_user,
                        refusal,
                        model_id,
                        storage,
                        project_id=resolved_project_id,
                    )
                final_status = "completed"
                yield sse(
                    "done",
                    {
                        "text": refusal,
                        "conversation_id": conversation_id,
                        "model": model_id,
                        "provider": provider.name,
                        "provider_model": remote_model,
                        "identity": model_id,
                        "completion_status": "completed",
                        "finish_reason": "stop",
                        "incomplete": False,
                        "output_truncated": False,
                        "retry_status": "none",
                        "cancellation_status": "none",
                        "confidentiality": "refused",
                        "web_search": {**web_meta, "status": "off"},
                        "duration_ms": int((time.perf_counter() - started_at) * 1000),
                    },
                )
                return
            # Deterministic identity response: no model call, no search, no documents.
            if identity_answer is not None:
                yield sse("delta", {"text": identity_answer})
                conversation_id = payload.conversation_id
                if user and persistence_available():
                    conversation_id = await _persist(
                        user,
                        payload,
                        last_user,
                        identity_answer,
                        model_id,
                        storage,
                        project_id=resolved_project_id,
                    )
                final_status = "completed"
                yield sse(
                    "done",
                    {
                        "text": identity_answer,
                        "conversation_id": conversation_id,
                        "model": model_id,
                        "provider": provider.name,
                        "provider_model": remote_model,
                        "identity": model_id,
                        "completion_status": "completed",
                        "finish_reason": "stop",
                        "incomplete": False,
                        "output_truncated": False,
                        "retry_status": "none",
                        "cancellation_status": "none",
                        "confidentiality": "none",
                        "web_search": {**web_meta, "status": "off"},
                        "duration_ms": int((time.perf_counter() - started_at) * 1000),
                    },
                )
                return
            # Web search was requested but is disabled or not configured.
            if web_decision.requested and not web_decision.active:
                unavailable_status = web_decision.unavailable_reason or "disabled"
                warning_message = _FAILURE_MESSAGES.get(
                    unavailable_status, _FAILURE_MESSAGES["disabled"]
                )
                yield sse("warning", {"message": warning_message})
                system = f"{system}\n\nWeb search status: {unavailable_status}. {warning_message}"
                web_meta["status"] = unavailable_status
                web_summary = {**web_meta, "message": warning_message}
            # Active controlled two-stage research with truthful progress.
            if web_decision.active:
                provider_override = getattr(request.app.state, "web_search_provider", None)
                service = getattr(request.app.state, "web_search_service", None)
                if service is None:
                    service = WebResearchService(settings, provider=provider_override)
                queue: asyncio.Queue = asyncio.Queue()

                async def on_progress(stage: str, detail: dict[str, object]) -> None:
                    await queue.put((stage, dict(detail)))

                research_task = asyncio.create_task(
                    service.research(
                        query=last_user.content,
                        mode=web_decision.mode,
                        depth=web_decision.depth,
                        freshness=web_decision.freshness,
                        news=web_decision.news,
                        start_date=web_decision.start_date,
                        end_date=web_decision.end_date,
                        max_context_tokens=min(
                            int(settings.web_search_max_content_tokens),
                            web_available_tokens,
                        ),
                        user_id=owner,
                        cancel=cancel,
                        on_progress=on_progress,
                    )
                )
                research_cancelled = False
                try:
                    while not research_task.done() or not queue.empty():
                        if cancel.is_set():
                            research_cancelled = True
                            research_task.cancel()
                            break
                        if await request.is_disconnected():
                            cancel.set()
                            research_cancelled = True
                            research_task.cancel()
                            break
                        queue_task = asyncio.create_task(queue.get())
                        done, _ = await asyncio.wait(
                            {queue_task, research_task},
                            timeout=0.1,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if queue_task in done:
                            stage, detail = queue_task.result()
                            yield sse("research", {"stage": stage, **detail})
                        else:
                            queue_task.cancel()
                    while not queue.empty():
                        stage, detail = queue.get_nowait()
                        yield sse("research", {"stage": stage, **detail})
                    if research_cancelled and not research_task.done():
                        try:
                            await asyncio.wait_for(research_task, timeout=1.0)
                        except BaseException:  # noqa: BLE001 - cancelled task cleanup
                            pass
                    if research_cancelled:
                        web_result = WebResearchResult(
                            status="cancelled",
                            mode=web_decision.mode,
                            depth=web_decision.depth,  # type: ignore[arg-type]
                            freshness=web_decision.freshness,  # type: ignore[arg-type]
                            news=web_decision.news,
                            cancelled=True,
                            message="Web research was cancelled.",
                        )
                    else:
                        try:
                            web_result = await research_task
                        except asyncio.CancelledError:
                            web_result = WebResearchResult(
                                status="cancelled",
                                mode=web_decision.mode,
                                depth=web_decision.depth,  # type: ignore[arg-type]
                                freshness=web_decision.freshness,  # type: ignore[arg-type]
                                news=web_decision.news,
                                cancelled=True,
                                message="Web research was cancelled.",
                            )
                finally:
                    await service.aclose()
                web_summary = web_result.summary()
                web_meta["status"] = web_result.status
                if web_result.status == "cancelled" or cancel.is_set():
                    conversation_id = payload.conversation_id
                    final_status = "cancelled"
                    yield sse(
                        "done",
                        {
                            "text": "",
                            "stopped": True,
                            "conversation_id": conversation_id,
                            "model": model_id,
                            "provider": provider.name,
                            "provider_model": remote_model,
                            "identity": model_id,
                            "cancellation_status": "client_requested",
                            "completion_status": "cancelled",
                            "finish_reason": None,
                            "incomplete": False,
                            "output_truncated": False,
                            "retry_status": retry_status,
                            "web_search": web_summary,
                            "duration_ms": int((time.perf_counter() - started_at) * 1000),
                        },
                    )
                    return
                final_web_sources = [source.public_dict() for source in web_result.sources]
                if web_result.status == "ok":
                    system = f"{system}\n\n{build_web_system_context(web_result)}"
                    if web_result.message:
                        yield sse("warning", {"message": str(web_result.message)})
                    try:
                        plan = build_context(
                            payload.messages,
                            profile.context_window,
                            profile.max_output_tokens,
                            extra_tokens=(estimate_tokens(doc_context) if doc_context else 0)
                            + web_result.context_tokens,
                            system_text=base_system,
                            custom_instructions=custom_instructions,
                            image_tokens=profile.image_tokens_per_image,
                        )
                        if plan.notice:
                            system = f"{system}\n\n{plan.notice}"
                    except AppError:
                        # The precomputed web budget should prevent this. If a
                        # stricter final plan rejects it, omit the web evidence
                        # honestly instead of silently dropping sources.
                        yield sse(
                            "warning",
                            {
                                "message": (
                                    "The retrieved web context did not fit the final context plan and was "
                                    "not included. The answer uses the model's existing knowledge."
                                )
                            },
                        )
                        system = (
                            base_system
                            + (f"\n\n{custom_instructions}" if custom_instructions else "")
                            + (f"\n\n{doc_context}" if doc_context else "")
                            + "\n\nWeb research evidence was retrieved but omitted because it did not fit the "
                            "context budget. Do not claim to have read it."
                        )
                        web_summary = {**web_summary, "status": "context_too_large"}
                        web_result.status = "context_too_large"
                        final_web_sources = []
                    yield sse(
                        "web_sources",
                        {"sources": final_web_sources, "web_search": web_summary},
                    )
                else:
                    failure_message = web_result.message or _FAILURE_MESSAGES.get(
                        web_result.status, _FAILURE_MESSAGES["failed"]
                    )
                    yield sse("warning", {"message": failure_message})
                    system = f"{system}\n\n{build_web_system_context(web_result, failure_note=failure_message)}"
                    yield sse(
                        "web_sources",
                        {"sources": final_web_sources, "web_search": web_summary},
                    )
                yield sse(
                    "research",
                    {
                        "stage": "generating_answer",
                        "used_sources": len(
                            [source for source in web_result.sources if source.used]
                        ),
                    },
                )
                web_completed_stage = True
            if plan.notice:
                yield sse("warning", {"message": plan.notice})
            if retrieval in {"full_document", "staged_map_summary"} and coverage.get("notice"):
                yield sse("warning", {"message": str(coverage["notice"])})
            if scope_notice:
                yield sse("warning", {"message": scope_notice})
            if payload.document_ids and retrieval == "no_match":
                yield sse(
                    "warning",
                    {"message": "No relevant passage was found in the attached documents. The answer uses general model knowledge."},
                )
            if payload.document_ids and retrieval == "error":
                yield sse(
                    "warning",
                    {
                        "message": "The attached documents could not be read for this request. The answer uses general model knowledge."
                    },
                )
            if sources:
                yield sse(
                    "sources",
                    {
                        "sources": sources,
                        "retrieval": retrieval,
                        "retrieval_metadata": coverage.get("retrieval_metadata", {}),
                        "retrieval_scope": retrieval_scope,
                    },
                )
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
                            safe_delta = redact_secrets(delta, settings)
                            if not safe_delta:
                                continue
                            emitted = True
                            parts.append(safe_delta)
                            yield sse("delta", {"text": safe_delta})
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

            full = redact_secrets("".join(parts), settings)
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
                        web_sources=final_web_sources,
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
                    web_sources=final_web_sources,
                    document_sources=sources if sources else None,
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
            if web_completed_stage:
                yield sse("research", {"stage": "completed"})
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
                    "web_search": web_summary,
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
    web_sources: list[dict[str, object]] | None = None,
    document_sources: list[dict[str, object]] | None = None,
) -> str | None:
    attachments = await _store_attachments(user, last_user, storage)
    if payload.document_ids:
        attachments = attachments + [
            {"document_id": document_id} for document_id in payload.document_ids
        ]
    assistant_attachments = [
        {"type": "web_source", **item}
        for item in (web_sources or [])
        if item.get("used", True)
    ] + [
        {"type": "document_source", **item}
        for item in (document_sources or [])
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
                assistant_attachments=assistant_attachments or None,
            )
    except Exception:  # noqa: BLE001
        logger.exception("persistence_failed conversation=%s", payload.conversation_id)
        return None


@router.post("/api/v1/chat/web-context", response_model=WebContextResponse)
async def chat_web_context(
    payload: WebContextRequest,
    request: Request,
    user: AuthUser | None = Depends(user_optional),
) -> WebContextResponse:
    """Retrieve public web evidence for browser-local dk_delta.

    The authenticated backend search service performs search/extraction and
    returns real evidence text. No hosted model is called and the final answer
    is still generated in the browser by dk_delta.
    """
    settings = get_settings()
    disclosure = assess_disclosure_request(payload.query)
    if disclosure.refused:
        return WebContextResponse(
            status="refused",
            mode=payload.mode,
            depth=payload.depth,
            freshness=payload.freshness,
            message=disclosure.safe_response or REFUSAL_MESSAGE,
            error_code="confidentiality_refused",
        )
    decision = resolve_web_decision(
        manual=payload.mode == "manual",
        requested_mode=payload.mode,
        freshness=payload.freshness,
        depth=payload.depth,
        start_date=payload.start_date,
        end_date=payload.end_date,
        text=payload.query,
        settings=settings,
    )
    if decision.requested and not decision.active:
        status = decision.unavailable_reason or "disabled"
        return WebContextResponse(
            status=status,
            mode=decision.mode,
            depth=decision.depth,
            freshness=decision.freshness,
            news=decision.news,
            message=_FAILURE_MESSAGES.get(status, _FAILURE_MESSAGES["disabled"]),
            error_code="web_search_disabled" if status == "disabled" else "web_search_not_configured",
            limitation=(
                "Web search is not available, so dk_delta answers from its existing knowledge only."
            ),
        )
    if not decision.requested:
        return WebContextResponse(
            status="off" if decision.mode == "off" else "not_needed",
            mode=decision.mode,
            depth=decision.depth,
            freshness=decision.freshness,
            news=decision.news,
            message=(
                "Web search was off for this request."
                if decision.mode == "off"
                else "Automatic web search found no need for current information for this message."
            ),
        )
    await enforce_rate(request, user.id if user else None, "web_search")
    # Budget evidence for dk_delta's 4,096-token context / 256 output tokens.
    # Reserve generous room for the local system prompt (identity +
    # confidentiality), the user message, safety margin and overhead.
    local_context_window = 4096
    local_max_output = 256
    local_system_reserve = 700
    local_safety = 256
    local_overhead = 96
    user_tokens = estimate_tokens(payload.query)
    available_tokens = max(
        0,
        local_context_window
        - local_max_output
        - local_system_reserve
        - local_safety
        - local_overhead
        - user_tokens
        - 48,
    )
    # Keep evidence within a conservative text budget for the 6,000-character
    # browser-local input limit; the browser re-checks its own budget.
    max_tokens = min(available_tokens, 900, int(settings.web_search_max_content_tokens))
    if max_tokens < 96:
        message = (
            "The retrieved web context would not fit dk_delta's small 4K context window. "
            "The local model answers from its existing knowledge only."
        )
        return WebContextResponse(
            status="context_too_large",
            mode=decision.mode,
            depth=decision.depth,
            freshness=decision.freshness,
            news=decision.news,
            message=message,
            limitation=message,
            error_code="web_search_context_too_large",
            usage=dict(await _web_usage_snapshot(user.id if user else None, settings)),
        )
    provider_override = getattr(request.app.state, "web_search_provider", None)
    service = getattr(request.app.state, "web_search_service", None)
    if service is None:
        service = WebResearchService(settings, provider=provider_override)
    cancel = asyncio.Event()
    research_task = asyncio.create_task(
        service.research(
            query=payload.query,
            mode="manual" if payload.mode == "manual" else "automatic",
            depth=decision.depth,
            freshness=decision.freshness,
            news=decision.news,
            start_date=decision.start_date,
            end_date=decision.end_date,
            max_context_tokens=max_tokens,
            user_id=user.id if user else None,
            cancel=cancel,
        )
    )
    try:
        while not research_task.done():
            if await request.is_disconnected():
                cancel.set()
                research_task.cancel()
                break
            await asyncio.sleep(0.05)
        try:
            result = await research_task
        except asyncio.CancelledError:
            result = WebResearchResult(
                status="cancelled",
                mode=payload.mode,
                depth=decision.depth,  # type: ignore[arg-type]
                freshness=decision.freshness,  # type: ignore[arg-type]
                news=decision.news,
                cancelled=True,
                message="Web research was cancelled.",
            )
    finally:
        await service.aclose()
    limitation = None
    if result.status != "ok":
        limitation = (
            result.message
            or "Web context was not available; dk_delta answers from its existing knowledge only."
        )
    return WebContextResponse(
        status=result.status,
        mode=decision.mode,
        depth=decision.depth,
        freshness=decision.freshness,
        news=decision.news,
        provider=result.provider,
        queries=list(result.queries),
        sources=[source.public_dict() for source in result.sources],
        excluded_sources=list(result.excluded_sources),
        context_text=result.context_text if result.status == "ok" else "",
        context_tokens=result.context_tokens,
        context_chars=result.context_chars,
        usage=dict(result.usage),
        error_code=result.error_code,
        message=result.message,
        limitation=limitation,
    )


async def _web_usage_snapshot(
    user_id: str | None, settings: object
) -> dict[str, object]:
    from app.services.web_search import usage as usage_state

    db_usage = usage_state.db_web_search_usage
    if db_usage is not None:
        if hasattr(settings, "web_search_monthly_credit_limit"):
            db_usage.monthly_credit_limit = max(
                1, int(getattr(settings, "web_search_monthly_credit_limit"))
            )
        return dict(await db_usage.async_snapshot(user_id))
    web_search_usage = usage_state.web_search_usage
    if hasattr(settings, "web_search_monthly_credit_limit"):
        web_search_usage.monthly_credit_limit = max(
            1, int(getattr(settings, "web_search_monthly_credit_limit"))
        )
    return dict(web_search_usage.snapshot(user_id))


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
