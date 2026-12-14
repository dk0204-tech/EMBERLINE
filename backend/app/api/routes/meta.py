from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_router, get_storage
from app.core.config import get_settings
from app.providers.router import ModelRouter
from app.storage.supabase import SupabaseStorage

router = APIRouter(tags=["meta"])


@router.get("/api/v1/config/public")
async def public_config() -> dict[str, object]:
    settings = get_settings()
    return {
        "app_name": settings.app_name,
        "version": settings.version,
        "auth_enabled": settings.supabase_configured,
        "guest_mode": settings.allow_guest,
        "persistence_enabled": settings.database_configured,
        "storage_enabled": settings.storage_configured,
        "image_generation_enabled": bool(
            settings.cloudflare_account_id and settings.cloudflare_api_token
        ),
        "ocr_enabled": shutil.which("tesseract") is not None,
        "max_upload_mb": settings.max_upload_mb,
        "max_pdf_pages": settings.max_pdf_pages,
        "privacy_url": "/privacy",
    }


@router.get("/api/v1/models")
async def models(model_router: ModelRouter = Depends(get_router)) -> dict[str, object]:
    await model_router.ensure_huggingface_catalog()
    return model_router.catalog_public()


@router.get("/api/v1/health/providers")
async def provider_health(
    request: Request,
    refresh: bool = False,
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    await model_router.ensure_huggingface_catalog(refresh=refresh)
    return {
        "providers": await model_router.health(refresh=refresh),
        "fallback_enabled": model_router.settings.allow_provider_fallback,
    }
