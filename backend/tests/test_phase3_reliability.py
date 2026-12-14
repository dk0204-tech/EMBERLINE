"""Phase 3 reliability tests: transport errors, metadata verification.

All HTTP is mocked. No provider is called and no inference request is made.
"""

from __future__ import annotations

import logging

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.base import ChatTurn
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.router import ModelRouter
from app.providers.xai import XAIProvider

TURN = [ChatTurn(role="user", content="Hi")]


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        gemini_api_key="gemini-secret",
        groq_api_key="groq-secret",
        xai_api_key="xai-secret",
        database_url="",
    )
    values.update(overrides)
    return Settings(**values)


def make(provider_class, handler) -> object:
    return provider_class(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


async def collect(stream) -> str:
    parts = []
    async for chunk in stream:
        parts.append(chunk)
    return "".join(parts)


PROVIDERS = [
    ("gemini", GeminiProvider, "gemini-3.8-flash", "gemini-secret"),
    ("groq", GroqProvider, "openai/gpt-oss-120b", "groq-secret"),
    ("xai", XAIProvider, "grok-4.7", "xai-secret"),
]


@pytest.mark.parametrize("name,provider_class,model,secret", PROVIDERS)
async def test_timeout_maps_to_provider_timeout(name, provider_class, model, secret) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(ProviderError) as error:
        await collect(make(provider_class, handler).stream_response(TURN, model))
    assert error.value.code == "provider_timeout"
    assert error.value.status_code == 504
    assert secret not in error.value.message


@pytest.mark.parametrize("name,provider_class,model,secret", PROVIDERS)
async def test_connection_error_maps_to_unavailable(name, provider_class, model, secret) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    with pytest.raises(ProviderError) as error:
        await collect(make(provider_class, handler).stream_response(TURN, model))
    assert error.value.code == "provider_unavailable"
    assert error.value.status_code == 503
    assert secret not in error.value.message


@pytest.mark.parametrize("name,provider_class,model,secret", PROVIDERS)
async def test_upstream_status_codes_are_classified(name, provider_class, model, secret) -> None:
    cases = {
        401: "provider_auth_failed",
        403: "provider_auth_failed",
        404: "model_not_available",
        429: "provider_rate_limited",
        500: "provider_unavailable",
        503: "provider_unavailable",
        400: "provider_error",
    }
    for status, code in cases.items():
        async def handler(_: httpx.Request, status=status) -> httpx.Response:
            return httpx.Response(status, json={"error": {"message": f"failed {status}"}})

        with pytest.raises(ProviderError) as error:
            await collect(make(provider_class, handler).stream_response(TURN, model))
        assert error.value.code == code, (name, status)
        assert secret not in error.value.message


@pytest.mark.parametrize("name,provider_class,model,secret", PROVIDERS)
async def test_empty_stream_maps_to_empty_response(name, provider_class, model, secret) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="data: [DONE]\n\n")

    with pytest.raises(ProviderError) as error:
        await collect(make(provider_class, handler).stream_response(TURN, model))
    assert error.value.code == "empty_response"


class _BrokenStream(httpx.AsyncByteStream):
    def __init__(self, first: bytes) -> None:
        self._first = first

    async def __aiter__(self):
        yield self._first
        raise httpx.ReadError("connection lost")

    async def aclose(self) -> None:
        return None


@pytest.mark.parametrize("name,provider_class,model,secret", PROVIDERS)
async def test_partial_stream_interruption_is_reported(name, provider_class, model, secret) -> None:
    first = (
        b'data: {"candidates":[{"content":{"parts":[{"text":"Hi"}]}}]}\n\n'
        if name == "gemini"
        else b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n'
    )

    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=_BrokenStream(first))

    stream = make(provider_class, handler).stream_response(TURN, model)
    assert await stream.__anext__() == "Hi"
    with pytest.raises(ProviderError) as error:
        await stream.__anext__()
    assert error.value.code == "provider_unavailable"
    assert error.value.status_code == 502
    assert "stream stopped" in error.value.message


