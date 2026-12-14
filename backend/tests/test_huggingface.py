from __future__ import annotations

import asyncio
import base64
import json
import logging

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.providers.base import ChatTurn, ImageInput
from app.providers.huggingface import (
    HostedModel,
    HuggingFaceProvider,
    parse_inference_provider_mapping,
)
from app.providers.router import ModelRouter

MODEL = "meta-llama/Llama-3.3-70B-Instruct"
ROUTING_MODEL = f"{MODEL}:together"
TOKEN = "hf_test_token_value"


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        hf_token=TOKEN,
        hf_hosted_enabled=True,
        hf_hosted_allowed_models=MODEL,
        hf_hosted_default_model="",
        database_url="",
    )
    values.update(overrides)
    return Settings(**values)


def provider_with(handler, s: Settings | None = None) -> HuggingFaceProvider:
    return HuggingFaceProvider(
        s or settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


async def collect(stream) -> str:
    parts: list[str] = []
    async for chunk in stream:
        parts.append(chunk)
    return "".join(parts)


def sse_body(*texts: str) -> str:
    events = [
        {"choices": [{"delta": {"content": text}}]}
        for text in texts
    ]
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"


def mapping(**providers: dict[str, object]) -> dict[str, object]:
    return {
        "id": MODEL,
        "tags": ["license:llama3.3"],
        "inferenceProviderMapping": providers
        or {
            "together": {
                "status": "live",
                "providerId": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
                "task": "conversational",
            },
            "fireworks-ai": {
                "status": "live",
                "providerId": "accounts/fireworks/models/llama-v3p3-70b-instruct",
                "task": "conversational",
            },
            "staging-provider": {
                "status": "staging",
                "providerId": "staging-id",
                "task": "conversational",
            },
            "image-provider": {
                "status": "live",
                "providerId": "image-id",
                "task": "text-to-image",
            },
        },
    }


def hosted_model() -> HostedModel:
    return parse_inference_provider_mapping(mapping(), MODEL)


# --------------------------------- provider ---------------------------------


async def test_streams_text_with_auth_history_and_sampling() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://router.huggingface.co/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        payload = json.loads(request.content)
        assert payload["model"] == ROUTING_MODEL
        assert payload["stream"] is True
        assert payload["temperature"] == 0.7
        assert payload["top_p"] == 0.95
        assert payload["max_tokens"] == 4_096
        roles = [message["role"] for message in payload["messages"]]
        assert roles == ["system", "user", "assistant", "user"]
        assert payload["messages"][1]["content"] == "Hello"
        return httpx.Response(
            200, text=sse_body("Hello ", "world"), headers={"content-type": "text/event-stream"}
        )

    turns = [
        ChatTurn(role="user", content="Hello"),
        ChatTurn(role="assistant", content="Hi"),
        ChatTurn(role="user", content="Tell me more"),
    ]
    text = await collect(provider_with(handler).stream_response(turns, ROUTING_MODEL, "Be brief."))
    assert text == "Hello world"


async def test_non_streaming_completion() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["stream"] is False
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "A short answer."}}]},
        )

    text = await provider_with(handler).generate_response(
        [ChatTurn(role="user", content="Question")], ROUTING_MODEL
    )
    assert text == "A short answer."


async def test_vision_uses_data_url() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        content = json.loads(request.content)["messages"][-1]["content"]
        assert content[0]["type"] == "text"
        assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
        return httpx.Response(200, json={"choices": [{"message": {"content": "An orb."}}]})

    image = ImageInput(mime="image/png", data=base64.b64encode(b"png").decode())
    provider = provider_with(handler)
    assert await provider.analyze_image(image, "What is this?", ROUTING_MODEL) == "An orb."


async def test_disabled_provider_raises() -> None:
    provider = HuggingFaceProvider(settings(hf_hosted_enabled=False))
    with pytest.raises(ProviderError) as error:
        await collect(provider.stream_response([ChatTurn(role="user", content="Hi")], MODEL))
    assert error.value.code == "provider_unavailable"


async def test_missing_allowlist_means_not_configured() -> None:
    provider = HuggingFaceProvider(settings(hf_hosted_allowed_models=""))
    with pytest.raises(ProviderError) as error:
        await collect(provider.stream_response([ChatTurn(role="user", content="Hi")], MODEL))
    assert error.value.code == "provider_unavailable"


async def test_invalid_credentials_do_not_leak_token() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid token"}})

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "provider_auth_failed"
    assert TOKEN not in error.value.message


async def test_rate_limit_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Too many requests"}})

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "provider_rate_limited"
    assert error.value.status_code == 429


