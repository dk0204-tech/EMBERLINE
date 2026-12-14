"""Phase 9 audio tests. Every outbound call uses a mocked transport."""

from __future__ import annotations

import base64
import json
import struct

import httpx
import pytest

from app.api.deps import get_audio_router
from app.audio.interfaces import AudioTask, SpeechRequest, TranscriptionRequest
from app.audio.providers.gemini import GeminiAudioProvider
from app.audio.providers.groq import GroqAudioProvider
from app.audio.providers.huggingface import HuggingFaceAudioProvider
from app.audio.providers.xai import XAIAudioProvider
from app.audio.router import AudioRouter
from app.audio.validation import inspect_audio
from app.core.config import Settings
from app.core.errors import AppError
from app.main import app


def wav_bytes(seconds: float = 0.5, *, sample_rate: int = 16_000, channels: int = 1) -> bytes:
    frames = int(sample_rate * seconds)
    payload = b"\x00\x00" * frames * channels
    byte_rate = sample_rate * channels * 2
    header = b"RIFF" + struct.pack("<I", 36 + len(payload)) + b"WAVE"
    header += b"fmt " + struct.pack(
        "<IHHIIHH", 16, 1, channels, sample_rate, byte_rate, channels * 2, 16
    )
    header += b"data" + struct.pack("<I", len(payload))
    return header + payload


