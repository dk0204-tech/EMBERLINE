"""Model-aware generation profiles for the four curated Emberline models.

This is the single source of truth for supported reasoning controls, sampling
parameters and response-length token budgets. Provider adapters consume a
resolved ``GenerationProfile`` and never hard-code one global payload.

Official documentation checked for this phase:
- Groq Qwen 3.8 27B: 131,072 context, 16,384 max output, reasoning_effort
  none/default/low/medium/high, reasoning_format=hidden, and 2,048 input
  tokens per image for vision.
- Groq GPT-OSS 120B: 131,072 context, 65,536 max output, reasoning_effort
  low/medium/high, include_reasoning=false. GPT-OSS does not support
  reasoning_format, so that field must be absent.
- Gemini 3.8 Flash: 1,048,576 input context, 65,536 max output, thinking
  levels LOW/MEDIUM/HIGH; temperature and topP are ignored by the model and
  must not be sent. Its image estimate stays at the conservative generic
  1,600 tokens; Groq's Qwen image accounting is not applied to Gemini.
- Browser-local dk_delta: 4,096 context, 256 output tokens, lightweight only.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

ResponseMode = Literal["fast", "balanced", "deep"]
ResponseLength = Literal["concise", "standard", "detailed"]

RESPONSE_MODES: tuple[ResponseMode, ...] = ("fast", "balanced", "deep")
RESPONSE_LENGTHS: tuple[ResponseLength, ...] = ("concise", "standard", "detailed")

# Safe defaults, not provider maxima.
LENGTH_OUTPUT_TOKENS: dict[ResponseLength, int] = {
    "concise": 1_024,
    "standard": 4_096,
    "detailed": 8_192,
}

KNOWN_LIMITS: dict[str, dict[str, object]] = {
    "dk_alpha": {
        "provider": "gemini",
        "model_id": "gemini-3.8-flash",
        "context_window": 1_048_576,
        "model_max_output_tokens": 65_536,
        "response_budget_cap": 8_192,
        "reasoning_control": "thinking_level",
        "reasoning_format": None,
        "include_reasoning": None,
        "image_tokens_per_image": 1_600,
        "supported_modes": RESPONSE_MODES,
        "supported_lengths": RESPONSE_LENGTHS,
    },
    "dk_beta": {
        "provider": "groq",
        "model_id": "openai/gpt-oss-120b",
        "context_window": 131_072,
        "model_max_output_tokens": 65_536,
        "response_budget_cap": 8_192,
        "reasoning_control": "reasoning_effort",
        "reasoning_format": None,
        "include_reasoning": False,
        "image_tokens_per_image": 0,
        "supported_modes": RESPONSE_MODES,
        "supported_lengths": RESPONSE_LENGTHS,
    },
    "dk_gamma": {
        "provider": "groq",
        "model_id": "qwen/qwen3.8-27b",
        "context_window": 131_072,
        "model_max_output_tokens": 16_384,
        "response_budget_cap": 8_192,
        "reasoning_control": "reasoning_effort",
        "reasoning_format": "hidden",
        "include_reasoning": None,
        "image_tokens_per_image": 2_048,
        "supported_modes": RESPONSE_MODES,
        "supported_lengths": RESPONSE_LENGTHS,
    },
    "dk_delta": {
        "provider": "browser-local",
        "model_id": "onnx-community/Qwen2.5-0.5B-Instruct",
        "context_window": 4_096,
        "model_max_output_tokens": 256,
        "response_budget_cap": 256,
        "reasoning_control": None,
        "reasoning_format": None,
        "include_reasoning": None,
        "image_tokens_per_image": 0,
        "supported_modes": (),
        "supported_lengths": ("concise",),
    },
}

_KNOWN_BY_MODEL = {
    str(item["model_id"]): identity
    for identity, item in KNOWN_LIMITS.items()
    if identity != "dk_delta"
}


@dataclass(frozen=True)
class GenerationProfile:
    identity: str
    provider: str
    underlying_model: str
    response_mode: str
    response_length: str
    reasoning_mode: str
    reasoning_effort: str | None
    thinking_level: str | None
    reasoning_format: str | None
    include_reasoning: bool | None
    image_tokens_per_image: int
    temperature: float | None
    top_p: float | None
    supports_temperature: bool
    supports_top_p: bool
    max_output_tokens: int
    context_window: int
    model_max_output_tokens: int
    output_safety_limit: int
    supports_streaming: bool
    max_tokens_field: str
    profile_id: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _known(identity: str | None, model_id: str) -> tuple[str | None, dict[str, object] | None]:
    if identity in KNOWN_LIMITS:
        known = KNOWN_LIMITS[str(identity)]
        # An operator can configure a different underlying model for a slot.
        # Use curated limits only when the actual model id matches them.
        if identity == "dk_delta" or model_id.strip() == str(known["model_id"]):
            return str(identity), known
    known_identity = _KNOWN_BY_MODEL.get(model_id.strip())
    if known_identity and (identity is None or identity == known_identity):
        return known_identity, KNOWN_LIMITS[known_identity]
    return None, None


def _supported_lengths(max_output: int, cap: int) -> tuple[str, ...]:
    return tuple(
        length
        for length in RESPONSE_LENGTHS
        if min(LENGTH_OUTPUT_TOKENS[length], max_output, cap) >= 256
    )


def _output_for(length: str, max_output: int, cap: int) -> int:
    requested = LENGTH_OUTPUT_TOKENS.get(length, LENGTH_OUTPUT_TOKENS["standard"])
    return max(1, min(requested, max_output, cap))


def generation_metadata(
    identity: str | None,
    provider: str,
    model_id: str,
    *,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
) -> dict[str, object]:
    """Return public, secret-free controls for a model catalogue entry."""
    known_id, known = _known(identity, model_id)
    if known is not None:
        return {
            "supported_modes": list(known["supported_modes"]),  # type: ignore[arg-type]
            "supported_lengths": list(known["supported_lengths"]),  # type: ignore[arg-type]
            "default_mode": "balanced",
            "default_length": "standard",
            "length_output_tokens": {
                str(length): _output_for(
                    str(length),
                    int(known["model_max_output_tokens"]),
                    int(known["response_budget_cap"]),
                )
                for length in known["supported_lengths"]  # type: ignore[union-attr]
            },
            "reasoning_supported": bool(known["reasoning_control"]),
            "reasoning_control": known["reasoning_control"],
            "reasoning_format": known["reasoning_format"],
            "include_reasoning": known["include_reasoning"],
            "image_tokens_per_image": int(known["image_tokens_per_image"]),
            "context_window": int(known["context_window"]),
            "model_max_output_tokens": int(known["model_max_output_tokens"]),
            "max_profile_output_tokens": int(known["response_budget_cap"]),
            "temperature_supported": known_id != "dk_alpha",
            "top_p_supported": known_id != "dk_alpha",
            "local": known_id == "dk_delta",
            "limitations": (
                [
                    "Lightweight 0.5B browser-local model: about 4K context, 256 output tokens, "
                    "6,000 input characters and 12 previous messages.",
                    "Not suitable for complex reasoning, code review or large documents.",
                    "Text only. It never switches to a hosted provider automatically.",
                ]
                if known_id == "dk_delta"
                else []
            ),
        }

    context = context_window if context_window and context_window > 0 else 32_000
    model_max = max_output_tokens if max_output_tokens and max_output_tokens > 0 else 4_096
    cap = min(model_max, LENGTH_OUTPUT_TOKENS["detailed"])
    lengths = _supported_lengths(model_max, cap)
    return {
        "supported_modes": ["balanced"],
        "supported_lengths": list(lengths),
        "default_mode": "balanced",
        "default_length": "standard" if "standard" in lengths else lengths[0],
        "length_output_tokens": {
            length: _output_for(length, model_max, cap) for length in lengths
        },
        "reasoning_supported": False,
        "reasoning_control": None,
        "reasoning_format": None,
        "include_reasoning": None,
        "image_tokens_per_image": 1_600,
        "context_window": context,
        "model_max_output_tokens": model_max,
        "max_profile_output_tokens": cap,
        "temperature_supported": True,
        "top_p_supported": True,
        "local": False,
        "limitations": [
            "This model has no verified per-model reasoning controls; Balanced mode is used."
        ],
    }


def resolve_generation_profile(
    identity: str | None,
    provider: str,
    model_id: str,
    *,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    mode: str = "balanced",
    length: str = "standard",
) -> GenerationProfile:
    """Resolve a validated, provider-safe execution profile.

    Unknown models fail conservatively: only Balanced mode is offered, no
    reasoning parameters are sent and output tokens are bounded by the
    catalogue maximum.
    """
    known_id, known = _known(identity, model_id)
    actual_provider = provider.strip().lower()
    if known is not None and actual_provider == "browser-local":
        # Local execution is handled in the browser. This profile is metadata
        # only and must never be sent to a hosted provider.
        return GenerationProfile(
            identity=known_id or "dk_delta",
            provider="browser-local",
            underlying_model=str(known["model_id"]),
            response_mode="fast",
            response_length="concise",
            reasoning_mode="none",
            reasoning_effort=None,
            thinking_level=None,
            reasoning_format=None,
            include_reasoning=None,
            image_tokens_per_image=0,
            temperature=None,
            top_p=None,
            supports_temperature=False,
            supports_top_p=False,
            max_output_tokens=int(known["model_max_output_tokens"]),
            context_window=int(known["context_window"]),
            model_max_output_tokens=int(known["model_max_output_tokens"]),
            output_safety_limit=int(known["response_budget_cap"]),
            supports_streaming=True,
            max_tokens_field="max_new_tokens",
            profile_id="dk_delta.local.v1",
        )

    if known is not None:
        supported_modes = tuple(str(item) for item in known["supported_modes"])  # type: ignore[union-attr]
        supported_lengths = tuple(str(item) for item in known["supported_lengths"])  # type: ignore[union-attr]
        selected_mode = mode if mode in supported_modes else "balanced"
        selected_length = length if length in supported_lengths else "standard"
        model_max = int(known["model_max_output_tokens"])
        cap = int(known["response_budget_cap"])
        context = int(known["context_window"])
        profile_identity = known_id or identity or model_id
        if known["reasoning_control"] == "thinking_level":
            thinking = {"fast": "LOW", "balanced": "MEDIUM", "deep": "HIGH"}[selected_mode]
            return GenerationProfile(
                identity=profile_identity,
                provider="gemini",
                underlying_model=model_id,
                response_mode=selected_mode,
                response_length=selected_length,
                reasoning_mode="thinking" if selected_mode != "fast" else "thinking",
                reasoning_effort=None,
                thinking_level=thinking,
                reasoning_format=None,
                include_reasoning=None,
                # Gemini keeps the generic conservative image estimate; Groq's
                # Qwen 2,048-token accounting is not verified for Gemini.
                image_tokens_per_image=int(known["image_tokens_per_image"]),
                # Gemini 3.6 Flash and newer ignores temperature/topP. Do not send them.
                temperature=None,
                top_p=None,
                supports_temperature=False,
                supports_top_p=False,
                max_output_tokens=_output_for(selected_length, model_max, cap),
                context_window=context,
                model_max_output_tokens=model_max,
                output_safety_limit=cap,
                supports_streaming=True,
                max_tokens_field="maxOutputTokens",
                profile_id=f"{profile_identity}.gemini.thinking.v1.{selected_mode}.{selected_length}",
            )
        if known["reasoning_control"] == "reasoning_effort":
            is_qwen = model_id == "qwen/qwen3.8-27b"
            if is_qwen:
                effort = {"fast": "none", "balanced": "medium", "deep": "high"}[selected_mode]
                reasoning_format = "hidden"
                include_reasoning = None
            else:
                # GPT-OSS documents low/medium/high only; never send 'none'.
                # GPT-OSS does not support reasoning_format. Hide reasoning
                # with include_reasoning=false instead.
                effort = {"fast": "low", "balanced": "medium", "deep": "high"}[selected_mode]
                reasoning_format = None
                include_reasoning = False
            return GenerationProfile(
                identity=profile_identity,
                provider="groq",
                underlying_model=model_id,
                response_mode=selected_mode,
                response_length=selected_length,
                reasoning_mode="instruct" if effort == "none" else "thinking",
                reasoning_effort=effort,
                thinking_level=None,
                reasoning_format=reasoning_format,
                include_reasoning=include_reasoning,
                image_tokens_per_image=int(known["image_tokens_per_image"]),
                temperature=0.7,
                top_p=0.95,
                supports_temperature=True,
                supports_top_p=True,
                max_output_tokens=_output_for(selected_length, model_max, cap),
                context_window=context,
                model_max_output_tokens=model_max,
                output_safety_limit=cap,
                supports_streaming=True,
                # Groq marks max_tokens deprecated in favour of max_completion_tokens.
                max_tokens_field="max_completion_tokens",
                profile_id=f"{profile_identity}.groq.effort.v1.{selected_mode}.{selected_length}",
            )

    # Unknown / discovered hosted model: conservative fallback, no reasoning claims.
    context = context_window if context_window and context_window > 0 else 32_000
    model_max = max_output_tokens if max_output_tokens and max_output_tokens > 0 else 4_096
    cap = min(model_max, LENGTH_OUTPUT_TOKENS["detailed"])
    lengths = _supported_lengths(model_max, cap)
    selected_length = length if length in lengths else ("standard" if "standard" in lengths else lengths[0])
    is_gemini = actual_provider == "gemini"
    supports_sampling = not is_gemini
    return GenerationProfile(
        identity=identity or model_id,
        provider=actual_provider,
        underlying_model=model_id,
        response_mode="balanced",
        response_length=selected_length,
        reasoning_mode="none",
        reasoning_effort=None,
        thinking_level=None,
        reasoning_format=None,
        include_reasoning=None,
        image_tokens_per_image=1_600,
        temperature=0.7 if supports_sampling else None,
        top_p=0.95 if supports_sampling else None,
        supports_temperature=supports_sampling,
        supports_top_p=supports_sampling,
        max_output_tokens=_output_for(selected_length, model_max, cap),
        context_window=context,
        model_max_output_tokens=model_max,
        output_safety_limit=cap,
        supports_streaming=True,
        max_tokens_field="max_tokens",
        profile_id=f"{identity or model_id}.{actual_provider}.conservative.v1",
    )
