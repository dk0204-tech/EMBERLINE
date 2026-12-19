from __future__ import annotations

import base64
import hashlib
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_router
from app.auth.deps import AuthUser, user_optional, user_required
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import enforce_rate
from app.core.security import sniff_image, validate_upload
from app.database.models import (
    Document,
    DocumentChunk,
    DocumentCollection,
)
from app.database.session import get_session, persistence_available, session_scope
from app.providers.base import ImageInput
from app.providers.embeddings import EmbeddingService
from app.providers.router import ModelRouter
from app.schemas.documents import (
    CollectionCreate,
    CollectionDocuments,
    CollectionList,
    CollectionRename,
    CollectionSearchRequest,
    CollectionSummary,
    PageText,
    DocumentIngestResponse,
    DocumentList,
    DocumentPagesResponse,
    DocumentSearchRequest,
    DocumentSearchResponse,
    DocumentSummary,
    EmbedResponse,
    OcrResult,
    RerankRequest,
    RerankResponse,
    VisionResult,
)
from app.services.conversations import ensure_profile
from app.services.document_index import chunk_pages, search_chunks
from app.services.ocr import extract_document
from app.services.reranking import RerankingService
from app.services.retrieval import retrieve
from app.services.semantic_index import (
    add_documents_to_collection,
    create_collection,
    delete_collection,
    index_document,
    list_collections,
    remove_documents_from_collection,
    rename_collection,
)

logger = logging.getLogger("emberline.documents")
router = APIRouter(tags=["documents"])


async def read_upload(file: UploadFile) -> bytes:
    settings = get_settings()
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise AppError("file_too_large", f"The file is larger than {settings.max_upload_mb} MB.", 413)
    return data


def safe_name(name: str | None) -> str:
    base = (name or "upload").replace("\\", "/").split("/")[-1]
    return base[:120] or "upload"


@router.post("/api/v1/ocr", response_model=OcrResult)
async def ocr_document(
    request: Request,
    file: UploadFile = File(...),
    language: str = Form("eng"),
    user: AuthUser | None = Depends(user_optional),
) -> OcrResult:
    await enforce_rate(request, user.id if user else None, "ocr")
    data = await read_upload(file)
    mime = validate_upload(data, safe_name(file.filename), get_settings().max_upload_mb)
    return await extract_document(data, mime, safe_name(file.filename), language)


@router.post("/api/v1/vision/analyze", response_model=VisionResult)
async def analyze_image(
    request: Request,
    file: UploadFile = File(...),
    prompt: str = Form("Describe this image in detail."),
    model: str | None = Form(None),
    user: AuthUser | None = Depends(user_optional),
    model_router: ModelRouter = Depends(get_router),
) -> VisionResult:
    await enforce_rate(request, user.id if user else None, "vision")
    if len(prompt) > 2000:
        raise AppError("prompt_too_long", "Keep the prompt under 2000 characters.")
    data = await read_upload(file)
    mime = sniff_image(data)
    provider, remote_model = model_router.resolve(model, vision=True)
    image = ImageInput(mime=mime, data=base64.b64encode(data).decode("ascii"))
    text = await provider.analyze_image(image, prompt, remote_model)
    info = model_router.info_for(model_router.model_id_for(model, True))
    return VisionResult(
        text=text,
        model=str(info["id"]) if info else "",
        provider=provider.name,
    )


