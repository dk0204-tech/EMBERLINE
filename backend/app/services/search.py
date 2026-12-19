"""Owner-scoped search across conversations, projects, prompts and documents."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.database.models import (
    Conversation,
    Document,
    DocumentChunk,
    Message,
    Project,
    SavedPrompt,
)


def _pattern(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _when(value: datetime | None) -> float:
    return value.timestamp() if value else 0.0


async def search_owned(
    session: AsyncSession,
    user_id: str,
    query: str,
    *,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    clean = " ".join((query or "").split())
    if not clean:
        raise AppError("search_query_required", "Enter a search term.", 400)
    if len(clean) > 120:
        raise AppError("search_query_too_long", "Keep the search term under 120 characters.", 400)
    limit = max(1, min(limit, 50))
    offset = max(0, offset)
    pattern = _pattern(clean)
    fetch = offset + limit

    results: list[dict[str, Any]] = []
    total = 0

    # Conversations: title or message content.
    matched_messages = select(Message.conversation_id).where(
        Message.content.ilike(pattern, escape="\\")
    )
    conversation_filter = or_(
        Conversation.title.ilike(pattern, escape="\\"),
        Conversation.id.in_(matched_messages),
    )
    total += int(
        (
            await session.execute(
                select(func.count(Conversation.id)).where(
                    Conversation.user_id == user_id, conversation_filter
                )
            )
        ).scalar_one()
    )
    conversations = (
        await session.execute(
            select(Conversation)
            .where(Conversation.user_id == user_id, conversation_filter)
            .order_by(Conversation.updated_at.desc())
            .limit(fetch)
        )
    ).scalars().all()
    for item in conversations:
        snippet = item.title
        if not item.title.lower().count(clean.lower()):
            message = (
                await session.execute(
                    select(Message.content)
                    .where(
                        Message.conversation_id == item.id,
                        Message.content.ilike(pattern, escape="\\"),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if message:
                snippet = message[:160]
        results.append(
            {
                "type": "conversation",
                "id": item.id,
                "title": item.title,
                "snippet": snippet,
                "updated_at": item.updated_at.isoformat() if item.updated_at else None,
                "_when": _when(item.updated_at),
                "project_id": item.project_id,
            }
        )

    # Projects.
    project_filter = or_(
        Project.name.ilike(pattern, escape="\\"),
        Project.description.ilike(pattern, escape="\\"),
        Project.instructions.ilike(pattern, escape="\\"),
    )
    total += int(
        (
            await session.execute(
                select(func.count(Project.id)).where(Project.user_id == user_id, project_filter)
            )
        ).scalar_one()
    )
    projects = (
        await session.execute(
            select(Project)
            .where(Project.user_id == user_id, project_filter)
            .order_by(Project.updated_at.desc())
            .limit(fetch)
        )
    ).scalars().all()
    for item in projects:
        results.append(
            {
                "type": "project",
                "id": item.id,
                "title": item.name,
                "snippet": (item.description or item.instructions or "")[:160],
                "updated_at": item.updated_at.isoformat() if item.updated_at else None,
                "_when": _when(item.updated_at),
            }
        )

    # Saved prompts.
    prompt_filter = or_(
        SavedPrompt.title.ilike(pattern, escape="\\"),
        SavedPrompt.description.ilike(pattern, escape="\\"),
        SavedPrompt.body.ilike(pattern, escape="\\"),
    )
    total += int(
        (
            await session.execute(
                select(func.count(SavedPrompt.id)).where(
                    SavedPrompt.user_id == user_id, prompt_filter
                )
            )
        ).scalar_one()
    )
    prompts = (
        await session.execute(
            select(SavedPrompt)
            .where(SavedPrompt.user_id == user_id, prompt_filter)
            .order_by(SavedPrompt.updated_at.desc())
            .limit(fetch)
        )
    ).scalars().all()
    for item in prompts:
        results.append(
            {
                "type": "prompt",
                "id": item.id,
                "title": item.title,
                "snippet": (item.description or item.body or "")[:160],
                "updated_at": item.updated_at.isoformat() if item.updated_at else None,
                "_when": _when(item.updated_at),
            }
        )

    # User-owned documents: filename or chunk content.
    matched_chunks = select(DocumentChunk.document_id).where(
        DocumentChunk.content.ilike(pattern, escape="\\")
    )
    document_filter = or_(
        Document.filename.ilike(pattern, escape="\\"),
        Document.id.in_(matched_chunks),
    )
    total += int(
        (
            await session.execute(
                select(func.count(Document.id)).where(
                    Document.user_id == user_id, document_filter
                )
            )
        ).scalar_one()
    )
    documents = (
        await session.execute(
            select(Document)
            .where(Document.user_id == user_id, document_filter)
            .order_by(Document.created_at.desc())
            .limit(fetch)
        )
    ).scalars().all()
    for item in documents:
        snippet = item.filename
        if clean.lower() not in item.filename.lower():
            chunk = (
                await session.execute(
                    select(DocumentChunk.content)
                    .where(
                        DocumentChunk.document_id == item.id,
                        DocumentChunk.content.ilike(pattern, escape="\\"),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if chunk:
                snippet = chunk[:160]
        results.append(
            {
                "type": "document",
                "id": item.id,
                "title": item.filename,
                "snippet": snippet,
                "updated_at": item.created_at.isoformat() if item.created_at else None,
                "_when": _when(item.created_at),
            }
        )

    results.sort(key=lambda item: item["_when"], reverse=True)
    page = results[offset : offset + limit]
    for item in page:
        item.pop("_when", None)
    return {"query": clean, "results": page, "total": total, "limit": limit, "offset": offset}
