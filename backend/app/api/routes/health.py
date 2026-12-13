from __future__ import annotations

import shutil

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.concurrency import limiter_mode
from app.core.config import get_settings
from app.database.session import get_session_factory, persistence_available

router = APIRouter(tags=["health"])


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request) -> JSONResponse:
    settings = get_settings()
    checks: dict[str, object] = {
        "database": "not_configured",
        "storage": "configured" if settings.storage_configured else "not_configured",
        "ocr": "available" if shutil.which("tesseract") else "unavailable",
        "inference": "not_configured",
        "image_generation": "not_configured",
        "rate_limiter": limiter_mode(),
    }
    healthy = True
    degraded: list[str] = []
    if persistence_available():
        try:
            factory = get_session_factory()
            async with factory() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception:  # noqa: BLE001
            checks["database"] = "error"
            healthy = False
            degraded.append("database_unavailable")
    else:
        degraded.append("database_not_configured")
        degraded.append("rate_limiter_local")
    provider_flags = settings.provider_configuration()
    if any(provider_flags.values()):
        checks["inference"] = "configured"
        checks["providers"] = [name for name, on in provider_flags.items() if on]
    else:
        healthy = False
        degraded.append("inference_not_configured")
    if settings.cloudflare_account_id and settings.cloudflare_api_token:
        checks["image_generation"] = "configured"
    else:
        degraded.append("image_generation_not_configured")
    if not settings.storage_configured:
        degraded.append("storage_not_configured")
    checks["degraded_reasons"] = degraded
    checks["version"] = settings.version
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ready" if healthy else "degraded", "checks": checks},
    )
