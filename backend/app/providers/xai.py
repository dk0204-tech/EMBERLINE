"""xAI Grok adapter.

xAI is a separate company and API from Groq. This uses the OpenAI-compatible
Chat Completions endpoint at https://api.x.ai/v1 (official REST reference).
Model identifiers come from XAI_MODEL and are not assumed across providers.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

import httpx

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.base import ChatProvider, ChatTurn, ImageInput, ModelCapabilities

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

    @staticmethod
    def _raise_for_status(status: int, body: str) -> None:
        logger.warning("xai_error status=%s", status)
        if status == 429:
            raise ProviderError(
                "provider_rate_limited",
                "The xAI rate limit or credit limit is reached. Please wait and try again.",
                429,
            )
        if status in (401, 403):
            raise ProviderError(
                "provider_auth_failed", "The xAI API key was rejected by the provider.", 502
            )
        if status == 404:
            raise ProviderError(
                "model_not_available", "The configured xAI model is not available to this key.", 400
            )
        raise ProviderError("provider_error", f"The xAI request failed ({status}).", 502)

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        if not self.configured:
            raise ProviderError("provider_unavailable", "xAI is not configured.", 503)
        client = await self._get_client()
        body = {
            "model": model,
            "messages": self._messages(turns, system),
            "stream": True,
            "temperature": 0.7,
            "max_tokens": 16_384,
        }
        headers = {
            "Authorization": f"Bearer {self.settings.xai_api_key}",
            "Content-Type": "application/json",
        }
        emitted = False
        # The async context manager closes the upstream response when this
        # generator is closed, which cancels the provider request.
        async with client.stream(
            "POST", f"{self.settings.xai_base_url.rstrip('/')}/chat/completions", json=body, headers=headers
        ) as response:
            if response.status_code != 200:
                raw = await response.aread()
                self._raise_for_status(response.status_code, raw.decode("utf-8", "replace"))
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
                    raise ProviderError("provider_error", "xAI reported an error during generation.", 502)
                for choice in event.get("choices", []):
                    delta = choice.get("delta", {}).get("content")
                    if delta:
                        emitted = True
                        yield delta
                    if choice.get("finish_reason") == "content_filter":
                        raise ProviderError(
                            "content_filtered", "The model declined this request.", 400
                        )
        if not emitted:
            raise ProviderError(
                "empty_response",
                "xAI returned no text. The request may have been filtered.",
                502,
            )

    async def health_check(self) -> bool:
        if not self.configured:
            return False
        try:
            client = await self._get_client()
            response = await client.get(
                f"{self.settings.xai_base_url.rstrip('/')}/models",
                headers={"Authorization": f"Bearer {self.settings.xai_api_key}"},
                timeout=10.0,
            )
            return response.status_code == 200
        except httpx.HTTPError:
            return False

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
