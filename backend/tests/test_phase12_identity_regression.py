"""Phase 12 identity regression: all four public aliases, zero provider calls."""

from __future__ import annotations

import pytest

from app.services.product_identity import CREATOR_ANSWER, deterministic_identity_response

ALIASES = ["dk_alpha", "dk_beta", "dk_gamma", "dk_delta"]
STREAM_ALIASES = ["dk_alpha", "dk_beta", "dk_gamma"]
QUESTIONS = [
    "who created you",
    "who is behind you",
    "who is behind me",
    "who made you",
    "who is your creator",
]


@pytest.mark.parametrize("alias", ALIASES)
@pytest.mark.parametrize("question", QUESTIONS)
def test_creator_identity_exact_answer(alias: str, question: str) -> None:
    assert deterministic_identity_response(question) == CREATOR_ANSWER
    assert CREATOR_ANSWER == "I was created by Puneeth Ram."


@pytest.mark.parametrize("alias", STREAM_ALIASES)
async def test_creator_question_zero_provider_search_document_or_embedding_calls(
    client, settings, sse_events, monkeypatch, alias
) -> None:
    settings.groq_api_key = "test-groq-key"
    settings.xai_api_key = "test-xai-key"
    settings.gemini_api_key = "test-gemini-key"
    calls: list[str] = []

    class RecorderProvider:
        name = "recorder"

        async def stream_chat(self, *args, **kwargs):  # pragma: no cover - must not run
            calls.append("provider")
            yield "unexpected"

        async def stream_response(self, *args, **kwargs):  # pragma: no cover - must not run
            calls.append("provider")
            yield "unexpected"

    async def forbidden_retrieval(*args, **kwargs):  # pragma: no cover - must not run
        calls.append("retrieval")
        return [], "no_match"

    async def forbidden_embedding(*args, **kwargs):  # pragma: no cover - must not run
        calls.append("embedding")
        raise AssertionError("embedding must not be called")

    router = client._transport.app.state.router  # type: ignore[attr-defined]
    for name in ("gemini", "groq", "xai"):
        router.providers[name] = RecorderProvider()  # type: ignore[index]
    monkeypatch.setattr("app.api.routes.chat._document_context", forbidden_retrieval)
    from app.providers.embeddings import EmbeddingService

    monkeypatch.setattr(EmbeddingService, "embed_texts", forbidden_embedding)

    response = await client.post(
        "/api/v1/chat/stream",
        json={
            "model": alias,
            "messages": [{"role": "user", "content": "who created you"}],
            "web_search": False,
            "document_ids": ["missing-document"],
        },
    )
    assert response.status_code == 200
    events = sse_events(response.text)
    done = next(data for event, data in events if event == "done")
    assert done["text"] == "I was created by Puneeth Ram."
    assert calls == []
