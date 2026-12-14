"""Shared hosted-audio provider plumbing.

Credentials stay in the backend. Errors are mapped to the same stable codes the
rest of Emberline uses, with audio-specific messages that never include the
request body, an audio URL, or a provider credential.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

import httpx

from app.audio.interfaces import AudioModelInfo, SpeechRequest, SpeechResult, TranscriptionRequest, TranscriptionResult, Voice
from app.core.config import Settings
from app.core.errors import ProviderError

logger = logging.getLogger("emberline.audio")

PROVIDER_LABELS = {
    "groq": "Groq",
    "xai": "xAI",
    "gemini": "Gemini",
    "huggingface": "Hugging Face",
    "local": "Browser-local",
}


def label_for(provider: str) -> str:
    return PROVIDER_LABELS.get(provider, provider)


class HostedAudioProvider:
    name: str = ""
    label: str = ""
    execution_mode = "hosted"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.settings.audio_timeout_seconds, connect=15.0),
                limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
            )
        return self._owned_client

    def _status_error(self, status: int) -> ProviderError:
        name = self.label or label_for(self.name)
        logger.warning("%s_audio_error status=%s", self.name, status)
        if status == 413:
            return ProviderError(
                "audio_too_large",
                f"{name} rejected the audio as too large.",
                413,
            )
        if status == 429:
            return ProviderError(
                "provider_rate_limited",
                f"The {name} rate limit is reached. Please wait and try again.",
                429,
            )
        if status in (401, 403):
            return ProviderError(
                "provider_auth_failed",
                f"The {name} audio API key was rejected by the provider.",
                502,
            )
        if status == 404:
            return ProviderError(
                "audio_model_unavailable",
                f"The configured {name} audio model is not available to this key.",
                400,
            )
        if status >= 500:
            return ProviderError(
                "provider_unavailable",
                f"{name} is temporarily unavailable.",
                503,
            )
        return ProviderError(
            "provider_error",
            f"The {name} audio request failed ({status}).",
            502,
        )

    def _transport_error(self, exc: Exception) -> ProviderError:
        name = self.label or label_for(self.name)
        if isinstance(exc, httpx.TimeoutException):
            return ProviderError(
                "provider_timeout", f"{name} did not answer in time.", 504
            )
        return ProviderError("provider_unavailable", f"{name} is unreachable.", 503)

    def models(self) -> tuple[AudioModelInfo, ...]:
        raise NotImplementedError

    async def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult:
        raise NotImplementedError

    async def synthesize(self, request: SpeechRequest) -> SpeechResult:
        raise NotImplementedError

    async def list_voices(self, *, refresh: bool = False) -> tuple[Voice, ...]:
        return ()

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None


def decode_json(response: httpx.Response, provider: str) -> dict[str, object]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError(
            "provider_error",
            f"{label_for(provider)} returned an invalid audio response.",
            502,
        ) from exc
    if not isinstance(payload, dict):
        raise ProviderError(
            "provider_error",
            f"{label_for(provider)} returned an invalid audio response.",
            502,
        )
    return payload


def segments_from_words(words: Iterable[object]) -> tuple:
    from app.audio.interfaces import TranscriptSegment

    result = []
    for word in words:
        if not isinstance(word, dict):
            continue
        text = word.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        start = word.get("start")
        end = word.get("end")
        result.append(
            TranscriptSegment(
                text=text.strip(),
                start_ms=int(round(float(start) * 1000)) if isinstance(start, (int, float)) else None,
                end_ms=int(round(float(end) * 1000)) if isinstance(end, (int, float)) else None,
            )
        )
    return tuple(result)
