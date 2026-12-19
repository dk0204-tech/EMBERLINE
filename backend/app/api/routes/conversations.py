from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_storage
from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.models import Conversation, Message
from app.database.session import get_session
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetail,
    ConversationList,
    ConversationOut,
    ConversationUpdate,
    MessageOut,
)
from app.services.conversations import (
    ensure_profile,
    list_conversations,
    owned_conversation,
)
from app.services.workspace import owned_project
from app.storage.supabase import SupabaseStorage

router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


@router.get("", response_model=ConversationList)
async def get_conversations(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> ConversationList:
    return ConversationList(conversations=await list_conversations(session, user.id))


@router.post("", response_model=ConversationOut, status_code=201)
async def create_conversation(
    payload: ConversationCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> ConversationOut:
    await ensure_profile(session, user.id, user.email)
    project_id = None
    if payload.project_id:
        project = await owned_project(session, payload.project_id, user.id)
        project_id = project.id
    conversation = Conversation(
        user_id=user.id, title=payload.title, model=payload.model, project_id=project_id
    )
    session.add(conversation)
    await session.commit()
    await session.refresh(conversation)
    return ConversationOut.model_validate(conversation)


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
    storage: SupabaseStorage = Depends(get_storage),
) -> ConversationDetail:
    conversation = await owned_conversation(session, conversation_id, user.id)
    rows = await session.execute(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at)
    )
    messages = list(rows.scalars().all())
    # Validate the scalar parent fields only: touching the unloaded ``messages``
    # relationship during async validation raises MissingGreenlet.
    base = ConversationOut.model_validate(conversation)
    detail = ConversationDetail(**base.model_dump(), messages=[])
    detail.messages = [MessageOut.model_validate(m) for m in messages]
    for message in detail.messages:
        if not message.attachments:
            continue
        enriched = []
        for item in message.attachments:
            entry = dict(item)
            path = entry.get("path")
            if isinstance(path, str) and path:
                entry["url"] = await storage.signed_url(user.id, path)
            enriched.append(entry)
        message.attachments = enriched
    detail.message_count = len(messages)
    return detail


@router.patch("/{conversation_id}", response_model=ConversationOut)
async def rename_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> ConversationOut:
    conversation = await owned_conversation(session, conversation_id, user.id)
    fields = payload.model_fields_set
    if "title" in fields and payload.title is not None:
        conversation.title = payload.title.strip()
    if "project_id" in fields:
        if payload.project_id:
            project = await owned_project(session, payload.project_id, user.id)
            conversation.project_id = project.id
        else:
            conversation.project_id = None
    await session.commit()
    await session.refresh(conversation)
    return ConversationOut.model_validate(conversation)


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> None:
    conversation = await owned_conversation(session, conversation_id, user.id)
    await session.delete(conversation)
    await session.commit()
