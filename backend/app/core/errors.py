import logging

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Structured application error with a stable machine code."""

    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ProviderError(AppError):
    def __init__(self, code: str, message: str, status_code: int = 502):
        super().__init__(code, message, status_code)


class ProviderUnavailable(ProviderError):
    def __init__(self, message: str = "No AI provider is configured for this capability."):
        super().__init__("provider_unavailable", message, 503)


logger = logging.getLogger("emberline.errors")


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    logger.warning("app_error code=%s status=%s", exc.code, exc.status_code)
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )
