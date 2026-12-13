from __future__ import annotations

import base64
import json

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.base import ChatTurn, ImageInput
from app.providers.xai import XAIProvider


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        xai_api_key="test-xai-key",
        xai_model="grok-4.7",
        database_url="",
    )
    values.update(overrides)
    return Settings(**values)


def provider_with(handler, s: Settings | None = None) -> XAIProvider:
    return XAIProvider(s or settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def collect(stream) -> str:
    parts = []
    async for chunk in stream:
        parts.append(chunk)
    return "".join(parts)


async def test_streams_text_and_auth() -> None:
    events = [
        {"choices": [{"delta": {"content": "Hello "}}]},
        {"choices": [{"delta": {"content": "world"}, "finish_reason": "stop"}]},
    ]
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"

    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/chat/completions")
        assert request.headers["authorization"] == "Bearer test-xai-key"
        payload = json.loads(request.content)
        assert payload["model"] == "grok-4.7"
        assert payload["stream"] is True
        assert payload["messages"][0]["role"] == "system"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    text = await collect(
        provider_with(handler).stream_response(
            [ChatTurn(role="user", content="Hi")], "grok-4.7", "Be brief."
        )
    )
    assert text == "Hello world"


async def test_vision_uses_data_url() -> None:
    body = 'data: {"choices":[{"delta":{"content":"A warm orb."}}]}\n\n'

    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        content = payload["messages"][-1]["content"]
        assert content[0]["type"] == "text"
        assert content[1]["type"] == "image_url"
        assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
        return httpx.Response(200, text=body)

    image = ImageInput(mime="image/png", data=base64.b64encode(b"png").decode())
    provider = provider_with(handler)
    text = await provider.analyze_image(image, "What is this?", "grok-4.7")
    assert text == "A warm orb."


async def test_not_configured_raises() -> None:
    provider = XAIProvider(settings(xai_api_key=""))
    with pytest.raises(ProviderError) as error:
        await collect(provider.stream_response([ChatTurn(role="user", content="Hi")], "grok-4.7"))
    assert error.value.code == "provider_unavailable"


async def test_rate_limit_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "quota"})

    with pytest.raises(ProviderError) as error:
        await collect(provider_with(handler).stream_response([ChatTurn(role="user", content="Hi")], "grok-4.7"))
    assert error.value.code == "provider_rate_limited"
    assert error.value.status_code == 429


async def test_health_check() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json={"data": []})

    assert await provider_with(handler).health_check() is True


async def test_capabilities_are_model_aware() -> None:
    provider = XAIProvider(settings())
    current = await provider.model_capabilities("grok-4.7")
    assert current.vision is True
    assert current.context_window >= 128_000
