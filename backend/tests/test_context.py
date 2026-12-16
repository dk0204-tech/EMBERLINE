from __future__ import annotations

from app.providers.base import ChatTurn
from app.services.context import build_context, estimate_tokens


def turns(count: int, size: int = 400) -> list[ChatTurn]:
    return [
        ChatTurn(role="user" if index % 2 == 0 else "assistant", content=f"turn {index} " + "x" * size)
        for index in range(count)
    ]


def test_short_conversation_is_kept_whole() -> None:
    plan = build_context(turns(4), 128_000, 4_096)
    assert len(plan.turns) == 4
    assert plan.dropped == 0
    assert plan.notice is None


def test_long_conversation_is_trimmed_and_explains_loss() -> None:
    plan = build_context(turns(400), 8_000, 2_000)
    assert plan.truncated is True
    assert plan.dropped > 0
    assert plan.notice is not None
    assert "left out" in plan.notice
    assert len(plan.turns) < 400
    # The newest turn is always preserved.
    assert plan.turns[-1].content.startswith("turn 399")


def test_newest_turn_is_rejected_when_huge() -> None:
    import pytest

    from app.core.errors import AppError

    with pytest.raises(AppError) as error:
        build_context([ChatTurn(role="user", content="y" * 90_000)], 8_000, 2_000)
    assert error.value.code == "input_too_large"
    assert "current message" in error.value.message


def test_token_estimate_is_conservative_but_finite() -> None:
    assert estimate_tokens("") == 1
    assert estimate_tokens("abcd" * 100) >= 100
