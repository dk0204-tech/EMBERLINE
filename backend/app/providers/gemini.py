from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

import httpx

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.base import ChatProvider, ChatTurn, ImageInput

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

logger = logging.getLogger("emberline.provider.gemini")


def _parts_for(turn: ChatTurn) -> list[dict[str, object]]:
    parts: list[dict[str, object]] = []
    if turn.content:
        parts.append({"text": turn.content})
    for image in turn.images:
        parts.append({"inlineData": {"mimeType": image.mime, "data": image.data}})
    if not parts:
        parts.append({"text": "(empty message)"})
    return parts


class GeminiProvider(ChatProvider):
    name = "gemini"

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._client = client
        self._owned_client: httpx.AsyncClient | None = None

    @property
    def configured(self) -> bool:
        return bool(self.settings.gemini_api_key)

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned_client is None:
            self._owned_client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.settings.request_timeout_seconds, connect=15.0)
            )
        return self._owned_client

    def _body(self, turns: list[ChatTurn], system: str | None) -> dict[str, object]:
        contents = [
            {"role": "model" if t.role == "assistant" else "user", "parts": _parts_for(t)}
            for t in turns
            if t.content or t.images
        ]
        body: dict[str, object] = {
            "contents": contents,
            "generationConfig": {"temperature": 0.7, "topP": 0.95, "maxOutputTokens": 8192},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return body

    @staticmethod
    def _raise_for_status(status: int, body: str) -> None:
        if status == 429:
            raise ProviderError(
                "provider_rate_limited",
                "The Gemini free-tier limit is reached. Please wait and try again.",
                429,
            )
        if status in (401, 403):
            raise ProviderError(
                "provider_auth_failed", "The Gemini API key was rejected by the provider.", 502
            )
        logger.warning("gemini_error status=%s", status)
        raise ProviderError("provider_error", f"The Gemini request failed ({status}).", 502)

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        if not self.configured:
            raise ProviderError("provider_unavailable", "Gemini is not configured.", 503)
        client = await self._get_client()
        url = f"{BASE_URL}/models/{model}:streamGenerateContent"
        headers = {
            "x-goog-api-key": self.settings.gemini_api_key,
            "Content-Type": "application/json",
        }
        emitted = False
        async with client.stream(
            "POST", url, params={"alt": "sse"}, json=self._body(turns, system), headers=headers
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
                    logger.warning("gemini_stream_error")
                    raise ProviderError("provider_error", "Gemini reported an error during generation.", 502)
                for candidate in event.get("candidates", []):
                    for part in candidate.get("content", {}).get("parts", []):
                        text = part.get("text")
                        if text:
                            emitted = True
                            yield text
                    reason = candidate.get("finishReason")
                    if reason in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
                        raise ProviderError(
                            "content_filtered", "The model declined this request.", 400
                        )
        if not emitted:
            raise ProviderError(
                "empty_response",
                "The model returned no text. It may have blocked the request.",
                502,
            )

    async def analyze_image(self, image: ImageInput, prompt: str, model: str) -> str:
        turn = ChatTurn(role="user", content=prompt, images=[image])
        return await self.generate_response([turn], model)

    async def health_check(self) -> bool:
        if not self.configured:
            return False
        try:
            client = await self._get_client()
            response = await client.get(
                f"{BASE_URL}/models", headers={"x-goog-api-key": self.settings.gemini_api_key}
            )
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
