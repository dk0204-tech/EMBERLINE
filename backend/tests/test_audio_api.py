"""Phase 9.5 audio API integration tests (mocked providers, real ASGI app).

All outbound provider calls use ``httpx.MockTransport``. These tests prove
the API contract: auth requirements, validation, limits, provider error
mapping, timeouts, cancellation/lease release and sanitised errors. They do
not prove live provider behaviour.
"""

from __future__ import annotations

import asyncio
import struct
from contextlib import asynccontextmanager

import httpx
import pytest

from conftest import patch_settings

from app.api.deps import get_audio_router
from app.audio.providers.groq import GroqAudioProvider
from app.audio.router import AudioRouter
from app.core.config import Settings
from app.main import app


def wav_bytes(seconds: float = 0.5, *, sample_rate: int = 16_000) -> bytes:
    frames = int(sample_rate * seconds)
    payload = b"\x00\x00" * frames
    byte_rate = sample_rate * 2
    header = b"RIFF" + struct.pack("<I", 36 + len(payload)) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, byte_rate, 2, 16)
    header += b"data" + struct.pack("<I", len(payload))
    return header + payload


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
        "audio_max_upload_mb": 1,
        "audio_multipart_overhead_bytes": 1024 * 1024,
    }
    values.update(overrides)
    return Settings(**values)


@asynccontextmanager
async def audio_client(monkeypatch, handler, **overrides):
    from httpx import ASGITransport, AsyncClient

    settings = audio_settings(**overrides)
    patch_settings(monkeypatch, settings)
    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    router = AudioRouter(
        settings,
        providers=[GroqAudioProvider(settings, client=transport)],
    )
    app.dependency_overrides[get_audio_router] = lambda: router
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, settings
    finally:
        app.dependency_overrides.clear()
        await transport.aclose()


async def test_models_endpoint_reports_configuration_without_secrets(monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("models endpoint must not call a provider")

    async with audio_client(monkeypatch, handler) as (client, _):
        response = await client.get("/api/v1/audio/models")
    assert response.status_code == 200
    body = response.json()
    assert body["audio_enabled"] is True
    assert body["configured"] == {
        "groq": True,
        "xai": False,
        "gemini": False,
        "huggingface": False,
    }
    assert body["max_upload_mb"] == 1
    assert "super-secret-groq-token" not in response.text
    assert any(model["id"] == "groq/whisper-large-v3" and model["available"] for model in body["models"])
    assert any(model["id"] == "groq/canopylabs/orpheus-v1-english" for model in body["models"])


async def test_transcription_rejects_unsupported_format_before_provider(monkeypatch) -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"text": "should not happen"})

    async with audio_client(monkeypatch, handler) as (client, _):
        response = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("notes.pdf", b"%PDF-1.7 not audio", "application/pdf")},
            data={"model": "groq/whisper-large-v3"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "audio_format_unsupported"
    assert calls == []


async def test_transcription_rejects_mime_mismatch_before_provider(monkeypatch) -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"text": "should not happen"})

    async with audio_client(monkeypatch, handler) as (client, _):
        response = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("clip.wav", wav_bytes(), "audio/mpeg")},
            data={"model": "groq/whisper-large-v3"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "audio_mime_mismatch"
    assert calls == []


async def test_transcription_rejects_file_over_file_limit(monkeypatch) -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"text": "should not happen"})

    big = wav_bytes()
    # Build a valid WAV slightly above the configured 1 MB limit.
    payload = b"\x00" * (1024 * 1024)
    header = b"RIFF" + struct.pack("<I", 36 + len(payload)) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16)
    header += b"data" + struct.pack("<I", len(payload))
    over_limit = header + payload
    assert len(over_limit) > 1024 * 1024
    assert big

    async with audio_client(monkeypatch, handler) as (client, _):
        response = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("big.wav", over_limit, "audio/wav")},
            data={"model": "groq/whisper-large-v3"},
        )
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "audio_too_large"
    assert "1 MB or smaller" in error["message"]
    assert calls == []


