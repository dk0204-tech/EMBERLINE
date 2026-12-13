"""Token-aware context construction.

The estimate is deliberately conservative and provider-independent. It is not
a tokenizer; it prevents unbounded requests and keeps the newest turns.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.providers.base import ChatTurn

IMAGE_TOKENS = 1_600
CHARS_PER_TOKEN = 4
SAFETY_TOKENS = 2_048


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN)


def estimate_turn(turn: ChatTurn) -> int:
    return estimate_tokens(turn.content) + IMAGE_TOKENS * len(turn.images)


@dataclass
class ContextPlan:
    turns: list[ChatTurn]
    dropped: int = 0
    truncated: bool = False
    estimated_tokens: int = 0
    notice: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)


def _clip_message(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    head = max_chars * 3 // 4
    tail = max_chars - head
    return f"{text[:head]}\n\n[… middle of message omitted …]\n\n{text[-tail:]}"


def build_context(
    turns: list[ChatTurn],
    context_window: int,
    max_output_tokens: int,
    extra_tokens: int = 0,
) -> ContextPlan:
    """Keep the newest turns inside the model window, without silent loss."""
    budget = max(2_000, context_window - min(max_output_tokens, context_window // 2) - SAFETY_TOKENS - extra_tokens)
    if not turns:
        return ContextPlan(turns=[], metadata={"budget": budget})

    kept: list[ChatTurn] = []
    used = 0
    for turn in reversed(turns):
        cost = estimate_turn(turn)
        if cost > budget:
            max_chars = max(500, (budget - IMAGE_TOKENS * len(turn.images)) * CHARS_PER_TOKEN)
            trimmed = turn.model_copy(update={"content": _clip_message(turn.content, max_chars)})
            kept.insert(0, trimmed)
            used += estimate_turn(trimmed)
            break
        if used + cost > budget:
            break
        kept.insert(0, turn)
        used += cost

    dropped = len(turns) - len(kept)
    # Do not drop the opening user request when the newest turns are short.
    first_user = next((turn for turn in turns if turn.role == "user"), None)
    if first_user is not None and dropped > 0 and kept and first_user is not kept[0]:
        first_cost = estimate_turn(first_user)
        marker_cost = 16
        if used + first_cost + marker_cost <= budget:
            kept.insert(0, first_user)
            kept.insert(1, ChatTurn(role="assistant", content="[Earlier conversation omitted to fit the model context.]"))
            used += first_cost + marker_cost
            dropped = len(turns) - len(kept) + 1

    notice = None
    if dropped > 0:
        notice = (
            f"{dropped} earlier message{'s' if dropped != 1 else ''} were left out of this request "
            "to stay inside the model context window."
        )

    return ContextPlan(
        turns=kept,
        dropped=max(0, dropped),
        truncated=dropped > 0,
        estimated_tokens=used,
        notice=notice,
        metadata={"budget": budget, "estimated_tokens": used, "dropped": max(0, dropped)},
    )
