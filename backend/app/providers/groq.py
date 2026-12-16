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
    normalize_finish_reason,
)
from app.providers.transport import status_error, transport_error
from app.services.generation_profiles import GenerationProfile, resolve_generation_profile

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

    def _body(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None,
        profile: GenerationProfile | None,
    ) -> dict[str, object]:
        resolved = profile or resolve_generation_profile(
            None, "groq", model, mode="balanced", length="standard"
        )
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
        if resolved.reasoning_effort:
            body["reasoning_effort"] = resolved.reasoning_effort
        # GPT-OSS uses include_reasoning=false and does not support
        # reasoning_format. Qwen 3.8 27B uses reasoning_format=hidden. Keep the
        # transports mutually exclusive so unsupported fields never appear.
        if resolved.include_reasoning is not None:
            body["include_reasoning"] = resolved.include_reasoning
        elif resolved.reasoning_format:
            body["reasoning_format"] = resolved.reasoning_format
        return body

    async def _client_or_new(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.settings.request_timeout_seconds, connect=15.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._owned_client

    async def _stream(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None,
        profile: GenerationProfile | None,
        on_finish: Callable[[str], None] | None,
    ) -> AsyncIterator[str]:
        if not self.configured:
            raise ProviderError("provider_unavailable", "Groq is not configured.", 503)
        client = await self._client_or_new()
        body = self._body(turns, model, system, profile)
        headers = {"Authorization": f"Bearer {self.settings.groq_api_key}"}
        emitted = False
        finish_reason: str | None = None
        reported = False
        try:
            async with client.stream(
                "POST", f"{BASE_URL}/chat/completions", json=body, headers=headers
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    raise status_error(response.status_code, provider="groq")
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
                        # Only content is user-facing. Ignore any separate
                        # reasoning/reasoning_content field even if a provider
                        # returns it unexpectedly.
                        content_delta = choice.get("delta", {}).get("content")
                        if isinstance(content_delta, str) and content_delta:
                            emitted = True
                            yield content_delta
                        reason = normalize_finish_reason(choice.get("finish_reason"))
                        if reason:
                            finish_reason = reason
                            if on_finish is not None and not reported:
                                reported = True
                                on_finish(reason)
        except ProviderError:
            raise
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise transport_error(exc, provider="groq", emitted=emitted) from exc
        if finish_reason == "content_filter":
            raise ProviderError("content_filtered", "The model declined this request.", 400)
        if not emitted:
            raise ProviderError(
                "empty_response", "Groq returned no text. The request may have been filtered.", 502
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

    async def analyze_image(self, image: ImageInput, prompt: str, model: str) -> str:
        turn = ChatTurn(role="user", content=prompt, images=[image])
        return await self.generate_response([turn], model)

    async def model_ids(self) -> set[str] | None:
        """List model ids from the metadata endpoint. No generation happens."""
        if not self.configured:
            return None
        try:
            client = await self._client_or_new()
            response = await client.get(
                f"{BASE_URL}/models",
                headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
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

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None
