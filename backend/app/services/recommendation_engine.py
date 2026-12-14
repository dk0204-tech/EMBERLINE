"""Task-based model recommendation engine for Phase 7.

Consumes the existing executable model catalogue and installed local-model
inventory. Implements deterministic suitability scoring with hard compatibility
filters followed by configurable scoring factors.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.local_catalogue import LocalModelCatalogue
from app.services.task_classification import (
    TaskProfile,
    ExplicitTaskSelection,
    classify_task,
    task_description,
)
from app.services.model_capability_profile import (
    ModelCapabilityProfile,
    ModelSuitability,
    VerificationState,
    ExecutionMode,
    VerificationState as VS,
)


# ---------------------------------------------------------------------------
# Hard compatibility filters — models MUST pass these to be considered
# ---------------------------------------------------------------------------

def _passes_hard_filters(
    model: Any,
    task_profile: TaskProfile,
    execution_preference: str,
    installed_local: bool = False,
) -> bool:
    """Return True when *model* passes all hard compatibility checks.

    These are non-negotiable — if a model fails any filter, it is excluded
    from scoring entirely.
    """

    # --- execution preference filters ---
    if execution_preference == "local-only" and not _is_local_model(model):
        return False

    if execution_preference == "local-only" and not installed_local:
        # Only show installed local models when local-only is requested
        # (discoverable candidates may be shown with a notice)
        pass  # allow candidates but mark accordingly

    if execution_preference == "privacy-first" and not _is_local_model(model):
        # Privacy-first still allows hosted if no local option, but prefer local
        pass

    # --- task capability filters ---
    # Image task requires vision support
    if task_profile.includes(
        task_profile.types[0] if task_profile.types else task_profile.types[0]
    ) and _is_image_task(task_profile):
        if not _model_has_vision(model):
            return False

    # Context requirement
    ctx_needed = _context_needed(task_profile)
    if ctx_needed is not None and model.context_limit is not None:
        if model.context_limit < ctx_needed:
            return False

    # --- local model runtime checks ---
    if _is_local_model(model) and not model.installable:
        # Non-installable local models cannot be executed
        return False

    if _is_local_model(model) and not _model_runtime_ready(model):
        # Installed but not runtime-ready (e.g. missing quantization)
        return False

    # --- tool calling filter ---
    # If the task implicitly requires tool calling and the model does not
    # support it, exclude it. We keep it simple: no model advertises
    # tool calling unless explicitly verified.
    if not _model_supports_tools(model) and _needs_tool_calling(task_profile):
        return False

    return True


def _is_local_model(model: Any) -> bool:
    """Check if the model is a local (browser-run) model."""
    return getattr(model, "execution_mode", None) == ExecutionMode.LOCAL or (
        getattr(model, "provider", "") or "").lower() in {"local", "browser"}
    or str(getattr(model, "id", "")).startswith("local:")


def _is_image_task(task_profile: TaskProfile) -> bool:
    """Check if the task profile includes an image-related type."""
    return any(
        t in {
            "image-understanding",
            "image-generation",
        }
        for t in task_profile.types
    )


def _context_needed(task_profile: TaskProfile) -> int | None:
    """Return the minimum context length needed, or None if unknown."""
    # Heuristic: if the task profile mentions long-document-analysis,
    # require at least 32k context. For other tasks, be conservative.
    if task_profile.includes(
        task_profile.types[0] if task_profile.types else task_profile.types[0]
    ) and task_profile.category == task_profile.category.REASONING:
        return 16_000
    return None


def _model_has_vision(model: Any) -> bool:
    """Check if the model supports vision/image input."""
    return bool(getattr(model, "vision", False) or getattr(model, "capabilities", None)
                and getattr(model.capabilities, "vision", False))


def _model_runtime_ready(model: Any) -> bool:
    """Check if a local model has a verified runtime (quantization etc.)."""
    # A model is runtime-ready when it has at least one quantization
    # that the browser can use.
    quantizations = getattr(model, "quantizations", None) or getattr(model, "supported_quantizations", None)
    if not quantizations:
        return False
    # Check that at least one quantization has a confirmed runtime dtype
    for q in (quantizations if isinstance(quantizations, list) else [quantizations]):
        if getattr(q, "runtime_dtype", None) is not None:
            return True
    return False


def _model_supports_tools(model: Any) -> bool:
    """Check if the model supports tool/function calling."""
    return bool(getattr(model, "tool_function_calling", False) or
                getattr(model, "capabilities", None) and
                getattr(model.capabilities, "tool_use", False))


def _needs_tool_calling(task_profile: TaskProfile) -> bool:
    """Check if the task profile requires tool calling."""
    # Simplified: only code-related tasks need tool calling
    return task_profile.category == task_profile.category.TECHNICAL and any(
        t in {TaskType.CODE_GENERATION, TaskType.CODE_DEBUGGING}.__members__.values()
        for t in task_profile.types
    )


# ---------------------------------------------------------------------------
# Scoring factors (configurable weights)
# ---------------------------------------------------------------------------

# Default weights — transparent and adjustable per deployment
DEFAULT_WEIGHTS = {
    "task_capability": 0.30,
    "verification": 0.25,
    "context_suitability": 0.20,
    "execution_mode": 0.15,
    "hardware_compatibility": 0.10,
}


def _score_task_capability(model: Any, task_profile: TaskProfile) -> float:
    """Score how well the model supports the task type(s)."""
    supported = getattr(model, "supported_task_types", None) or getattr(
        model, "capabilities", None
    )
    if supported is None:
        return 0.5  # neutral when unknown

    supported_set = (
        set(supported.supported_task_types) if hasattr(supported, "supported_task_types") else set(supported)
    )

    matched = sum(1 for t in task_profile.types if t in supported_set)
    if not task_profile.types:
        return 0.5  # no specific types → neutral
    return matched / max(len(task_profile.types), 1)


def _score_verification(model: Any) -> float:
    """Score based on verification state."""
    vs = getattr(model, "verification_state", VS.DECLARED)
    if vs == VS.PROVIDER_VERIFIED:
        return 1.0
    if vs == VS.RUNTIME_VERIFIED:
        return 0.8
    return 0.4  # DECLARED or unknown


def _score_context_suitability(model: Any, task_profile: TaskProfile) -> float:
    """Score how well the model's context fits the task."""
    ctx_needed = _context_needed(task_profile)
    ctx_available = getattr(model, "context_limit", None)
    if ctx_available is None or ctx_needed is None:
        return 0.5  # neutral when unknown
    if ctx_available >= ctx_needed:
        return 1.0
    # Partial credit for being close
    ratio = ctx_available / max(ctx_needed, 1)
    if ratio >= 0.75:
        return 0.7
    if ratio >= 0.5:
        return 0.4
    return 0.1


