"""Prompt Studio: reusable prompts, variables, preview and version history."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.models import PromptVersion, SavedPrompt
from app.database.session import get_session
from app.schemas.phase11 import (
    PromptCreate,
    PromptDuplicateRequest,
    PromptRenderRequest,
    PromptUpdate,
)
from app.services.prompts import render_prompt
from app.services.workspace import (
    ensure_profile_row,
    owned_prompt,
    prompt_payload,
    prompt_version_payload,
)

router = APIRouter(prefix="/api/v1/prompts", tags=["prompts"])


def _pattern(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("")
async def list_prompts(
    q: str | None = Query(default=None, max_length=120),
    category: str | None = Query(default=None, max_length=80),
    favorite: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    statement = select(SavedPrompt).where(SavedPrompt.user_id == user.id)
    count_statement = select(func.count(SavedPrompt.id)).where(SavedPrompt.user_id == user.id)
    if q and q.strip():
        pattern = _pattern(q.strip())
        condition = or_(
            SavedPrompt.title.ilike(pattern, escape="\\"),
            SavedPrompt.description.ilike(pattern, escape="\\"),
            SavedPrompt.body.ilike(pattern, escape="\\"),
        )
        statement = statement.where(condition)
        count_statement = count_statement.where(condition)
    if category and category.strip():
        statement = statement.where(SavedPrompt.category == category.strip())
        count_statement = count_statement.where(SavedPrompt.category == category.strip())
    if favorite is not None:
        statement = statement.where(SavedPrompt.favorite.is_(favorite))
        count_statement = count_statement.where(SavedPrompt.favorite.is_(favorite))
    total = int((await session.execute(count_statement)).scalar_one())
    rows = (
        await session.execute(
            statement.order_by(SavedPrompt.favorite.desc(), SavedPrompt.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return {"prompts": [prompt_payload(row) for row in rows], "total": total}


@router.post("", status_code=201)
async def create_prompt(
    payload: PromptCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await ensure_profile_row(session, user.id, user.email)
    prompt = SavedPrompt(
        user_id=user.id,
        title=payload.title,
        description=payload.description,
        body=payload.body,
        category=payload.category.strip() or "general",
        tags=payload.tags,
        favorite=payload.favorite,
        current_version=1,
    )
    session.add(prompt)
    await session.flush()
    session.add(PromptVersion(prompt_id=prompt.id, version=1, title=prompt.title, body=prompt.body))
    await session.commit()
    await session.refresh(prompt)
    return prompt_payload(prompt)


@router.get("/{prompt_id}")
async def get_prompt(
    prompt_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    prompt = await owned_prompt(session, prompt_id, user.id)
    versions = (
        await session.execute(
            select(PromptVersion)
            .where(PromptVersion.prompt_id == prompt.id)
            .order_by(PromptVersion.version.desc())
        )
    ).scalars().all()
    payload = prompt_payload(prompt)
    payload["versions"] = [prompt_version_payload(v) for v in versions]
    return payload


@router.get("/{prompt_id}/versions")
async def list_versions(
    prompt_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    prompt = await owned_prompt(session, prompt_id, user.id)
    versions = (
        await session.execute(
            select(PromptVersion)
            .where(PromptVersion.prompt_id == prompt.id)
            .order_by(PromptVersion.version.desc())
        )
    ).scalars().all()
    return {"versions": [prompt_version_payload(v) for v in versions]}


@router.patch("/{prompt_id}")
async def update_prompt(
    prompt_id: str,
    payload: PromptUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    prompt = await owned_prompt(session, prompt_id, user.id)
    fields = payload.model_fields_set
    body_or_title_changed = False
    if "title" in fields and payload.title is not None:
        body_or_title_changed = body_or_title_changed or payload.title != prompt.title
        prompt.title = payload.title
    if "body" in fields and payload.body is not None:
        body_or_title_changed = body_or_title_changed or payload.body != prompt.body
        prompt.body = payload.body
    if "description" in fields and payload.description is not None:
        prompt.description = payload.description
    if "category" in fields and payload.category is not None:
        prompt.category = payload.category.strip() or "general"
    if "tags" in fields and payload.tags is not None:
        prompt.tags = payload.tags
    if "favorite" in fields and payload.favorite is not None:
        prompt.favorite = payload.favorite
    if body_or_title_changed:
        prompt.current_version += 1
        session.add(
            PromptVersion(
                prompt_id=prompt.id,
                version=prompt.current_version,
                title=prompt.title,
                body=prompt.body,
            )
        )
    await session.commit()
    await session.refresh(prompt)
    return prompt_payload(prompt)


@router.post("/{prompt_id}/duplicate", status_code=201)
async def duplicate_prompt(
    prompt_id: str,
    payload: PromptDuplicateRequest,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    source = await owned_prompt(session, prompt_id, user.id)
    title = (payload.title or f"{source.title} (copy)")[:160]
    copy = SavedPrompt(
        user_id=user.id,
        title=title,
        description=source.description,
        body=source.body,
        category=source.category,
        tags=list(source.tags) if isinstance(source.tags, list) else [],
        favorite=False,
        current_version=1,
    )
    session.add(copy)
    await session.flush()
    session.add(PromptVersion(prompt_id=copy.id, version=1, title=copy.title, body=copy.body))
    await session.commit()
    await session.refresh(copy)
    return prompt_payload(copy)


@router.post("/{prompt_id}/render")
async def render(
    prompt_id: str,
    payload: PromptRenderRequest,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    prompt = await owned_prompt(session, prompt_id, user.id)
    if len(payload.values) > 40:
        raise AppError("too_many_values", "Too many variable values.", 400)
    return render_prompt(prompt.body, payload.values)


@router.post("/{prompt_id}/restore/{version}")
async def restore_version(
    prompt_id: str,
    version: int,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    prompt = await owned_prompt(session, prompt_id, user.id)
    row = (
        await session.execute(
            select(PromptVersion).where(
                PromptVersion.prompt_id == prompt.id, PromptVersion.version == version
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise AppError("version_not_found", "Prompt version not found.", 404)
    prompt.title = row.title
    prompt.body = row.body
    prompt.current_version += 1
    session.add(
        PromptVersion(
            prompt_id=prompt.id,
            version=prompt.current_version,
            title=prompt.title,
            body=prompt.body,
        )
    )
    await session.commit()
    await session.refresh(prompt)
    return prompt_payload(prompt)


@router.delete("/{prompt_id}", status_code=204)
async def delete_prompt(
    prompt_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> None:
    prompt = await owned_prompt(session, prompt_id, user.id)
    versions = (
        await session.execute(select(PromptVersion).where(PromptVersion.prompt_id == prompt.id))
    ).scalars().all()
    for row in versions:
        await session.delete(row)
    await session.delete(prompt)
    await session.commit()
