"""Hugging Face Inference Providers adapter.

Requests go to the official Inference Router at
``https://router.huggingface.co/v1/chat/completions`` with an OpenAI-compatible
chat payload. Routing is pinned with ``model:provider`` so a request can never
be served by a different provider without the user knowing.

Hosted models are not guessed. Each model in ``HF_HOSTED_ALLOWED_MODELS`` is
validated against the Hub's ``inferenceProviderMapping`` metadata; only models
with a live text-generation provider, a provider-specific model id and an
acceptable licence are registered. Public ids are prefixed with ``hf:`` and are
kept separate from the provider-specific ids.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass, field

import httpx

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.base import (
    ChatProvider,
    ChatTurn,
    ModelCapabilities,
    normalize_finish_reason,
)
from app.services.generation_profiles import GenerationProfile

logger = logging.getLogger("emberline.provider.huggingface")

PROVIDER_NAME = "huggingface"
PUBLIC_ID_PREFIX = "hf:"

# Task names used by the Hub mapping. "conversational" is the chat task.
SUPPORTED_TASKS = frozenset(
    {"conversational", "text-generation", "text2text-generation", "image-text-to-text"}
)
VISION_TASKS = frozenset({"image-text-to-text"})
UNSUPPORTED_LICENCES = frozenset({"unknown", "other"})

# Preferred order when a model is served by several live providers.
PROVIDER_PREFERENCE = (
    "hf-inference",
    "together",
    "fireworks-ai",
    "novita",
    "deepinfra",
    "cerebras",
    "groq",
    "scaleway",
    "featherless-ai",
    "nscale",
    "hyperbolic",
    "nebius",
)

MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
PROVIDER_ID_PATTERN = re.compile(r"^[^\s]{1,200}$")

CREDIT_MARKERS = (
    "insufficient credit",
    "insufficient_credit",
    "no credit",
    "out of credits",
    "payment required",
    "billing",
    "quota",
)

DEFAULT_CONTEXT_WINDOW = 32_000
DEFAULT_MAX_OUTPUT_TOKENS = 4_096


@dataclass(frozen=True)
class HostedModel:
    """A validated hosted model. Provider ids stay on the server."""

    public_id: str
    hf_model_id: str
    provider: str
    provider_model_id: str
    task: str
    licence: str
    context_window: int = DEFAULT_CONTEXT_WINDOW
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    vision: bool = False

    @property
    def routing_model(self) -> str:
        """Router model string, e.g. ``org/model:together``. Never auto-routed."""
        return f"{self.hf_model_id}:{self.provider}"


@dataclass
class DiscoveryResult:
    models: list[HostedModel] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)


def parse_allowed_models(raw: str) -> tuple[list[tuple[str, str | None]], dict[str, str]]:
    """Parse each allowlist entry independently.

    Returns the valid ``(model_id, provider_hint)`` pairs plus a sanitised map
    of rejected entries. One bad entry never removes the other entries. The
    first entry for a model wins, so an explicit provider pin is preserved and
    repeated entries are ignored.
    """
    entries: list[tuple[str, str | None]] = []
    errors: dict[str, str] = {}
    seen: set[str] = set()
    for item in raw.split(","):
        entry = item.strip()
        if not entry:
            continue
        key = entry[:120]
        model_id, _, provider = entry.partition("@")
        model_id = model_id.strip()
        provider = provider.strip() or None
        if not MODEL_ID_PATTERN.match(model_id):
            errors[key] = "hf_invalid_model_id"
            continue
        if provider is not None and not PROVIDER_ID_PATTERN.match(provider):
            errors[key] = "hf_invalid_provider_id"
            continue
        if model_id in seen:
            continue
        seen.add(model_id)
        entries.append((model_id, provider))
    return entries, errors


def _licence(payload: dict[str, object]) -> str:
    card = payload.get("cardData")
    if isinstance(card, dict):
        value = card.get("license")
        if isinstance(value, str) and value.strip():
            return value.strip()
    tags = payload.get("tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag.lower().startswith("license:"):
                value = tag.split(":", 1)[1].strip()
                if value:
                    return value
    return "unspecified"


def _positive_int(value: object, fallback: int) -> int:
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, float) and value > 0:
        return int(value)
    return fallback


def _input_modalities(payload: dict[str, object]) -> list[str]:
    architecture = payload.get("architecture")
    if not isinstance(architecture, dict):
        return []
    modalities = architecture.get("input_modalities")
    if isinstance(modalities, list):
        return [item for item in modalities if isinstance(item, str)]
    return []


def parse_inference_provider_mapping(
    payload: dict[str, object],
    hf_model_id: str,
    provider_hint: str | None = None,
) -> HostedModel:
    """Validate Hub metadata and build one hosted model.

    Raises ``ProviderError`` with a stable code when the model cannot be
    registered. No network access happens here.
    """
    if not isinstance(payload, dict) or not payload:
        raise ProviderError("hf_invalid_mapping", "The Hugging Face model metadata is empty.", 502)

    gated = payload.get("gated")
    if gated not in (None, False, "false"):
        raise ProviderError(
            "hf_model_gated",
            f"{hf_model_id} is gated. Accept its licence on Hugging Face before use.",
            403,
        )

    mapping = payload.get("inferenceProviderMapping")
    if not isinstance(mapping, dict) or not mapping:
        raise ProviderError(
            "hf_invalid_mapping",
            f"{hf_model_id} has no inference provider mapping.",
            502,
        )

    licence = _licence(payload)
    if licence.lower() in UNSUPPORTED_LICENCES:
        raise ProviderError(
            "hf_licence_unsupported",
            f"{hf_model_id} has an unsupported licence ('{licence}').",
            400,
        )

    candidates: list[tuple[str, str, str, int, int]] = []
    for name, entry in mapping.items():
        if not isinstance(name, str) or not isinstance(entry, dict):
            continue
        if entry.get("status") != "live":
            continue
        task = entry.get("task")
        if not isinstance(task, str) or task not in SUPPORTED_TASKS:
            continue
        provider_id = entry.get("providerId")
        if not isinstance(provider_id, str) or not PROVIDER_ID_PATTERN.match(provider_id.strip()):
            continue
        candidates.append(
            (
                name,
                provider_id.strip(),
                task,
                _positive_int(entry.get("context_length"), DEFAULT_CONTEXT_WINDOW),
                _positive_int(entry.get("max_completion_tokens"), DEFAULT_MAX_OUTPUT_TOKENS),
            )
        )

    if provider_hint is not None:
        candidates = [item for item in candidates if item[0] == provider_hint]
        if not candidates:
            raise ProviderError(
                "hf_provider_unavailable",
                f"{hf_model_id} is not served by the pinned provider '{provider_hint}'.",
                503,
            )

    if not candidates:
        raise ProviderError(
            "model_not_supported",
            f"{hf_model_id} has no live text-generation inference provider.",
            400,
        )

    def order(item: tuple[str, str, str, int, int]) -> tuple[int, str]:
        name = item[0]
        rank = PROVIDER_PREFERENCE.index(name) if name in PROVIDER_PREFERENCE else len(PROVIDER_PREFERENCE)
        return rank, name

    name, provider_id, task, context_window, max_output_tokens = sorted(candidates, key=order)[0]
    vision = task in VISION_TASKS or "image" in _input_modalities(payload)
    if vision:
        task = "image-text-to-text"
    return HostedModel(
        public_id=f"{PUBLIC_ID_PREFIX}{hf_model_id}",
        hf_model_id=hf_model_id,
        provider=name,
        provider_model_id=provider_id,
        task=task,
        licence=licence,
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        vision=vision,
    )


def _error_text(body: str) -> str:
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        return body[:400].lower()
    return _message_text(payload).lower()[:400]


def _message_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = [_message_text(value.get(key)) for key in ("error", "message", "detail")]
        return " ".join(part for part in parts if part)
    if isinstance(value, list):
        return " ".join(_message_text(item) for item in value)
    return ""


def _is_credit_error(text: str) -> bool:
    return any(marker in text for marker in CREDIT_MARKERS)


OUTAGE_CODES = frozenset(
    {"hf_timeout", "hub_unreachable", "provider_rate_limited", "provider_auth_failed"}
)


def _outage_code(result: object) -> str | None:
    """Return a code when a discovery result is a Hub outage, not a bad model."""
    if isinstance(result, HostedModel) or not isinstance(result, str):
        return None
    if result in OUTAGE_CODES:
        return result
    if result.startswith("hub_error_5"):
        return result
    return None


def _raise_for_status(status: int, body: str) -> None:
    """Map an upstream HTTP failure to a stable Emberline error."""
    text = _error_text(body)
    logger.warning("huggingface_error status=%s", status)
    if "gated" in text:
        raise ProviderError(
            "hf_model_gated",
            "This Hugging Face model is gated. Accept its licence on Hugging Face first.",
            403,
        )
    if status == 402 or _is_credit_error(text):
        raise ProviderError(
            "hf_insufficient_credits",
            "Hugging Face Inference Providers has no credit left for this request.",
            402,
        )
    if status in (401, 403):
        raise ProviderError(
            "provider_auth_failed",
            "The Hugging Face token was rejected or lacks Inference Providers permission.",
            502,
        )
    if status == 404:
        raise ProviderError(
            "model_not_available",
            "The Hugging Face model or its provider is not available.",
            400,
        )
    if status == 429:
        raise ProviderError(
            "provider_rate_limited",
            "The Hugging Face rate limit is reached. Please wait and try again.",
            429,
        )
    if status in (400, 422) and (
        "not supported" in text or "unsupported" in text or "does not support" in text
    ):
        raise ProviderError(
            "model_not_supported",
            "The Hugging Face model does not support this request. Check its parameters.",
            400,
        )
    if status in (400, 422):
        raise ProviderError(
            "hf_invalid_request",
            "Hugging Face rejected the request. Check the model's supported parameters.",
            400,
        )
    if status in (502, 503, 504):
        raise ProviderError(
            "provider_unavailable", "Hugging Face is temporarily unavailable.", 503
        )
    raise ProviderError("provider_error", f"The Hugging Face request failed ({status}).", 502)


class HostedModelCatalog:
    """Validated hosted models: synchronous reads, asynchronous refresh."""

    def __init__(self) -> None:
        self._models: dict[str, HostedModel] = {}
        self._errors: dict[str, str] = {}
        self._checked_at = 0.0
        self._last_error: str | None = None

    def models(self) -> list[HostedModel]:
        return list(self._models.values())

    def get(self, public_id: str) -> HostedModel | None:
        return self._models.get(public_id)

    def errors(self) -> dict[str, str]:
        return dict(self._errors)

    def checked_at(self) -> str | None:
        if not self._checked_at:
            return None
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._checked_at))

    def last_error(self) -> str | None:
        return self._last_error

    def stale(self, ttl: float) -> bool:
        return not self._checked_at or (time.monotonic() - self._checked_at) > max(30.0, ttl)

    def replace(self, models: list[HostedModel], errors: dict[str, str]) -> None:
        self._models = {model.public_id: model for model in models}
        self._errors = dict(errors)
        self._checked_at = time.monotonic()
        self._last_error = None

    def mark_failure(self, code: str, errors: dict[str, str] | None = None) -> None:
        """Record an outage without discarding a previously valid catalogue.

        The last successful ``checked_at`` stays unchanged, so the next read
        still sees a stale catalogue and can retry later.
        """
        self._last_error = code
        if errors:
            self._errors = dict(errors)


class HuggingFaceProvider(ChatProvider):
    name = PROVIDER_NAME

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
        catalog: HostedModelCatalog | None = None,
    ):
        self.settings = settings
        self.catalog = catalog or HostedModelCatalog()
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None
        self._discovery_lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        return bool(self.settings.hf_hosted_configured)

    @property
    def base_url(self) -> str:
        return self.settings.hf_router_base_url.rstrip("/")

    @property
    def hub_url(self) -> str:
        return self.settings.hf_hub_base_url.rstrip("/")

    def _request_timeout(self) -> float:
        return max(5.0, min(float(self.settings.hf_hosted_request_timeout), 300.0))

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._request_timeout(), connect=10.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._owned_client

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.hf_token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }

    def _messages(self, turns: list[ChatTurn], system: str | None) -> list[dict[str, object]]:
        messages: list[dict[str, object]] = []
        if system:
            messages.append({"role": "system", "content": system})
        for turn in turns:
            if turn.images:
                content: list[dict[str, object]] = [
                    {"type": "text", "text": turn.content or "(see image)"}
                ]
                for image in turn.images:
                    content.append(
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{image.mime};base64,{image.data}"},
                        }
                    )
                messages.append({"role": turn.role, "content": content})
            elif turn.content:
                messages.append({"role": turn.role, "content": turn.content})
        return messages

    def _body(
        self, turns: list[ChatTurn], model: str, system: str | None, stream: bool
    ) -> dict[str, object]:
        temperature = min(max(float(self.settings.hf_hosted_temperature), 0.0), 2.0)
        top_p = min(max(float(self.settings.hf_hosted_top_p), 0.01), 1.0)
        max_tokens = min(max(int(self.settings.hf_hosted_max_output_tokens), 1), 32_768)
        return {
            "model": model,
            "messages": self._messages(turns, system),
            "stream": stream,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
        }

    @staticmethod
    def _stream_error(error: object) -> None:
        text = _message_text(error).lower()
        if _is_credit_error(text):
            raise ProviderError(
                "hf_insufficient_credits",
                "Hugging Face Inference Providers has no credit left for this request.",
                402,
            )
        if "gated" in text:
            raise ProviderError(
                "hf_model_gated",
                "This Hugging Face model is gated. Accept its licence on Hugging Face first.",
                403,
            )
        logger.warning("huggingface_stream_error")
        raise ProviderError(
            "provider_error", "Hugging Face reported an error during generation.", 502
        )

    async def _stream(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None,
        on_finish: Callable[[str], None] | None,
    ) -> AsyncIterator[str]:
        if not self.configured:
            raise ProviderError(
                "provider_unavailable", "Hugging Face hosted inference is not enabled.", 503
            )
        client = await self._get_client()
        body = self._body(turns, model, system, stream=True)
        emitted = False
        reported = False
        # The context manager closes the upstream response when the caller
        # closes this generator, which cancels the provider request.
        try:
            async with client.stream(
                "POST", f"{self.base_url}/chat/completions", json=body, headers=self._headers()
            ) as response:
                if response.status_code != 200:
                    raw = await response.aread()
                    _raise_for_status(response.status_code, raw.decode("utf-8", "replace"))
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload or payload == "[DONE]":
                        continue
                    try:
                        event = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if "error" in event:
                        self._stream_error(event["error"])
                    for choice in event.get("choices", []):
                        delta = choice.get("delta", {}).get("content")
                        if isinstance(delta, str) and delta:
                            emitted = True
                            yield delta
                        reason = normalize_finish_reason(choice.get("finish_reason"))
                        if reason == "content_filter":
                            raise ProviderError(
                                "content_filtered", "The model declined this request.", 400
                            )
                        if reason and on_finish is not None and not reported:
                            reported = True
                            on_finish(reason)
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "hf_timeout", "Hugging Face did not answer in time.", 504
            ) from exc
        except httpx.TransportError as exc:
            if emitted:
                raise ProviderError(
                    "hf_stream_interrupted",
                    "The Hugging Face stream stopped before it finished.",
                    502,
                ) from exc
            raise ProviderError(
                "provider_unavailable", "Hugging Face is unreachable.", 503
            ) from exc
        if not emitted:
            raise ProviderError(
                "empty_response",
                "Hugging Face returned no text. The request may have been filtered.",
                502,
            )

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        async with aclosing(self._stream(turns, model, system, None)) as stream:
            async for delta in stream:
                yield delta

    async def stream_chat(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None = None,
        *,
        profile: GenerationProfile | None = None,
        on_finish: Callable[[str], None] | None = None,
    ) -> AsyncIterator[str]:
        # Message output safety cap comes from the resolved profile; HF keeps
        # its documented max_tokens field for compatibility.
        async with aclosing(self._stream(turns, model, system, on_finish)) as stream:
            async for delta in stream:
                yield delta

    async def generate_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> str:
        """Non-streaming completion using the same router endpoint."""
        if not self.configured:
            raise ProviderError(
                "provider_unavailable", "Hugging Face hosted inference is not enabled.", 503
            )
        client = await self._get_client()
        body = self._body(turns, model, system, stream=False)
        try:
            response = await client.post(
                f"{self.base_url}/chat/completions", json=body, headers=self._headers()
            )
        except httpx.TimeoutException as exc:
            raise ProviderError(
                "hf_timeout", "Hugging Face did not answer in time.", 504
            ) from exc
        except httpx.TransportError as exc:
            raise ProviderError(
                "provider_unavailable", "Hugging Face is unreachable.", 503
            ) from exc
        if response.status_code != 200:
            _raise_for_status(response.status_code, response.text)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                "provider_error", "Hugging Face returned an invalid response.", 502
            ) from exc
        if not isinstance(payload, dict):
            raise ProviderError(
                "provider_error", "Hugging Face returned an invalid response.", 502
            )
        if "error" in payload:
            self._stream_error(payload["error"])
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderError(
                "empty_response", "Hugging Face returned no text.", 502
            )
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            content = "".join(
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(
                "empty_response", "Hugging Face returned no text.", 502
            )
        return content

    async def model_capabilities(self, model: str) -> ModelCapabilities:
        hosted = self.catalog.get(model) or self.catalog.get(f"{PUBLIC_ID_PREFIX}{model}")
        if hosted is None:
            return ModelCapabilities()
        return ModelCapabilities(
            vision=hosted.vision,
            image_types=("image/png", "image/jpeg", "image/webp") if hosted.vision else (),
            context_window=hosted.context_window,
            max_output_tokens=hosted.max_output_tokens,
        )

    async def health_check(self) -> bool:
        if not self.configured:
            return False
        try:
            client = await self._get_client()
            response = await client.get(f"{self.base_url}/models", headers=self._headers())
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def discover(self) -> DiscoveryResult:
        """Validate allowlisted models against the Hub provider mapping."""
        if not self.configured:
            self.catalog.replace([], {})
            return DiscoveryResult()

        async with self._discovery_lock:
            entries, entry_errors = parse_allowed_models(
                self.settings.hf_hosted_allowed_models
            )

            if not entries:
                self.catalog.replace([], entry_errors)
                return DiscoveryResult(errors=entry_errors)

            client = await self._get_client()
            results = await asyncio.gather(
                *(self._discover_one(client, model_id, hint) for model_id, hint in entries)
            )

        models: list[HostedModel] = []
        errors: dict[str, str] = dict(entry_errors)
        for model_id, result in zip((entry[0] for entry in entries), results, strict=True):
            if isinstance(result, HostedModel):
                models.append(result)
            else:
                errors[model_id] = result

        outage = next(
            (code for code in (_outage_code(result) for result in results) if code), None
        )
        if not models and outage and self.catalog.models():
            # Hub outage or timeout: keep the last good catalogue in place.
            self.catalog.mark_failure(outage, errors)
            return DiscoveryResult(models=self.catalog.models(), errors=errors)

        self.catalog.replace(models, errors)
        return DiscoveryResult(models=models, errors=errors)

    async def _discover_one(
        self, client: httpx.AsyncClient, model_id: str, provider_hint: str | None
    ) -> HostedModel | str:
        try:
            response = await client.get(
                f"{self.hub_url}/api/models/{model_id}",
                params={"expand[]": "inferenceProviderMapping"},
                headers={"Authorization": f"Bearer {self.settings.hf_token}"},
            )
        except httpx.TimeoutException:
            return "hf_timeout"
        except httpx.TransportError:
            return "hub_unreachable"
        if response.status_code != 200:
            text = _error_text(response.text)
            if "gated" in text:
                return "hf_model_gated"
            if response.status_code in (401, 403):
                return "provider_auth_failed"
            if response.status_code == 404:
                return "hf_model_not_found"
            if response.status_code == 429:
                return "provider_rate_limited"
            return f"hub_error_{response.status_code}"
        try:
            payload = response.json()
        except ValueError:
            return "hf_invalid_mapping"
        if not isinstance(payload, dict):
            return "hf_invalid_mapping"
        try:
            return parse_inference_provider_mapping(payload, model_id, provider_hint)
        except ProviderError as exc:
            logger.warning("huggingface_model_rejected model=%s code=%s", model_id, exc.code)
            return exc.code

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None
