"""xAI Grok adapter.

xAI is a separate company and API from Groq. This uses the OpenAI-compatible
Chat Completions endpoint at https://api.x.ai/v1 (official REST reference).
Model identifiers come from XAI_MODEL and are not assumed across providers.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing

import httpx

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.base import (
    ChatProvider,
    ChatTurn,
    ImageInput,
    ModelCapabilities,
    normalize_finish_reason,
)
from app.providers.transport import status_error, transport_error
from app.services.generation_profiles import GenerationProfile, resolve_generation_profile

logger = logging.getLogger("emberline.provider.xai")

# Documented image-input limits for Grok models: JPEG, PNG, WebP, ICO.
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")


class XAIProvider(ChatProvider):
    name = "xai"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None

    @property
    def configured(self) -> bool:
        return bool(self.settings.xai_api_key)

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.settings.request_timeout_seconds, connect=15.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._owned_client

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
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None,
        profile: GenerationProfile | None,
    ) -> dict[str, object]:
        resolved = profile or resolve_generation_profile(None, "xai", model)
        body: dict[str, object] = {
            "model": model,
            "messages": self._messages(turns, system),
            "stream": True,
            resolved.max_tokens_field: resolved.max_output_tokens,
        }
        if resolved.supports_temperature and resolved.temperature is not None:
            body["temperature"] = resolved.temperature
        if resolved.supports_top_p and resolved.top_p is not None:
            body["top_p"] = resolved.top_p
        return body

    async def _stream(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None,
        profile: GenerationProfile | None,
        on_finish: Callable[[str], None] | None,
    ) -> AsyncIterator[str]:
        if not self.configured:
            raise ProviderError("provider_unavailable", "xAI is not configured.", 503)
        client = await self._get_client()
        body = self._body(turns, model, system, profile)
        headers = {
            "Authorization": f"Bearer {self.settings.xai_api_key}",
            "Content-Type": "application/json",
        }
        emitted = False
        reported = False
        # The async context manager closes the upstream response when this
        # generator is closed, which cancels the provider request.
        try:
            async with client.stream(
                "POST",
                f"{self.settings.xai_base_url.rstrip('/')}/chat/completions",
                json=body,
                headers=headers,
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    raise status_error(response.status_code, provider="xai")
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
                        logger.warning("xai_stream_error")
                        raise ProviderError(
                            "provider_error", "xAI reported an error during generation.", 502
                        )
                    for choice in event.get("choices", []):
                        delta = choice.get("delta", {}).get("content")
                        if delta:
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
        except ProviderError:
            raise
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise transport_error(exc, provider="xai", emitted=emitted) from exc
        if not emitted:
            raise ProviderError(
                "empty_response",
                "xAI returned no text. The request may have been filtered.",
                502,
            )

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        async with aclosing(self._stream(turns, model, system, None, None)) as stream:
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
        async with aclosing(self._stream(turns, model, system, profile, on_finish)) as stream:
            async for delta in stream:
                yield delta

    async def model_ids(self) -> set[str] | None:
        """List model ids from the metadata endpoint. No generation happens."""
        if not self.configured:
            return None
        try:
            client = await self._get_client()
            response = await client.get(
                f"{self.settings.xai_base_url.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {self.settings.xai_api_key}"},
                timeout=10.0,
            )
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        models = payload.get("data")
        if not isinstance(models, list):
            return None
        return {
            entry["id"]
            for entry in models
            if isinstance(entry, dict) and isinstance(entry.get("id"), str)
        }

    async def health_check(self) -> bool:
        return await self.model_ids() is not None

    async def model_capabilities(self, model: str) -> ModelCapabilities:
        # Grok 4.7 and later text models accept image input. The configured model
        # is treated as multimodal only when the name is a current Grok 4+ model.
        vision = model.startswith("grok-4") or model.startswith("grok-3")
        return ModelCapabilities(
            vision=vision,
            image_types=IMAGE_TYPES if vision else (),
            context_window=500_000,
            max_output_tokens=16_384,
        )

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None
