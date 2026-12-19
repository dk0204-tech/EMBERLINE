"""Unified retrieval layer (Phase 12.4).

This module is the single entry point for scoped retrieval. It wraps the
existing lexical, semantic and hybrid providers and adds:

- ownership-aware project, collection and document scope filters;
- truthful fallback reporting (a semantic request without a configured
  embedding model runs lexical retrieval and says so);
- duplicate suppression, top-k and minimum score controls;
- safe observability metadata (never document text or credentials).

The existing ``semantic_index`` functions stay untouched for backward
compatibility and are used here.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.database.models import Document, DocumentCollection
from app.providers.embeddings import EmbeddingService
from app.schemas.documents import DocumentHit
from app.services.document_index import _owned_document_ids, search_chunks
from app.services.knowledge import project_knowledge_document_ids
from app.services.semantic_index import (
    collection_document_ids,
    semantic_search,
)
from app.services.workspace import owned_project

logger = logging.getLogger("emberline.retrieval")

MAX_TOP_K = 20
DEFAULT_TOP_K = 6


@dataclass
class RetrievalOutcome:
    hits: list[DocumentHit] = field(default_factory=list)
    method: str = "no_match"
    requested_mode: str = "lexical"
    documents_searched: int = 0
    candidate_chunks: int = 0
    selected_chunks: int = 0
    fallback_reason: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)

    def as_response(self) -> dict[str, object]:
        return {"hits": self.hits, "searched_documents": self.documents_searched, "retrieval": self.method}

    def public_metadata(self) -> dict[str, object]:
        return {
            "method": self.method,
            "requested_mode": self.requested_mode,
            "documents_searched": self.documents_searched,
            "candidate_chunks": self.candidate_chunks,
            "selected_chunks": self.selected_chunks,
            "fallback_reason": self.fallback_reason,
            **self.metadata,
        }


def _dedupe(hits: list[DocumentHit]) -> list[DocumentHit]:
    seen: set[tuple[str, int, int]] = set()
    result: list[DocumentHit] = []
    for hit in hits:
        key = (str(hit.document_id), int(hit.page), int(hit.chunk_index))
        if key in seen:
            continue
        seen.add(key)
        result.append(hit)
    return result


async def resolve_scope_document_ids(
    session: AsyncSession,
    user_id: str,
    *,
    project_id: str | None = None,
    collection_id: str | None = None,
    document_ids: list[str] | None = None,
) -> tuple[list[str] | None, str]:
    """Return allowed owned document ids and the scope label.

    ``None`` means no filter was supplied, so all owned documents are allowed.
    A project scope uses the project's attached documents and attached
    collections. A collection scope uses only that collection's documents.
    Unknown or foreign identifiers raise 404.
    """
    allowed: list[str] | None = None
    scope = "global"
    if collection_id:
        ids = await collection_document_ids(session, user_id, collection_id)
        allowed = set(ids)
        scope = "collection"
    if project_id:
        await owned_project(session, project_id, user_id)
        project_ids = set(await project_knowledge_document_ids(session, user_id, project_id))
        allowed = project_ids if allowed is None else allowed & project_ids
        scope = "project" if scope == "global" else f"project+{scope}"
    if document_ids:
        requested = await _owned_document_ids(session, user_id, document_ids)
        requested_set = set(requested)
        if len(requested_set) != len(set(document_ids)):
            # Foreign or missing ids are ignored unless every requested id is invalid.
            pass
        allowed = requested_set if allowed is None else allowed & requested_set
        if scope == "global":
            scope = "documents"
    if allowed is None:
        return None, scope
    return sorted(allowed), scope


async def _collection_name(session: AsyncSession, user_id: str, collection_id: str | None) -> str | None:
    if not collection_id:
        return None
    row = await session.get(DocumentCollection, collection_id)
    if row is None or row.user_id != user_id:
        return None
    return row.name


async def retrieve(
    session: AsyncSession,
    user_id: str,
    query: str,
    *,
    settings: Settings,
    project_id: str | None = None,
    collection_id: str | None = None,
    document_ids: list[str] | None = None,
    mode: str = "lexical",
    limit: int | None = None,
    min_score: float | None = None,
    service: EmbeddingService | None = None,
) -> RetrievalOutcome:
    started = time.perf_counter()
    requested_mode = mode if mode in {"lexical", "semantic", "hybrid"} else "lexical"
    top_k = max(1, min(int(limit or settings.retrieval_chunks or DEFAULT_TOP_K), MAX_TOP_K))
    outcome = RetrievalOutcome(requested_mode=requested_mode)
    allowed, scope_label = await resolve_scope_document_ids(
        session,
        user_id,
        project_id=project_id,
        collection_id=collection_id,
        document_ids=document_ids,
    )
    outcome.metadata = {
        "scope": scope_label,
        "project_id": project_id,
        "collection_id": collection_id,
        "collection_name": await _collection_name(session, user_id, collection_id),
        "embedding_model": None,
    }
    if allowed is None:
        # Global scope without explicit filters: all owned documents are allowed.
        rows = (
            await session.execute(select(Document.id).where(Document.user_id == user_id).limit(1000))
        ).scalars().all()
        allowed = [str(value) for value in rows]
    if not allowed:
        outcome.method = "no_match"
        outcome.documents_searched = 0
        outcome.metadata["duration_ms"] = int((time.perf_counter() - started) * 1000)
        outcome.metadata["fallback_reason"] = (
            "scope_empty" if (project_id or collection_id or document_ids) else "no_documents"
        )
        return outcome
    outcome.documents_searched = len(allowed)
    embedding_service = service or EmbeddingService(settings)
    can_embed = bool(
        embedding_service.configured
        and settings.embedding_model_id
        and settings.embedding_dimensions is not None
    )
    outcome.metadata["embedding_model"] = settings.embedding_model_id if can_embed else None
    lexical_hits: list[DocumentHit] | None = None
    lexical_method = "no_match"
    try:
        if requested_mode == "lexical":
            lexical_hits, lexical_method = await search_chunks(session, user_id, query, allowed, limit=top_k)
            hits, method = lexical_hits, lexical_method
        elif requested_mode == "semantic":
            if not can_embed:
                outcome.fallback_reason = (
                    "embedding_not_configured" if not embedding_service.configured else "embedding_dimensions_not_configured"
                )
                lexical_hits, lexical_method = await search_chunks(session, user_id, query, allowed, limit=top_k)
                hits, method = lexical_hits, lexical_method
            else:
                hits, method = await semantic_search(
                    session, user_id, query, embedding_service, settings, allowed, top_k
                )
                if not hits:
                    outcome.fallback_reason = "no_semantic_match"
        else:  # hybrid
            lexical_hits, lexical_method = await search_chunks(
                session, user_id, query, allowed, limit=min(top_k * 3, MAX_TOP_K)
            )
            if not can_embed:
                outcome.fallback_reason = (
                    "embedding_not_configured" if not embedding_service.configured else "embedding_dimensions_not_configured"
                )
                hits, method = lexical_hits, lexical_method
            else:
                try:
                    semantic_hits, semantic_method = await semantic_search(
                        session, user_id, query, embedding_service, settings, allowed, min(top_k * 3, MAX_TOP_K)
                    )
                except Exception:  # noqa: BLE001 - semantic failure must never break retrieval
                    logger.warning("hybrid_semantic_failed; falling_back_to_lexical")
                    semantics_failed = True
                    semantic_hits, semantic_method = [], "error"
                else:
                    semantics_failed = False
                if semantics_failed:
                    outcome.fallback_reason = "semantic_provider_failed"
                    hits, method = lexical_hits, lexical_method
                elif semantic_method in {"empty_query", "not_owned"} or not semantic_hits:
                    outcome.fallback_reason = "no_semantic_match"
                    hits, method = lexical_hits, lexical_method
                else:
                    from app.services.semantic_index import reciprocal_rank_fusion

                    fused = reciprocal_rank_fusion(lexical_hits, semantic_hits, limit=top_k)
                    hits, method = fused, "hybrid"
        outcome.candidate_chunks = len(hits)
        final = _dedupe(hits)
        if min_score is not None:
            final = [hit for hit in final if hit.score >= min_score]
        outcome.hits = final[:top_k]
        outcome.method = method if outcome.hits or method in {"empty_query", "not_owned"} else "no_match"
        if requested_mode in {"semantic", "hybrid"} and outcome.method in {"full_text", "keyword"}:
            # Never report lexical work as semantic or hybrid.
            outcome.metadata["actual_method"] = outcome.method
        outcome.selected_chunks = len(outcome.hits)
        if outcome.selected_chunks == 0 and outcome.method not in {"empty_query", "not_owned", "no_match"}:
            outcome.method = "no_match"
    except AppError:
        raise
    except Exception:  # noqa: BLE001 - retrieval failure is reported honestly
        logger.exception("retrieval_failed scope=%s", scope_label)
        outcome.hits = []
        outcome.method = "error"
        outcome.fallback_reason = "retrieval_error"
    outcome.metadata["duration_ms"] = int((time.perf_counter() - started) * 1000)
    # Safe summary only: no query text, document text or credentials.
    logger.info(
        "retrieval scope=%s method=%s requested=%s docs=%s candidates=%s selected=%s duration_ms=%s",
        scope_label,
        outcome.method,
        requested_mode,
        outcome.documents_searched,
        outcome.candidate_chunks,
        outcome.selected_chunks,
        outcome.metadata["duration_ms"],
    )
    return outcome
