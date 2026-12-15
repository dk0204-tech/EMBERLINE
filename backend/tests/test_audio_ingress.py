"""Phase 9.3 ASGI ingress tests for the audio upload body guard.

These tests exercise the real FastAPI application path through the ASGI
middleware stack, not a standalone byte counter. The transcription provider
uses ``httpx.MockTransport`` and never makes a network call.
"""

from __future__ import annotations

import json
import struct

import httpx
import pytest

from app.api.deps import get_audio_router
from app.audio.providers.groq import GroqAudioProvider
from app.audio.router import AudioRouter
from app.core.config import Settings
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


def wav_of_size(size: int, *, sample_rate: int = 8_000) -> bytes:
    """A structurally valid mono 16-bit PCM WAV of exactly ``size`` bytes."""

    assert size >= 44
    payload_size = size - 44
    if payload_size % 2:
        payload_size -= 1
    payload = b"\x00" * payload_size
    byte_rate = sample_rate * 2
    header = b"RIFF" + struct.pack("<I", 36 + len(payload)) + b"WAVE"
    header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, byte_rate, 2, 16)
    header += b"data" + struct.pack("<I", len(payload))
    data = header + payload
    if len(data) < size:
        data += b"\x00" * (size - len(data))
    return data


BOUNDARY = "----EmberlineAudioBoundary"


def multipart(
    file_bytes: bytes,
    *,
    filename: str = "clip.wav",
    mime: str = "audio/wav",
    fields: dict[str, str] | None = None,
) -> tuple[bytes, str]:
    chunks: list[bytes] = []
    for name, value in (fields or {}).items():
        chunks.append(
            f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    chunks.append(
        (
            f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'
        ).encode()
        + file_bytes
        + b"\r\n"
    )
    chunks.append(f"--{BOUNDARY}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={BOUNDARY}"


def multipart_of_total_size(target: int, *, filename: str = "clip.wav") -> tuple[bytes, str]:
    """Build a multipart request whose total body length is exactly ``target``."""

    empty_body, content_type = multipart(b"")
    overhead = len(empty_body)
    file_size = target - overhead
    assert file_size >= 44
    body, content_type = multipart(wav_of_size(file_size), filename=filename)
    assert len(body) == target
    return body, content_type


async def asgi_call(
    *,
    method: str,
    path: str,
    chunks: list[bytes],
    headers: dict[str, str] | None = None,
    disconnect_after_chunks: bool = False,
) -> tuple[int, dict[str, str], bytes, int]:
    """Call the real ASGI app with full control over the receive channel.

    Returns (status, headers, body, receive_calls).
    """

    messages: list[dict[str, object]] = []
    for index, chunk in enumerate(chunks):
        messages.append(
            {
                "type": "http.request",
                "body": chunk,
                "more_body": (index < len(chunks) - 1) or disconnect_after_chunks,
            }
        )
    if disconnect_after_chunks:
        messages.append({"type": "http.disconnect"})

    receive_calls = 0
    message_index = 0

    async def receive():
        nonlocal receive_calls, message_index
        receive_calls += 1
        if message_index < len(messages):
            item = messages[message_index]
            message_index += 1
            return item
        return {"type": "http.disconnect"}

    status = 0
    response_headers: dict[str, str] = {}
    body_parts: list[bytes] = []

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = int(message["status"])
            for key, value in message.get("headers", []):
                response_headers[key.decode("latin-1").lower()] = value.decode("latin-1")
        elif message["type"] == "http.response.body":
            body_parts.append(message.get("body", b""))

    raw_headers = {"host": "test"}
    if headers:
        raw_headers.update({key.lower(): value for key, value in headers.items()})
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [(key.encode("latin-1"), value.encode("latin-1")) for key, value in raw_headers.items()],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
        "scheme": "http",
        "root_path": "",
    }
    await app(scope, receive, send)
    return status, response_headers, b"".join(body_parts), receive_calls


class ProviderProbe:
    def __init__(self, settings: Settings) -> None:
        self.calls: list[str] = []
        self.router = AudioRouter(settings, providers=[self._provider(settings)])

    def _provider(self, settings: Settings) -> GroqAudioProvider:
        async def handler(request: httpx.Request) -> httpx.Response:
            self.calls.append(request.url.path)
            return httpx.Response(
                200,
                json={
                    "text": "hello from ingress",
                    "language": "english",
                    "duration": 0.5,
                },
            )

        self._transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return GroqAudioProvider(settings, client=self._transport)

    async def aclose(self) -> None:
        await self._transport.aclose()


@pytest.fixture
def env(monkeypatch):
    from conftest import patch_settings

    def build(**overrides: object):
        values: dict[str, object] = {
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
        settings = Settings(**values)
        patch_settings(monkeypatch, settings)
        return settings

    return build


@pytest.fixture
async def probe(env):
    settings = env(audio_max_upload_mb=1, audio_multipart_overhead_bytes=0)
    instance = ProviderProbe(settings)
    app.dependency_overrides[get_audio_router] = lambda: instance.router
    yield instance
    app.dependency_overrides.clear()
    await instance.aclose()


# 1. Comfortably below the limit.
async def test_request_below_limit_is_transcribed(probe) -> None:
    body, content_type = multipart(wav_bytes())
    status, _, payload, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[body],
        headers={"content-type": content_type, "content-length": str(len(body))},
    )
    assert status == 200
    assert json.loads(payload)["text"] == "hello from ingress"
    assert probe.calls == ["/openai/v1/audio/transcriptions"]


# 2. Request exactly at the permitted body limit.
async def test_request_at_body_limit_is_accepted(probe) -> None:
    limit = 1024 * 1024
    body, content_type = multipart_of_total_size(limit)
    assert len(body) == limit
    status, _, payload, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[body],
        headers={"content-type": content_type, "content-length": str(len(body))},
    )
    assert status == 200, payload
    assert json.loads(payload)["text"] == "hello from ingress"


