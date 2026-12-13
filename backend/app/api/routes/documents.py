from __future__ import annotations

import base64
import hashlib
import logging

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_router
from app.auth.deps import AuthUser, user_optional, user_required
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import enforce_rate
from app.core.security import sniff_image, validate_upload
from app.database.models import Document, DocumentChunk
from app.database.session import get_session, persistence_available, session_scope
from app.providers.base import ImageInput
from app.providers.router import ModelRouter
from app.schemas.documents import (
    DocumentIngestResponse,
    DocumentList,
    DocumentSearchRequest,
    DocumentSearchResponse,
    DocumentSummary,
    OcrResult,
    VisionResult,
)
from app.services.conversations import ensure_profile
from app.services.document_index import chunk_pages, search_chunks
from app.services.ocr import extract_document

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
        document = Document(
            user_id=user.id,
            filename=name,
            mime=mime,
            content_hash=content_hash,
            page_count=max(1, len(extracted.pages)),
            char_count=extracted.char_count,
            chunk_count=len(chunks),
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
            chunk_count=document.chunk_count,
            created_at=document.created_at.isoformat(),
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
    hits, method = await search_chunks(
        session,
        user.id,
        payload.query,
        payload.document_ids,
        limit=get_settings().retrieval_chunks,
    )
    statement = select(func.count(Document.id)).where(Document.user_id == user.id)
    if payload.document_ids:
        statement = statement.where(Document.id.in_(payload.document_ids))
    count = int((await session.execute(statement)).scalar_one())
    return DocumentSearchResponse(hits=hits, searched_documents=count, retrieval=method)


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
