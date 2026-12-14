"""Browser-local ONNX catalogue endpoints.

These endpoints return metadata only. They never download weights, execute
repository code or start inference.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.auth.deps import AuthUser, user_if_present
from app.core.errors import AppError
from app.core.rate_limit import enforce_rate
from app.services.local_catalogue import LocalModelCatalogue

router = APIRouter(tags=["local-models"])


def get_local_catalogue(request: Request) -> LocalModelCatalogue:
    return request.app.state.local_catalogue


@router.get("/api/v1/local-models")
async def discover_local_models(
    request: Request,
    q: str | None = Query(default=None, max_length=100),
    architecture: str | None = Query(default=None, max_length=64),
    quantization: str | None = Query(default=None, max_length=16),
    compatibility: str | None = Query(default=None, max_length=24),
    max_size_mb: int | None = Query(default=None, ge=1, le=50_000),
    sort: str = Query(default="downloads", max_length=24),
    limit: int = Query(default=12, ge=1, le=24),
    user: AuthUser | None = Depends(user_if_present),
    catalogue: LocalModelCatalogue = Depends(get_local_catalogue),
) -> dict[str, object]:
    await enforce_rate(request, user.id if user else None, "hub")
    return await catalogue.discover(
        q=q,
        architecture=architecture,
        quantization=quantization,
        compatibility=compatibility,
        max_size_mb=max_size_mb,
        sort=sort,
        limit=limit,
    )


@router.get("/api/v1/local-models/{model_id:path}")
async def local_model_detail(
    model_id: str,
    request: Request,
    user: AuthUser | None = Depends(user_if_present),
    catalogue: LocalModelCatalogue = Depends(get_local_catalogue),
) -> dict[str, object]:
    if len(model_id) > 200:
        raise AppError("invalid_model_id", "Use a repository id such as org/model.", 400)
    await enforce_rate(request, user.id if user else None, "hub")
    return await catalogue.detail(model_id)
