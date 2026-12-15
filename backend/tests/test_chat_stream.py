from __future__ import annotations

from collections.abc import AsyncIterator

from httpx import AsyncClient

from app.auth.deps import AuthUser, user_required
from app.main import app
from app.providers.base import ChatProvider, ChatTurn
from app.services.chat import cancellations


class FakeProvider(ChatProvider):
    name = "gemini"

    def __init__(self, chunks: list[str] | None = None, fail: bool = False):
        self.chunks = chunks or ["Hello", " from", " the model."]
        self.fail = fail
        self.seen_turns: list[ChatTurn] = []

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        self.seen_turns = turns
        if self.fail:
            from app.core.errors import ProviderError

            raise ProviderError("provider_rate_limited", "The free limit is reached.", 429)
        for chunk in self.chunks:
            yield chunk

    async def health_check(self) -> bool:
        return True


def body(model: str = "gemini-3.8-flash") -> dict:
    return {
        "model": model,
        "messages": [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi"},
            {"role": "user", "content": "Tell me more"},
        ],
    }


async def test_stream_emits_meta_delta_done(client: AsyncClient, sse_events) -> None:
    client._transport.app.state.router.providers["gemini"] = FakeProvider()  # type: ignore[attr-defined]
    response = await client.post("/api/v1/chat/stream", json=body())
    assert response.status_code == 200
    events = sse_events(response.text)
    names = [e[0] for e in events]
    assert names[0] == "meta"
    assert names[-1] == "done"
    text = "".join(d["text"] for name, d in events if name == "delta")
    assert text == "Hello from the model."
    assert events[-1][1]["text"] == text
    assert "test-gemini-key" not in response.text


async def test_stream_passes_full_context(client: AsyncClient) -> None:
    fake = FakeProvider()
    client._transport.app.state.router.providers["gemini"] = fake  # type: ignore[attr-defined]
    await client.post("/api/v1/chat/stream", json=body())
    assert [turn.content for turn in fake.seen_turns] == ["Hello", "Hi", "Tell me more"]


async def test_stream_provider_error_is_structured(client: AsyncClient, sse_events) -> None:
    client._transport.app.state.router.providers["gemini"] = FakeProvider(fail=True)  # type: ignore[attr-defined]
    response = await client.post("/api/v1/chat/stream", json=body())
    events = sse_events(response.text)
    error = dict(events)["error"]
    assert error["code"] == "provider_rate_limited"


async def test_fallback_reports_candidate_model_and_provider_model(
    client: AsyncClient, settings, sse_events, monkeypatch
) -> None:
    settings.groq_api_key = "test-groq-key"
    settings.allow_provider_fallback = True
    monkeypatch.setattr("app.api.routes.chat.get_settings", lambda: settings)
    failing = FakeProvider(fail=True)
    fallback = FakeProvider(chunks=["Fallback answer."])
    fallback.name = "groq"
    client._transport.app.state.router.providers["gemini"] = failing  # type: ignore[attr-defined]
    client._transport.app.state.router.providers["groq"] = fallback  # type: ignore[attr-defined]
    payload = body()
    payload["allow_fallback"] = True
    response = await client.post("/api/v1/chat/stream", json=payload)
    events = sse_events(response.text)
    done = [data for name, data in events if name == "done"][-1]
    assert done["text"] == "Fallback answer."
    assert done["model"] == "dk_beta"
    assert done["provider"] == "groq"
    assert done["provider_model"] == "openai/gpt-oss-120b"
    assert any(name == "provider" and data["model"] == "dk_beta" for name, data in events)


async def test_stream_rejects_empty_and_non_user_last_message(client: AsyncClient) -> None:
    bad = body()
    bad["messages"][-1]["content"] = "   "
    response = await client.post("/api/v1/chat/stream", json=bad)
    assert response.status_code == 422

    bad = body()
    bad["messages"][-1]["role"] = "assistant"
    response = await client.post("/api/v1/chat/stream", json=bad)
    assert response.status_code == 422


async def test_stop_requires_authentication(client: AsyncClient) -> None:
    response = await client.post("/api/v1/chat/stop", json={"request_id": "does-not-exist"})
    assert response.status_code == 401


async def test_stop_unknown_request(client: AsyncClient) -> None:
    app.dependency_overrides[user_required] = lambda: AuthUser("user-a", "a@example.com", "t")
    try:
        response = await client.post("/api/v1/chat/stop", json={"request_id": "does-not-exist"})
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


async def test_stop_registered_request(client: AsyncClient) -> None:
    app.dependency_overrides[user_required] = lambda: AuthUser("user-a", "a@example.com", "t")
    try:
        event = cancellations.reserve("abc123", "user-a")
        assert event
        response = await client.post("/api/v1/chat/stop", json={"request_id": "abc123"})
        assert response.json() == {"stopped": True}
        assert event.is_set()
    finally:
        cancellations.discard("abc123")
        app.dependency_overrides.clear()


async def test_stop_rejects_another_users_generation(client: AsyncClient) -> None:
    app.dependency_overrides[user_required] = lambda: AuthUser("user-b", "b@example.com", "t")
    try:
        event = cancellations.reserve("owned-by-a", "user-a")
        assert event
        response = await client.post("/api/v1/chat/stop", json={"request_id": "owned-by-a"})
        assert response.status_code == 404
        assert not event.is_set()
    finally:
        cancellations.discard("owned-by-a")
        app.dependency_overrides.clear()
