"""Project-collection intelligence (Phase 12.2).

All helpers take the authenticated user id and verify ownership in application
code. The backend uses a privileged database connection, so these checks are
the primary isolation layer; RLS in migration 006 is the second layer for
direct user-scoped database access.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.database.models import (
    CollectionDocument,
    Document,
    DocumentCollection,
    DocumentEmbedding,
    ProjectCollection,
    ProjectDocument,
)
from app.providers.embeddings import EmbeddingService
from app.services.semantic_index import _owned_collection, _owned_document_ids


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def project_collection_ids(session: AsyncSession, user_id: str, project_id: str) -> list[str]:
    rows = (
        await session.execute(
            select(ProjectCollection.collection_id).where(
                ProjectCollection.user_id == user_id,
                ProjectCollection.project_id == project_id,
            )
        )
    ).scalars().all()
    return [str(value) for value in rows]


async def project_collections_payload(
    session: AsyncSession, user_id: str, project_id: str
) -> list[dict[str, object]]:
    rows = (
        await session.execute(
            select(DocumentCollection, func.count(CollectionDocument.document_id))
            .join(ProjectCollection, ProjectCollection.collection_id == DocumentCollection.id)
            .outerjoin(
                CollectionDocument,
                CollectionDocument.collection_id == DocumentCollection.id,
            )
            .where(
                ProjectCollection.project_id == project_id,
                ProjectCollection.user_id == user_id,
                DocumentCollection.user_id == user_id,
            )
            .group_by(DocumentCollection.id)
            .order_by(DocumentCollection.name.asc())
        )
    ).all()
    return [
        {
            "id": collection.id,
            "name": collection.name,
            "document_count": int(count or 0),
        }
        for collection, count in rows
    ]


async def project_knowledge_document_ids(
    session: AsyncSession, user_id: str, project_id: str, limit: int = 200
) -> list[str]:
    """Owned documents in a project: attached documents plus attached collections.

    Only documents owned by ``user_id`` are returned, and only collections that
    belong to the same user are considered. Order is stable and duplicates are
    removed.
    """
    direct = (
        await session.execute(
            select(Document.id)
            .join(ProjectDocument, ProjectDocument.document_id == Document.id)
            .where(ProjectDocument.project_id == project_id, Document.user_id == user_id)
            .order_by(Document.created_at.asc())
        )
    ).scalars().all()
    from_collections = (
        await session.execute(
            select(Document.id)
            .join(CollectionDocument, CollectionDocument.document_id == Document.id)
            .join(ProjectCollection, ProjectCollection.collection_id == CollectionDocument.collection_id)
            .join(
                DocumentCollection,
                (DocumentCollection.id == ProjectCollection.collection_id)
                & (DocumentCollection.user_id == user_id),
            )
            .where(
                ProjectCollection.project_id == project_id,
                ProjectCollection.user_id == user_id,
                Document.user_id == user_id,
            )
            .order_by(Document.created_at.asc())
        )
    ).scalars().all()
    seen: list[str] = []
    for value in list(direct) + list(from_collections):
        text = str(value)
        if text not in seen:
            seen.append(text)
        if len(seen) >= limit:
            break
    return seen


async def attach_collections_to_project(
    session: AsyncSession, user_id: str, project_id: str, collection_ids: list[str]
) -> None:
    unique = list(dict.fromkeys(collection_ids))
    if not unique:
        raise AppError("invalid_collections", "Select at least one collection.", 400)
    for collection_id in unique:
        await _owned_collection(session, user_id, collection_id)
    existing = set(await project_collection_ids(session, user_id, project_id))
    for collection_id in unique:
        if collection_id not in existing:
            session.add(
                ProjectCollection(
                    user_id=user_id,
                    project_id=project_id,
                    collection_id=collection_id,
                )
            )
    await session.commit()


async def detach_collection_from_project(
    session: AsyncSession, user_id: str, project_id: str, collection_id: str
) -> None:
    link = (
        await session.execute(
            select(ProjectCollection).where(
                ProjectCollection.user_id == user_id,
                ProjectCollection.project_id == project_id,
                ProjectCollection.collection_id == collection_id,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        raise AppError("collection_not_in_project", "Collection is not attached to this project.", 404)
    await session.delete(link)
    await session.commit()


async def remove_all_project_collections(session: AsyncSession, project_id: str) -> None:
    rows = (
        await session.execute(
            select(ProjectCollection).where(ProjectCollection.project_id == project_id)
        )
    ).scalars().all()
    for row in rows:
        await session.delete(row)


async def project_knowledge_overview(
    session: AsyncSession, user_id: str, project_id: str, settings: Settings
) -> dict[str, object]:
    collections = await project_collections_payload(session, user_id, project_id)
    document_ids = await project_knowledge_document_ids(session, user_id, project_id)
    indexed = 0
    awaiting = 0
    failed = 0
    retrieval_ready_ids: list[str] = []
    if document_ids:
        rows = (
            await session.execute(
                select(Document.id, Document.indexing_status, Document.chunk_count).where(
                    Document.user_id == user_id, Document.id.in_(document_ids)
                )
            )
        ).all()
        for doc_id, status, chunk_count in rows:
            if status == "failed":
                failed += 1
            elif status in {"indexed", "partially_indexed"} and int(chunk_count or 0) > 0:
                indexed += 1
                retrieval_ready_ids.append(str(doc_id))
            else:
                awaiting += 1
    embedding_rows = 0
    if retrieval_ready_ids:
        embedding_rows = int(
            (
                await session.execute(
                    select(func.count(DocumentEmbedding.id)).where(
                        DocumentEmbedding.user_id == user_id,
                        DocumentEmbedding.document_id.in_(retrieval_ready_ids),
                        DocumentEmbedding.model_id == settings.embedding_model_id,
                    )
                )
            ).scalar_one()
        )
    service = EmbeddingService(settings)
    semantic_available = bool(
        service.configured and settings.embedding_dimensions is not None and embedding_rows > 0
    )
    lexical_available = indexed > 0
    if lexical_available and semantic_available:
        default_method = "hybrid"
    elif semantic_available:
        default_method = "semantic"
    elif lexical_available:
        default_method = "lexical"
    else:
        default_method = "unavailable"
    return {
        "project_id": project_id,
        "collections": collections,
        "total_collections": len(collections),
        "total_documents": len(document_ids),
        "indexed_documents": indexed,
        "awaiting_indexing": awaiting,
        "failed_indexing": failed,
        "retrieval": {
            "available": lexical_available,
            "lexical_available": lexical_available,
            "semantic_available": semantic_available,
            "hybrid_available": lexical_available and semantic_available,
            "default_method": default_method,
            "embedding_model": settings.embedding_model_id if semantic_available else None,
        },
    }