def audio_settings(**overrides) -> Settings:
    values = {
        "_env_file": None,
        "groq_api_key": "test-groq",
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


def test_inspect_wav_reports_container_facts() -> None:
    inspection = inspect_audio(
        wav_bytes(), declared_mime="audio/wav", filename="clip.wav", settings=audio_settings()
    )
    assert inspection.format == "wav"
    assert inspection.mime == "audio/wav"
    assert inspection.duration_ms == 500
    assert inspection.sample_rate == 16_000
    assert inspection.channels == 1


def test_mime_must_match_magic_bytes() -> None:
    with pytest.raises(AppError) as error:
        inspect_audio(
            wav_bytes(),
            declared_mime="audio/mpeg",
            filename="clip.wav",
            settings=audio_settings(),
        )
    assert error.value.code == "audio_mime_mismatch"


def test_oversized_audio_is_rejected_before_probe() -> None:
    with pytest.raises(AppError) as error:
        inspect_audio(
            b"RIFF" + b"\x00" * (1024 * 1024 + 8),
            declared_mime="audio/wav",
            filename="big.wav",
            settings=audio_settings(audio_max_upload_mb=1),
        )
    assert error.value.code == "audio_too_large"


def test_non_audio_bytes_are_rejected() -> None:
    with pytest.raises(AppError) as error:
        inspect_audio(
            b"%PDF-1.7 not audio",
            declared_mime="application/pdf",
            filename="notes.pdf",
            settings=audio_settings(),
        )
    assert error.value.code == "audio_format_unsupported"


async def test_groq_transcription_uses_official_endpoint_and_verbose_json() -> None:
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.content
        return httpx.Response(
            200,
            json={
                "text": "hello world",
                "language": "english",
                "duration": 0.5,
                "segments": [{"text": "hello world", "start": 0.0, "end": 0.5}],
            },
        )

    settings = audio_settings()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = GroqAudioProvider(settings, client=client)
    result = await provider.transcribe(
        TranscriptionRequest(
            data=wav_bytes(),
            mime="audio/wav",
            filename="recording.wav",
            model="whisper-large-v3",
            duration_ms=500,
        )
    )
    await client.aclose()
    assert seen["path"] == "/openai/v1/audio/transcriptions"
    assert seen["auth"] == "Bearer test-groq"
    assert b"verbose_json" in seen["body"]
    assert result.text == "hello world"
    assert result.segments[0].start_ms == 0
    assert result.language == "english"


async def test_groq_speech_enforces_documented_character_limit() -> None:
    settings = audio_settings()
    provider = GroqAudioProvider(settings, client=httpx.AsyncClient())
    with pytest.raises(AppError) as error:
        await provider.synthesize(
            SpeechRequest(
                text="x" * 201,
                model="canopylabs/orpheus-v1-english",
                voice="autumn",
            )
        )
    assert error.value.code == "text_too_long"
    await provider.aclose()


async def test_xai_transcription_maps_words_and_requires_configured_key() -> None:
    settings = audio_settings(xai_api_key="test-xai")

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/stt"
        assert request.content.rfind(b"name=\"file\"") > request.content.find(b"name=\"model\"")
        return httpx.Response(
            200,
            json={
                "text": "hello",
                "language": "en",
                "duration": 0.5,
                "words": [{"text": "hello", "start": 0.0, "end": 0.4}],
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await XAIAudioProvider(settings, client=client).transcribe(
        TranscriptionRequest(
            data=wav_bytes(),
            mime="audio/wav",
            filename="recording.wav",
            model="grok-voice-transcribe-2.0",
            duration_ms=500,
        )
    )
    await client.aclose()
    assert result.segments[0].text == "hello"


async def test_xai_speech_decodes_base64_audio() -> None:
    raw = wav_bytes()
    settings = audio_settings(xai_api_key="test-xai")

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/tts/voices":
            return httpx.Response(200, json={"voices": [{"voice_id": "eve", "name": "Eve", "language": "en"}]})
        assert request.url.path == "/v1/tts"
        body = json.loads(request.content)
        assert body["language"] == "en"
        assert body["voice_id"] == "eve"
        return httpx.Response(
            200,
            json={
                "audio": base64.b64encode(raw).decode("ascii"),
                "content_type": "audio/wav",
                "duration": 0.5,
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await XAIAudioProvider(settings, client=client).synthesize(
        SpeechRequest(text="hello", model="tts", voice="eve", language="en")
    )
    await client.aclose()
    assert result.data == raw
    assert result.mime == "audio/wav"


async def test_gemini_speech_reads_the_model_output_audio_block() -> None:
    raw = wav_bytes()
    settings = audio_settings(gemini_api_key="test-gemini")

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1beta/interactions"
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "audio"}
        assert body["store"] is False
        return httpx.Response(
            200,
            json={
                "steps": [
                    {"type": "model_output", "content": [{"type": "text", "text": "ignored"}]},
                    {
                        "type": "model_output",
                        "content": [
                            {
                                "type": "audio",
                                "mime_type": "audio/wav",
                                "data": base64.b64encode(raw).decode("ascii"),
                            }
                        ],
                    },
                ]
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await GeminiAudioProvider(settings, client=client).synthesize(
        SpeechRequest(text="hello", model="gemini-3.8-flash-tts", voice="kore")
    )
    await client.aclose()
    assert result.data == raw


async def test_huggingface_audio_requires_allowlist() -> None:
    settings = audio_settings(hf_token="test-hf", hf_audio_allowed_models="openai/whisper-large-v3")
    provider = HuggingFaceAudioProvider(settings, client=httpx.AsyncClient())
    with pytest.raises(AppError) as error:
        await provider.transcribe(
            TranscriptionRequest(
                data=wav_bytes(),
                mime="audio/wav",
                filename="recording.wav",
                model="someone/else",
            )
        )
    assert error.value.code == "audio_model_unavailable"
    await provider.aclose()


def test_router_never_substitutes_an_unavailable_model() -> None:
    settings = audio_settings(groq_api_key="")
    router = AudioRouter(settings)
    with pytest.raises(AppError) as error:
        router.resolve("groq/whisper-large-v3", AudioTask.TRANSCRIPTION)
    assert error.value.code == "audio_model_unavailable"


def test_router_rejects_task_mismatch() -> None:
    settings = audio_settings()
    router = AudioRouter(settings)
    with pytest.raises(AppError) as error:
        router.resolve("groq/whisper-large-v3", AudioTask.SPEECH)
    assert error.value.code == "audio_task_mismatch"


async def test_transcription_route_returns_text_and_never_persists_by_default(client) -> None:
    settings = audio_settings()
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json={"text": "hello from route", "language": "english", "duration": 0.5},
        )

    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    router = AudioRouter(settings, providers=[GroqAudioProvider(settings, client=transport)])
    app.dependency_overrides[get_audio_router] = lambda: router
    try:
        response = await client.post(
            "/api/v1/audio/transcriptions",
            files={"file": ("clip.wav", wav_bytes(), "audio/wav")},
            data={"model": "groq/whisper-large-v3"},
        )
    finally:
        app.dependency_overrides.clear()
        await transport.aclose()
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "hello from route"
    assert body["persisted"] is False
    assert body["id"] is None
    assert calls == ["/openai/v1/audio/transcriptions"]


async def test_speech_route_returns_audio_without_cache(client) -> None:
    settings = audio_settings()
    raw = wav_bytes()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=raw,
            headers={"content-type": "audio/wav"},
        )

    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    router = AudioRouter(settings, providers=[GroqAudioProvider(settings, client=transport)])
    app.dependency_overrides[get_audio_router] = lambda: router
    try:
        response = await client.post(
            "/api/v1/audio/speech",
            json={
                "text": "hello",
                "model": "groq/canopylabs/orpheus-v1-english",
                "voice": "autumn",
            },
        )
    finally:
        app.dependency_overrides.clear()
        await transport.aclose()
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("audio/wav")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-audio-provider"] == "groq"
    assert response.content == raw
