from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_router, get_storage
from app.auth.deps import AuthUser, user_if_present
from app.core.config import get_settings
from app.core.rate_limit import enforce_rate
from app.providers.router import ModelRouter
from app.services.product_identity import product_identity_payload
from app.storage.supabase import SupabaseStorage

router = APIRouter(tags=["meta"])

# Public display labels for image models. Never includes credentials.
IMAGE_MODEL_LABELS = {
    "@cf/black-forest-labs/flux-2-klein-4b": "FLUX.2 Klein 4B",
}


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
        "image_model": settings.cloudflare_image_model,
        "image_model_label": IMAGE_MODEL_LABELS.get(
            settings.cloudflare_image_model, settings.cloudflare_image_model
        ),
        "ocr_enabled": shutil.which("tesseract") is not None,
        "max_upload_mb": settings.max_upload_mb,
        "max_pdf_pages": settings.max_pdf_pages,
        "privacy_url": "/privacy",
        # Public, secret-free web search state. Never includes provider keys.
        "web_search": settings.web_search_status(),
        "product": product_identity_payload(),
    }


@router.get("/api/v1/models")
async def models(
    request: Request,
    refresh: bool = False,
    user: AuthUser | None = Depends(user_if_present),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    """Return the cached catalogue at once. Stale data refreshes in the background.

    Ordinary listing is public and never waits. ``?refresh=true`` asks for an
    immediate refresh and is strictly rate limited per identity. No operator
    role exists in this application, so a token is used only for identity
    when it is present and valid.
    """
    if refresh:
        await enforce_rate(request, user.id if user else None, "refresh")
    await model_router.ensure_huggingface_catalog(refresh=refresh)
    return model_router.catalog_public()


@router.get("/api/v1/health/providers")
async def provider_health(
    request: Request,
    refresh: bool = False,
    user: AuthUser | None = Depends(user_if_present),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    if refresh:
        await enforce_rate(request, user.id if user else None, "refresh")
    await model_router.ensure_huggingface_catalog(refresh=refresh)
    return {
        "providers": await model_router.health(refresh=refresh),
        "fallback_enabled": model_router.settings.allow_provider_fallback,
    }
