"""Phase 3.1 tests: forced refresh protection and execution-state semantics.

HTTP is mocked. No provider is called and no inference request is made.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.core.rate_limit import limiter
from app.providers.base import ChatTurn
from app.providers.huggingface import HostedModel
from app.providers.router import ModelRouter
from app.providers.huggingface import parse_inference_provider_mapping

MODEL = "meta-llama/Llama-3.3-70B-Instruct"
TOKEN = "hf_phase31_secret_token"
TURN = [ChatTurn(role="user", content="Hi")]


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        gemini_api_key="gemini-key",
        groq_api_key="",
        xai_api_key="",
        database_url="",
        refresh_min_interval_seconds=0.0,
    )
    values.update(overrides)
    return Settings(**values)


def hosted_settings(**overrides) -> Settings:
    values = dict(
        hf_token=TOKEN,
        hf_hosted_enabled=True,
        hf_hosted_allowed_models=MODEL,
    )
    values.update(overrides)
    return settings(**values)


def hosted_model() -> HostedModel:
    return parse_inference_provider_mapping(
        {
            "id": MODEL,
            "tags": ["license:llama3.3"],
            "inferenceProviderMapping": {
                "together": {
                    "status": "live",
                    "providerId": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
                    "task": "conversational",
                }
            },
        },
        MODEL,
    )


def router_with_hosted(**overrides) -> ModelRouter:
    router = ModelRouter(hosted_settings(**overrides))
    router.hf_catalog.replace([hosted_model()], {})
    return router


def model_named(router: ModelRouter, provider: str) -> dict[str, object]:
    return next(
        model for model in router.available_models() if model["provider"] == provider
    )


# -------------------------- forced refresh protection -----------------------


async def test_unauthenticated_forced_refresh_is_rate_limited(client, settings) -> None:
    limiter.clear()
    settings.refresh_rate_limit_per_minute = 1
    first = await client.get("/api/v1/models?refresh=true")
    assert first.status_code == 200
    second = await client.get("/api/v1/models?refresh=true")
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "rate_limited"


async def test_model_listing_stays_public_without_guest_mode(client, settings) -> None:
    settings.allow_guest = False
    response = await client.get("/api/v1/models")
    assert response.status_code == 200
    assert response.json()["models"] is not None


async def test_invalid_token_does_not_break_public_listing(
    client, settings, monkeypatch
) -> None:
    import app.auth.deps as deps

    settings.supabase_url = "https://example.supabase.co"
    settings.supabase_anon_key = "anon"

    async def invalid(_: str):
        return None

    deps.clear_auth_cache()
    monkeypatch.setattr(deps, "_verify_with_supabase", invalid)
    response = await client.get(
        "/api/v1/models", headers={"Authorization": "Bearer expired"}
    )
    assert response.status_code == 200
    deps.clear_auth_cache()


async def test_forced_health_refresh_is_rate_limited(client, settings) -> None:
    limiter.clear()
    settings.refresh_rate_limit_per_minute = 1
    settings.gemini_api_key = ""  # keep the health pass offline
    first = await client.get("/api/v1/health/providers?refresh=true")
    assert first.status_code == 200
    second = await client.get("/api/v1/health/providers?refresh=true")
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "rate_limited"


async def test_concurrent_forced_refreshes_are_rejected(monkeypatch) -> None:
    router = router_with_hosted()
    release = asyncio.Event()
    started = asyncio.Event()

    async def slow_discover():
        started.set()
        await release.wait()

    monkeypatch.setattr(router.providers["huggingface"], "discover", slow_discover)
    running = asyncio.create_task(router.ensure_huggingface_catalog(refresh=True))
    await asyncio.wait_for(started.wait(), timeout=1.0)
    with pytest.raises(AppError) as error:
        await router.ensure_huggingface_catalog(refresh=True)
    assert error.value.code == "refresh_in_progress"
    assert error.value.status_code == 409
    release.set()
    await running


async def test_forced_refresh_has_a_cooldown(monkeypatch) -> None:
    router = router_with_hosted(refresh_min_interval_seconds=60.0)
    calls: list[bool] = []

    async def discover():
        calls.append(True)

    monkeypatch.setattr(router.providers["huggingface"], "discover", discover)
    await router.ensure_huggingface_catalog(refresh=True)
    with pytest.raises(AppError) as error:
        await router.ensure_huggingface_catalog(refresh=True)
    assert error.value.code == "refresh_too_soon"
    assert error.value.status_code == 429
    assert calls == [True]


async def test_forced_refresh_does_not_expose_the_token(
    client, settings, monkeypatch, caplog
) -> None:
    limiter.clear()
    app_router = _app_router()
    settings.hf_token = TOKEN
    settings.hf_hosted_enabled = True
    settings.hf_hosted_allowed_models = MODEL
    settings.refresh_rate_limit_per_minute = 5

    async def failing_discover():
        raise httpx.ConnectError("hub down with hf_phase31_secret_token")

    monkeypatch.setattr(app_router.providers["huggingface"], "discover", failing_discover)
    response = await client.get("/api/v1/models?refresh=true")
    assert response.status_code == 200
    assert TOKEN not in response.text
    assert "hub down" not in response.text
    assert TOKEN not in caplog.text
    assert "hub down" not in caplog.text
    assert response.json()["hosted_discovery"]["last_error"] == "hf_discovery_failed"


def _app_router() -> ModelRouter:
    from app.main import app

    return app.state.router


# --------------------------- execution semantics ----------------------------


async def test_configured_but_unverified_model_is_selectable() -> None:
    router = ModelRouter(settings())
    gemini = model_named(router, "gemini")
    assert gemini["configured"] is True
    assert gemini["model_verified"] is False
    assert gemini["verification_status"] == "unverified"
    assert gemini["execution_status"] == "configured_unverified"
    assert gemini["unavailable_reason"] is None
    assert gemini["verification_level"] == "none"
    assert gemini["inference_verified"] is False
    provider, remote = router.resolve("gemini-3.8-flash")
    assert provider.name == "gemini"
    assert remote == "gemini-3.8-flash"


async def test_model_id_verified_without_inference_verified(monkeypatch) -> None:
    router = ModelRouter(settings())

    async def ids() -> set[str]:
        return {"gemini-3.8-flash"}

    monkeypatch.setattr(router.providers["gemini"], "model_ids", ids)
    await router.verify_models()
    gemini = model_named(router, "gemini")
    assert gemini["model_id_verified"] is True
    assert gemini["inference_verified"] is False
    assert gemini["verification_level"] == "model_id"
    assert gemini["execution_status"] == "available"


async def test_provider_unavailable_is_not_model_unavailable(monkeypatch) -> None:
    router = ModelRouter(settings())
    router._health = {"gemini": {"configured": True, "available": False}}

    async def ids() -> None:
        return None

    monkeypatch.setattr(router.providers["gemini"], "model_ids", ids)
    await router.verify_models()
    gemini = model_named(router, "gemini")
    assert gemini["provider_available"] is False
    assert gemini["verification_status"] == "unverified"
    assert gemini["execution_status"] == "unavailable"
    assert gemini["unavailable_reason"] == "provider_unavailable"
    assert gemini["model_verified"] is False


async def test_missing_model_id_is_model_unavailable(monkeypatch) -> None:
    router = ModelRouter(settings())
    router._health = {"gemini": {"configured": True, "available": True}}

    async def ids() -> set[str]:
        return {"another-model"}

    monkeypatch.setattr(router.providers["gemini"], "model_ids", ids)
    await router.verify_models()
    gemini = model_named(router, "gemini")
    assert gemini["provider_available"] is True
    assert gemini["verification_status"] == "unavailable"
    assert gemini["execution_status"] == "unavailable"
    assert gemini["unavailable_reason"] == "model_id_missing"


async def test_huggingface_metadata_is_mapping_only() -> None:
    router = router_with_hosted()
    hosted = next(
        model for model in router.available_models() if model["provider"] == "huggingface"
    )
    assert hosted["hosted_mapping_validated"] is True
    assert hosted["model_id_verified"] is False
    assert hosted["inference_verified"] is False
    assert hosted["verification_level"] == "hosted_mapping"
    assert hosted["execution_status"] == "available"


async def test_health_never_claims_inference_verified(monkeypatch) -> None:
    router = ModelRouter(settings())

    async def ok() -> bool:
        return True

    monkeypatch.setattr(router, "verify_models", _noop)
    monkeypatch.setattr(router.providers["gemini"], "health_check", ok)
    result = await router.health(refresh=True)
    gemini = result["gemini"]
    assert gemini["inference_verified"] is False
    assert all(item["inference_verified"] is False for item in gemini["models"])


async def _noop() -> None:
    return None
