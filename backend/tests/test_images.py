from __future__ import annotations

import base64
import io

import httpx
import pytest
from PIL import Image

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.images import ImageProvider


def settings() -> Settings:
    return Settings(
        _env_file=None,
        cloudflare_account_id="acct",
        cloudflare_api_token="token",
        database_url="",
    )


def make_provider(handler, s: Settings | None = None) -> ImageProvider:
    return ImageProvider(s or settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 18), (200, 120, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


async def test_generate_returns_real_bytes() -> None:
    raw = png_bytes()
    payload = {"success": True, "result": {"image": base64.b64encode(raw).decode()}}

    async def handler(request: httpx.Request) -> httpx.Response:
        assert "accounts/acct/ai/run/" in str(request.url)
        assert request.headers["authorization"] == "Bearer token"
        return httpx.Response(200, json=payload)

    result = await make_provider(handler).generate("a warm amber orb", "16:9")
    assert result.data == raw
    assert (result.width, result.height) == (32, 18)
    assert result.mime == "image/png"


async def test_quota_maps_to_accurate_message() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"success": False})

    with pytest.raises(ProviderError) as error:
        await make_provider(handler).generate("x", "1:1")
    assert error.value.code == "image_quota_exhausted"


async def test_missing_configuration() -> None:
    provider = ImageProvider(Settings(_env_file=None, cloudflare_account_id="", cloudflare_api_token=""))
    with pytest.raises(ProviderError) as error:
        await provider.generate("x", "1:1")
    assert error.value.code == "image_provider_unavailable"


async def test_invalid_aspect_ratio() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {"image": ""}})

    with pytest.raises(Exception) as error:
        await make_provider(handler).generate("x", "7:3")
    assert getattr(error.value, "code", "") == "invalid_aspect_ratio"


async def test_generate_endpoint_without_config(client) -> None:
    response = await client.post(
        "/api/v1/images/generate", json={"prompt": "amber glass orb", "aspect_ratio": "1:1"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "image_provider_unavailable"
