"""Project-specific and user-controlled memory context for chat.

Rules enforced here:
- A project is loaded only when the conversation or request explicitly names
  an owned project. Another user's project returns 404.
- A project's instructions and documents never leak into another project.
- When a project is active, only that project's owned documents and the
  documents in its attached collections are allowed.
- An explicit collection scope uses only that owned collection's documents.
- An explicit global scope never silently pulls in project documents.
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
    MemoryEntry,
    Project,
    UserPreference,
)
from app.services.knowledge import project_collection_ids, project_knowledge_document_ids
from app.services.semantic_index import collection_document_ids
from app.services.workspace import owned_project

MAX_MEMORY_ENTRIES = 40
MAX_MEMORY_CHARS = 4000
MAX_PROJECT_DOCUMENTS = 100


@dataclass
class ChatContext:
    project_id: str | None = None
    project_instructions: str = ""
    memory_text: str = ""
    document_ids: list[str] = field(default_factory=list)
    collection_ids: list[str] = field(default_factory=list)
    context_scope: str = "global"
    retrieval_scope: str = "global"
    scope_notice: str | None = None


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
    context_scope: str = "auto",
    collection_id: str | None = None,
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

    scope = context_scope if context_scope in {"auto", "project", "collection", "global"} else "auto"
    if scope == "project" and not project:
        raise AppError(
            "project_required",
            "Project knowledge scope needs an active project.",
            400,
        )
    if scope == "collection" and not collection_id:
        raise AppError("collection_required", "Collection scope needs a collection_id.", 400)
    if scope == "auto" and collection_id:
        scope = "collection"

    context = ChatContext(project_id=effective_project_id, context_scope=scope)
    if project is not None:
        context.project_instructions = project.instructions or ""

    requested = list(dict.fromkeys(requested_document_ids))
    effective: list[str] = []

    if scope == "global":
        context.retrieval_scope = "global"
        effective = requested
        if project is not None and not requested:
            context.scope_notice = (
                "Global scope is active. Project documents and collections were not used for retrieval."
            )
    elif scope == "collection":
        assert collection_id is not None
        collection_docs = await collection_document_ids(session, user_id, collection_id)
        if project is not None:
            attached = await project_collection_ids(session, user_id, project.id)
            if collection_id not in attached:
                raise AppError(
                    "collection_not_in_project",
                    "This collection is not attached to the active project. Project context was not mixed.",
                    400,
                )
        context.collection_ids = [collection_id]
        context.retrieval_scope = "project+collection" if project is not None else "collection"
        if requested:
            foreign = [doc for doc in requested if doc not in set(collection_docs)]
            if foreign:
                raise AppError(
                    "document_not_in_collection",
                    "One or more requested documents are not part of the selected collection.",
                    400,
                )
            effective = requested
        else:
            effective = collection_docs
        if not effective:
            context.scope_notice = "The selected collection has no documents yet."
    else:  # auto / project
        if project is not None:
            allowed = set(await project_knowledge_document_ids(session, user_id, project.id))
            context.collection_ids = await project_collection_ids(session, user_id, project.id)
            context.retrieval_scope = "project"
            if requested:
                foreign = [doc for doc in requested if doc not in allowed]
                if foreign:
                    raise AppError(
                        "document_not_in_project",
                        "One or more attached documents are not part of the selected project. "
                        "Project context was not mixed.",
                        400,
                    )
                effective = requested
            else:
                effective = sorted(allowed)
            if not effective:
                context.scope_notice = (
                    "No documents or collections are attached to this project. "
                    "Project chat answers without personal document retrieval."
                )
        else:
            context.retrieval_scope = "global"
            effective = requested

    context.document_ids = effective[:MAX_PROJECT_DOCUMENTS]
    if use_memory:
        context.memory_text = await _memory_block(session, user_id, effective_project_id)
    return context