async def test_insufficient_credits_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"error": {"message": "Insufficient credits"}})

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "hf_insufficient_credits"


async def test_gated_model_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"message": "This model is gated"}})

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "hf_model_gated"


async def test_unsupported_parameter_error_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "model does not support temperature"}})

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "model_not_supported"


async def test_unknown_remote_model_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "Model not found"}})

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "model_not_available"


async def test_timeout_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("too slow")

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "hf_timeout"
    assert error.value.status_code == 504


class _BrokenStream(httpx.AsyncByteStream):
    def __init__(self) -> None:
        self._sent = False

    async def __aiter__(self):
        yield b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n'
        raise httpx.ReadError("connection lost")

    async def aclose(self) -> None:
        return None


async def test_stream_interruption_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=_BrokenStream())

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "hf_stream_interrupted"


class _ClosableStream(httpx.AsyncByteStream):
    def __init__(self, closed: asyncio.Event, first: bytes) -> None:
        self._closed = closed
        self._first = first

    async def __aiter__(self):
        yield self._first
        await asyncio.sleep(30)

    async def aclose(self) -> None:
        self._closed.set()


async def test_closing_the_stream_cancels_the_upstream_request() -> None:
    closed = asyncio.Event()

    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, stream=_ClosableStream(closed, sse_body("Hello").encode())
        )

    stream = provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL)
    assert await stream.__anext__() == "Hello"
    await stream.aclose()
    assert closed.is_set()


async def test_stream_error_event_is_mapped() -> None:
    body = 'data: {"error":{"message":"Insufficient credits for this request"}}\n\n'

    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body)

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "hf_insufficient_credits"


async def test_empty_stream_is_rejected() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="data: [DONE]\n\n")

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert error.value.code == "empty_response"


async def test_health_check() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://router.huggingface.co/v1/models"
        return httpx.Response(200, json={"data": []})

    assert await provider_with(handler).health_check() is True


async def test_credentials_never_reach_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "upstream failed"}})

    with pytest.raises(ProviderError):
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], ROUTING_MODEL))
    assert TOKEN not in caplog.text


# ------------------------------ provider mapping ----------------------------


def test_mapping_selects_live_text_provider_and_keeps_ids_separate() -> None:
    hosted = hosted_model()
    assert hosted.public_id == f"hf:{MODEL}"
    assert hosted.provider == "together"
    assert hosted.provider_model_id == "meta-llama/Llama-3.3-70B-Instruct-Turbo"
    assert hosted.routing_model == ROUTING_MODEL
    assert hosted.licence == "llama3.3"
    assert hosted.task == "conversational"
    assert hosted.vision is False


def test_mapping_can_pin_a_provider() -> None:
    hosted = parse_inference_provider_mapping(mapping(), MODEL, "fireworks-ai")
    assert hosted.provider == "fireworks-ai"
    assert hosted.provider_model_id.startswith("accounts/fireworks/")


def test_mapping_rejects_unavailable_pinned_provider() -> None:
    with pytest.raises(ProviderError) as error:
        parse_inference_provider_mapping(mapping(), MODEL, "missing-provider")
    assert error.value.code == "hf_provider_unavailable"


def test_mapping_rejects_gated_model() -> None:
    payload = mapping()
    payload["gated"] = "auto"
    with pytest.raises(ProviderError) as error:
        parse_inference_provider_mapping(payload, MODEL)
    assert error.value.code == "hf_model_gated"


def test_mapping_rejects_unsupported_licence() -> None:
    payload = mapping()
    payload["tags"] = ["license:other"]
    with pytest.raises(ProviderError) as error:
        parse_inference_provider_mapping(payload, MODEL)
    assert error.value.code == "hf_licence_unsupported"


def test_mapping_rejects_model_without_live_text_provider() -> None:
    payload = mapping(
        image={
            "status": "live",
            "providerId": "image-id",
            "task": "text-to-image",
        },
        staging={
            "status": "staging",
            "providerId": "staging-id",
            "task": "conversational",
        },
    )
    with pytest.raises(ProviderError) as error:
        parse_inference_provider_mapping(payload, MODEL)
    assert error.value.code == "model_not_supported"


def test_mapping_rejects_missing_provider_identifier() -> None:
    payload = mapping(
        together={"status": "live", "task": "conversational"},
    )
    with pytest.raises(ProviderError) as error:
        parse_inference_provider_mapping(payload, MODEL)
    assert error.value.code == "model_not_supported"


def test_mapping_rejects_empty_metadata() -> None:
    with pytest.raises(ProviderError) as error:
        parse_inference_provider_mapping({}, MODEL)
    assert error.value.code == "hf_invalid_mapping"


