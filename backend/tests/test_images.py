from __future__ import annotations

import base64
import io
import logging
from email import policy
from email.parser import BytesParser

import httpx
import pytest
from PIL import Image

from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.providers.images import ImageProvider


DEFAULT_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"

ASPECT_SIZES = [
    ("1:1", 1024, 1024),
    ("16:9", 1024, 576),
    ("9:16", 576, 1024),
    ("4:3", 1024, 768),
    ("3:4", 768, 1024),
]


def settings() -> Settings:
    return Settings(
        _env_file=None,
        cloudflare_account_id="acct",
        cloudflare_api_token="cf-secret-test-credential",
        cloudflare_image_model=DEFAULT_MODEL,
        database_url="",
    )


def make_provider(handler, s: Settings | None = None) -> ImageProvider:
    return ImageProvider(s or settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 18), (200, 120, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def multipart_form(request: httpx.Request) -> dict[str, str]:
    content_type = request.headers["content-type"]
    assert content_type.startswith("multipart/form-data; boundary=")
    message = BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: "
        + content_type.encode()
        + b"\r\nMIME-Version: 1.0\r\n\r\n"
        + request.content
    )
    return {
        part.get_param("name", header="content-disposition"): part.get_content()
        for part in message.iter_parts()
    }


async def test_generate_returns_real_bytes() -> None:
    raw = png_bytes()
    payload = {"success": True, "result": {"image": base64.b64encode(raw).decode()}}

    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith(f"/accounts/acct/ai/run/{DEFAULT_MODEL}")
        assert request.headers["authorization"] == "Bearer cf-secret-test-credential"
        form = multipart_form(request)
        assert form == {"prompt": "a warm amber orb", "width": "1024", "height": "576"}
        return httpx.Response(200, json=payload)

    result = await make_provider(handler).generate("a warm amber orb", "16:9")
    assert result.data == raw
    assert (result.width, result.height) == (32, 18)
    assert result.mime == "image/png"
    assert result.model == DEFAULT_MODEL


@pytest.mark.parametrize(("ratio", "width", "height"), ASPECT_SIZES)
async def test_aspect_ratio_maps_to_documented_dimensions(
    ratio: str, width: int, height: int
) -> None:
    assert 256 <= width <= 1920
    assert 256 <= height <= 1920

    async def handler(request: httpx.Request) -> httpx.Response:
        # FLUX.2 Klein takes multipart fields only. Its steps are fixed at four,
        # so neither steps nor num_steps may be sent.
        form = multipart_form(request)
        assert form == {"prompt": "ratio check", "width": str(width), "height": str(height)}
        return httpx.Response(
            200,
            json={"success": True, "result": {"image": base64.b64encode(png_bytes()).decode()}},
        )

    result = await make_provider(handler).generate("ratio check", ratio)
    assert (result.width, result.height) == (32, 18)


async def test_credentials_are_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    async def success(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"result": {"image": base64.b64encode(png_bytes()).decode()}}
        )

    async def rejected(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"success": False})

    await make_provider(success).generate("log check", "1:1")
    with pytest.raises(ProviderError):
        await make_provider(rejected).generate("log check", "1:1")
    assert "cf-secret-test-credential" not in caplog.text


async def test_model_setting_remains_configurable() -> None:
    custom_model = "@cf/black-forest-labs/flux-2-klein-9b"
    assert Settings(_env_file=None).cloudflare_image_model == DEFAULT_MODEL
    configured = settings()
    configured.cloudflare_image_model = custom_model

    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith(f"/ai/run/{custom_model}")
        return httpx.Response(
            200,
            json={"result": {"image": base64.b64encode(png_bytes()).decode()}},
        )

    result = await make_provider(handler, configured).generate("test", "3:4")
    assert result.model == custom_model
    assert (result.width, result.height) == (32, 18)


async def test_invalid_generated_image_is_rejected() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"result": {"image": base64.b64encode(b"not an image").decode()}},
        )

    with pytest.raises(AppError) as error:
        await make_provider(handler).generate("test", "1:1")
    assert error.value.code == "unsupported_image"


async def test_malformed_image_response_is_rejected() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {"image": {"unexpected": "object"}}})

    with pytest.raises(ProviderError) as error:
        await make_provider(handler).generate("test", "1:1")
    assert error.value.code == "image_provider_error"


@pytest.mark.parametrize("status_code", [401, 403])
async def test_authentication_errors_are_mapped_without_exposing_credentials(
    status_code: int,
) -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"success": False})

    with pytest.raises(ProviderError) as error:
        await make_provider(handler).generate("test", "1:1")
    assert error.value.code == "image_auth_failed"
    assert "cf-secret-test-credential" not in error.value.message


async def test_timeout_is_mapped() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("request timed out")

    with pytest.raises(ProviderError) as error:
        await make_provider(handler).generate("test", "1:1")
    assert error.value.code == "image_timeout"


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
