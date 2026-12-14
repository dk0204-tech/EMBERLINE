"""Semantic document index: embedding storage, hybrid retrieval, collections.

Design (Phase 8.1/8.2 hardening):

- Embeddings are JSONB arrays tied to one configured model, revision and
  dimension. Columns stay JSONB (see migration 001); there is no runtime
  ``extensions.vector(dim)`` / SQL ``<->`` path today. A future pgvector
  migration would be separate and deliberate.
- Incompatible vectors never compare: storage refuses mixed dimensions and
  retrieval only reads vectors of the active model + revision + dimension.
- Retrieval computes cosine in Python over a bounded candidate set
  (``MAX_SEMANTIC_CANDIDATES``). The JSONB path is the deployed path and is
  tested; it is not a hidden fallback coexisting with a native vector column.
- Hybrid ranking uses Reciprocal Rank Fusion (RRF). ``ts_rank`` and cosine
  scores live on different scales and are not calibrated, so ranks are fused
  instead of raw scores. No retrieval-quality claim is made without a benchmark.
- Every query filters by the authenticated ``user_id``. Retrieval never
  crosses users. The backend connects with the privileged service role, which
  bypasses RLS, so application filtering is the primary enforcement; RLS
  policies in the migrations only protect user-scoped direct DB access.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.database.models import (
    CollectionDocument,
    Document,
    DocumentChunk,
    DocumentCollection,
    DocumentEmbedding,
)
from app.providers.embeddings import EmbeddingService, cosine_similarity
from app.schemas.documents import DocumentHit
from app.services.document_index import _owned_document_ids

logger = logging.getLogger("emberline.semantic_index")

MAX_SEMANTIC_CANDIDATES = 400
MAX_COLLECTION_DOCUMENTS = 100
DEFAULT_RRF_K = 60


@dataclass(frozen=True)
class RankedHit:
    hit: DocumentHit
    rank_lexical: int | None
    rank_semantic: int | None
    score: float


def reciprocal_rank_fusion(
    lexical: list[DocumentHit],
    semantic: list[DocumentHit],
    *,
    limit: int,
    k: int = DEFAULT_RRF_K,
) -> list[DocumentHit]:
    """Fuse two ranked lists by rank. Scores are RRF scores, not quality claims."""
    fused: dict[tuple[str, str, int], DocumentHit] = {}
    scores: dict[tuple[str, str, int], float] = {}
    for rank, hit in enumerate(lexical, start=1):
        key = (hit.document_id, str(hit.chunk_index), hit.page)
        fused[key] = hit
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    for rank, hit in enumerate(semantic, start=1):
        key = (hit.document_id, str(hit.chunk_index), hit.page)
        if key not in fused:
            fused[key] = hit
        scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    ordered = sorted(fused.values(), key=lambda hit: scores[(hit.document_id, str(hit.chunk_index), hit.page)], reverse=True)
    result: list[DocumentHit] = []
    for hit in ordered[: max(1, limit)]:
        result.append(
            hit.model_copy(
                update={"score": round(scores[(hit.document_id, str(hit.chunk_index), hit.page)], 6)}
            )
        )
    return result


async def index_document(
    session: AsyncSession,
    user_id: str,
    document_id: str,
    service: EmbeddingService,
    settings: Settings,
) -> tuple[int, str, int]:
    """Embed every chunk of one owned document. Skips unchanged chunks.

    Returns ``(embedded_count, model_id, dimensions)``. A chunk that already
    has an embedding for the active model and dimension is skipped, so a
    retry never duplicates work.
    """
    document = await session.get(Document, document_id)
    if document is None or document.user_id != user_id:
        raise AppError("document_not_found", "Document not found.", 404)
    rows = (
        await session.execute(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index)
        )
    ).scalars().all()
    if not rows:
        raise AppError("document_not_found", "Document not found.", 404)
    model_id = settings.embedding_model_id
    expected = settings.embedding_dimensions
    existing_rows = (
        await session.execute(
            select(DocumentEmbedding).where(
                DocumentEmbedding.document_id == document_id,
                DocumentEmbedding.model_id == model_id,
            )
        )
    ).scalars().all()
    existing = {row.chunk_id: row for row in existing_rows}
    pending = [
        chunk for chunk in rows
        if chunk.id not in existing
        or (expected is not None and existing[chunk.id].dimensions != expected)
        or existing[chunk.id].revision != settings.embedding_revision
    ]
    if not pending:
        dimensions = next(iter(existing.values())).dimensions if existing else 0
        return 0, model_id, dimensions
    vectors = await service.embed_texts([chunk.content for chunk in pending])
    dimensions_set = {len(vector) for vector in vectors}
    if len(dimensions_set) != 1:
        raise AppError(
            "embedding_dimension_mismatch",
            "The embedding service returned inconsistent vector sizes.",
            502,
        )
    dimensions = dimensions_set.pop()
    if expected is not None and dimensions != expected:
        raise AppError(
            "embedding_dimension_mismatch",
            "The embedding dimensions do not match the configured index.",
            502,
        )
    for chunk, vector in zip(pending, vectors, strict=True):
        row = existing.get(chunk.id)
        if row is None:
            session.add(
                DocumentEmbedding(
                    chunk_id=chunk.id,
                    document_id=document_id,
                    user_id=user_id,
                    model_id=model_id,
                    revision=settings.embedding_revision,
                    dimensions=len(vector),
                    embedding=vector,
                )
            )
        else:
            row.dimensions = len(vector)
            row.embedding = vector
            row.revision = settings.embedding_revision
    await session.commit()
    return len(pending), model_id, dimensions


async def semantic_search(
    session: AsyncSession,
    user_id: str,
    query: str,
    service: EmbeddingService,
    settings: Settings,
    document_ids: list[str] | None = None,
    limit: int = 6,
) -> tuple[list[DocumentHit], str]:
    """Vector search over JSON embeddings with bounded Python cosine."""
    cleaned = " ".join(query.split())[:1000]
    if not cleaned:
        return [], "empty_query"
    owned = await _owned_document_ids(session, user_id, document_ids or [])
    if document_ids and not owned:
        return [], "not_owned"
    model_id = settings.embedding_model_id
    query_vector = (await service.embed_texts([cleaned]))[0]
    expected = settings.embedding_dimensions
    statement = (
        select(DocumentEmbedding, DocumentChunk, Document.filename)
        .join(DocumentChunk, DocumentChunk.id == DocumentEmbedding.chunk_id)
        .join(Document, Document.id == DocumentEmbedding.document_id)
        .where(
            DocumentEmbedding.user_id == user_id,
            DocumentEmbedding.model_id == model_id,
            Document.user_id == user_id,
            DocumentEmbedding.revision == settings.embedding_revision,
        )
    )
    if owned:
        statement = statement.where(DocumentEmbedding.document_id.in_(owned))
    rows = (await session.execute(statement.limit(MAX_SEMANTIC_CANDIDATES))).all()
    hits: list[DocumentHit] = []
    for embedding, chunk, filename in rows:
        vector = embedding.embedding
        if not isinstance(vector, list) or len(vector) != len(query_vector):
            continue
        # Dimension must match the stored (i.e. configured) dimension.
        # If config has dimensions set, also reject rows with a different length.
        if settings.embedding_dimensions is not None and embedding.dimensions != settings.embedding_dimensions:
            continue
        try:
            score = cosine_similarity(query_vector, [float(value) for value in vector])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(score):
            continue
        hits.append(
            DocumentHit(
                document_id=chunk.document_id,
                filename=filename,
                page=chunk.page,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                score=score,
            )
        )
    hits.sort(key=lambda hit: hit.score, reverse=True)
    return hits[: max(1, min(limit, 20))], "semantic" if hits else "no_match"


async def hybrid_search(
    session: AsyncSession,
    user_id: str,
    query: str,
    service: EmbeddingService | None,
    settings: Settings,
    document_ids: list[str] | None = None,
    limit: int = 6,
) -> tuple[list[DocumentHit], str]:
    """Lexical plus semantic fused with RRF. Falls back to lexical safely."""
    from app.services.document_index import search_chunks

    lexical_hits, method = await search_chunks(
        session, user_id, query, document_ids, limit=max(limit * 3, limit)
    )
    if service is None or not service.configured or not settings.embedding_model_id:
        return lexical_hits, method if lexical_hits else "no_match"
    if settings.embedding_dimensions is None:
        # Dimension not pinned: fall back to lexical. Never assume 384.
        logger.warning("embedding_dimensions_not_configured; falling back to lexical")
        return lexical_hits, method if lexical_hits else "no_match"
    try:
        semantic_hits, semantic_method = await semantic_search(
            session, user_id, query, service, settings, document_ids, limit=max(limit * 3, limit)
        )
    except Exception:  # noqa: BLE001 - semantic failure must never break chat
        logger.warning("semantic_search_failed; falling back to lexical")
        return lexical_hits, method if lexical_hits else "no_match"
    if semantic_method in {"empty_query", "not_owned"}:
        return lexical_hits, method if lexical_hits else "no_match"
    if not semantic_hits:
        return lexical_hits, method if lexical_hits else "no_match"
    fused = reciprocal_rank_fusion(lexical_hits, semantic_hits, limit=limit)
    return fused, "hybrid"


# ------------------------------- collections -------------------------------


async def create_collection(session: AsyncSession, user_id: str, name: str) -> DocumentCollection:
    clean = " ".join(name.split())[:120]
    if not clean:
        raise AppError("invalid_name", "Collection name is required.", 400)
    collection = DocumentCollection(user_id=user_id, name=clean)
    session.add(collection)
    await session.commit()
    await session.refresh(collection)
    return collection


async def _owned_collection(session: AsyncSession, user_id: str, collection_id: str) -> DocumentCollection:
    collection = await session.get(DocumentCollection, collection_id)
    if collection is None or collection.user_id != user_id:
        raise AppError("collection_not_found", "Collection not found.", 404)
    return collection


async def list_collections(session: AsyncSession, user_id: str) -> list[DocumentCollection]:
    rows = (
        await session.execute(
            select(DocumentCollection)
            .where(DocumentCollection.user_id == user_id)
            .order_by(DocumentCollection.updated_at.desc())
        )
    ).scalars().all()
    return list(rows)


async def rename_collection(
    session: AsyncSession, user_id: str, collection_id: str, name: str
) -> DocumentCollection:
    collection = await _owned_collection(session, user_id, collection_id)
    clean = " ".join(name.split())[:120]
    if not clean:
        raise AppError("invalid_name", "Collection name is required.", 400)
    collection.name = clean
    await session.commit()
    await session.refresh(collection)
    return collection


async def delete_collection(session: AsyncSession, user_id: str, collection_id: str) -> None:
    collection = await _owned_collection(session, user_id, collection_id)
    await session.delete(collection)
    await session.commit()


async def collection_document_ids(session: AsyncSession, user_id: str, collection_id: str) -> list[str]:
    await _owned_collection(session, user_id, collection_id)
    rows = (
        await session.execute(
            select(CollectionDocument.document_id)
            .join(Document, Document.id == CollectionDocument.document_id)
            .where(
                CollectionDocument.collection_id == collection_id,
                Document.user_id == user_id,
            )
        )
    ).scalars().all()
    return [str(value) for value in rows]


async def add_documents_to_collection(
    session: AsyncSession, user_id: str, collection_id: str, document_ids: list[str]
) -> list[str]:
    await _owned_collection(session, user_id, collection_id)
    owned = await _owned_document_ids(session, user_id, document_ids[:MAX_COLLECTION_DOCUMENTS])
    if document_ids and len(owned) != len(set(document_ids[:MAX_COLLECTION_DOCUMENTS])):
        raise AppError(
            "document_not_found",
            "One or more documents do not exist or are not yours.",
            404,
        )
    existing = set(await collection_document_ids(session, user_id, collection_id))
    for document_id in owned:
        if document_id not in existing:
            session.add(
                CollectionDocument(collection_id=collection_id, document_id=document_id)
            )
    await session.commit()
    return await collection_document_ids(session, user_id, collection_id)


async def remove_documents_from_collection(
    session: AsyncSession, user_id: str, collection_id: str, document_ids: list[str]
) -> list[str]:
    await _owned_collection(session, user_id, collection_id)
    from sqlalchemy import delete

    await session.execute(
        delete(CollectionDocument).where(
            CollectionDocument.collection_id == collection_id,
            CollectionDocument.document_id.in_(document_ids[:MAX_COLLECTION_DOCUMENTS]),
        )
    )
    await session.commit()
    return await collection_document_ids(session, user_id, collection_id)


async def search_collection(
    session: AsyncSession,
    user_id: str,
    collection_id: str,
    query: str,
    service: EmbeddingService | None,
    settings: Settings,
    mode: str = "lexical",
    limit: int = 6,
) -> tuple[list[DocumentHit], str, int]:
    ids = await collection_document_ids(session, user_id, collection_id)
    if not ids:
        return [], "no_match", 0
    if mode == "hybrid" and service is not None:
        hits, method = await hybrid_search(session, user_id, query, service, settings, ids, limit)
    elif mode == "semantic" and service is not None:
        hits, method = await semantic_search(session, user_id, query, service, settings, ids, limit)
    else:
        from app.services.document_index import search_chunks

        hits, method = await search_chunks(session, user_id, query, ids, limit)
    return hits, method, len(ids)


def collection_count_statement(user_id: str):
    return select(func.count(DocumentCollection.id)).where(DocumentCollection.user_id == user_id)