def test_mapping_marks_vision_model() -> None:
    payload = mapping(
        together={
            "status": "live",
            "providerId": "vision-id",
            "task": "image-text-to-text",
        }
    )
    assert parse_inference_provider_mapping(payload, MODEL).vision is True


# -------------------------------- discovery ---------------------------------


def hub_handler(seen: list[str] | None = None):
    async def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        if "Gated-Model" in str(request.url):
            return httpx.Response(403, json={"error": "This model is gated"})
        return httpx.Response(200, json=mapping())

    return handler


async def test_discovery_registers_only_valid_models() -> None:
    s = settings(hf_hosted_allowed_models=f"{MODEL},meta-llama/Gated-Model")
    provider = provider_with(hub_handler(), s)
    result = await provider.discover()
    assert [model.public_id for model in result.models] == [f"hf:{MODEL}"]
    assert result.errors == {"meta-llama/Gated-Model": "hf_model_gated"}
    assert provider.catalog.get(f"hf:{MODEL}") is not None


async def test_discovery_is_skipped_when_disabled() -> None:
    called = False

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json=mapping())

    provider = provider_with(handler, settings(hf_hosted_enabled=False))
    result = await provider.discover()
    assert result.models == []
    assert called is False


async def test_discovery_rejects_invalid_allowlist_entry() -> None:
    provider = provider_with(hub_handler(), settings(hf_hosted_allowed_models="not a model id"))
    result = await provider.discover()
    assert result.models == []
    assert result.errors == {"not a model id": "hf_invalid_model_id"}


async def test_one_invalid_entry_does_not_remove_valid_models() -> None:
    s = settings(
        hf_hosted_allowed_models=(
            f"not a model id, {MODEL}@together, broken/id@bad provider, other model, {MODEL}"
        )
    )
    provider = provider_with(hub_handler(), s)
    result = await provider.discover()
    assert [model.public_id for model in result.models] == [f"hf:{MODEL}"]
    assert result.models[0].provider == "together"
    assert result.errors["not a model id"] == "hf_invalid_model_id"
    assert result.errors["broken/id@bad provider"] == "hf_invalid_provider_id"
    assert result.errors["other model"] == "hf_invalid_model_id"
    assert set(result.errors) == {
        "not a model id",
        "broken/id@bad provider",
        "other model",
    }


async def test_repeated_allowlist_entries_are_deduplicated() -> None:
    s = settings(hf_hosted_allowed_models=f"{MODEL}, {MODEL}, {MODEL}@together")
    provider = provider_with(hub_handler(), s)
    result = await provider.discover()
    assert [model.public_id for model in result.models] == [f"hf:{MODEL}"]
    assert result.errors == {}


async def test_hub_outage_keeps_the_previous_catalogue() -> None:
    async def offline(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("hub down")

    provider = provider_with(hub_handler())
    assert (await provider.discover()).models
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(offline))
    result = await provider.discover()
    assert [model.public_id for model in result.models] == [f"hf:{MODEL}"]
    assert provider.catalog.get(f"hf:{MODEL}") is not None
    assert result.errors == {MODEL: "hub_unreachable"}
    assert provider.catalog.last_error() == "hub_unreachable"


async def test_bad_metadata_still_replaces_the_catalogue() -> None:
    async def rejected(_: httpx.Request) -> httpx.Response:
        payload = mapping()
        payload["gated"] = "auto"
        return httpx.Response(200, json=payload)

    provider = provider_with(hub_handler())
    assert (await provider.discover()).models
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(rejected))
    result = await provider.discover()
    assert result.models == []
    assert provider.catalog.get(f"hf:{MODEL}") is None


# ------------------------------ model registry ------------------------------


def router_with_hosted(**overrides) -> ModelRouter:
    s = settings(gemini_api_key="gemini-key", **overrides)
    router = ModelRouter(s)
    router.hf_catalog.replace([hosted_model()], {})
    return router


def test_hosted_model_is_registered_but_defaults_are_preserved() -> None:
    router = router_with_hosted()
    models = router.available_models()
    assert {model["provider"] for model in models} == {"gemini", "huggingface"}
    hosted = next(model for model in models if model["provider"] == "huggingface")
    assert hosted["id"] == f"hf:{MODEL}"
    assert hosted["remote_id"] == ROUTING_MODEL
    assert hosted["provider_model_id"] == "meta-llama/Llama-3.3-70B-Instruct-Turbo"
    assert hosted["provider_status"] == "live"
    assert hosted["licence"] == "llama3.3"
    assert hosted["execution_mode"] == "hosted"
    assert hosted["vision"] is False
    assert router.default_model() == "gemini-3.8-flash"
    gemini = next(model for model in models if model["provider"] == "gemini")
    assert gemini["execution_mode"] == "cloud"


