"""Request IDs, security headers and safe request logging."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.body_limit import is_audio_transcription_request

logger = logging.getLogger("emberline.http")

MAX_BODY_BYTES = 13 * 1024 * 1024


def _request_id(request: Request) -> str:
    supplied = request.headers.get("x-request-id", "")
    if supplied and len(supplied) <= 80 and supplied.isascii() and supplied.replace("-", "").isalnum():
        return supplied
    return uuid.uuid4().hex


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = _request_id(request)
        request.state.request_id = request_id
        length = request.headers.get("content-length")
        # Audio uploads have their own bounded ASGI guard (file limit plus a
        # documented multipart overhead). Do not reject them with the smaller
        # general-purpose body cap before that guard can run.
        if (
            length
            and length.isdigit()
            and int(length) > MAX_BODY_BYTES
            and not is_audio_transcription_request(request.method, request.url.path)
        ):
            return JSONResponse(
                status_code=413,
                content={"error": {"code": "request_too_large", "message": "The request is too large."}},
                headers={"X-Request-ID": request_id},
            )
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("unhandled request=%s method=%s path=%s", request_id, request.method, request.url.path)
            raise
        elapsed = (time.perf_counter() - started) * 1000
        from app.core.concurrency import limiter_mode

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Emberline-Limits"] = limiter_mode()
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith(("/api/", "/health/")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            )
        if request.url.path.startswith("/api/"):
            logger.info(
                "request=%s method=%s path=%s status=%s ms=%.0f",
                request_id,
                request.method,
                request.url.path,
                response.status_code,
                elapsed,
            )
        return response
