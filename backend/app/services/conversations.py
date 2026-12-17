from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.database.models import Conversation, Message, Profile
from app.schemas.conversation import ConversationOut


def title_from(text: str) -> str:
    clean = " ".join(text.split())
    if not clean:
        return "Image conversation"
    return clean[:60] + ("..." if len(clean) > 60 else "")


async def ensure_profile(session: AsyncSession, user_id: str, email: str | None) -> None:
    profile = await session.get(Profile, user_id)
    if profile is None:
        session.add(Profile(id=user_id, email=email))
        await session.flush()
    elif email and profile.email != email:
        profile.email = email


async def owned_conversation(
    session: AsyncSession, conversation_id: str, user_id: str
) -> Conversation:
    conversation = await session.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        # Do not reveal whether another user's conversation exists.
        raise AppError("conversation_not_found", "Conversation not found.", 404)
    return conversation


async def list_conversations(session: AsyncSession, user_id: str) -> list[ConversationOut]:
    counts = (
        select(Message.conversation_id, func.count(Message.id).label("count"))
        .group_by(Message.conversation_id)
        .subquery()
    )
    rows = await session.execute(
        select(Conversation, func.coalesce(counts.c.count, 0))
        .outerjoin(counts, counts.c.conversation_id == Conversation.id)
        .where(Conversation.user_id == user_id, Conversation.archived.is_(False))
        .order_by(Conversation.updated_at.desc())
        .limit(100)
    )
    result: list[ConversationOut] = []
    for conversation, count in rows.all():
        item = ConversationOut.model_validate(conversation)
        item.message_count = int(count)
        result.append(item)
    return result


async def save_turn(
    session: AsyncSession,
    user_id: str | None,
    email: str | None,
    conversation_id: str | None,
    user_content: str,
    assistant_content: str,
    model: str,
    attachments: list[dict] | None,
    project_id: str | None = None,
    assistant_attachments: list[dict] | None = None,
) -> str | None:
    """Persist one exchange. Returns the conversation id, or None without auth."""
    if not user_id:
        return conversation_id
    await ensure_profile(session, user_id, email)
    conversation: Conversation | None = None
    if conversation_id:
        try:
            conversation = await owned_conversation(session, conversation_id, user_id)
        except AppError:
            conversation = None
    if conversation is None:
        conversation = Conversation(
            user_id=user_id,
            title=title_from(user_content) if user_content else title_from(assistant_content),
            model=model,
            project_id=project_id,
        )
        session.add(conversation)
        await session.flush()
    elif conversation.project_id is None and project_id:
        # Project ownership was checked before the chat request started.
        conversation.project_id = project_id
    conversation.updated_at = func.now()
    session.add(
        Message(
            conversation_id=conversation.id,
            role="user",
            content=user_content,
            attachments=attachments,
        )
    )
    session.add(
        Message(
            conversation_id=conversation.id,
            role="assistant",
            content=assistant_content,
            model=model,
            attachments=assistant_attachments or None,
        )
    )
    await session.commit()
    return conversation.id
