"""Phase 10.4 evaluation harness tests. No live provider calls are made."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from app.core.errors import AppError
from app.providers.base import ChatProvider, ChatTurn
from app.services import chat_evaluation
from app.services.chat_evaluation import (
    DATASET_VERSION,
    load_cases,
    run_live_evaluation,
    run_mocked_evaluation,
    run_offline_evaluation,
    verify_response,
)


def test_dataset_is_versioned_curated_and_covers_required_categories() -> None:
    cases = load_cases()
    assert len(cases) >= 12
    assert {case.dataset_version for case in cases} == {DATASET_VERSION}
    categories = {case.task_category for case in cases}
    for required in (
        "factual",
        "multi_step_reasoning",
        "long_context_extraction",
        "long_document_summarization",
        "code_understanding",
        "instruction_following",
        "data_interpretation",
        "technical_explanation",
        "multilingual",
        "insufficient_information",
    ):
        assert required in categories
    assert all(case.verification_criteria for case in cases)
    assert all(case.required_evidence for case in cases)


def test_verification_helpers_are_honest_heuristics() -> None:
    cases = {case.id: case for case in load_cases()}
    assert verify_response(cases["long-context-001"], "MIDDLE-MARKER-OMEGA-42")["passed"] is True
    assert verify_response(cases["instruction-following-001"], "- one\n- two\n- three")["passed"] is True
    assert verify_response(cases["instruction-following-001"], "# Title\n- one\n- two\n- three")["passed"] is False
    assert (
        verify_response(
            cases["insufficient-001"],
            "The passage is insufficient: the exact date and budget are not specified.",
        )["passed"]
        is True
    )
    assert (
        verify_response(
            cases["insufficient-001"],
            "It launched on 15 March with a budget of $5 million.",
        )["passed"]
        is False
    )


def test_offline_evaluation_validates_profiles_and_payloads_without_network() -> None:
    report = run_offline_evaluation()
    assert report["mode"] == "offline"
    assert report["dataset_version"] == DATASET_VERSION
    checks = {item["identity"]: item for item in report["checks"]}
    assert set(checks) == {"dk_alpha", "dk_beta", "dk_gamma", "dk_delta"}
    assert checks["dk_alpha"]["sends_temperature"] is False
    assert checks["dk_alpha"]["sends_top_p"] is False
    assert checks["dk_alpha"]["thinking_level"] == "MEDIUM"
    assert checks["dk_beta"]["max_completion_tokens"] == 4_096
    assert checks["dk_beta"]["uses_deprecated_max_tokens"] is False
    assert checks["dk_beta"]["reasoning_effort"] == "medium"
    assert checks["dk_beta"]["include_reasoning"] is False
    assert checks["dk_beta"]["reasoning_format"] is None
    assert checks["dk_beta"]["image_tokens_per_image"] == 0
    assert checks["dk_gamma"]["reasoning_effort"] == "medium"
    assert checks["dk_gamma"]["reasoning_format"] == "hidden"
    assert checks["dk_gamma"]["include_reasoning"] is None
    assert checks["dk_gamma"]["image_tokens_per_image"] == 2_048
    assert checks["dk_alpha"]["image_tokens_per_image"] == 1_600
    assert checks["dk_delta"]["never_switches_to_hosted"] is True
    assert all(item["no_current_input_truncation"] for item in checks.values())
    assert "does not measure model answer quality" in report["warning"]
    delta_cases = report["models"]["dk_delta"]["cases"]
    assert delta_cases
    assert all(
        item["context_status"] in {"fits", "rejected_input_too_large"}
        and item["current_user_input_modified"] is False
        for item in delta_cases
    )


async def test_mocked_evaluation_exercises_provider_parsing_only() -> None:
    report = await run_mocked_evaluation()
    assert report["mode"] == "mocked"
    assert "never measures" in report["warning"]
    by_id = {item["identity"]: item for item in report["models"]}
    for identity in ("dk_alpha", "dk_beta", "dk_gamma"):
        assert by_id[identity]["status"] == "mock_transport_ok"
        assert by_id[identity]["text"] == "mock answer"
        assert by_id[identity]["finish_reason"] == "stop"
    assert by_id["dk_delta"]["status"] == "not_executed_browser_local"


async def test_live_evaluation_requires_explicit_confirmation() -> None:
    with pytest.raises(AppError) as error:
        await run_live_evaluation(confirm_live=False)
    assert error.value.code == "live_confirmation_required"
    assert "charges" in error.value.message


class LiveFakeProvider(ChatProvider):
    name = "gemini"

    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        yield "Canberra"

    async def stream_chat(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None = None,
        *,
        profile=None,
        on_finish=None,
    ) -> AsyncIterator[str]:
        yield "Canberra"
        if on_finish:
            on_finish("stop")

    async def health_check(self) -> bool:
        return True


async def test_live_evaluation_selection_metadata_and_secret_redaction(monkeypatch) -> None:
    cases = load_cases()[:2]
    fake = LiveFakeProvider()

    def configured(identity_id: str, settings):
        if identity_id != "dk_alpha":
            return None
        return fake, "gemini-3.8-flash", "gemini", 1_048_576, 65_536

    monkeypatch.setattr(chat_evaluation, "_configured_provider", configured)
    report = await run_live_evaluation(
        models=["dk_alpha", "dk_delta"],
        cases=cases,
        confirm_live=True,
    )
    assert report["mode"] == "live"
    assert report["request_metadata"]["input_prompts_stored"] is False
    serialized = str(report)
    assert "test-gemini-key" not in serialized
    assert "What is the capital city" not in serialized
    alpha = report["models"]["dk_alpha"]
    assert alpha["status"] == "executed"
    assert alpha["cases"][0]["verification"]["passed"] is True
    assert alpha["cases"][0]["finish_reason"] == "stop"
    delta = report["models"]["dk_delta"]
    assert delta["status"] == "skipped_unavailable"
    assert "browser-local" in delta["reason"]


async def test_live_evaluation_skips_unconfigured_providers_without_calling(monkeypatch) -> None:
    monkeypatch.setattr(chat_evaluation, "_configured_provider", lambda *_: None)
    report = await run_live_evaluation(
        models=["dk_beta"], cases=load_cases()[:1], confirm_live=True
    )
    assert report["models"]["dk_beta"]["status"] == "skipped_unavailable"