@router.post("/api/v1/documents/ingest", response_model=DocumentIngestResponse, status_code=201)
async def ingest_document(
    request: Request,
    file: UploadFile = File(...),
    language: str = Form("eng"),
    user: AuthUser = Depends(user_required),
) -> DocumentIngestResponse:
    """Extract, chunk and store a document for retrieval and page-cited answers."""
    await enforce_rate(request, user.id, "ocr")
    if not persistence_available():
        raise AppError(
            "persistence_not_configured",
            "Document storage is not configured on the server. You can still extract and send the text.",
            503,
        )
    settings = get_settings()
    data = await read_upload(file)
    name = safe_name(file.filename)
    mime = validate_upload(data, name, settings.max_upload_mb)
    content_hash = hashlib.sha256(data).hexdigest()
    async with session_scope() as session:
        existing = (
            await session.execute(
                select(Document).where(
                    Document.user_id == user.id, Document.content_hash == content_hash
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            chunks = (
                await session.execute(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == existing.id)
                    .order_by(DocumentChunk.chunk_index)
                )
            ).scalars().all()
            preview = "\n\n".join(chunk.content for chunk in chunks)[:6000]
            return DocumentIngestResponse(
                id=existing.id,
                filename=existing.filename,
                mime=existing.mime,
                page_count=existing.page_count,
                char_count=existing.char_count,
                chunk_count=existing.chunk_count,
                created_at=existing.created_at.isoformat(),
                indexing_status=existing.indexing_status or "indexed",
                indexing_error=existing.indexing_error,
                indexed_at=existing.indexed_at.isoformat() if existing.indexed_at else None,
                engine="cached",
                truncated=existing.char_count > len(preview),
                duplicate=True,
                text=preview,
                pages=[],
            )
    extracted = await extract_document(data, mime, name, language)
    pages = [(page.page, page.text) for page in extracted.pages]
    chunks, over_limit = chunk_pages(
        pages,
        chunk_chars=settings.document_chunk_chars,
        overlap=settings.document_chunk_overlap,
        max_chunks=settings.max_document_chunks,
    )
    if not chunks:
        raise AppError("no_extractable_text", "No text could be read from this document.")

    async with session_scope() as session:
        await ensure_profile(session, user.id, user.email)
        partial = bool(extracted.truncated or over_limit)
        document = Document(
            user_id=user.id,
            filename=name,
            mime=mime,
            content_hash=content_hash,
            page_count=max(1, len(extracted.pages)),
            char_count=extracted.char_count,
            chunk_count=len(chunks),
            indexing_status="partially_indexed" if partial else "indexed",
            indexed_at=datetime.now(timezone.utc),
        )
        session.add(document)
        await session.flush()
        for chunk in chunks:
            session.add(
                DocumentChunk(
                    document_id=document.id,
                    page=chunk.page,
                    chunk_index=chunk.index,
                    content=chunk.content,
                )
            )
        await session.commit()
        await session.refresh(document)
        return DocumentIngestResponse(
            id=document.id,
            filename=document.filename,
            mime=document.mime,
            page_count=document.page_count,
            char_count=document.char_count,
            chunk_count=len(chunks),
            created_at=document.created_at.isoformat(),
            indexing_status=document.indexing_status,
            indexed_at=document.indexed_at.isoformat() if document.indexed_at else None,
            engine=extracted.engine,
            truncated=extracted.truncated or over_limit,
            duplicate=False,
            text=extracted.text[:6000],
            pages=[
                page.model_copy(update={"text": page.text[:2000]})
                for page in extracted.pages[:50]
            ],
        )


@router.get("/api/v1/documents", response_model=DocumentList)
async def list_documents(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> DocumentList:
    rows = await session.execute(
        select(Document)
        .where(Document.user_id == user.id)
        .order_by(Document.created_at.desc())
        .limit(50)
    )
    return DocumentList(
        documents=[
            DocumentSummary(
                id=row.id,
                filename=row.filename,
                mime=row.mime,
                page_count=row.page_count,
                char_count=row.char_count,
                chunk_count=row.chunk_count,
                created_at=row.created_at.isoformat(),
                indexing_status=row.indexing_status or "indexed",
                indexing_error=row.indexing_error,
                indexed_at=row.indexed_at.isoformat() if row.indexed_at else None,
            )
            for row in rows.scalars().all()
        ]
    )


@router.post("/api/v1/documents/search", response_model=DocumentSearchResponse)
async def search_document(
    payload: DocumentSearchRequest,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> DocumentSearchResponse:
    outcome = await retrieve(
        session,
        user.id,
        payload.query,
        settings=get_settings(),
        document_ids=payload.document_ids or None,
        mode=payload.mode,
        limit=payload.top_k,
        min_score=payload.min_score,
    )
    return DocumentSearchResponse(
        hits=outcome.hits,
        searched_documents=outcome.documents_searched,
        retrieval=outcome.method,
        retrieval_metadata=outcome.public_metadata(),
    )


@router.post("/api/v1/documents/{document_id}/reindex", response_model=EmbedResponse)
async def reindex_document(
    document_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> EmbedResponse:
    """Idempotent retry: re-embeds only missing or changed chunks."""
    document = await session.get(Document, document_id)
    if document is None or document.user_id != user.id:
        raise AppError("document_not_found", "Document not found.", 404)
    settings = get_settings()
    service = EmbeddingService(settings)
    if not service.configured:
        raise AppError(
            "embedding_not_configured",
            "No embedding model is configured on the server. Set EMBEDDING_MODEL_ID.",
            503,
        )
    try:
        embedded_count, model_id, dimensions = await index_document(
            session, user.id, document.id, service, settings
        )
    except AppError as exc:
        document.indexing_status = "failed"
        document.indexing_error = str(exc.message)[:400]
        await session.commit()
        raise
    document.indexing_status = (
        "partially_indexed" if document.chunk_count >= settings.max_document_chunks else "indexed"
    )
    document.indexing_error = None
    document.indexed_at = datetime.now(timezone.utc)
    await session.commit()
    return EmbedResponse(
        document_id=document.id,
        chunk_count=embedded_count,
        model_id=model_id,
        dimensions=dimensions,
    )


@router.get("/api/v1/documents/{document_id}/pages", response_model=DocumentPagesResponse)
async def document_pages(
    document_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> DocumentPagesResponse:
    """Owner-only source inspection for citations and page navigation."""
    document = await session.get(Document, document_id)
    if document is None or document.user_id != user.id:
        raise AppError("document_not_found", "Document not found.", 404)
    chunks = (
        await session.execute(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document.id)
            .order_by(DocumentChunk.page, DocumentChunk.chunk_index)
            .limit(200)
        )
    ).scalars().all()
    by_page: dict[int, list[str]] = {}
    for chunk in chunks:
        by_page.setdefault(int(chunk.page), []).append(chunk.content)
    pages = [
        PageText(page=page, text="\n\n".join(parts)[:4000], method="text")
        for page, parts in sorted(by_page.items())
    ]
    return DocumentPagesResponse(
        document_id=document.id,
        filename=document.filename,
        indexing_status=document.indexing_status or "indexed",
        pages=pages,
        truncated=len(chunks) >= 200,
    )


@router.post("/api/v1/documents/{document_id}/embed", response_model=EmbedResponse)
async def embed_document(
    document_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> EmbedResponse:
    document = await session.get(Document, document_id)
    if document is None or document.user_id != user.id:
        raise AppError("document_not_found", "Document not found.", 404)
    settings = get_settings()
    service = EmbeddingService(settings)
    if not service.configured:
        raise AppError(
            "embedding_not_configured",
            "No embedding model is configured on the server. Set EMBEDDING_MODEL_ID.",
            503,
        )
    embedded_count, model_id, dimensions = await index_document(
        session, user.id, document.id, service, settings
    )
    return EmbedResponse(
        document_id=document.id,
        chunk_count=embedded_count,
        model_id=model_id,
        dimensions=dimensions,
    )


async def _collection_response(session: AsyncSession, user_id: str, collection_id: str) -> CollectionSummary:
    from app.services.semantic_index import collection_document_ids

    collection = await session.get(DocumentCollection, collection_id)
    if collection is None or collection.user_id != user_id:
        raise AppError("collection_not_found", "Collection not found.", 404)
    ids = await collection_document_ids(session, user_id, collection_id)
    return CollectionSummary(id=collection.id, name=collection.name, document_ids=ids)


@router.post("/api/v1/collections", response_model=CollectionSummary)
async def collection_create_route(
    payload: CollectionCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> CollectionSummary:
    collection = await create_collection(session, user.id, payload.name)
    return CollectionSummary(id=collection.id, name=collection.name, document_ids=[])


@router.get("/api/v1/collections", response_model=CollectionList)
async def collection_list_route(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> CollectionList:
    rows = await list_collections(session, user.id)
    summaries = []
    for row in rows:
        summaries.append(await _collection_response(session, user.id, row.id))
    return CollectionList(collections=summaries)


@router.patch("/api/v1/collections/{collection_id}", response_model=CollectionSummary)
async def collection_rename_route(
    collection_id: str,
    payload: CollectionRename,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> CollectionSummary:
    await rename_collection(session, user.id, collection_id, payload.name)
    return await _collection_response(session, user.id, collection_id)


@router.delete("/api/v1/collections/{collection_id}", status_code=204)
async def collection_delete_route(
    collection_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> None:
    await delete_collection(session, user.id, collection_id)


@router.post("/api/v1/collections/{collection_id}/documents", response_model=CollectionSummary)
async def collection_add_route(
    collection_id: str,
    payload: CollectionDocuments,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> CollectionSummary:
    await add_documents_to_collection(session, user.id, collection_id, payload.document_ids)
    return await _collection_response(session, user.id, collection_id)


@router.delete("/api/v1/collections/{collection_id}/documents", response_model=CollectionSummary)
async def collection_remove_route(
    collection_id: str,
    payload: CollectionDocuments,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> CollectionSummary:
    await remove_documents_from_collection(session, user.id, collection_id, payload.document_ids)
    return await _collection_response(session, user.id, collection_id)


@router.post("/api/v1/collections/{collection_id}/search", response_model=DocumentSearchResponse)
async def collection_search_route(
    collection_id: str,
    payload: CollectionSearchRequest,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> DocumentSearchResponse:
    outcome = await retrieve(
        session,
        user.id,
        payload.query,
        settings=get_settings(),
        collection_id=collection_id,
        mode=payload.mode,
        limit=payload.top_k,
    )
    return DocumentSearchResponse(
        hits=outcome.hits,
        searched_documents=outcome.documents_searched,
        retrieval=outcome.method,
        retrieval_metadata=outcome.public_metadata(),
    )


@router.post("/api/v1/rerank", response_model=RerankResponse)
async def rerank_route(
    payload: RerankRequest,
    user: AuthUser = Depends(user_required),
) -> RerankResponse:
    service = RerankingService(get_settings())
    return await service.rerank(payload.query, payload.passages)


@router.delete("/api/v1/documents/{document_id}", status_code=204)
async def delete_document(
    document_id: str,
    user: AuthUser = Depends(user_required),
) -> None:
    async with session_scope() as session:
        document = await session.get(Document, document_id)
        if document is None or document.user_id != user.id:
            raise AppError("document_not_found", "Document not found.", 404)
        await session.delete(document)
        await session.commit()