def test_hosted_models_are_not_registered_when_disabled() -> None:
    router = router_with_hosted(hf_hosted_enabled=False)
    assert all(model["provider"] != "huggingface" for model in router.available_models())


def test_resolve_hosted_model_returns_routing_id() -> None:
    router = router_with_hosted()
    provider, remote = router.resolve(f"hf:{MODEL}")
    assert provider.name == "huggingface"
    assert remote == ROUTING_MODEL


def test_unknown_hosted_model_is_rejected() -> None:
    router = router_with_hosted()
    with pytest.raises(AppError) as error:
        router.resolve("hf:unknown/model")
    assert error.value.code == "model_not_available"


def test_hosted_default_model_applies_when_it_is_the_only_provider() -> None:
    s = settings(hf_hosted_default_model=MODEL)
    router = ModelRouter(s)
    router.hf_catalog.replace([hosted_model()], {})
    assert router.default_model() == f"hf:{MODEL}"


async def test_ensure_catalog_calls_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    router = router_with_hosted()
    calls: list[bool] = []

    async def fake_discover():
        calls.append(True)
        return None

    monkeypatch.setattr(router.providers["huggingface"], "discover", fake_discover)
    await router.ensure_huggingface_catalog(refresh=True)
    assert calls == [True]


async def test_stale_catalogue_refreshes_in_the_background(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    router = router_with_hosted()
    # Make the catalogue stale without losing the models.
    router.hf_catalog._checked_at = 0.0
    release = asyncio.Event()
    calls: list[bool] = []

    async def slow_discover():
        calls.append(True)
        await release.wait()

    monkeypatch.setattr(router.providers["huggingface"], "discover", slow_discover)
    await asyncio.wait_for(router.ensure_huggingface_catalog(), timeout=0.5)
    await asyncio.sleep(0)  # let the scheduled task start
    # The call returned while discovery is still running.
    assert calls == [True]
    assert router.hf_catalog.get(f"hf:{MODEL}") is not None
    assert router.catalog_public()["hosted_discovery"]["refreshing"] is True
    release.set()
    await router.wait_for_catalog_refresh()
    assert router.catalog_public()["hosted_discovery"]["refreshing"] is False


async def test_simultaneous_model_lists_start_one_discovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    router = router_with_hosted()
    router.hf_catalog._checked_at = 0.0
    release = asyncio.Event()
    calls: list[bool] = []

    async def slow_discover():
        calls.append(True)
        await release.wait()

    monkeypatch.setattr(router.providers["huggingface"], "discover", slow_discover)
    await asyncio.gather(*(router.ensure_huggingface_catalog() for _ in range(5)))
    assert calls == [True]
    release.set()
    await router.wait_for_catalog_refresh()


async def test_fresh_catalogue_does_not_discover(monkeypatch: pytest.MonkeyPatch) -> None:
    router = router_with_hosted()
    called = False

    async def fake_discover():
        nonlocal called
        called = True

    monkeypatch.setattr(router.providers["huggingface"], "discover", fake_discover)
    await router.ensure_huggingface_catalog()
    assert called is False


async def test_discovery_timeout_keeps_the_catalogue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    router = router_with_hosted()

    async def timeout_discover():
        raise asyncio.TimeoutError

    monkeypatch.setattr(router.providers["huggingface"], "discover", timeout_discover)
    await router.ensure_huggingface_catalog(refresh=True)
    assert router.hf_catalog.get(f"hf:{MODEL}") is not None
    discovery = router.catalog_public()["hosted_discovery"]
    assert discovery["last_error"] == "hf_timeout"
    assert discovery["errors"] == {}


async def test_no_credentials_means_no_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    router = ModelRouter(settings(hf_hosted_enabled=False))
    called = False

    async def fake_discover():
        nonlocal called
        called = True

    monkeypatch.setattr(router.providers["huggingface"], "discover", fake_discover)
    await router.ensure_huggingface_catalog()
    assert called is False
    assert router.catalog_public()["hosted_discovery"]["enabled"] is False


async def test_models_endpoint_exposes_execution_mode(client) -> None:
    response = await client.get("/api/v1/models")
    assert response.status_code == 200
    models = response.json()["models"]
    assert models
    assert all("execution_mode" in model for model in models)
    assert TOKEN not in response.text


def test_catalog_public_reports_discovery_state() -> None:
    router = router_with_hosted()
    public = router.catalog_public()
    discovery = public["hosted_discovery"]
    assert discovery["enabled"] is True
    assert discovery["models"][0]["id"] == f"hf:{MODEL}"
    assert discovery["errors"] == {}