async def test_transcription_rejects_invalid_language_hint(monkeypatch) -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"text": "should not happen"})

    async with audio_client(monkeypatch, handler) as (client, _):
        response = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("clip.wav", wav_bytes(), "audio/wav")},
            data={"model": "groq/whisper-large-v3", "language": "not a language!"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "language_invalid"
    assert calls == []


async def test_transcription_provider_error_is_sanitised_and_lease_released(monkeypatch) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, json={"error": "provider-secret-body"})
        return httpx.Response(
            200, json={"text": "second attempt ok", "language": "english", "duration": 0.5}
        )

    async with audio_client(monkeypatch, handler) as (client, _):
        first = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("clip.wav", wav_bytes(), "audio/wav")},
            data={"model": "groq/whisper-large-v3"},
        )
        assert first.status_code == 429
        body = first.json()
        assert body["error"]["code"] == "provider_rate_limited"
        assert "provider-secret-body" not in first.text
        # The failed call released the guest concurrency lease.
        second = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("clip.wav", wav_bytes(), "audio/wav")},
            data={"model": "groq/whisper-large-v3"},
        )
        assert second.status_code == 200
        assert second.json()["text"] == "second attempt ok"
    assert calls == 2


async def test_transcription_provider_timeout_maps_to_504(monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("upstream timeout detail", request=request)

    async with audio_client(monkeypatch, handler) as (client, _):
        response = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("clip.wav", wav_bytes(), "audio/wav")},
            data={"model": "groq/whisper-large-v3"},
        )
    assert response.status_code == 504
    body = response.json()
    assert body["error"]["code"] == "provider_timeout"
    assert "upstream timeout detail" not in response.text


async def test_transcription_unavailable_model_is_not_substituted(monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("an unavailable model must not call a provider")

    async with audio_client(monkeypatch, handler, groq_api_key="") as (client, _):
        response = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("clip.wav", wav_bytes(), "audio/wav")},
            data={"model": "groq/whisper-large-v3"},
        )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "audio_model_unavailable"


async def test_speech_validation_error_paths(monkeypatch) -> None:
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, content=b"should not happen")

    async with audio_client(monkeypatch, handler) as (client, _):
        long_text = await client.post(
            "/api/v1/audio/speech",
            json={
                "text": "x" * 201,
                "model": "groq/canopylabs/orpheus-v1-english",
                "voice": "autumn",
            },
        )
        assert long_text.status_code == 422
        assert long_text.json()["error"]["code"] == "text_too_long"

        bad_voice = await client.post(
            "/api/v1/audio/speech",
            json={
                "text": "hello",
                "model": "groq/canopylabs/orpheus-v1-english",
                "voice": "not-a-voice",
            },
        )
        assert bad_voice.status_code == 400
        assert bad_voice.json()["error"]["code"] == "voice_unavailable"
    assert calls == []


async def test_speech_empty_provider_response_is_502(monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"", headers={"content-type": "audio/wav"})

    async with audio_client(monkeypatch, handler) as (client, _):
        response = await client.post(
            "/api/v1/audio/speech",
            json={
                "text": "hello",
                "model": "groq/canopylabs/orpheus-v1-english",
                "voice": "autumn",
            },
        )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "empty_response"


async def test_audio_history_endpoints_require_authentication(monkeypatch) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("auth check must run before provider use")

    async with audio_client(monkeypatch, handler) as (client, _):
        get_one = await client.get("/api/v1/audio/transcriptions/00000000-0000-4000-8000-000000000001")
        delete_one = await client.delete(
            "/api/v1/audio/transcriptions/00000000-0000-4000-8000-000000000001"
        )
        listing = await client.get("/api/v1/audio/transcriptions")
    assert get_one.status_code == 401
    assert get_one.json()["error"]["code"] == "auth_required"
    assert delete_one.status_code == 401
    assert delete_one.json()["error"]["code"] == "auth_required"
    # A guest gets an empty history, never another user's records.
    assert listing.status_code == 200
    assert listing.json() == {"persistence_enabled": False, "items": []}


async def test_cancelled_transcription_releases_concurrency_lease(monkeypatch) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(2)
        return httpx.Response(
            200, json={"text": "after cancel", "language": "english", "duration": 0.5}
        )

    async with audio_client(monkeypatch, handler) as (client, _):
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(
                client.post(
                    "/api/v1/audio/transcriptions",
                    files={"file": ("clip.wav", wav_bytes(), "audio/wav")},
                    data={"model": "groq/whisper-large-v3"},
                ),
                timeout=0.05,
            )
        # Yield once so the cancelled request's finally blocks can run.
        await asyncio.sleep(0.05)
        second = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("clip.wav", wav_bytes(), "audio/wav")},
            data={"model": "groq/whisper-large-v3"},
        )
    assert second.status_code == 200
    assert second.json()["text"] == "after cancel"
