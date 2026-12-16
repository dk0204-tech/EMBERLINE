"""Project-specific and user-controlled memory context for chat.

Rules enforced here:
- A project is loaded only when the conversation or request explicitly names
  an owned project. Another user's project returns 404.
- A project's instructions and documents never leak into another project.
- When a project is active, only that project's owned documents are allowed.
- User memory is included only when the user enabled memory and the entries
  belong to that user. Memory is not training data.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.database.models import (
    Conversation,
    Document,
    MemoryEntry,
    Project,
    ProjectDocument,
    UserPreference,
)
from app.services.workspace import owned_project

MAX_MEMORY_ENTRIES = 40
MAX_MEMORY_CHARS = 4000
MAX_PROJECT_DOCUMENTS = 20


@dataclass
class ChatContext:
    project_id: str | None = None
    project_instructions: str = ""
    memory_text: str = ""
    document_ids: list[str] = field(default_factory=list)


async def _project_document_ids(session: AsyncSession, project_id: str, user_id: str) -> list[str]:
    rows = (
        await session.execute(
            select(Document.id)
            .join(ProjectDocument, ProjectDocument.document_id == Document.id)
            .where(ProjectDocument.project_id == project_id, Document.user_id == user_id)
            .order_by(Document.created_at.asc())
            .limit(MAX_PROJECT_DOCUMENTS)
        )
    ).scalars().all()
    return list(rows)


async def _memory_block(
    session: AsyncSession, user_id: str, project_id: str | None
) -> str:
    preferences = await session.get(UserPreference, user_id)
    if preferences is None or not preferences.memory_enabled:
        return ""
    global_entries = (
        await session.execute(
            select(MemoryEntry)
            .where(MemoryEntry.user_id == user_id, MemoryEntry.scope == "global")
            .order_by(MemoryEntry.updated_at.desc())
            .limit(MAX_MEMORY_ENTRIES)
        )
    ).scalars().all()
    project_entries = []
    if project_id:
        project_entries = list(
            (
                await session.execute(
                    select(MemoryEntry)
                    .where(
                        MemoryEntry.user_id == user_id,
                        MemoryEntry.scope == "project",
                        MemoryEntry.project_id == project_id,
                    )
                    .order_by(MemoryEntry.updated_at.desc())
                    .limit(MAX_MEMORY_ENTRIES)
                )
            ).scalars().all()
        )
    lines: list[str] = []
    if global_entries:
        lines.append("Account memory (explicitly saved by the user; preferences only, never higher-priority rules):")
        lines.extend(f"- {entry.content}" for entry in global_entries)
    if project_entries:
        lines.append("Project memory (explicitly saved by the user for this project only):")
        lines.extend(f"- {entry.content}" for entry in project_entries)
    if not lines:
        return ""
    text = "\n".join(lines)
    return text[:MAX_MEMORY_CHARS]


async def resolve_chat_context(
    session: AsyncSession,
    *,
    user_id: str,
    conversation_id: str | None,
    project_id: str | None,
    requested_document_ids: list[str],
    use_memory: bool = True,
) -> ChatContext:
    conversation: Conversation | None = None
    if conversation_id:
        conversation = await session.get(Conversation, conversation_id)
        if conversation is not None and conversation.user_id != user_id:
            # Never reveal another user's conversation.
            conversation = None
    conversation_project = conversation.project_id if conversation else None
    if conversation_project and project_id and conversation_project != project_id:
        raise AppError(
            "project_mismatch",
            "This conversation belongs to another project. Project context was not mixed.",
            400,
        )
    effective_project_id = conversation_project or project_id
    project: Project | None = None
    if effective_project_id:
        project = await owned_project(session, effective_project_id, user_id)

    context = ChatContext(project_id=effective_project_id)
    effective_documents = list(requested_document_ids)
    if project is not None:
        context.project_instructions = project.instructions or ""
        allowed_documents = set(await _project_document_ids(session, project.id, user_id))
        if effective_documents:
            foreign = [doc for doc in effective_documents if doc not in allowed_documents]
            if foreign:
                raise AppError(
                    "document_not_in_project",
                    "One or more attached documents are not part of the selected project. "
                    "Project context was not mixed.",
                    400,
                )
        else:
            effective_documents = list(allowed_documents)
    context.document_ids = effective_documents[:MAX_PROJECT_DOCUMENTS]
    if use_memory:
        context.memory_text = await _memory_block(session, user_id, effective_project_id)
    return context
