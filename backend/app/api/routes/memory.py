"""User-controlled memory: explicit save, view, edit, delete and clear."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete as sql_delete
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.models import MemoryEntry
from app.database.session import get_session
from app.schemas.phase11 import MemoryCreate, MemoryUpdate
from app.services.workspace import (
    ensure_preferences,
    ensure_profile_row,
    memory_payload,
    owned_memory,
    owned_project,
)

router = APIRouter(prefix="/api/v1/memory", tags=["memory"])


@router.get("")
async def list_memory(
    scope: str | None = Query(default=None, pattern="^(global|project)$"),
    project_id: str | None = Query(default=None, max_length=64),
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    preferences = await ensure_preferences(session, user.id, user.email)
    statement = select(MemoryEntry).where(MemoryEntry.user_id == user.id)
    if scope:
        statement = statement.where(MemoryEntry.scope == scope)
    if project_id:
        project = await owned_project(session, project_id, user.id)
        statement = statement.where(MemoryEntry.project_id == project.id)
    rows = (
        await session.execute(statement.order_by(MemoryEntry.updated_at.desc()).limit(200))
    ).scalars().all()
    await session.commit()
    return {
        "memory_enabled": bool(preferences.memory_enabled),
        "entries": [memory_payload(row) for row in rows],
    }


@router.post("", status_code=201)
async def create_memory(
    payload: MemoryCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await ensure_profile_row(session, user.id, user.email)
    project_id: str | None = None
    if payload.scope == "project":
        if not payload.project_id:
            raise AppError("project_required", "Choose a project for project memory.", 400)
        project = await owned_project(session, payload.project_id, user.id)
        project_id = project.id
    elif payload.project_id:
        raise AppError("invalid_scope", "Global memory cannot target a project.", 400)
    row = MemoryEntry(
        user_id=user.id,
        scope=payload.scope,
        project_id=project_id,
        content=payload.content,
        source=payload.source.strip() or "manual",
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return memory_payload(row)


@router.patch("/{memory_id}")
async def update_memory(
    memory_id: str,
    payload: MemoryUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    row = await owned_memory(session, memory_id, user.id)
    row.content = payload.content
    await session.commit()
    await session.refresh(row)
    return memory_payload(row)


@router.delete("", status_code=200)
async def clear_memory(
    scope: str = Query(default="all", pattern="^(all|global|project)$"),
    project_id: str | None = Query(default=None, max_length=64),
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    statement = sql_delete(MemoryEntry).where(MemoryEntry.user_id == user.id)
    if scope == "global":
        statement = statement.where(MemoryEntry.scope == "global")
    elif scope == "project":
        if not project_id:
            raise AppError("project_required", "Choose a project to clear project memory.", 400)
        project = await owned_project(session, project_id, user.id)
        statement = statement.where(
            MemoryEntry.scope == "project", MemoryEntry.project_id == project.id
        )
    result = await session.execute(statement)
    await session.commit()
    return {"deleted": int(result.rowcount or 0)}


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(
    memory_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> None:
    row = await owned_memory(session, memory_id, user.id)
    await session.delete(row)
    await session.commit()
