"""Shared transport error mapping for provider adapters.

Every adapter maps network failures to the same stable codes so the chat SSE
stream and the frontend see one vocabulary. Messages never contain request
bodies, URLs with query strings or credentials.
"""

from __future__ import annotations

import logging

import httpx

from app.core.errors import ProviderError

logger = logging.getLogger("emberline.provider.transport")

PROVIDER_LABELS = {
    "gemini": "Gemini",
    "groq": "Groq",
    "xai": "xAI",
    "huggingface": "Hugging Face",
}


def provider_label(provider: str) -> str:
    return PROVIDER_LABELS.get(provider, provider)


def transport_error(
    exc: Exception, *, provider: str, emitted: bool = False
) -> ProviderError:
    """Map a timeout or transport failure to a stable provider error.

    ``emitted`` says whether text already reached the user. An interruption
    after partial text keeps the same code but a different message, so the
    frontend can keep the partial answer.
    """
    name = provider_label(provider)
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError("provider_timeout", f"{name} did not answer in time.", 504)
    if emitted:
        return ProviderError(
            "provider_unavailable",
            f"The {name} stream stopped before it finished.",
            502,
        )
    return ProviderError("provider_unavailable", f"{name} is unreachable.", 503)


def status_error(status: int, *, provider: str) -> ProviderError:
    """Map an upstream HTTP status to a stable provider error."""
    name = provider_label(provider)
    logger.warning("%s_error status=%s", provider, status)
    if status == 429:
        return ProviderError(
            "provider_rate_limited",
            f"The {name} rate limit is reached. Please wait and try again.",
            429,
        )
    if status in (401, 403):
        return ProviderError(
            "provider_auth_failed", f"The {name} API key was rejected by the provider.", 502
        )
    if status == 404:
        return ProviderError(
            "model_not_available",
            f"The configured {name} model is not available to this key.",
            400,
        )
    if status >= 500:
        return ProviderError("provider_unavailable", f"{name} is temporarily unavailable.", 503)
    return ProviderError("provider_error", f"The {name} request failed ({status}).", 502)