# 3. Request exceeding the body limit.
async def test_request_over_body_limit_returns_413_before_provider(probe) -> None:
    limit = 1024 * 1024
    body, content_type = multipart(wav_of_size(limit))
    assert len(body) > limit
    status, headers, payload, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[body],
        headers={"content-type": content_type, "content-length": str(len(body))},
    )
    assert status == 413
    assert headers["content-type"].startswith("application/json")
    assert json.loads(payload)["error"]["code"] == "audio_too_large"
    assert probe.calls == []


# 4. Request without Content-Length (chunked transfer).
async def test_request_without_content_length_is_counted(probe) -> None:
    small_body, content_type = multipart(wav_bytes())
    status, _, _, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[small_body[:10], small_body[10:100], small_body[100:]],
        headers={"content-type": content_type},
    )
    assert status == 200

    big_body, content_type = multipart(wav_of_size(1024 * 1024))
    status, _, payload, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[big_body[: 512 * 1024], big_body[512 * 1024 :]],
        headers={"content-type": content_type},
    )
    assert status == 413
    assert json.loads(payload)["error"]["code"] == "audio_too_large"


# 5. Misleading Content-Length.
async def test_misleading_content_length_is_rejected_by_actual_bytes(probe) -> None:
    body, content_type = multipart(wav_of_size(1024 * 1024))
    body = body[: 1024 * 1024 + 10]
    # Content-Length claims the request is tiny.
    status, _, payload, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[body[: 200 * 1024], body[200 * 1024 :]],
        headers={"content-type": content_type, "content-length": "100"},
    )
    assert status == 413
    assert json.loads(payload)["error"]["code"] == "audio_too_large"

    # A declared length above the limit is rejected before reading the body.
    status, _, _, receive_calls = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[b"tiny"],
        headers={
            "content-type": content_type,
            "content-length": str(1024 * 1024 + 1),
        },
    )
    assert status == 413
    assert receive_calls == 0


# 6. Incrementally delivered request body.
async def test_incremental_delivery_is_counted(probe) -> None:
    body, content_type = multipart(wav_bytes())
    step = max(1, len(body) // 7)
    chunks = [body[i : i + step] for i in range(0, len(body), step)]
    status, _, _, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=chunks,
        headers={"content-type": content_type},
    )
    assert status == 200
    assert probe.calls == ["/openai/v1/audio/transcriptions"]


# 7. Client disconnect during upload.
async def test_client_disconnect_during_upload_is_handled(probe) -> None:
    body, content_type = multipart(wav_bytes())
    status, _, payload, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[body[: len(body) // 3]],
        headers={"content-type": content_type, "content-length": str(len(body))},
        disconnect_after_chunks=True,
    )
    assert status == 400
    assert json.loads(payload)["error"]["code"] == "client_disconnected"
    assert probe.calls == []


# 8. Oversized upload rejected before transcription provider execution.
async def test_oversized_upload_never_reaches_provider(probe) -> None:
    body, content_type = multipart(wav_of_size(1024 * 1024 + 16))
    status, _, _, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[body],
        headers={"content-type": content_type},
    )
    assert status == 413
    assert probe.calls == []


# 9. Unrelated endpoint remains unaffected.
async def test_unrelated_endpoint_is_not_subject_to_audio_guard(probe) -> None:
    # Body is larger than the 1 MiB audio request limit, but this is /speech.
    payload = b'{"text":"' + b"x" * (1024 * 1024 + 50) + b'","model":"m"}'
    status, _, body, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/speech",
        chunks=[payload],
        headers={"content-type": "application/json", "content-length": str(len(payload))},
    )
    assert status != 413
    # It reaches normal validation instead of the audio upload guard.
    assert b"audio_too_large" not in body
    assert probe.calls == []

    # CORS preflight for the guarded path is still handled normally.
    status, headers, _, _ = await asgi_call(
        method="OPTIONS",
        path="/api/v1/audio/transcriptions",
        chunks=[],
        headers={
            "origin": "http://localhost:3000",
            "access-control-request-method": "POST",
        },
    )
    assert status == 200
    assert "access-control-allow-origin" in headers


