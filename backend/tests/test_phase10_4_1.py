"""Phase 10.4.1: final Groq payload and vision-token corrections.

All provider calls use httpx MockTransport. No live request is made.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.providers.base import ChatProvider, ChatTurn, ImageInput
from app.providers.groq import GroqProvider
from app.providers.router import ModelRouter
from app.runtime.adapters import prepare_chat
from app.runtime.capabilities import (
    MAX_IMAGE_BASE64_CHARS,
    MAX_IMAGES_PER_REQUEST,
    validate_execution,
)
from app.runtime.contracts import ContentPart, RuntimeRequest
from app.services.context import build_context, estimate_tokens, estimate_turn
from app.services.generation_profiles import resolve_generation_profile


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        database_url="",
        gemini_api_key="test-gemini-key",
        groq_api_key="test-groq-key",
    )
    values.update(overrides)
    return Settings(**values)


def image_n(count: int) -> list[ImageInput]:
    return [ImageInput(mime="image/png", data="AAAA") for _ in range(count)]


# --- Exact final Groq payloads ----------------------------------------------


@pytest.mark.parametrize(
    ("mode", "length", "effort", "max_output"),
    [
        ("fast", "concise", "low", 1_024),
        ("balanced", "standard", "medium", 4_096),
        ("deep", "detailed", "high", 8_192),
    ],
)
def test_dk_beta_exact_final_payload_for_all_modes(
    mode: str, length: str, effort: str, max_output: int
) -> None:
    provider = GroqProvider(settings())
    profile = resolve_generation_profile(
        "dk_beta",
        "groq",
        "openai/gpt-oss-120b",
        context_window=131_072,
        max_output_tokens=65_536,
        mode=mode,
        length=length,
    )
    body = provider._body(
        [ChatTurn(role="user", content="Hello")],
        "openai/gpt-oss-120b",
        "System",
        profile,
    )
    assert body == {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Hello"},
        ],
        "stream": True,
        "max_completion_tokens": max_output,
        "temperature": 0.7,
        "top_p": 0.95,
        "reasoning_effort": effort,
        "include_reasoning": False,
    }
    assert "reasoning_format" not in body
    assert "max_tokens" not in body


@pytest.mark.parametrize(
    ("mode", "length", "effort", "max_output"),
    [
        ("fast", "concise", "none", 1_024),
        ("balanced", "standard", "medium", 4_096),
        ("deep", "detailed", "high", 8_192),
    ],
)
def test_dk_gamma_exact_final_payload_for_all_modes(
    mode: str, length: str, effort: str, max_output: int
) -> None:
    provider = GroqProvider(settings())
    profile = resolve_generation_profile(
        "dk_gamma",
        "groq",
        "qwen/qwen3.8-27b",
        context_window=131_072,
        max_output_tokens=16_384,
        mode=mode,
        length=length,
    )
    body = provider._body(
        [ChatTurn(role="user", content="Hello")],
        "qwen/qwen3.8-27b",
        "System",
        profile,
    )
    assert body == {
        "model": "qwen/qwen3.8-27b",
        "messages": [
            {"role": "system", "content": "System"},
            {"role": "user", "content": "Hello"},
        ],
        "stream": True,
        "max_completion_tokens": max_output,
        "temperature": 0.7,
        "top_p": 0.95,
        "reasoning_effort": effort,
        "reasoning_format": "hidden",
    }
    assert "include_reasoning" not in body
    assert "max_tokens" not in body


@pytest.mark.parametrize(
    ("identity", "model"),
    [
        ("dk_beta", "openai/gpt-oss-120b"),
        ("dk_gamma", "qwen/qwen3.8-27b"),
    ],
)
async def test_groq_stream_never_leaks_reasoning_and_keeps_finish(
    identity: str, model: str
) -> None:
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            text=(
                'data: {"choices":[{"delta":{"reasoning":"secret thought",'
                '"reasoning_content":"other secret","content":"Visible "}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"answer",'
                '"reasoning":"late secret"},'
                '"finish_reason":"length"}]}\n\n'
            ),
        )

    provider = GroqProvider(
        settings(), client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    profile = resolve_generation_profile(
        identity,
        "groq",
        model,
        context_window=131_072,
        max_output_tokens=16_384 if identity == "dk_gamma" else 65_536,
        mode="balanced",
        length="standard",
    )
    finishes: list[str] = []
    parts: list[str] = []
    async for delta in provider.stream_chat(
        [ChatTurn(role="user", content="Hi")],
        model,
        "System",
        profile=profile,
        on_finish=finishes.append,
    ):
        parts.append(delta)
    assert "".join(parts) == "Visible answer"
    assert "secret" not in "".join(parts)
    assert finishes == ["length"]
    if identity == "dk_beta":
        assert seen["include_reasoning"] is False
        assert "reasoning_format" not in seen
    else:
        assert seen["reasoning_format"] == "hidden"
        assert "include_reasoning" not in seen


# --- Provider-specific image token accounting --------------------------------


def gamma_profile():
    return resolve_generation_profile(
        "dk_gamma",
        "groq",
        "qwen/qwen3.8-27b",
        context_window=131_072,
        max_output_tokens=16_384,
        mode="balanced",
        length="standard",
    )


def test_image_token_estimates_stay_provider_specific() -> None:
    gamma = gamma_profile()
    alpha = resolve_generation_profile(
        "dk_alpha",
        "gemini",
        "gemini-3.8-flash",
        context_window=1_048_576,
        max_output_tokens=65_536,
    )
    beta = resolve_generation_profile(
        "dk_beta",
        "groq",
        "openai/gpt-oss-120b",
        context_window=131_072,
        max_output_tokens=65_536,
    )
    unknown = resolve_generation_profile(
        "custom-vision", "groq", "custom/model", context_window=32_000, max_output_tokens=4_096
    )
    assert gamma.image_tokens_per_image == 2_048
    assert alpha.image_tokens_per_image == 1_600
    assert beta.image_tokens_per_image == 0
    assert unknown.image_tokens_per_image == 1_600
    turn = ChatTurn(role="user", content="Inspect", images=image_n(1))
    assert estimate_turn(turn, image_tokens=gamma.image_tokens_per_image) == (
        estimate_tokens("Inspect") + 2_048 + 8
    )


@pytest.mark.parametrize("count", [1, 3])
def test_one_and_three_images_use_gamma_image_budget(count: int) -> None:
    gamma = gamma_profile()
    text = "Compare these images."
    turn = ChatTurn(role="user", content=text, images=image_n(count))
    plan = build_context(
        [turn],
        gamma.context_window,
        gamma.max_output_tokens,
        system_text="SYSTEM RULES " * 40,
        custom_instructions="USER PREFERENCE " * 20,
        image_tokens=gamma.image_tokens_per_image,
    )
    meta = plan.metadata
    assert meta["image_tokens_per_image"] == 2_048
    assert meta["estimated_image_input_tokens"] == count * 2_048
    assert meta["output_reservation_tokens"] == 4_096
    assert meta["system_instruction_tokens"] > 0
    assert meta["custom_instruction_tokens"] > 0
    fixed = (
        int(meta["system_instruction_tokens"])
        + int(meta["custom_instruction_tokens"])
        + int(meta["provider_overhead_tokens"])
    )
    assert meta["final_estimated_input_tokens"] == (
        fixed + estimate_tokens(text) + count * 2_048 + 8
    )


def test_text_plus_three_images_exact_budget_and_exceed() -> None:
    gamma = gamma_profile()
    context_window = 20_000
    output_tokens = 4_096
    system = "SYSTEM RULES " * 80
    custom = "USER PREFERENCE " * 40
    probe = build_context(
        [ChatTurn(role="user", content="ok")],
        context_window,
        output_tokens,
        system_text=system,
        custom_instructions=custom,
        image_tokens=gamma.image_tokens_per_image,
    )
    budget = int(probe.metadata["available_input_budget"])
    text_tokens_needed = budget - 3 * 2_048 - 8
    assert text_tokens_needed > 10
    # For an ASCII letter run estimate_tokens = ceil(length / 3).
    exact_length = 3 * (text_tokens_needed - 1) + 1
    exact_text = "x" * exact_length
    assert estimate_tokens(exact_text) == text_tokens_needed
    exact_turn = ChatTurn(role="user", content=exact_text, images=image_n(3))
    assert estimate_turn(exact_turn, image_tokens=2_048) == budget

    plan = build_context(
        [exact_turn],
        context_window,
        output_tokens,
        system_text=system,
        custom_instructions=custom,
        image_tokens=2_048,
    )
    meta = plan.metadata
    assert plan.turns[-1].content == exact_text
    assert meta["current_user_input_modified"] is False
    assert meta["image_tokens_per_image"] == 2_048
    assert meta["estimated_image_input_tokens"] == 6_144
    assert meta["output_reservation_tokens"] == output_tokens
    assert meta["system_instruction_tokens"] > 0
    assert meta["custom_instruction_tokens"] > 0
    assert meta["final_estimated_input_tokens"] == budget + int(
        meta["system_instruction_tokens"]
    ) + int(meta["custom_instruction_tokens"]) + int(meta["provider_overhead_tokens"])
    assert meta["final_estimated_input_tokens"] <= context_window - output_tokens

    beyond_text = "x" * (exact_length + 3)
    assert estimate_tokens(beyond_text) == text_tokens_needed + 1
    with pytest.raises(AppError) as error:
        build_context(
            [ChatTurn(role="user", content=beyond_text, images=image_n(3))],
            context_window,
            output_tokens,
            system_text=system,
            custom_instructions=custom,
            image_tokens=2_048,
        )
    assert error.value.code == "input_too_large"
    assert error.value.status_code == 413


# --- Image count and size boundaries -----------------------------------------


def _prepare_gamma(count: int):
    router = ModelRouter(settings())
    return prepare_chat(
        router,
        request_id=f"req-{count}",
        model_id="dk_gamma",
        messages=[
            ChatTurn(role="user", content="Describe these images.", images=image_n(count))
        ],
        document_ids=[],
        user_id=None,
        allow_fallback=False,
    )


@pytest.mark.parametrize("count", [1, 3])
def test_prepare_chat_accepts_one_and_three_images(count: int) -> None:
    prepared = _prepare_gamma(count)
    assert prepared.info["id"] == "dk_gamma"
    assert prepared.diagnostics.provider_model == "qwen/qwen3.8-27b"


def test_prepare_chat_rejects_fourth_image_before_provider() -> None:
    assert MAX_IMAGES_PER_REQUEST == 3
    with pytest.raises(AppError) as error:
        _prepare_gamma(4)
    assert error.value.code == "content_too_large"
    assert error.value.status_code == 413
    assert "at most three images" in error.value.message


def test_image_schema_and_runtime_reject_oversized_image() -> None:
    oversized = "A" * (MAX_IMAGE_BASE64_CHARS + 1)
    with pytest.raises(ValidationError):
        ImageInput(mime="image/png", data=oversized)

    # Simulate a caller bypassing schema validation so the runtime check is
    # exercised independently.
    bypass = ImageInput.model_construct(mime="image/png", data=oversized)
    part = ContentPart(type="image", mime=bypass.mime, data=bypass.data)
    request = RuntimeRequest(
        request_id="req-big-image",
        model="dk_gamma",
        messages=({"role": "user", "content": "Describe"},),
        content_parts=(part,),
    )
    with pytest.raises(AppError) as error:
        validate_execution(
            {
                "id": "dk_gamma",
                "provider": "groq",
                "remote_id": "qwen/qwen3.8-27b",
                "text": True,
                "vision": True,
                "streaming": True,
                "document_context": True,
                "execution_mode": "cloud",
                "image_types": ["image/png", "image/jpeg", "image/webp"],
            },
            request,
        )
    assert error.value.code == "content_too_large"
    assert error.value.status_code == 413


# --- Route integration -------------------------------------------------------


class GroqVisionStub(ChatProvider):
    name = "groq"

    def __init__(self) -> None:
        self.called = False
        self.profile = None

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        yield "Looks good."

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
        yield "Looks good."
        if on_finish:
            on_finish("stop")

    async def health_check(self) -> bool:
        return True


async def test_chat_route_uses_gamma_2048_image_budget_and_rejects_four(
    client, sse_events
) -> None:
    router = client._transport.app.state.router  # type: ignore[attr-defined]
    router.settings.groq_api_key = "test-groq-key"
    stub = GroqVisionStub()
    router.providers["groq"] = stub
    three = [{"mime": "image/png", "data": "AAAA"} for _ in range(3)]
    response = await client.post(
        "/api/v1/chat/stream",
        json={
            "model": "dk_gamma",
            "messages": [{"role": "user", "content": "Compare these.", "images": three}],
            "response_length": "standard",
        },
    )
    assert response.status_code == 200
    meta = [data for name, data in sse_events(response.text) if name == "meta"][0]
    assert meta["context"]["image_tokens_per_image"] == 2_048
    assert meta["context"]["estimated_image_input_tokens"] == 6_144
    assert meta["context"]["output_reservation_tokens"] == 4_096
    assert meta["generation"]["image_tokens_per_image"] == 2_048
    assert meta["generation"]["reasoning_format"] == "hidden"
    assert meta["generation"]["include_reasoning"] is None
    assert stub.called is True

    stub.called = False
    four = [{"mime": "image/png", "data": "AAAA"} for _ in range(4)]
    rejected = await client.post(
        "/api/v1/chat/stream",
        json={
            "model": "dk_gamma",
            "messages": [{"role": "user", "content": "Compare these.", "images": four}],
        },
    )
    assert rejected.status_code == 413
    assert rejected.json()["error"]["code"] == "content_too_large"
    assert stub.called is False
