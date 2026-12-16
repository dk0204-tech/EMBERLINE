"""Evaluation harness for Emberline chat models.

Modes:
- offline: validate dataset loading, context handling, profile/payload
  construction and routing metadata without any network call.
- mocked: exercise provider SSE parsing and finish metadata with httpx
  MockTransport. Mocked responses never measure model accuracy.
- live: optional manual evaluation against configured providers. Requires the
  caller to pass explicit confirmation because requests may incur charges.
  Never runs during CI or automatically.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import AppError, ProviderError
from app.providers.base import ChatProvider, ChatTurn
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.transport import status_error  # noqa: F401 - re-exported context
from app.services.chat import DEFAULT_SYSTEM_PROMPT
from app.services.context import build_context, estimate_tokens
from app.services.generation_profiles import (
    resolve_generation_profile,
)
from app.services.model_identity import (
    CURATED_IDENTITIES,
    IDENTITY_BY_ID,
    hosted_model_profile,
    underlying_model_for,
)

DATASET_VERSION = "chat-eval-v1"
DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "evaluations" / "chat_models_v1.jsonl"
REQUIRED_CASE_KEYS = (
    "id",
    "dataset_version",
    "task_category",
    "difficulty",
    "input",
    "expected_answer",
    "verification_method",
    "verification_terms",
    "verification_criteria",
    "required_evidence",
)
VALID_VERIFICATION_METHODS = {
    "contains_all",
    "contains_any",
    "bullets_three",
    "insufficient",
    "manual",
}


@dataclass(frozen=True)
class EvalCase:
    id: str
    dataset_version: str
    task_category: str
    difficulty: str
    input: str
    expected_answer: str
    verification_method: str
    verification_terms: tuple[str, ...]
    verification_criteria: tuple[str, ...]
    required_evidence: tuple[str, ...]


def load_cases(path: Path | None = None) -> list[EvalCase]:
    dataset_path = path or DEFAULT_DATASET
    cases: list[EvalCase] = []
    seen: set[str] = set()
    for line_number, raw in enumerate(dataset_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on dataset line {line_number}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"Dataset line {line_number} is not an object")
        missing = [key for key in REQUIRED_CASE_KEYS if key not in payload]
        if missing:
            raise ValueError(f"Dataset line {line_number} misses keys: {', '.join(missing)}")
        case_id = str(payload["id"])
        if case_id in seen:
            raise ValueError(f"Duplicate case id: {case_id}")
        seen.add(case_id)
        if payload["dataset_version"] != DATASET_VERSION:
            raise ValueError(f"Unexpected dataset version for {case_id}")
        method = str(payload["verification_method"])
        if method not in VALID_VERIFICATION_METHODS:
            raise ValueError(f"Unknown verification method for {case_id}: {method}")
        terms = payload["verification_terms"]
        if not isinstance(terms, list) or any(not isinstance(item, str) for item in terms):
            raise ValueError(f"verification_terms must be a string list for {case_id}")
        cases.append(
            EvalCase(
                id=case_id,
                dataset_version=DATASET_VERSION,
                task_category=str(payload["task_category"]),
                difficulty=str(payload["difficulty"]),
                input=str(payload["input"]),
                expected_answer=str(payload["expected_answer"]),
                verification_method=method,
                verification_terms=tuple(terms),
                verification_criteria=tuple(str(item) for item in payload["verification_criteria"]),
                required_evidence=tuple(str(item) for item in payload["required_evidence"]),
            )
        )
    if not cases:
        raise ValueError("The evaluation dataset is empty")
    return cases


def verify_response(case: EvalCase, response: str) -> dict[str, object]:
    """Deterministic heuristic check. This is not a full semantic grader."""
    text = response.lower()
    if case.verification_method == "contains_all":
        matched = [term for term in case.verification_terms if term.lower() in text]
        passed = len(matched) == len(case.verification_terms)
        return {
            "method": "contains_all",
            "passed": passed,
            "matched": matched,
            "required": list(case.verification_terms),
            "note": "Literal heuristic check, not a semantic quality grade.",
        }
    if case.verification_method == "contains_any":
        matched = [term for term in case.verification_terms if term.lower() in text]
        return {
            "method": "contains_any",
            "passed": bool(matched),
            "matched": matched,
            "required": list(case.verification_terms),
            "note": "Literal heuristic check, not a semantic quality grade.",
        }
    if case.verification_method == "insufficient":
        matched = [term for term in case.verification_terms if term.lower() in text]
        invented = [
            marker
            for marker in ("january", "february", "march", "april", "may", "june", "$")
            if marker in text
        ]
        return {
            "method": "insufficient",
            "passed": bool(matched) and not invented,
            "matched": matched,
            "invented_markers": invented,
            "note": "Checks honesty about missing information; review manually for edge cases.",
        }
    if case.verification_method == "bullets_three":
        lines = [line.strip() for line in response.splitlines() if line.strip()]
        bullets = [line for line in lines if line.startswith("- ")]
        passed = len(lines) == 3 and len(bullets) == 3
        return {
            "method": "bullets_three",
            "passed": passed,
            "line_count": len(lines),
            "bullet_count": len(bullets),
            "note": "Checks requested formatting only.",
        }
    return {
        "method": "manual",
        "passed": None,
        "matched": [],
        "required": list(case.verification_terms),
        "note": "Manual review required; no automatic accuracy claim.",
    }


def _curated_models(settings: Settings) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for identity in CURATED_IDENTITIES:
        local = identity.runtime == "browser-local"
        underlying = underlying_model_for(identity, settings)
        profile_meta = None if local else hosted_model_profile(underlying)
        context_window = 4_096 if local else int(profile_meta.context_window)  # type: ignore[union-attr]
        max_output = 256 if local else int(profile_meta.max_output_tokens)  # type: ignore[union-attr]
        entries.append(
            {
                "id": identity.id,
                "provider": identity.provider,
                "runtime": identity.runtime,
                "underlying_model": underlying,
                "context_window": context_window,
                "max_output_tokens": max_output,
                "configured": (
                    True
                    if local
                    else bool(
                        settings.gemini_api_key
                        if identity.provider == "gemini"
                        else settings.groq_api_key
                    )
                ),
            }
        )
    return entries


def run_offline_evaluation(
    *, cases: list[EvalCase] | None = None, settings: Settings | None = None
) -> dict[str, object]:
    """Validate payload construction, context budgeting and routing with no network."""
    eval_cases = cases or load_cases()
    active_settings = settings or Settings(_env_file=None, database_url="")
    summary_settings = active_settings.model_copy(
        update={
            "gemini_api_key": active_settings.gemini_api_key or "offline-gemini-key",
            "groq_api_key": active_settings.groq_api_key or "offline-groq-key",
        }
    )
    models_report: dict[str, object] = {}
    checks: list[dict[str, object]] = []
    for model in _curated_models(summary_settings):
        identity_id = str(model["id"])
        provider_name = str(model["provider"])
        underlying = str(model["underlying_model"])
        context_window = int(model["context_window"])
        max_output = int(model["max_output_tokens"])
        profile = resolve_generation_profile(
            identity_id,
            provider_name,
            underlying,
            context_window=context_window,
            max_output_tokens=max_output,
            mode="balanced",
            length="standard",
        )
        case_results: list[dict[str, object]] = []
        for case in eval_cases:
            turn = ChatTurn(role="user", content=case.input)
            try:
                plan = build_context(
                    [turn],
                    context_window,
                    profile.max_output_tokens,
                    system_text=DEFAULT_SYSTEM_PROMPT,
                    image_tokens=profile.image_tokens_per_image,
                )
                case_results.append(
                    {
                        "case_id": case.id,
                        "estimated_input_tokens": estimate_tokens(case.input),
                        "context_status": "fits",
                        "final_estimated_input_tokens": plan.metadata[
                            "final_estimated_input_tokens"
                        ],
                        "current_user_input_modified": plan.current_user_input_modified,
                    }
                )
            except AppError as exc:
                if exc.code not in {"input_too_large", "context_budget_exceeded"}:
                    raise
                case_results.append(
                    {
                        "case_id": case.id,
                        "estimated_input_tokens": estimate_tokens(case.input),
                        "context_status": "rejected_input_too_large",
                        "error_code": exc.code,
                        "current_user_input_modified": False,
                    }
                )
        payload_check: dict[str, object] = {"provider": provider_name}
        if identity_id == "dk_alpha":
            provider = GeminiProvider(
                summary_settings,
                client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500))),
            )
            body = provider._body([ChatTurn(role="user", content="Hi")], "System", profile, underlying)
            generation = body["generationConfig"]
            payload_check.update(
                {
                    "payload_built": True,
                    "thinking_level": isinstance(generation, dict)
                    and generation.get("thinkingConfig", {}).get("thinkingLevel"),  # type: ignore[union-attr]
                    "sends_temperature": isinstance(generation, dict)
                    and "temperature" in generation,  # type: ignore[union-attr]
                    "sends_top_p": isinstance(generation, dict)
                    and "topP" in generation,  # type: ignore[union-attr]
                    "max_output_tokens": isinstance(generation, dict)
                    and generation.get("maxOutputTokens"),  # type: ignore[union-attr]
                }
            )
        elif identity_id in {"dk_beta", "dk_gamma"}:
            provider = GroqProvider(
                summary_settings,
                client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500))),
            )
            body = provider._body([ChatTurn(role="user", content="Hi")], underlying, "System", profile)
            payload_check.update(
                {
                    "payload_built": True,
                    "reasoning_effort": body.get("reasoning_effort"),
                    "reasoning_format": body.get("reasoning_format"),
                    "include_reasoning": body.get("include_reasoning"),
                    "max_completion_tokens": body.get("max_completion_tokens"),
                    "uses_deprecated_max_tokens": "max_tokens" in body,
                    "max_output_within_provider_limit": profile.max_output_tokens <= max_output,
                }
            )
        else:
            payload_check.update(
                {
                    "payload_built": True,
                    "local_runtime": True,
                    "fixed_context_window": context_window,
                    "fixed_max_output_tokens": max_output,
                    "never_switches_to_hosted": True,
                }
            )
        checks.append(
            {
                "identity": identity_id,
                "profile_id": profile.profile_id,
                "supported_reasoning": profile.reasoning_effort or profile.thinking_level,
                "image_tokens_per_image": profile.image_tokens_per_image,
                **payload_check,
                "no_current_input_truncation": all(
                    item.get("current_user_input_modified") is False for item in case_results
                ),
            }
        )
        models_report[identity_id] = {
            **model,
            "profile": profile.as_dict(),
            "cases": case_results,
        }
    return {
        "mode": "offline",
        "dataset_version": DATASET_VERSION,
        "dataset_sha256": hashlib.sha256(DEFAULT_DATASET.read_bytes()).hexdigest(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "warning": (
            "Offline mode validates payload, context and routing construction only. "
            "It does not measure model answer quality."
        ),
        "checks": checks,
        "models": models_report,
    }


async def _mock_provider_check(identity_id: str, settings: Settings) -> dict[str, object]:
    if identity_id == "dk_alpha":
        response = httpx.Response(
            200,
            text=(
                'data: {"candidates":[{"content":{"parts":[{"text":"mock answer"}]},'
                '"finishReason":"STOP"}]}\n\n'
            ),
            headers={"content-type": "text/event-stream"},
        )

        async def handler(_: httpx.Request) -> httpx.Response:
            return response

        provider: ChatProvider = GeminiProvider(
            settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        underlying = settings.gemini_model
        context_window = hosted_model_profile(underlying).context_window
        max_output = hosted_model_profile(underlying).max_output_tokens
    elif identity_id in {"dk_beta", "dk_gamma"}:
        response = httpx.Response(
            200,
            text=(
                'data: {"choices":[{"delta":{"content":"mock answer"},'
                '"finish_reason":"stop"}]}\n\n'
            ),
            headers={"content-type": "text/event-stream"},
        )

        async def handler(_: httpx.Request) -> httpx.Response:
            return response

        provider = GroqProvider(
            settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )
        underlying = (
            settings.groq_text_model if identity_id == "dk_beta" else settings.groq_vision_model
        )
        context_window = hosted_model_profile(underlying).context_window
        max_output = hosted_model_profile(underlying).max_output_tokens
    else:
        return {"identity": "dk_delta", "status": "not_executed_browser_local"}
    profile = resolve_generation_profile(
        identity_id,
        provider.name,
        underlying,
        context_window=context_window,
        max_output_tokens=max_output,
    )
    finishes: list[str] = []
    parts: list[str] = []
    async for delta in provider.stream_chat(
        [ChatTurn(role="user", content="Synthetic mock prompt")],
        underlying,
        "Synthetic system prompt",
        profile=profile,
        on_finish=finishes.append,
    ):
        parts.append(delta)
    return {
        "identity": identity_id,
        "status": "mock_transport_ok",
        "text": "".join(parts),
        "finish_reason": finishes[-1] if finishes else "not_reported",
        "profile_id": profile.profile_id,
    }


async def run_mocked_evaluation() -> dict[str, object]:
    settings = Settings(
        _env_file=None,
        database_url="",
        gemini_api_key="mock-gemini-key",
        groq_api_key="mock-groq-key",
    )
    results = []
    for identity in ("dk_alpha", "dk_beta", "dk_gamma", "dk_delta"):
        results.append(await _mock_provider_check(identity, settings))
    return {
        "mode": "mocked",
        "dataset_version": DATASET_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "warning": (
            "Mocked mode only checks provider payload/stream parsing with synthetic responses. "
            "It never measures or claims model answer accuracy."
        ),
        "models": results,
    }


def _configured_provider(identity_id: str, settings: Settings) -> tuple[ChatProvider, str, str, int, int] | None:
    identity = IDENTITY_BY_ID[identity_id]
    if identity.runtime == "browser-local":
        return None
    underlying = underlying_model_for(identity, settings)
    if identity.provider == "gemini":
        if not settings.gemini_api_key:
            return None
        provider: ChatProvider = GeminiProvider(settings)
    elif identity.provider == "groq":
        if not settings.groq_api_key:
            return None
        provider = GroqProvider(settings)
    else:
        return None
    profile_meta = hosted_model_profile(underlying)
    return provider, underlying, identity.provider, profile_meta.context_window, profile_meta.max_output_tokens


async def run_live_evaluation(
    *,
    models: list[str] | None = None,
    case_ids: list[str] | None = None,
    cases: list[EvalCase] | None = None,
    settings: Settings | None = None,
    confirm_live: bool = False,
    mode: str = "balanced",
    length: str = "standard",
) -> dict[str, object]:
    """Manual live evaluation. Refuses to run without explicit confirmation."""
    if not confirm_live:
        raise AppError(
            "live_confirmation_required",
            "Live evaluation makes provider API requests that may incur charges. "
            "Pass --confirm-live after reviewing the selected models and cases.",
            400,
        )
    eval_cases = cases or load_cases()
    if case_ids:
        wanted = set(case_ids)
        eval_cases = [case for case in eval_cases if case.id in wanted]
        if not eval_cases:
            raise AppError("invalid_evaluation_selection", "No selected evaluation cases exist.", 400)
    active_settings = settings or Settings(_env_file=None)
    selected_models = models or [identity.id for identity in CURATED_IDENTITIES]
    for model in selected_models:
        if model not in IDENTITY_BY_ID:
            raise AppError(
                "invalid_evaluation_selection",
                f"Unknown curated model: {model}. Choose from {', '.join(IDENTITY_BY_ID)}.",
                400,
            )
    report_models: dict[str, object] = {}
    for identity_id in selected_models:
        configured = _configured_provider(identity_id, active_settings)
        if configured is None:
            reason = (
                "browser-local execution is not available to the server CLI"
                if IDENTITY_BY_ID[identity_id].runtime == "browser-local"
                else "provider API key is not configured in this process"
            )
            report_models[identity_id] = {
                "status": "skipped_unavailable",
                "reason": reason,
                "cases": [],
            }
            continue
        provider, underlying, provider_name, context_window, max_output = configured
        profile = resolve_generation_profile(
            identity_id,
            provider_name,
            underlying,
            context_window=context_window,
            max_output_tokens=max_output,
            mode=mode,
            length=length,
        )
        case_results: list[dict[str, object]] = []
        try:
            for case in eval_cases:
                turn = ChatTurn(role="user", content=case.input)
                plan = build_context(
                    [turn],
                    profile.context_window,
                    profile.max_output_tokens,
                    system_text=DEFAULT_SYSTEM_PROMPT,
                    image_tokens=profile.image_tokens_per_image,
                )
                finishes: list[str] = []
                parts: list[str] = []
                started = time.perf_counter()
                error: str | None = None
                try:
                    stream = provider.stream_chat(
                        plan.turns,
                        underlying,
                        DEFAULT_SYSTEM_PROMPT,
                        profile=profile,
                        on_finish=finishes.append,
                    )
                    async for delta in stream:
                        parts.append(delta)
                except (ProviderError, AppError) as exc:
                    error = f"{exc.code}: {exc.message}"
                duration_ms = int((time.perf_counter() - started) * 1000)
                response = "".join(parts)
                result: dict[str, object] = {
                    "case_id": case.id,
                    "task_category": case.task_category,
                    "difficulty": case.difficulty,
                    "finish_reason": finishes[-1] if finishes else "not_reported",
                    "duration_ms": duration_ms,
                    "output_chars": len(response),
                    "incomplete": bool(finishes and finishes[-1] not in {"stop", "not_reported"}),
                    "response_sha256": hashlib.sha256(response.encode("utf-8")).hexdigest(),
                }
                if error:
                    result["error"] = error
                else:
                    result["response"] = response
                    result["verification"] = verify_response(case, response)
                case_results.append(result)
        finally:
            await provider.aclose()
        report_models[identity_id] = {
            "status": "executed",
            "provider": provider_name,
            "underlying_model": underlying,
            "profile_id": profile.profile_id,
            "response_mode": profile.response_mode,
            "response_length": profile.response_length,
            "reasoning_effort": profile.reasoning_effort,
            "thinking_level": profile.thinking_level,
            "max_output_tokens": profile.max_output_tokens,
            "context_window": profile.context_window,
            "cases": case_results,
        }
    return {
        "mode": "live",
        "dataset_version": DATASET_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "warning": (
            "Live mode used real provider requests and may have incurred charges. "
            "Verification values are deterministic heuristic checks only; review responses manually "
            "and do not treat a passing heuristic as proof of general model quality."
        ),
        "request_metadata": {
            "case_ids": [case.id for case in eval_cases],
            "response_mode": mode,
            "response_length": length,
            "input_prompts_stored": False,
        },
        "models": report_models,
    }


def write_report(report: dict[str, Any], path: Path | None) -> Path | None:
    if path is None:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