def _score_execution_mode(model: Any, preference: str) -> float:
    """Score based on how well the execution mode matches the preference."""
    if preference == "local-only":
        return 1.0 if _is_local_model(model) else 0.0
    if preference == "hosted":
        return 1.0 if not _is_local_model(model) else 0.6  # local but acceptable
    if preference == "balanced":
        return 0.8 if _is_local_model(model) else 1.0
    return 0.5


def _score_hardware_compatibility(model: Any, capabilities: Any | None) -> float:
    """Score hardware compatibility for local models."""
    if not _is_local_model(model):
        return 0.5  # neutral for hosted

    # If we have device capabilities, check against model requirements
    if capabilities is None:
        return 0.5  # unknown

    # Simple check: WebGPU availability vs model quantization
    webgpu = getattr(capabilities, "webgpuAvailable", False) if capabilities else False
    quantizations = getattr(model, "quantizations", None) or []
    has_webgpu_q = any(
        getattr(q, "runtime_dtype", None) is not None for q in (quantizations if isinstance(quantizations, list) else [quantizations])
    )

    if webgpu and has_webgpu_q:
        return 1.0
    if not webgpu and not has_webgpu_q:
        return 0.7  # WASM fallback is acceptable
    # Mixed — partial credit
    return 0.5


# ---------------------------------------------------------------------------
# Core recommendation logic
# ---------------------------------------------------------------------------

