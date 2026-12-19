"""Owner-scoped workspace search."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthUser, user_required
from app.database.session import get_session
from app.services.search import search_owned

router = APIRouter(tags=["search"])


@router.get("/api/v1/search")
async def search(
    q: str = Query(min_length=1, max_length=120),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    return await search_owned(session, user.id, q, limit=limit, offset=offset)
