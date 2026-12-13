from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

import httpx

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.base import ChatProvider, ChatTurn, ImageInput

BASE_URL = "https://api.groq.com/openai/v1"

logger = logging.getLogger("emberline.provider.groq")


class GroqProvider(ChatProvider):
    name = "groq"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None

    @property
    def configured(self) -> bool:
        return bool(self.settings.groq_api_key)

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

    async def _client_or_new(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.settings.request_timeout_seconds, connect=15.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._owned_client

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        if not self.configured:
            raise ProviderError("provider_unavailable", "Groq is not configured.", 503)
        client = await self._client_or_new()
        body = {
            "model": model,
            "messages": self._messages(turns, system),
            "stream": True,
            "temperature": 0.7,
            "max_tokens": 8192,
        }
        headers = {"Authorization": f"Bearer {self.settings.groq_api_key}"}
        async with client.stream(
            "POST", f"{BASE_URL}/chat/completions", json=body, headers=headers
        ) as response:
            if response.status_code != 200:
                await response.aread()
                if response.status_code == 429:
                    raise ProviderError(
                        "provider_rate_limited", "The Groq rate limit is reached.", 429
                    )
                if response.status_code in (401, 403):
                    raise ProviderError(
                        "provider_auth_failed", "The Groq API key was rejected.", 502
                    )
                logger.warning("groq_error status=%s", response.status_code)
                raise ProviderError(
                    "provider_error", f"The Groq request failed ({response.status_code}).", 502
                )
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
                for choice in event.get("choices", []):
                    delta = choice.get("delta", {}).get("content")
                    if delta:
                        yield delta

    async def analyze_image(self, image: ImageInput, prompt: str, model: str) -> str:
        turn = ChatTurn(role="user", content=prompt, images=[image])
        return await self.generate_response([turn], model)

    async def health_check(self) -> bool:
        if not self.configured:
            return False
        try:
            client = await self._client_or_new()
            response = await client.get(
                f"{BASE_URL}/models",
                headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                timeout=10.0,
            )
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None