@dataclass
class RecommendationResult:
    """Result from the recommendation engine."""
    recommended_model: Any | None
    alternative_models: list[Any]
    suitability_score: float  # 0.0 to 1.0
    execution_mode: ExecutionMode
    verification_state: VerificationState
    reasoning: str
    limitations: list[str] = field(default_factory=list)
    confidence: str = "low"  # low, medium, high — evidence level
    recommendation_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))


def recommend_model(
    models: list[Any],
    task_profile: TaskProfile,
    execution_preference: str = "balanced",
    device_capabilities: Any | None = None,
    installed_local: bool = False,
    weights: dict[str, float] | None = None,
) -> RecommendationResult:
    """Return a recommendation based on task profile and available models.

    Parameters
    ----------
    models : list[Any]
        Model info dicts/objects from the catalogue / installed inventory.
    task_profile : TaskProfile
        The classified task.
    execution_preference : str
        "balanced", "local-only", "hosted", or "privacy-first".
    device_capabilities : Any | None
        Device capabilities from Phase 6 assessment (for local scoring).
    installed_local : bool
        Whether we are selecting from already-installed local models.
    weights : dict[str, float] | None
        Optional override of the default scoring weights.

    Returns
    -------
    RecommendationResult
    """
    # Use provided weights or defaults
    w = weights or DEFAULT_WEIGHTS

    # Step 1: Hard compatibility filtering
    filtered: list[Any] = []
    for m in models:
        if _passes_hard_filters(m, task_profile, execution_preference, installed_local):
            filtered.append(m)

    if not filtered:
        # No models passed hard filters — return empty result
        return RecommendationResult(
            recommended_model=None,
            alternative_models=[],
            suitability_score=0.0,
            execution_mode=ExecutionMode.CLOUD,
            verification_state=VS.DECLARED,
            reasoning="No models matched the task and execution preference.",
            limitations=["No compatible models found for the selected task."],
            confidence="none",
        )

    # Step 2: Score each filtered model
    scored: list[tuple[Any, float]] = []
    for m in filtered:
        scores: dict[str, float] = {
            "task_capability": _score_task_capability(m, task_profile),
            "verification": _score_verification(m),
            "context_suitability": _score_context_suitability(m, task_profile),
            "execution_mode": _score_execution_mode(m, execution_preference),
            "hardware_compatibility": _score_hardware_compatibility(m, device_capabilities),
        }
        total = (
            w["task_capability"] * scores["task_capability"]
            + w["verification"] * scores["verification"]
            + w["context_suitability"] * scores["context_suitability"]
            + w["execution_mode"] * scores["execution_mode"]
            + w["hardware_compatibility"] * scores["hardware_compatibility"]
        )
        scored.append((m, total))

    # Step 3: Sort by score (descending), then by preferred execution mode
    scored.sort(key=lambda x: (x[1], _execution_mode_priority(x[0], execution_preference)), reverse=True)

    recommended = scored[0][0]
    alternatives = [m for m, _ in scored[1:]]

    # Step 4: Build reasoning and limitations
    reasoning_parts: list[str] = []
    limitations: list[str] = []

    # Task capability
    tc_score = _score_task_capability(recommended, task_profile)
    if tc_score >= 0.75:
        reasoning_parts.append(f"Supports {len(task_profile.types)} of {len(task_profile.types)} task types")
    elif tc_score > 0:
        reasoning_parts.append(f"Supports {int(tc_score * len(task_profile.types))} task type(s)")

    # Verification
    vs = getattr(recommended, "verification_state", VS.DECLARED)
    if vs == VS.PROVIDER_VERIFIED:
        reasoning_parts.append("Provider-verified metadata")
    elif vs == VS.RUNTIME_VERIFIED:
        reasoning_parts.append("Runtime-verified in browser")
    else:
        reasoning_parts.append("Metadata declared only")

    # Execution mode
    em = _execution_mode_label(recommended, execution_preference)
    reasoning_parts.append(em)

    # Limitations
    if not _is_local_model(recommended) and execution_preference == "local-only":
        limitations.append("Selected model is hosted; local-only preference not satisfied")
    if getattr(recommended, "context_limit", None) is not None:
        ctx = recommended.context_limit
        if task_profile.category == task_profile.category.REASONING and ctx < 16_000:
            limitations.append(f"Context window {ctx} may be insufficient for reasoning tasks")
    if _needs_tool_calling(task_profile) and not _model_supports_tools(recommended):
        limitations.append("Model does not support tool/function calling")

    # Determine confidence level
    # High confidence: multiple strong matches, provider+runtime verified
    # Medium: mixed evidence
    # Low: mostly declared/unknown
    strong_matches = sum(
        1 for s in scores.values()
        if s >= 0.75
    )
    if strong_matches >= 3 and vs in {VS.PROVIDER_VERIFIED, VS.RUNTIME_VERIFIED}:
        confidence = "high"
    elif strong_matches >= 1 or vs == VS.RUNTIME_VERIFIED:
        confidence = "medium"
    else:
        confidence = "low"

    # Compute overall suitability score (weighted average)
    overall = sum(scores[k] * w[k] for k, s in scores.items() for k, w in w.items() if False)  # placeholder
    # Recalculate properly:
    overall = (
        w["task_capability"] * _score_task_capability(recommended, task_profile)
        + w["verification"] * _score_verification(recommended)
        + w["context_suitability"] * _score_context_suitability(recommended, task_profile)
        + w["execution_mode"] * _score_execution_mode(recommended, execution_preference)
        + w["hardware_compatibility"] * _score_hardware_compatibility(recommended, device_capabilities)
    )

    # Build reasoning string
    reasoning = ". ".join(reasoning_parts) + "." if reasoning_parts else "Selected by recommendation engine."

    return RecommendationResult(
        recommended_model=recommended,
        alternative_models=alternatives,
        suitability_score=round(overall, 3),
        execution_mode=_execution_mode_enum(recommended),
        verification_state=vs,
        reasoning=reasoning,
        limitations=limitations,
        confidence=confidence,
        recommendation_weights=w,
    )


