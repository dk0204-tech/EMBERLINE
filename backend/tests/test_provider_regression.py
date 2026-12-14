"""Regression tests for the pre-existing Gemini and Groq adapters.

Hugging Face hosted inference must not change how these providers behave.
HTTP is mocked; no live request is made.
"""

from __future__ import annotations

import json

import httpx

from app.core.config import Settings
from app.providers.groq import GroqProvider
from app.providers.gemini import GeminiProvider
from app.providers.base import ChatTurn


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        gemini_api_key="gemini-key",
        groq_api_key="groq-key",
        database_url="",
    )
    values.update(overrides)
    return Settings(**values)


async def collect(stream) -> str:
    parts = []
    async for chunk in stream:
        parts.append(chunk)
    return "".join(parts)


async def test_gemini_streaming_is_unchanged() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models/gemini-3.8-flash:streamGenerateContent")
        assert request.headers["x-goog-api-key"] == "gemini-key"
        return httpx.Response(
            200,
            text='data: {"candidates":[{"content":{"parts":[{"text":"Hello"}]}}]}\n\n',
        )

    provider = GeminiProvider(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    text = await collect(
        provider.stream_response([ChatTurn(role="user", content="Hi")], "gemini-3.8-flash")
    )
    assert text == "Hello"


async def test_groq_streaming_is_unchanged() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/chat/completions")
        assert request.headers["authorization"] == "Bearer groq-key"
        body = json.loads(request.content)
        assert body["model"] == "openai/gpt-oss-120b"
        return httpx.Response(
            200, text='data: {"choices":[{"delta":{"content":"Hi"}}]}\n\n'
        )

    provider = GroqProvider(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    text = await collect(
        provider.stream_response([ChatTurn(role="user", content="Hi")], "openai/gpt-oss-120b")
    )
    assert text == "Hi"