@pytest.mark.parametrize("name,provider_class,model,secret", PROVIDERS)
async def test_secrets_never_reach_logs(
    name, provider_class, model, secret, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "upstream failed"}})

    with pytest.raises(ProviderError):
        await collect(make(provider_class, handler).stream_response(TURN, model))
    assert secret not in caplog.text
    assert "Authorization" not in caplog.text


# --------------------------- model verification ----------------------------


def router(**overrides) -> ModelRouter:
    return ModelRouter(settings(**overrides))


async def test_metadata_check_verifies_a_known_model(monkeypatch) -> None:
    model_router = router()

    async def ids() -> set[str]:
        return {"gemini-3.8-flash"}

    monkeypatch.setattr(model_router.providers["gemini"], "model_ids", ids)
    await model_router.verify_models()
    gemini = next(
        model for model in model_router.available_models() if model["provider"] == "gemini"
    )
    assert gemini["configured"] is True
    assert gemini["model_verified"] is True
    assert gemini["verification_status"] == "verified"
    assert gemini["execution_status"] == "available"


async def test_missing_model_id_is_unavailable(monkeypatch) -> None:
    model_router = router()

    async def ids() -> set[str]:
        return {"some-other-model"}

    monkeypatch.setattr(model_router.providers["gemini"], "model_ids", ids)
    await model_router.verify_models()
    gemini = next(
        model for model in model_router.available_models() if model["provider"] == "gemini"
    )
    assert gemini["model_verified"] is False
    assert gemini["verification_status"] == "unavailable"
    assert gemini["execution_status"] == "unavailable"


async def test_failed_metadata_check_is_unverified_not_unavailable(monkeypatch) -> None:
    model_router = router()

    async def ids() -> None:
        return None

    monkeypatch.setattr(model_router.providers["gemini"], "model_ids", ids)
    await model_router.verify_models()
    gemini = next(
        model for model in model_router.available_models() if model["provider"] == "gemini"
    )
    assert gemini["model_verified"] is False
    assert gemini["verification_status"] == "unverified"
    assert gemini["execution_status"] == "configured_unverified"


async def test_unchecked_model_is_not_claimed_unavailable(monkeypatch) -> None:
    model_router = router()
    groq = next(
        model for model in model_router.available_models() if model["provider"] == "groq"
    )
    assert groq["model_verified"] is False
    assert groq["verification_status"] == "unverified"
    assert groq["execution_status"] == "configured_unverified"


async def test_provider_model_list_uses_no_generation(monkeypatch) -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-120b"}]})

    provider = make(GroqProvider, handler)
    assert await provider.model_ids() == {"openai/gpt-oss-120b"}
    assert calls == ["/openai/v1/models"]
    assert all("chat/completions" not in path for path in calls)


async def test_public_config_exposes_safe_image_metadata(client) -> None:
    response = await client.get("/api/v1/config/public")
    body = response.json()
    assert body["image_model"] == "@cf/black-forest-labs/flux-2-klein-4b"
    assert body["image_model_label"] == "FLUX.2 Klein 4B"
    assert "test-gemini-key" not in response.text


async def test_models_endpoint_does_not_wait_for_huggingface(client, monkeypatch) -> None:
    import asyncio

    from app.main import app

    model_router = app.state.router
    model_router.settings.hf_token = "token"
    model_router.settings.hf_hosted_enabled = True
    model_router.settings.hf_hosted_allowed_models = "org/model"
    model_router.hf_catalog._checked_at = 0.0

    async def slow_discover():
        await asyncio.sleep(30)

    monkeypatch.setattr(model_router.providers["huggingface"], "discover", slow_discover)
    response = await asyncio.wait_for(client.get("/api/v1/models"), timeout=1.0)
    assert response.status_code == 200
    assert response.json()["hosted_discovery"]["refreshing"] is True
    await model_router.close()
