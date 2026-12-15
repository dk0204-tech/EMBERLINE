"""Bounded streaming ASGI body guard for audio upload ingress.

The audio endpoint accepts one audio file of up to ``AUDIO_MAX_UPLOAD_MB``
(default 25 MB) inside a ``multipart/form-data`` request body. Multipart
framing, part headers and the small text fields add overhead, so the total
request-body limit is deliberately larger than the audio-file limit:

    request-body limit = audio file limit + AUDIO_MULTIPART_OVERHEAD_BYTES

The default overhead is 1 MiB. That safely covers boundaries, part headers
and the documented form field limits (model 200, language 16, prompt 1000,
persist and boundary markers), while still bounding an oversized stream.

The guard counts bytes incrementally from the ASGI ``receive`` channel.
It never buffers the request body. ``Content-Length`` is used only for an
early rejection; it is never trusted to admit a request. A missing,
incorrect or chunked Content-Length is handled by counting the actual bytes.

When the limit is crossed, the guard raises to abort the multipart parse (so
Starlette closes any temporary upload file), suppresses the framework's own
400 parse error response, and sends one sanitised HTTP 413 response instead.
"""

from __future__ import annotations

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

AUDIO_TRANSCRIPTION_PATH = "/api/v1/audio/transcriptions"
AUDIO_TRANSCRIPTION_METHOD = "POST"
DEFAULT_MULTIPART_OVERHEAD_BYTES = 1024 * 1024


def is_audio_transcription_request(method: str | None, path: str | None) -> bool:
    """Return True only for the guarded audio upload endpoint."""

    return method == AUDIO_TRANSCRIPTION_METHOD and path == AUDIO_TRANSCRIPTION_PATH


def audio_request_body_limit(
    max_upload_mb: int,
    overhead_bytes: int = DEFAULT_MULTIPART_OVERHEAD_BYTES,
) -> int:
    """Total body limit: file limit plus documented multipart overhead."""

    return max(1, max_upload_mb) * 1024 * 1024 + max(0, overhead_bytes)


class _BodyTooLarge(Exception):
    pass


class AudioBodyLimitMiddleware:
    """Count and bound the request body for audio transcription uploads only."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    def _limit(self) -> int:
        # Imported at call time so tests and runtime settings patches apply.
        from app.core import config as core_config

        settings = core_config.get_settings()
        return audio_request_body_limit(
            settings.audio_max_upload_mb,
            settings.audio_multipart_overhead_bytes,
        )

    @staticmethod
    def _json_response(status: int, code: str, message: str) -> list[Message]:
        body = json.dumps({"error": {"code": code, "message": message}}).encode("utf-8")
        return [
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            },
            {"type": "http.response.body", "body": body, "more_body": False},
        ]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or not is_audio_transcription_request(
            scope.get("method"), scope.get("path")
        ):
            await self.app(scope, receive, send)
            return

        limit = self._limit()
        declared: bytes | None = None
        for key, value in scope.get("headers") or []:
            if key.lower() == b"content-length":
                declared = value
                break
        if declared is not None:
            try:
                declared_length = int(declared)
            except ValueError:
                declared_length = None
            if declared_length is not None and declared_length > limit:
                # Reject before reading any byte from the client.
                for message in self._json_response(
                    413,
                    "audio_too_large",
                    "The audio upload request is too large.",
                ):
                    await send(message)
                return

        received = 0
        too_large = False
        disconnected = False
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal response_started
            # Suppress the framework's generic 400 parse error when this guard
            # is about to send the correct 413 (or disconnect) response.
            if too_large or disconnected:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        async def limited_receive() -> Message:
            nonlocal received, too_large, disconnected
            message = await receive()
            if message.get("type") == "http.request":
                chunk = message.get("body") or b""
                received += len(chunk)
                if received > limit:
                    too_large = True
                    raise _BodyTooLarge
            elif message.get("type") == "http.disconnect":
                disconnected = True
            return message

        try:
            await self.app(scope, limited_receive, send_wrapper)
        except _BodyTooLarge:
            pass
        except Exception as exc:  # noqa: BLE001 - disconnect handling below
            from starlette.requests import ClientDisconnect

            if not isinstance(exc, ClientDisconnect):
                raise
            disconnected = True

        if response_started:
            return
        if too_large:
            for message in self._json_response(
                413,
                "audio_too_large",
                "The audio upload request is too large.",
            ):
                await send(message)
        elif disconnected:
            for message in self._json_response(
                400,
                "client_disconnected",
                "The upload was interrupted.",
            ):
                await send(message)