# 10. Existing 25 MB (configured MB) file-level validation still works.
async def test_file_level_size_validation_still_applies(monkeypatch) -> None:
    from conftest import patch_settings

    settings = Settings(
        _env_file=None,
        groq_api_key="test-groq",
        allow_guest=True,
        guest_rate_limit_per_minute=1000,
        user_rate_limit_per_minute=1000,
        audio_rate_limit_per_minute=1000,
        audio_max_upload_mb=1,
        audio_multipart_overhead_bytes=1024 * 1024,
    )
    patch_settings(monkeypatch, settings)
    instance = ProviderProbe(settings)
    app.dependency_overrides[get_audio_router] = lambda: instance.router
    try:
        # File is 1 byte over the file limit, but the total body is under the
        # request-body limit (1 MiB file cap + 1 MiB overhead).
        body, content_type = multipart(wav_of_size(1024 * 1024 + 1))
        assert len(body) < 2 * 1024 * 1024
        status, _, payload, _ = await asgi_call(
            method="POST",
            path="/api/v1/audio/transcriptions",
            chunks=[body],
            headers={"content-type": content_type, "content-length": str(len(body))},
        )
        assert status == 413
        error = json.loads(payload)["error"]
        assert error["code"] == "audio_too_large"
        # The route-level message proves the file-level check ran.
        assert "1 MB or smaller" in error["message"]
        assert instance.calls == []
    finally:
        app.dependency_overrides.clear()
        await instance.aclose()


# 11. Multipart overhead is accounted for.
async def test_multipart_overhead_allows_a_file_at_the_file_limit(monkeypatch) -> None:
    # Use a separate settings environment with the documented overhead
    # allowance so multipart framing does not reject a legitimate file.
    from conftest import patch_settings

    settings = Settings(
        _env_file=None,
        groq_api_key="test-groq",
        allow_guest=True,
        guest_rate_limit_per_minute=1000,
        user_rate_limit_per_minute=1000,
        audio_rate_limit_per_minute=1000,
        audio_max_upload_mb=1,
        audio_multipart_overhead_bytes=1024 * 1024,
    )
    patch_settings(monkeypatch, settings)
    instance = ProviderProbe(settings)
    app.dependency_overrides[get_audio_router] = lambda: instance.router
    try:
        file_bytes = wav_of_size(1024 * 1024)
        body, content_type = multipart(file_bytes)
        assert len(body) > 1024 * 1024
        assert len(body) < 2 * 1024 * 1024
        status, _, payload, _ = await asgi_call(
            method="POST",
            path="/api/v1/audio/transcriptions",
            chunks=[body],
            headers={"content-type": content_type, "content-length": str(len(body))},
        )
        assert status == 200, payload
        assert instance.calls == ["/openai/v1/audio/transcriptions"]
    finally:
        app.dependency_overrides.clear()
        await instance.aclose()


# 12. Upload cleanup after parsing failure / aborted oversized upload.
async def test_upload_temp_file_closed_when_body_limit_aborts_parse(
    monkeypatch, probe
) -> None:
    import starlette.formparsers as formparsers

    tracked: list[object] = []
    original = formparsers.SpooledTemporaryFile

    class TrackingTempFile(original):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            tracked.append(self)

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", TrackingTempFile)

    limit = 1024 * 1024
    body, content_type = multipart(wav_of_size(limit + 64 * 1024))
    chunks = [body[i : i + 64 * 1024] for i in range(0, len(body), 64 * 1024)]
    status, _, payload, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=chunks,
        headers={"content-type": content_type},
    )
    assert status == 413
    assert json.loads(payload)["error"]["code"] == "audio_too_large"
    assert probe.calls == []
    # Starlette opened a SpooledTemporaryFile for the file part and closed it
    # when the body guard aborted the parse.
    assert tracked, "expected the multipart parser to open a temp file"
    assert all(getattr(item, "closed", False) for item in tracked)


# 13. Correct HTTP 413 response shape and security headers.
async def test_413_response_shape_and_headers(probe) -> None:
    body, content_type = multipart(wav_of_size(1024 * 1024))
    status, headers, payload, _ = await asgi_call(
        method="POST",
        path="/api/v1/audio/transcriptions",
        chunks=[body],
        headers={
            "content-type": content_type,
            "content-length": str(len(body)),
            "x-request-id": "phase93test",
        },
    )
    assert status == 413
    assert headers["content-type"].startswith("application/json")
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-request-id"] == "phase93test"
    error = json.loads(payload)["error"]
    assert set(error) == {"code", "message"}
    assert error["code"] == "audio_too_large"
    assert isinstance(error["message"], str) and error["message"]
