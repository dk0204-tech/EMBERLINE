from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import (
    account,
    audio,
    chat,
    conversations,
    documents,
    forge,
    health,
    images,
    local_models,
    memory,
    meta,
    model_hub,
    profile,
    projects,
    prompts,
    search,
    workflows,
)
from app.audio.router import AudioRouter
from app.core.body_limit import AudioBodyLimitMiddleware
from app.core.config import get_settings
from app.core.errors import AppError, app_error_handler
from app.core.middleware import RequestContextMiddleware
from app.core.rate_limit import configure_logging
from app.database.session import dispose_engine
from app.providers.images import ImageProvider
from app.providers.router import ModelRouter
from app.services.local_catalogue import LocalModelCatalogue
from app.services.model_hub import ModelHubService
from app.services import workflows as workflow_service
from app.storage.supabase import SupabaseStorage

logger = logging.getLogger("emberline.main")
configure_logging()


async def _workflow_maintenance_loop() -> None:
    """Periodically recover stale workflow leases and purge expired runs."""
    while True:
        try:
            await workflow_service.run_workflow_maintenance_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - keep the loop alive
            logger.warning("workflow_maintenance_loop_failed error=%s", type(exc).__name__)
        interval = max(1, get_settings().workflow_maintenance_interval_seconds)
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    app.state.router = ModelRouter(settings)
    app.state.images = ImageProvider(settings)
    app.state.audio = AudioRouter(settings)
    app.state.storage = SupabaseStorage(settings)
    app.state.hub = ModelHubService(settings)
    app.state.local_catalogue = LocalModelCatalogue(settings)
    # Validate allowlisted Hugging Face models once at startup. This is
    # fail-soft: discovery errors never stop the service from booting.
    await app.state.router.ensure_huggingface_catalog()
    maintenance_task: asyncio.Task[None] | None = None
    if settings.database_configured:
        maintenance_task = asyncio.create_task(_workflow_maintenance_loop())
    yield
    if maintenance_task is not None:
        maintenance_task.cancel()
        with suppress(asyncio.CancelledError):
            await maintenance_task
    await app.state.router.close()
    await app.state.images.aclose()
    await app.state.audio.aclose()
    await app.state.hub.aclose()
    await app.state.local_catalogue.aclose()
    await app.state.storage.aclose()
    await dispose_engine()


settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
    openapi_url="/openapi.json",
)

# Innermost: audio upload body guard. RequestContext stays outside it so
# rejected requests still receive request-id and security headers, and CORS
# stays outermost so browsers can read the 413 response.
app.add_middleware(AudioBodyLimitMiddleware)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
    expose_headers=[
        "X-Request-ID",
        "X-Audio-Model",
        "X-Audio-Provider",
        "X-Audio-Duration-Ms",
    ],
    max_age=600,
)

app.add_exception_handler(AppError, app_error_handler)


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    details = "; ".join(
        f"{'.'.join(str(x) for x in error['loc'])}: {error['msg']}" for error in exc.errors()
    )[:500]
    return JSONResponse(
        status_code=422,
        content={"error": {"code": "validation_error", "message": details or "Invalid request."}},
    )


app.include_router(health.router)
app.include_router(meta.router)
app.include_router(model_hub.router)
app.include_router(local_models.router)
app.include_router(chat.router)
app.include_router(conversations.router)
app.include_router(documents.router)
app.include_router(images.router)
app.include_router(audio.router)
app.include_router(account.router)
app.include_router(profile.router)
app.include_router(projects.router)
app.include_router(prompts.router)
app.include_router(memory.router)
app.include_router(search.router)
app.include_router(forge.router)
app.include_router(workflows.router)
app.include_router(workflows.runs_router)
