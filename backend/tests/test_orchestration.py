"""Phase 7 orchestration tests — deterministic synthetic metadata only.

No inference provider is ever called. These tests pin the hard-filter and
scoring behaviours that the frontend mirrors: explicit task selection wins,
local-only excludes hosted, image tasks require vision, unknown context/pricing
stays unknown, and unverified tool calling is never advertised.
"""

from __future__ import annotations

from app.services.model_capability_profile import (
    ExecutionMode,
    ModelCapabilityProfile,
    VerificationState,
)
from app.services.recommendation_engine import (
    apply_explicit_task_selection,
    recommend_installed_local,
    recommend_model,
)
from app.services.task_classification import (
    ExplicitTaskSelection,
    TaskCategory,
    TaskProfile,
    TaskType,
    classify_task,
)


def task_profile(task_type: TaskType) -> TaskProfile:
    category = {
        TaskType.GENERAL_CONVERSATION: TaskCategory.GENERAL,
        TaskType.QUESTION_ANSWERING: TaskCategory.GENERAL,
        TaskType.CREATIVE_WRITING: TaskCategory.GENERAL,
        TaskType.EXPLANATION: TaskCategory.GENERAL,
        TaskType.CODE_GENERATION: TaskCategory.TECHNICAL,
        TaskType.CODE_DEBUGGING: TaskCategory.TECHNICAL,
        TaskType.CODE_EXPLANATION: TaskCategory.TECHNICAL,
        TaskType.SOFTWARE_ARCHITECTURE: TaskCategory.TECHNICAL,
        TaskType.TECHNICAL_DOCUMENTATION: TaskCategory.TECHNICAL,
        TaskType.MATHEMATICS: TaskCategory.REASONING,
        TaskType.LOGICAL_REASONING: TaskCategory.REASONING,
        TaskType.ANALYTICAL_PROBLEM_SOLVING: TaskCategory.REASONING,
        TaskType.MULTI_STEP_REASONING: TaskCategory.REASONING,
        TaskType.SUMMARISATION: TaskCategory.KNOWLEDGE,
        TaskType.LONG_DOCUMENT_ANALYSIS: TaskCategory.KNOWLEDGE,
        TaskType.INFORMATION_EXTRACTION: TaskCategory.KNOWLEDGE,
        TaskType.RESEARCH_ASSISTANCE: TaskCategory.KNOWLEDGE,
        TaskType.IMAGE_UNDERSTANDING: TaskCategory.MODAL,
        TaskType.IMAGE_GENERATION: TaskCategory.MODAL,
    }[task_type]
    return TaskProfile(category=category, types=(task_type,))


def _profile(
    model_id: str,
    *,
    provider: str = "test",
    execution_mode: ExecutionMode = ExecutionMode.CLOUD,
    verification: VerificationState = VerificationState.PROVIDER_VERIFIED,
    vision: bool = False,
    context: int | None = 128_000,
    supported: tuple[str, ...] = ("general-conversation",),
    cost: float | None = None,
) -> ModelCapabilityProfile:
    return ModelCapabilityProfile(
        public_model_id=model_id,
        provider=provider,
        execution_mode=execution_mode,
        supported_task_types=supported,
        vision_capable=vision,
        context_limit=context,
        verification_state=verification,
        cost_per_token=cost,
    )


def test_classification_is_keyword_best_effort_only():
    profile = classify_task("Write a Python function to sort a list")
    assert TaskType.CODE_GENERATION in profile.types
    assert classify_task("Hello, how are you?").category == TaskCategory.GENERAL


def test_explicit_task_selection_wins_over_classification():
    explicit = ExplicitTaskSelection(
        task_profile=task_profile(TaskType.IMAGE_UNDERSTANDING)
    )
    models = [
        _profile("text-model"),
        _profile("vision-model", vision=True),
    ]
    result = apply_explicit_task_selection(models, explicit)
    assert result.recommended_model is not None
    assert result.recommended_model.public_model_id == "vision-model"