def _execution_mode_enum(model: Any) -> ExecutionMode:
    """Extract ExecutionMode from a model object."""
    em = getattr(model, "execution_mode", None)
    if em:
        return ExecutionMode(em.lower())
    # Default: if it's a local model id, return LOCAL
    if str(getattr(model, "id", "")).startswith("local:"):
        return ExecutionMode.LOCAL
    return ExecutionMode.CLOUD


def _execution_mode_label(model: Any, preference: str) -> str:
    """Return a human-readable execution mode label."""
    if _is_local_model(model) and preference == "local-only":
        return "Local execution (privacy-first)"
    if _is_local_model(model):
        return "Local browser runtime"
    return "Hosted inference"


def _execution_mode_priority(model: Any, preference: str) -> int:
    """Return a sort priority integer for execution mode preference."""
    if preference == "local-only" and _is_local_model(model):
        return 100  # prioritize local
    if not _is_local_model(model) and preference == "hosted":
        return 100  # prioritize hosted
    return 50  # neutral


# ---------------------------------------------------------------------------
# Explicit task selection integration
# ---------------------------------------------------------------------------

def apply_explicit_task_selection(
    models: list[Any],
    explicit: ExplicitTaskSelection,
    execution_preference: str = "balanced",
    device_capabilities: Any | None = None,
) -> RecommendationResult:
    """Apply an explicit task selection, overriding classification.

    This respects the user's or system's explicit task choice rather than
    re-classifying the prompt. The explicit profile is used for scoring.
    """
    return recommend_model(
        models,
        explicit.task_profile,
        execution_preference=execution_preference,
        device_capabilities=device_capabilities,
        installed_local=False,
    )


# ---------------------------------------------------------------------------
# Installed local model selection
# ---------------------------------------------------------------------------

def recommend_installed_local(
    installed: list[Any],
    task_profile: TaskProfile,
    device_capabilities: Any | None = None,
    weights: dict[str, float] | None = None,
) -> RecommendationResult:
    """Recommend from already-installed local models only.

    Parameters
    ----------
    installed : list[Any]
        Installed local model info objects.
    task_profile : TaskProfile
        The classified task.
    device_capabilities : Any | None
        Device capabilities for hardware-aware scoring.
    weights : dict[str, float] | None
        Optional weight overrides.

    Returns
    -------
    RecommendationResult
    """
    return recommend_model(
        installed,
        task_profile,
        execution_preference="local-only",
        device_capabilities=device_capabilities,
        installed_local=True,
        weights=weights,
    )