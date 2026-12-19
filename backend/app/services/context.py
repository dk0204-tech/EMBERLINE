"""Transparent, conservative context construction.

The estimator does not call any external token API and does not upload user
content. It is deliberately conservative for code, JSON, Markdown, URLs,
tables, numbers, symbols and non-Latin scripts. The latest user message is
never clipped: if it cannot fit the selected model, the request is rejected
with a structured ``input_too_large`` error. Older history is dropped only as
complete messages and always emits a visible warning.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.core.errors import AppError
from app.providers.base import ChatTurn

DEFAULT_IMAGE_TOKENS = 1_600
# Backward-compatible name for callers that do not pass a model-specific value.
IMAGE_TOKENS = DEFAULT_IMAGE_TOKENS
MESSAGE_OVERHEAD_TOKENS = 8
PROVIDER_PAYLOAD_OVERHEAD_TOKENS = 32
NOTICE_RESERVE_TOKENS = 96
ESTIMATOR_NAME = "conservative-unicode-v1"


def estimate_tokens(text: str) -> int:
    """Conservative local estimate. Never uploads content or calls a token API.

    ASCII word runs are estimated at 3 characters/token (rather than the
    optimistic 4 used previously). Punctuation/symbols are estimated at 0.75
    tokens each, which is conservative for code, JSON, Markdown, URLs and
    technical notation. Non-ASCII characters are estimated from UTF-8 bytes
    divided by two, which is conservative for CJK and mixed-language input.
    """
    if not text:
        return 1
    tokens = 0.0
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        code = ord(char)
        if code >= 128:
            tokens += max(0.75, len(char.encode("utf-8")) / 2.0)
            index += 1
        elif char.isalnum():
            end = index + 1
            while end < length and text[end].isascii() and text[end].isalnum():
                end += 1
            tokens += (end - index) / 3.0
            index = end
        elif char.isspace():
            end = index + 1
            while end < length and text[end].isspace():
                end += 1
            tokens += max(0.25, (end - index) * 0.2)
            index = end
        else:
            # ASCII punctuation and symbols: conservative for JSON, code and URLs.
            tokens += 0.75
            index += 1
    return max(1, math.ceil(tokens))


def estimate_turn(turn: ChatTurn, *, image_tokens: int = DEFAULT_IMAGE_TOKENS) -> int:
    image_cost = max(0, int(image_tokens)) * len(turn.images)
    return estimate_tokens(turn.content) + image_cost + MESSAGE_OVERHEAD_TOKENS


def estimate_system_tokens(system: str | None) -> int:
    return (estimate_tokens(system) + MESSAGE_OVERHEAD_TOKENS) if system else 0


def safety_margin_for(context_window: int) -> int:
    return min(2_048, max(256, context_window // 50))


@dataclass
class ContextPlan:
    turns: list[ChatTurn]
    dropped: int = 0
    truncated: bool = False
    estimated_tokens: int = 0
    notice: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)
    current_user_input_modified: bool = False


def build_context(
    turns: list[ChatTurn],
    context_window: int,
    max_output_tokens: int,
    extra_tokens: int = 0,
    *,
    system_text: str = "",
    custom_instructions: str = "",
    provider_overhead_tokens: int = PROVIDER_PAYLOAD_OVERHEAD_TOKENS,
    safety_tokens: int | None = None,
    image_tokens: int = DEFAULT_IMAGE_TOKENS,
) -> ContextPlan:
    """Plan an input that fits the actual model context window.

    The budget accounts for system instructions, custom instructions, document
    context, provider/role overhead, output reservation and a safety margin.
    The newest message is preserved whole or the request raises
    ``input_too_large``. Only older complete messages may be omitted.
    """
    context_window = int(context_window)
    image_tokens = max(0, int(image_tokens))
    if context_window <= 0:
        raise AppError(
            "context_budget_exceeded",
            "The selected model has no usable context window.",
            400,
        )
    requested_output = max(1, int(max_output_tokens))
    # A single response can never reserve more than half of the window.
    reserved_output = min(requested_output, max(1, context_window // 2))
    safety = (
        int(safety_tokens)
        if safety_tokens is not None
        else safety_margin_for(context_window)
    )
    system_tokens = estimate_system_tokens(system_text)
    custom_tokens = estimate_system_tokens(custom_instructions)
    document_tokens = max(0, int(extra_tokens))
    fixed_tokens = (
        system_tokens
        + custom_tokens
        + document_tokens
        + provider_overhead_tokens
    )
    available_input_budget = max(
        0,
        context_window
        - reserved_output
        - safety
        - fixed_tokens
        - NOTICE_RESERVE_TOKENS,
    )

    original_turn_tokens = sum(
        estimate_turn(turn, image_tokens=image_tokens) for turn in turns
    )
    original_input_tokens = fixed_tokens + original_turn_tokens

    if not turns:
        metadata = {
            "budget": available_input_budget,
            "estimated_tokens": fixed_tokens,
            "dropped": 0,
            "truncated": False,
            "original_estimated_input_tokens": fixed_tokens,
            "final_estimated_input_tokens": fixed_tokens,
            "system_instruction_tokens": system_tokens,
            "custom_instruction_tokens": custom_tokens,
            "document_context_tokens": document_tokens,
            "output_reservation_tokens": reserved_output,
            "context_window": context_window,
            "available_input_budget": available_input_budget,
            "safety_margin_tokens": safety,
            "provider_overhead_tokens": provider_overhead_tokens,
            "image_tokens_per_image": image_tokens,
            "estimated_image_input_tokens": 0,
            "dropped_historical_messages": 0,
            "truncated_message_count": 0,
            "current_user_input_modified": False,
            "omission_reason": None,
            "notice": None,
            "estimator": ESTIMATOR_NAME,
        }
        return ContextPlan(turns=[], metadata=metadata)

    latest = turns[-1]
    latest_cost = estimate_turn(latest, image_tokens=image_tokens)
    if latest_cost > available_input_budget:
        raise AppError(
            "input_too_large",
            (
                "Your current message is too large for the selected model's context window "
                f"(estimated {latest_cost} tokens; {available_input_budget} tokens available "
                f"after reserving output and instructions out of {context_window}). "
                "Shorten the message, choose a model with a larger context window, or upload "
                "the material in the Document workspace for retrieval or staged summarisation."
            ),
            413,
        )

    # Keep newest complete conversation groups. A group starts at a user
    # message and includes the following assistant message, so older history
    # is never left as a dangling half-exchange.
    groups: list[list[ChatTurn]] = []
    current_group: list[ChatTurn] = []
    for turn in turns:
        if turn.role == "user" and current_group:
            groups.append(current_group)
            current_group = []
        current_group.append(turn)
    if current_group:
        groups.append(current_group)

    kept_groups: list[list[ChatTurn]] = []
    used = 0
    for group_index in range(len(groups) - 1, -1, -1):
        group = groups[group_index]
        cost = sum(estimate_turn(turn, image_tokens=image_tokens) for turn in group)
        if used + cost <= available_input_budget:
            kept_groups.insert(0, group)
            used += cost
            continue
        if group_index == len(groups) - 1 and group[-1] is latest:
            # Route requests end at a user message, so this is normally the
            # whole group. Keep the prechecked latest message whole if an
            # assistant tail made the final group slightly too large.
            if len(group) > 1:
                kept_groups.insert(0, [latest])
                used += latest_cost
        break
    kept = [turn for group in kept_groups for turn in group]
    dropped = len(turns) - len(kept)
    notice = None
    if dropped > 0:
        notice = (
            f"{dropped} earlier message{'s' if dropped != 1 else ''} "
            f"{'were' if dropped != 1 else 'was'} left out of this request "
            "to stay inside the model context window. The current message was not changed."
        )
    notice_tokens = estimate_tokens(notice) if notice else 0
    final_input_tokens = fixed_tokens + used + notice_tokens
    kept_image_count = sum(len(turn.images) for turn in kept)
    metadata = {
        "budget": available_input_budget,
        "estimated_tokens": final_input_tokens,
        "dropped": dropped,
        "truncated": dropped > 0,
        "original_estimated_input_tokens": original_input_tokens,
        "final_estimated_input_tokens": final_input_tokens,
        "system_instruction_tokens": system_tokens,
        "custom_instruction_tokens": custom_tokens,
        "document_context_tokens": document_tokens,
        "output_reservation_tokens": reserved_output,
        "context_window": context_window,
        "available_input_budget": available_input_budget,
        "safety_margin_tokens": safety,
        "provider_overhead_tokens": provider_overhead_tokens,
        "image_tokens_per_image": image_tokens,
        "estimated_image_input_tokens": kept_image_count * image_tokens,
        "dropped_historical_messages": dropped,
        "truncated_message_count": dropped,
        "current_user_input_modified": False,
        "omission_reason": "earlier_history_omitted" if dropped else None,
        "notice": notice,
        "estimator": ESTIMATOR_NAME,
    }
    return ContextPlan(
        turns=kept,
        dropped=dropped,
        truncated=dropped > 0,
        estimated_tokens=final_input_tokens,
        notice=notice,
        metadata=metadata,
        current_user_input_modified=False,
    )