def test_image_task_requires_vision_support():
    profile = task_profile(TaskType.IMAGE_UNDERSTANDING)
    models = [_profile("text-model"), _profile("vision-model", vision=True)]
    result = recommend_model(models, profile)
    assert result.recommended_model is not None
    assert result.recommended_model.public_model_id == "vision-model"
    assert all(
        alt.public_model_id != "text-model" for alt in result.alternative_models
    )


def test_local_only_excludes_hosted_models():
    profile = task_profile(TaskType.GENERAL_CONVERSATION)
    models = [
        _profile("cloud-a"),
        _profile(
            "local:qwen2.5-0.5b-instruct",
            provider="local",
            execution_mode=ExecutionMode.LOCAL,
            verification=VerificationState.DECLARED,
            context=32_000,
        ),
    ]
    result = recommend_model(
        models, profile, execution_preference="local-only", installed_local=True
    )
    assert result.recommended_model is not None
    assert result.recommended_model.public_model_id == "local:qwen2.5-0.5b-instruct"


def test_known_small_context_is_excluded_for_long_document_task():
    profile = task_profile(TaskType.LONG_DOCUMENT_ANALYSIS)
    models = [
        _profile("tiny-ctx", context=4_000),
        _profile("big-ctx", context=128_000),
    ]
    result = recommend_model(models, profile)
    assert result.recommended_model is not None
    assert result.recommended_model.public_model_id == "big-ctx"


def test_unknown_context_is_not_fabricated():
    profile = task_profile(TaskType.GENERAL_CONVERSATION)
    models = [_profile("unknown-ctx", context=None)]
    result = recommend_model(models, profile)
    assert result.recommended_model is not None
    assert any(
        "not declared" in item.lower() for item in result.limitations
    )


def test_tool_calling_is_never_advertised_without_support():
    profile = task_profile(TaskType.CODE_GENERATION)
    models = [_profile("no-tools", supported=("code-generation",))]
    result = recommend_model(models, profile)
    # CODE_GENERATION currently requires tool calling in the hard filter, so
    # an unsupported model yields no executable recommendation rather than an
    # advertised capability.
    assert result.recommended_model is None
    assert result.confidence == "none"


def test_provider_verified_beats_declared_at_equal_capability():
    profile = task_profile(TaskType.GENERAL_CONVERSATION)
    models = [
        _profile(
            "declared-a", verification=VerificationState.DECLARED
        ),
        _profile(
            "verified-a", verification=VerificationState.PROVIDER_VERIFIED
        ),
    ]
    result = recommend_model(models, profile)
    assert result.recommended_model is not None
    assert result.recommended_model.public_model_id == "verified-a"
    assert 0.0 <= result.suitability_score <= 1.0


def test_lowest_cost_never_treats_unknown_price_as_free():
    profile = task_profile(TaskType.GENERAL_CONVERSATION)

    class WithCost(ModelCapabilityProfile):
        free_tier = False

    unknown = _profile("unknown-price", cost=None)
    # Attach free_tier dynamically (profiles have no such field by design;
    # cost helpers use getattr).
    object.__setattr__(unknown, "free_tier", False)
    free = _profile("free-tier", cost=None)
    object.__setattr__(free, "free_tier", True)

    result = recommend_model(
        [unknown, free], profile, cost_preference="lowest"
    )
    assert result.recommended_model is not None
    assert result.recommended_model.public_model_id == "free-tier"


def test_recommend_installed_local_uses_installed_inventory_only():
    profile = task_profile(TaskType.GENERAL_CONVERSATION)
    installed = [
        _profile(
            "local:installed-model",
            provider="local",
            execution_mode=ExecutionMode.LOCAL,
            verification=VerificationState.DECLARED,
            context=32_000,
        )
    ]
    result = recommend_installed_local(installed, profile)
    assert result.recommended_model is not None
    assert result.recommended_model.public_model_id == "local:installed-model"


def test_empty_catalogue_returns_no_recommendation_not_an_error():
    profile = task_profile(TaskType.GENERAL_CONVERSATION)
    result = recommend_model([], profile)
    assert result.recommended_model is None
    assert result.alternative_models == []
    assert result.confidence == "none"
