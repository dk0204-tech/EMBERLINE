"""Public Hugging Face Model Hub discovery endpoints.

These endpoints only read public Hub metadata. They are separate from the
executable catalogue at ``/api/v1/models`` and never start inference.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import get_router
from app.auth.deps import AuthUser, user_if_present
from app.core.errors import AppError
from app.core.rate_limit import enforce_rate
from app.providers.router import ModelRouter
from app.services.model_hub import ModelHubService
from app.services.model_status import (
    configuration_for,
    hub_state,
    status_payload,
)

router = APIRouter(tags=["model-hub"])


def get_hub(request: Request) -> ModelHubService:
    return request.app.state.hub


def _executable(model: dict[str, object], model_router: ModelRouter) -> dict[str, object] | None:
    public_id = f"hf:{model['id']}"
    return next(
        (item for item in model_router.available_models() if item["id"] == public_id),
        None,
    )


def _inference_record(
    model: dict[str, object],
    executable: dict[str, object] | None,
    model_router: ModelRouter,
) -> dict[str, object] | None:
    if executable is None:
        return None
    provider = str(
        executable.get("hosted_provider") or executable.get("provider") or ""
    )
    provider_model_id = str(
        executable.get("provider_model_id") or executable.get("remote_id") or ""
    )
    if not provider or not provider_model_id:
        return None
    return model_router.inference_verification.latest(
        f"hf:{model['id']}", provider, provider_model_id
    )


def _status(
    model: dict[str, object],
    executable: dict[str, object] | None,
    model_router: ModelRouter,
) -> dict[str, object]:
    inference = _inference_record(model, executable, model_router)
    success = bool(inference and inference.get("status") == "success")
    state = hub_state(
        model,
        executable,
        success,
        bool(model_router.settings.hf_hosted_enabled),
        bool(model_router.settings.hf_hosted_configured),
    )
    provider_checked_at = (
        executable.get("provider_last_checked") if executable is not None else None
    )
    return status_payload(
        state,
        model,
        executable,
        inference,
        model_router.hf_catalog.checked_at() if model.get("hosted_ready") else None,
        str(provider_checked_at) if provider_checked_at else None,
    )


def _activation(
    model: dict[str, object],
    executable: dict[str, object] | None,
    status: dict[str, object],
) -> dict[str, object]:
    model_id = str(model["id"])
    public_id = f"hf:{model_id}"
    if executable is not None:
        return {
            "executable": True,
            "mode": "hosted",
            "model_id": public_id,
            "status": status,
            "configuration": None,
            "message": (
                "This model is enabled on this server and can be selected in chat. "
                "Metadata verification does not prove that inference works."
            ),
        }
    compatibility = str(model.get("compatibility") or "")
    if compatibility == "GATED":
        return {
            "executable": False,
            "mode": "gated",
            "model_id": None,
            "status": status,
            "configuration": None,
            "message": (
                "This repository is gated. Its licence must be accepted on Hugging Face, "
                "and an operator must enable it on this server."
            ),
        }
    if compatibility == "HOSTED READY" or status.get("state") in {
        "HOSTED_READY",
        "CONFIGURATION_REQUIRED",
    }:
        return {
            "executable": False,
            "mode": "allowlist_required",
            "model_id": None,
            "status": status,
            "configuration": configuration_for(model),
            "message": (
                "A hosted provider can serve this model, but it is not enabled here. "
                f"An operator must add {model_id} to HF_HOSTED_ALLOWED_MODELS and restart the backend."
            ),
        }
    if model.get("local_candidate"):
        return {
            "executable": False,
            "mode": "local_candidate",
            "model_id": None,
            "status": status,
            "configuration": None,
            "message": (
                "This repository may fit a browser-local runtime. It is not installed, "
                "downloaded or enabled. An operator must validate it first."
            ),
        }
    return {
        "executable": False,
        "mode": "unsupported",
        "model_id": None,
        "status": status,
        "configuration": None,
        "message": (
            "Emberline has no execution path for this model's task or runtime. "
            "It remains available for discovery only."
        ),
    }


@router.get("/api/v1/models/discover")
async def discover_models(
    request: Request,
    q: str | None = Query(default=None, max_length=100),
    task: str | None = Query(default=None, max_length=64),
    author: str | None = Query(default=None, max_length=96),
    provider: str | None = Query(default=None, max_length=40),
    library: str | None = Query(default=None, max_length=64),
    licence: str | None = Query(default=None, alias="license", max_length=48),
    sort: str = Query(default="downloads", max_length=32),
    limit: int = Query(default=20, ge=1, le=50),
    cursor: str | None = Query(default=None, max_length=2048),
    min_parameters: int | None = Query(default=None, ge=0, le=10**13),
    max_parameters: int | None = Query(default=None, ge=0, le=10**13),
    user: AuthUser | None = Depends(user_if_present),
    hub: ModelHubService = Depends(get_hub),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    await enforce_rate(request, user.id if user else None, "hub")
    result = await hub.discover(
        q=q,
        task=task,
        author=author,
        provider=provider,
        library=library,
        licence=licence,
        sort=sort,
        limit=limit,
        cursor=cursor,
        min_parameters=min_parameters,
        max_parameters=max_parameters,
    )
    executable_models = model_router.available_models()
    by_public_id = {str(item["id"]): item for item in executable_models}
    for item in result["items"]:
        assert isinstance(item, dict)
        executable = by_public_id.get(f"hf:{item['id']}")
        status = _status(item, executable, model_router)
        item["execution"] = {
            "state": status["state"],
            "label": status["label"],
            "executable": executable is not None,
            "inference_verified": status["readiness"]["inference_tested"],  # type: ignore[index]
        }
    result["cache_ttl_seconds"] = int(hub.cache_ttl)
    return result


@router.get("/api/v1/models/discover/{model_id:path}")
async def discover_model(
    model_id: str,
    request: Request,
    user: AuthUser | None = Depends(user_if_present),
    hub: ModelHubService = Depends(get_hub),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    if len(model_id) > 200:
        raise AppError("invalid_model_id", "Use a repository id such as org/model.", 400)
    await enforce_rate(request, user.id if user else None, "hub")
    detail = await hub.model_detail(model_id)
    model = detail["model"]
    assert isinstance(model, dict)
    executable = _executable(model, model_router)
    status = _status(model, executable, model_router)
    detail["executable"] = executable is not None
    detail["status"] = status
    detail["activation"] = _activation(model, executable, status)
    return detail
