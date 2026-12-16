"""Phase 10.4 regression tests: context, profiles, providers, long documents, chat."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import replace

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.database.base import Base
from app.database.models import Document, DocumentChunk, Profile
from app.providers.base import ChatProvider, ChatTurn
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.schemas.documents import DocumentHit
from app.services.chat import DEFAULT_SYSTEM_PROMPT
from app.services.context import (
    IMAGE_TOKENS,
    build_context,
    estimate_tokens,
    estimate_turn,
)
from app.services.generation_profiles import (
    resolve_generation_profile,
)
from app.services.long_document import (
    is_comprehensive_summary_request,
    load_all_chunks,
    pack_batches,
    run_staged_summary,
)


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        database_url="",
        gemini_api_key="test-gemini-key",
        groq_api_key="test-groq-key",
    )
    values.update(overrides)
    return Settings(**values)


def conversation(count: int, size: int = 120) -> list[ChatTurn]:
    return [
        ChatTurn(
            role="user" if index % 2 == 0 else "assistant",
            content=f"HISTORY-{index:03d} " + "word " * size,
        )
        for index in range(count)
    ]


# --- Context management ---------------------------------------------------


def test_context_small_medium_and_history_drop_are_explicit() -> None:
    latest = ChatTurn(role="user", content="START-MARKER " + "content " * 20 + "MIDDLE-MARKER END-MARKER")
    plan = build_context([latest], 32_000, 4_096)
    assert plan.turns == [latest]
    assert plan.dropped == 0
    assert plan.truncated is False
    assert plan.metadata["current_user_input_modified"] is False
    assert plan.metadata["notice"] is None

    history = conversation(30)
    history[-1] = latest
    plan = build_context(history, 2_000, 200)
    assert plan.truncated is True
    assert plan.dropped > 0
    assert plan.notice is not None and "left out" in plan.notice
    assert plan.turns[-1].content == latest.content
    assert plan.metadata["current_user_input_modified"] is False
    assert plan.metadata["dropped_historical_messages"] == plan.dropped
    assert plan.metadata["truncated_message_count"] == plan.dropped
    assert plan.metadata["omission_reason"] == "earlier_history_omitted"
    # Every kept historical turn is complete, in original order.
    kept_contents = [turn.content for turn in plan.turns[:-1]]
    originals = [turn.content for turn in history[: -1]]
    start = originals.index(kept_contents[0])
    assert originals[start : start + len(kept_contents)] == kept_contents
    assert all("HISTORY-" in content for content in kept_contents)


def test_context_metadata_accounts_for_system_custom_documents_output_and_images() -> None:
    turn = ChatTurn(
        role="user",
        content="Check this image and attachment.",
        images=[{"mime": "image/png", "data": "AAAA"}],  # type: ignore[list-item]
    )
    plan = build_context(
        [turn],
        16_000,
        2_000,
        extra_tokens=1_200,
        system_text="SYSTEM RULES " * 100,
        custom_instructions="USER PREFERENCE " * 80,
    )
    meta = plan.metadata
    assert meta["system_instruction_tokens"] > 0
    assert meta["custom_instruction_tokens"] > 0
    assert meta["document_context_tokens"] == 1_200
    assert meta["output_reservation_tokens"] == 2_000
    assert meta["context_window"] == 16_000
    assert meta["available_input_budget"] < 16_000 - 2_000 - 1_200
    assert meta["original_estimated_input_tokens"] > meta["final_estimated_input_tokens"] or meta["dropped"] == 0
    assert meta["final_estimated_input_tokens"] <= 16_000 - 2_000
    assert "image" not in meta  # metadata is explicit above; no hidden image omission
    assert meta["image_tokens_per_image"] == IMAGE_TOKENS
    assert meta["estimated_image_input_tokens"] == IMAGE_TOKENS
    assert estimate_turn(turn) >= IMAGE_TOKENS


def test_context_exact_limit_is_kept_and_one_token_beyond_is_rejected() -> None:
    context_window = 4_000
    output_tokens = 500
    probe = build_context([ChatTurn(role="user", content="ok")], context_window, output_tokens)
    budget = int(probe.metadata["available_input_budget"])
    # For an ASCII letter run estimate_turn = ceil(n / 3) + 8.
    need = budget - 8
    assert need > 10
    exact_length = 3 * (need - 1) + 1
    exact_text = "x" * exact_length
    assert estimate_turn(ChatTurn(role="user", content=exact_text)) == budget
    plan = build_context(
        [ChatTurn(role="user", content=exact_text)], context_window, output_tokens
    )
    assert plan.turns[0].content == exact_text
    assert len(plan.turns[0].content) == exact_length
    assert plan.metadata["current_user_input_modified"] is False

    beyond_text = "x" * (exact_length + 3)
    assert estimate_turn(ChatTurn(role="user", content=beyond_text)) == budget + 1
    with pytest.raises(AppError) as error:
        build_context([ChatTurn(role="user", content=beyond_text)], context_window, output_tokens)
    assert error.value.code == "input_too_large"
    assert error.value.status_code == 413
    assert "Document workspace" in error.value.message


def test_context_never_clips_current_message_with_markers() -> None:
    content = (
        "BEGIN-UNIQUE-MARKER\n"
        + ("critical detail " * 2_200)
        + "\nMIDDLE-UNIQUE-MARKER\n"
        + ("more detail " * 2_200)
        + "\nEND-UNIQUE-MARKER"
    )
    with pytest.raises(AppError) as error:
        build_context([ChatTurn(role="user", content=content)], 8_000, 2_000)
    assert error.value.code == "input_too_large"
    assert "middle of message omitted" not in error.value.message
    assert "not changed" not in error.value.message


def test_estimator_is_conservative_for_structured_and_non_english_content() -> None:
    json_text = json.dumps({"items": [{"id": index, "ratio": index / 7} for index in range(80)]})
    code = "def f(x):\n    return {'a': [x**2 for x in range(100)]}\n"
    url = "https://example.com/path/to/resource?alpha=1&beta=two#section"
    cjk = "東京は日本の首都です。これは混合言語のテストです。" * 20
    mixed = "Résumé — 数据, الملف; θ=42.5, 1,234,567.89\n" * 20
    for text in (json_text, code, url, cjk, mixed):
        naive = max(1, len(text) // 4)
        assert estimate_tokens(text) > naive, text[:30]


def test_short_and_long_turns_keep_complete_order() -> None:
    turns = [
        ChatTurn(role="assistant", content="short answer"),
        ChatTurn(role="user", content="long request " * 30),
        ChatTurn(role="assistant", content="short reply"),
        ChatTurn(role="user", content="LATEST-START " + "tail " * 20 + "LATEST-END"),
    ]
    plan = build_context(turns, 3_000, 300)
    assert plan.turns[-1].content == turns[-1].content
    assert all(turn in turns for turn in plan.turns)
    assert [turns.index(turn) for turn in plan.turns] == sorted(turns.index(turn) for turn in plan.turns)


# --- Model-specific generation profiles and provider payloads ----------------


@pytest.mark.parametrize(
    ("mode", "level", "effort", "max_output"),
    [
        ("fast", "LOW", "none", 1_024),
        ("balanced", "MEDIUM", "medium", 4_096),
        ("deep", "HIGH", "high", 8_192),
    ],
)
def test_qwen_and_gemini_profiles_are_model_specific(
    mode: str, level: str, effort: str, max_output: int
) -> None:
    qwen = resolve_generation_profile(
        "dk_gamma",
        "groq",
        "qwen/qwen3.8-27b",
        context_window=131_072,
        max_output_tokens=16_384,
        mode=mode,
        length={"fast": "concise", "balanced": "standard", "deep": "detailed"}[mode],
    )
    assert qwen.reasoning_effort == effort
    assert qwen.reasoning_format == "hidden"
    assert qwen.include_reasoning is None
    assert qwen.image_tokens_per_image == 2_048
    assert qwen.max_tokens_field == "max_completion_tokens"
    assert qwen.max_output_tokens == max_output
    assert qwen.context_window == 131_072

    gemini = resolve_generation_profile(
        "dk_alpha",
        "gemini",
        "gemini-3.8-flash",
        context_window=1_048_576,
        max_output_tokens=65_536,
        mode=mode,
        length={"fast": "concise", "balanced": "standard", "deep": "detailed"}[mode],
    )
    assert gemini.thinking_level == level
    assert gemini.supports_temperature is False
    assert gemini.supports_top_p is False
    assert gemini.include_reasoning is None
    assert gemini.image_tokens_per_image == 1_600
    assert gemini.max_output_tokens == max_output
    assert gemini.context_window == 1_048_576


def test_gpt_oss_profiles_never_send_none_effort() -> None:
    values = {}
    for mode in ("fast", "balanced", "deep"):
        profile = resolve_generation_profile(
            "dk_beta",
            "groq",
            "openai/gpt-oss-120b",
            context_window=131_072,
            max_output_tokens=65_536,
            mode=mode,
        )
        values[mode] = profile.reasoning_effort
        assert profile.include_reasoning is False
        assert profile.reasoning_format is None
    assert values == {"fast": "low", "balanced": "medium", "deep": "high"}
    assert resolve_generation_profile("dk_delta", "browser-local", "onnx-community/Qwen2.5-0.5B-Instruct").max_output_tokens == 256


def test_groq_payload_uses_documented_reasoning_and_completion_tokens() -> None:
    provider = GroqProvider(settings())
    deep = resolve_generation_profile(
        "dk_gamma",
        "groq",
        "qwen/qwen3.8-27b",
        context_window=131_072,
        max_output_tokens=16_384,
        mode="deep",
        length="detailed",
    )
    body = provider._body(
        [ChatTurn(role="user", content="Solve this")],
        "qwen/qwen3.8-27b",
        "System",
        deep,
    )
    assert body["reasoning_effort"] == "high"
    assert body["reasoning_format"] == "hidden"
    assert "include_reasoning" not in body
    assert body["max_completion_tokens"] == 8_192
    assert "max_tokens" not in body
    fast = resolve_generation_profile(
        "dk_gamma",
        "groq",
        "qwen/qwen3.8-27b",
        context_window=131_072,
        max_output_tokens=16_384,
        mode="fast",
        length="concise",
    )
    fast_body = provider._body(
        [ChatTurn(role="user", content="Hi")], "qwen/qwen3.8-27b", None, fast
    )
    assert fast_body["reasoning_effort"] == "none"
    assert fast_body["reasoning_format"] == "hidden"
    assert "include_reasoning" not in fast_body
    assert fast_body["max_completion_tokens"] == 1_024


def test_gemini_payload_omits_ignored_sampling_parameters() -> None:
    provider = GeminiProvider(settings())
    deep = resolve_generation_profile(
        "dk_alpha",
        "gemini",
        "gemini-3.8-flash",
        context_window=1_048_576,
        max_output_tokens=65_536,
        mode="deep",
        length="detailed",
    )
    body = provider._body(
        [ChatTurn(role="user", content="Hi")], "System", deep, "gemini-3.8-flash"
    )
    generation = body["generationConfig"]
    assert isinstance(generation, dict)
    assert generation["maxOutputTokens"] == 8_192
    assert generation["thinkingConfig"] == {
        "thinkingLevel": "HIGH",
        "includeThoughts": False,
    }
    assert "temperature" not in generation
    assert "topP" not in generation
    assert "reasoning_effort" not in json.dumps(body)
    assert "thinkingConfig" in json.dumps(body)


async def test_gemini_hides_thought_parts_and_reports_max_tokens() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=(
                'data: {"candidates":[{"content":{"parts":['
                '{"text":"hidden reasoning","thought":true},'
                '{"text":"Visible answer"}]},"finishReason":"MAX_TOKENS"}]}\n\n'
            ),
        )

    provider = GeminiProvider(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    profile = resolve_generation_profile(
        "dk_alpha", "gemini", "gemini-3.8-flash", context_window=1_048_576, max_output_tokens=65_536
    )
    finishes: list[str] = []
    parts: list[str] = []
    async for delta in provider.stream_chat(
        [ChatTurn(role="user", content="Hi")],
        "gemini-3.8-flash",
        "System",
        profile=profile,
        on_finish=finishes.append,
    ):
        parts.append(delta)
    assert "".join(parts) == "Visible answer"
    assert "hidden reasoning" not in "".join(parts)
    assert finishes == ["length"]


async def test_groq_reports_length_finish_reason() -> None:
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            text=(
                'data: {"choices":[{"delta":{"reasoning":"secret thought",'
                '"reasoning_content":"other secret","content":"partial"},'
                '"finish_reason":"length"}]}\n\n'
            ),
        )

    provider = GroqProvider(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    profile = resolve_generation_profile(
        "dk_beta",
        "groq",
        "openai/gpt-oss-120b",
        context_window=131_072,
        max_output_tokens=65_536,
        mode="deep",
        length="detailed",
    )
    finishes: list[str] = []
    parts: list[str] = []
    async for delta in provider.stream_chat(
        [ChatTurn(role="user", content="Hi")],
        "openai/gpt-oss-120b",
        "System",
        profile=profile,
        on_finish=finishes.append,
    ):
        parts.append(delta)
    assert "".join(parts) == "partial"
    assert "secret" not in "".join(parts)
    assert finishes == ["length"]
    assert seen["reasoning_effort"] == "high"
    assert seen["include_reasoning"] is False
    assert "reasoning_format" not in seen
    assert seen["max_completion_tokens"] == 8_192
    assert "max_tokens" not in seen


# --- Long-document processing ------------------------------------------------


class SummaryProvider(ChatProvider):
    name = "groq"

    def __init__(self, finish: str = "stop"):
        self.calls: list[str] = []
        self.finish = finish

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        async for chunk in self.stream_chat(turns, model, system):
            yield chunk

    async def stream_chat(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None = None,
        *,
        profile=None,
        on_finish: Callable[[str], None] | None = None,
    ) -> AsyncIterator[str]:
        self.calls.append(turns[-1].content)
        index = len(self.calls)
        yield f"summary-{index}"
        if on_finish:
            on_finish(self.finish)

    async def health_check(self) -> bool:
        return True


def test_comprehensive_summary_intent_and_batching_cover_every_chunk() -> None:
    assert is_comprehensive_summary_request("Summarize the entire attached document")
    assert is_comprehensive_summary_request("Give a comprehensive overview of all sections")
    assert not is_comprehensive_summary_request("What does page 4 say about amber glass?")

    hits = [
        DocumentHit(
            document_id="doc-1",
            filename="manual.pdf",
            page=(index // 3) + 1,
            chunk_index=index,
            content=f"UNIQUE-SECTION-{index:02d} " + "technical detail " * 18,
            score=0.0,
        )
        for index in range(14)
    ]
    batches = pack_batches(hits, max_tokens=450)
    assert len(batches) > 1
    flattened = [item.chunk_index for batch in batches for item in batch]
    assert flattened == list(range(14))


async def test_staged_summary_processes_all_sections_without_top_k_only() -> None:
    hits = [
        DocumentHit(
            document_id="doc-1",
            filename="manual.pdf",
            page=(index // 3) + 1,
            chunk_index=index,
            content=f"UNIQUE-SECTION-{index:02d} " + "technical detail " * 18,
            score=0.0,
        )
        for index in range(14)
    ]
    base = resolve_generation_profile(
        "dk_beta", "groq", "openai/gpt-oss-120b", context_window=131_072, max_output_tokens=65_536
    )
    small = replace(base, context_window=5_000, max_output_tokens=1_000, output_safety_limit=1_000)
    provider = SummaryProvider()
    staged = await run_staged_summary(
        provider,
        "openai/gpt-oss-120b",
        small,
        hits,
        "Summarize the entire document",
        DEFAULT_SYSTEM_PROMPT,
        "",
    )
    assert staged.coverage["method"] == "staged_map_summary"
    assert staged.coverage["complete"] is True
    assert staged.coverage["indexed_sections"] == 14
    assert staged.coverage["processed_sections"] == 14
    assert int(staged.coverage["batches"]) > 1
    combined_calls = "\n".join(provider.calls)
    for index in range(14):
        assert f"UNIQUE-SECTION-{index:02d}" in combined_calls
    assert "Coverage complete: yes" in staged.context
    assert "staged_map_summary" in staged.context
    assert {source["page"] for source in staged.sources} == {1, 2, 3, 4, 5}


async def test_staged_summary_reports_truncated_sections_as_incomplete() -> None:
    hits = [
        DocumentHit(
            document_id="doc-1",
            filename="manual.pdf",
            page=1,
            chunk_index=index,
            content=f"SECTION-{index:02d} " + "detail " * 30,
            score=0.0,
        )
        for index in range(6)
    ]
    base = resolve_generation_profile(
        "dk_beta", "groq", "openai/gpt-oss-120b", context_window=131_072, max_output_tokens=65_536
    )
    small = replace(base, context_window=4_000, max_output_tokens=800, output_safety_limit=800)
    staged = await run_staged_summary(
        SummaryProvider(finish="length"),
        "openai/gpt-oss-120b",
        small,
        hits,
        "Give a comprehensive summary",
        DEFAULT_SYSTEM_PROMPT,
        "",
    )
    assert staged.coverage["complete"] is False
    assert staged.coverage["truncated_summary_sections"]
    assert "Coverage complete: NO" in staged.context
    assert "incomplete" in str(staged.coverage["notice"]).lower()


@pytest.fixture
async def factory():
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def seed_document(factory, user_id: str, name: str, chunks: list[str]) -> str:
    async with factory() as session:
        if await session.get(Profile, user_id) is None:
            session.add(Profile(id=user_id, email=f"{user_id}@example.com"))
            await session.flush()
        document = Document(user_id=user_id, filename=name, mime="text/plain", chunk_count=len(chunks))
        session.add(document)
        await session.flush()
        for index, content in enumerate(chunks):
            session.add(
                DocumentChunk(
                    document_id=document.id,
                    page=(index // 2) + 1,
                    chunk_index=index,
                    content=content,
                )
            )
        await session.commit()
        return document.id


async def test_load_all_chunks_keeps_ownership_and_document_order(factory) -> None:
    mine = await seed_document(factory, "user-a", "mine.pdf", ["A-0", "A-1", "A-2"])
    foreign = await seed_document(factory, "user-b", "secret.pdf", ["B-0", "B-1"])
    async with factory() as session:
        owned = await load_all_chunks(session, "user-a", [mine, foreign])
        assert [hit.content for hit in owned] == ["A-0", "A-1", "A-2"]
        assert [hit.page for hit in owned] == [1, 1, 2]
        assert all(hit.document_id == mine for hit in owned)
        assert await load_all_chunks(session, "user-a", [foreign]) == []


# --- Chat route integration --------------------------------------------------


class FinishProvider(ChatProvider):
    name = "gemini"

    def __init__(self, finish: str = "length", chunks: list[str] | None = None):
        self.finish = finish
        self.chunks = chunks or ["Partial ", "answer"]
        self.profile = None
        self.called = False

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        for chunk in self.chunks:
            yield chunk

    async def stream_chat(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None = None,
        *,
        profile=None,
        on_finish: Callable[[str], None] | None = None,
    ) -> AsyncIterator[str]:
        self.called = True
        self.profile = profile
        for chunk in self.chunks:
            yield chunk
        if on_finish:
            on_finish(self.finish)

    async def health_check(self) -> bool:
        return True


async def test_chat_route_reports_output_limit_as_incomplete(
    client, sse_events, settings
) -> None:
    provider = FinishProvider(finish="length")
    client._transport.app.state.router.providers["gemini"] = provider  # type: ignore[attr-defined]
    response = await client.post(
        "/api/v1/chat/stream",
        json={
            "model": "gemini-3.8-flash",
            "messages": [{"role": "user", "content": "Write a long answer"}],
            "response_mode": "deep",
            "response_length": "concise",
        },
    )
    assert response.status_code == 200
    events = sse_events(response.text)
    meta = [data for name, data in events if name == "meta"][0]
    assert meta["generation"]["thinking_level"] == "HIGH"
    assert meta["generation"]["max_output_tokens"] == 1_024
    assert meta["context"]["current_user_input_modified"] is False
    assert "output_reservation_tokens" in meta["context"]
    assert meta["response_mode"] == "deep"
    warnings = [data["message"] for name, data in events if name == "warning"]
    assert any("output limit" in message for message in warnings)
    done = [data for name, data in events if name == "done"][-1]
    assert done["text"] == "Partial answer"
    assert done["incomplete"] is True
    assert done["output_truncated"] is True
    assert done["finish_reason"] == "length"
    assert done["completion_status"] == "completed_with_length"


async def test_chat_route_provider_profile_carries_requested_mode(
    client, sse_events, settings
) -> None:
    provider = FinishProvider(finish="stop", chunks=["Complete"])
    client._transport.app.state.router.providers["gemini"] = provider  # type: ignore[attr-defined]
    response = await client.post(
        "/api/v1/chat/stream",
        json={
            "model": "dk_alpha",
            "messages": [{"role": "user", "content": "Hello"}],
            "response_mode": "fast",
            "response_length": "standard",
        },
    )
    assert response.status_code == 200
    events = sse_events(response.text)
    done = [data for name, data in events if name == "done"][-1]
    assert done["incomplete"] is False
    assert done["completion_status"] == "completed"
    assert provider.profile is not None
    assert provider.profile.thinking_level == "LOW"
    assert provider.profile.max_output_tokens == 4_096


async def test_chat_route_rejects_oversized_current_input_before_provider(
    client, settings
) -> None:
    # A custom small-window model id makes the provider profile conservative.
    settings.gemini_model = "custom-small-window-model"
    client._transport.app.state.router.settings.gemini_model = "custom-small-window-model"  # type: ignore[attr-defined]
    provider = FinishProvider()
    client._transport.app.state.router.providers["gemini"] = provider  # type: ignore[attr-defined]
    response = await client.post(
        "/api/v1/chat/stream",
        json={
            "model": "gemini-3.8-flash",
            "messages": [{"role": "user", "content": "X" * 90_000}],
        },
    )
    assert response.status_code == 413
    body = response.json()
    assert body["error"]["code"] == "input_too_large"
    assert "Document workspace" in body["error"]["message"]
    assert provider.called is False
