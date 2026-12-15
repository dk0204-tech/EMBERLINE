"""Phase 10 Groq TTS regression tests (mocked transport, no paid calls)."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager

import httpx
import pytest

from conftest import patch_settings

from app.audio.interfaces import SpeechRequest
from app.audio.providers.groq import GroqAudioProvider
from app.audio.router import AudioRouter
from app.api.deps import get_audio_router
from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.main import app

WAV = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 32


def audio_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "groq_api_key": "super-secret-groq-token",
        "xai_api_key": "",
        "gemini_api_key": "",
        "hf_token": "",
        "database_url": "",
        "supabase_url": "",
        "supabase_anon_key": "",
        "allow_guest": True,
        "guest_rate_limit_per_minute": 1000,
        "user_rate_limit_per_minute": 1000,
        "audio_rate_limit_per_minute": 1000,
        "audio_speech_rate_limit_per_minute": 1000,
    }
    values.update(overrides)
    return Settings(**values)


@asynccontextmanager
async def audio_client(monkeypatch, handler, **overrides):
    from httpx import ASGITransport, AsyncClient

    settings = audio_settings(**overrides)
    patch_settings(monkeypatch, settings)
    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    router = AudioRouter(settings, providers=[GroqAudioProvider(settings, client=transport)])
    app.dependency_overrides[get_audio_router] = lambda: router
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, settings
    finally:
        app.dependency_overrides.clear()
        await transport.aclose()


async def test_groq_speech_payload_matches_documented_contract() -> None:
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})

    settings = audio_settings()
    provider = GroqAudioProvider(
        settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    result = await provider.synthesize(
        SpeechRequest(text="Hello", model="canopylabs/orpheus-v1-english", voice="autumn")
    )
    assert result.data == WAV
    assert result.mime == "audio/wav"
    assert seen["url"] == "https://api.groq.com/openai/v1/audio/speech"
    assert seen["auth"] == "Bearer super-secret-groq-token"
    assert seen["body"] == {
        "model": "canopylabs/orpheus-v1-english",
        "input": "Hello",
        "voice": "autumn",
        "response_format": "wav",
    }


async def test_groq_speech_rejects_non_wav_body() -> None:
    bodies = (b"<html>not audio</html>", b"RIFF" + b"\x00" * 40, b"RIFF\x00\x00\x00\x00HTML")
    for body in bodies:
        async def handler(request: httpx.Request, body: bytes = body) -> httpx.Response:
            return httpx.Response(
                200, content=body, headers={"content-type": "audio/wav"}
            )

        settings = audio_settings()
        provider = GroqAudioProvider(
            settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        with pytest.raises(AppError) as error:
            await provider.synthesize(
                SpeechRequest(text="Hello", model="canopylabs/orpheus-v1-english", voice="autumn")
            )
        assert error.value.code == "provider_error"
        assert error.value.status_code == 502


async def test_groq_speech_rejects_non_wav_output_format_before_network() -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=WAV)

    settings = audio_settings()
    provider = GroqAudioProvider(
        settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(AppError) as error:
        await provider.synthesize(
            SpeechRequest(
                text="Hello",
                model="canopylabs/orpheus-v1-english",
                voice="autumn",
                output_format="mp3",
            )
        )
    assert error.value.code == "audio_format_unsupported"
    assert calls == []


async def test_groq_speech_400_reports_safe_upstream_code_without_body(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "model_terms_required",
                    "message": "Secret prompt echo super-secret-groq-token",
                }
            },
        )

    settings = audio_settings()
    provider = GroqAudioProvider(
        settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError) as error:
        await provider.synthesize(
            SpeechRequest(text="Hello", model="canopylabs/orpheus-v1-english", voice="autumn")
        )
    assert error.value.code == "provider_error"
    assert "400" in error.value.message
    assert "model_terms_required" in error.value.message
    assert "Secret prompt echo" not in error.value.message
    assert "super-secret-groq-token" not in error.value.message
    assert "model_terms_required" in caplog.text
    assert "Secret prompt echo" not in caplog.text


@pytest.mark.parametrize(
    "status,code,expected_status",
    [
        (403, "provider_auth_failed", 502),
        (401, "provider_auth_failed", 502),
        (429, "provider_rate_limited", 429),
        (404, "audio_model_unavailable", 400),
        (500, "provider_unavailable", 503),
    ],
)
async def test_groq_speech_error_mapping(status, code, expected_status) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"code": "upstream_code"}})

    settings = audio_settings()
    provider = GroqAudioProvider(
        settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ProviderError) as error:
        await provider.synthesize(
            SpeechRequest(text="Hello", model="canopylabs/orpheus-v1-english", voice="autumn")
        )
    assert error.value.code == code
    assert error.value.status_code == expected_status


async def test_audio_speech_endpoint_exposes_headers_via_cors(monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})

    async with audio_client(
        monkeypatch,
        handler,
        frontend_origins="https://emberline-liart.vercel.app",
    ) as (client, _):
        preflight = await client.options(
            "/api/v1/audio/speech",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code == 200

        response = await client.post(
            "/api/v1/audio/speech",
            headers={"Origin": "http://localhost:3000"},
            json={
                "text": "Hello",
                "model": "groq/canopylabs/orpheus-v1-english",
                "voice": "autumn",
            },
        )
        assert response.status_code == 200
        assert response.content == WAV
        assert response.headers["content-type"].startswith("audio/wav")
        exposed = response.headers.get("access-control-expose-headers", "")
        assert "X-Request-ID" in exposed
        assert "X-Audio-Model" in exposed
        assert "X-Audio-Provider" in exposed
        assert "X-Audio-Duration-Ms" in exposed
