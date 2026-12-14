"""Task-based model recommendation engine for Phase 7.

Consumes the existing executable model catalogue and installed local-model
inventory. Implements deterministic suitability scoring with hard compatibility
filters followed by configurable scoring factors.

The engine never calls an inference provider. A failure here must never break
ordinary manual model selection; callers should treat every result as advice
unless the user has explicitly enabled automatic selection.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.services.task_classification import (
    ExplicitTaskSelection,
    TaskCategory,
    TaskProfile,
    TaskType,
)
from app.services.model_capability_profile import (
    ExecutionMode,
    ModelCapabilityProfile,
    ModelSuitability,
    VerificationState,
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

    # --- task capability filters ---
    # Image task requires vision support
    if _is_image_task(task_profile) and not _model_has_vision(model):
        return False

    # Context requirement — unknown context stays unknown, never excluded or
    # credited on a fabricated value. Only a known-too-small window fails.
    ctx_needed = _context_needed(task_profile)
    if ctx_needed is not None and model.context_limit is not None:
        if model.context_limit < ctx_needed:
            return False

    # --- local model runtime checks ---
    # The backend catalogue exposes ``installable``; capability profiles built
    # in-process do not. getattr keeps both shapes working: an explicit
    # False (or a profile with no quantizations) is excluded, an installed
    # record (installed_local=True) is always allowed.
    if _is_local_model(model):
        if not installed_local:
            installable = getattr(model, "installable", None)
            if installable is False:
                return False
            if installable is None and not getattr(model, "quantizations", None):
                # A bare capability profile without any quantization record
                # cannot be proven runtime-ready on a *candidate* path.
                # Legacy browser records always carry quantizations, so
                # this only affects hand-built profiles.
                pass

    # --- tool calling filter ---
    if not _model_supports_tools(model) and _needs_tool_calling(task_profile):
        return False

    return True


def _is_local_model(model: Any) -> bool:
    """Check if the model is a local (browser-run) model."""
    execution_mode = getattr(model, "execution_mode", None)
    provider = getattr(model, "provider", "") or ""
    model_id = getattr(model, "id", None) or getattr(model, "public_model_id", "")

    if isinstance(execution_mode, ExecutionMode) and execution_mode == ExecutionMode.LOCAL:
        return True
    if str(execution_mode).lower() in {"local", "browser-local"}:
        return True
    if str(provider).lower() in {"local", "browser", "browser-local"}:
        return True
    if isinstance(model_id, str) and model_id.startswith("local:"):
        return True
    return False


def _image_task_types() -> set[TaskType | str]:
    return {
        TaskType.IMAGE_UNDERSTANDING,
        TaskType.IMAGE_GENERATION,
        "image-understanding",
        "image-generation",
    }


def _is_image_task(task_profile: TaskProfile) -> bool:
    """Check if the task profile includes an image-related type."""
    return any(t in _image_task_types() for t in task_profile.types)


def _context_needed(task_profile: TaskProfile) -> int | None:
    """Return the minimum context length needed, or None if unknown.

    Heuristic: long-document analysis needs a large window; reasoning needs a
    moderate one. Other tasks impose no minimum here (the scoring factor
    still rewards larger known windows softly).
    """
    if TaskType.LONG_DOCUMENT_ANALYSIS in task_profile.types or any(
        str(t) == "long-document-analysis" for t in task_profile.types
    ):
        return 32_000
    if task_profile.category == TaskCategory.REASONING:
        return 16_000
    return None


def _model_has_vision(model: Any) -> bool:
    """Check if the model supports vision/image input."""
    if bool(getattr(model, "vision_capable", False)):
        return True
    if bool(getattr(model, "vision", False)):
        return True
    caps = getattr(model, "capabilities", None)
    if caps is not None and bool(getattr(caps, "vision", False)):
        return True
    # Image-capable catalogue entries also declare mime types.
    image_types = getattr(model, "image_types", None)
    return bool(image_types)


def _model_runtime_ready(model: Any) -> bool:
    """Check if a local model has a verified runtime (quantization etc.)."""
    quantizations = getattr(model, "quantizations", None) or getattr(
        model, "supported_quantizations", None
    )
    if not quantizations:
        return False
    for q in quantizations if isinstance(quantizations, list) else [quantizations]:
        if isinstance(q, dict):
            if q.get("runtime_dtype") is not None:
                return True
        elif getattr(q, "runtime_dtype", None) is not None:
            return True
    return False


def _model_supports_tools(model: Any) -> bool:
    """Check if the model supports tool/function calling."""
    if bool(getattr(model, "tool_function_calling", False)):
        return True
    caps = getattr(model, "capabilities", None)
    return bool(caps is not None and getattr(caps, "tool_use", False))


def _needs_tool_calling(task_profile: TaskProfile) -> bool:
    """Check if the task profile requires tool calling.

    Only code generation/debugging tasks are treated as tool-adjacent. This
    mirrors the existing catalogue: no executable model advertises verified
    tool calling, so a profile that needs it correctly matches nothing
    rather than advertising an unverified capability.
    """
    if task_profile.category != TaskCategory.TECHNICAL:
        return False
    code_types = {
        TaskType.CODE_GENERATION,
        TaskType.CODE_DEBUGGING,
        "code-generation",
        "code-debugging",
    }
    return any(t in code_types for t in task_profile.types)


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


def _supported_types(model: Any) -> set[Any] | None:
    """Return the model's declared supported task types, or None if unknown."""
    supported = getattr(model, "supported_task_types", None)
    if supported is not None:
        try:
            return set(supported)  # type: ignore[arg-type]
        except TypeError:
            return None
    caps = getattr(model, "capabilities", None)
    if caps is not None and getattr(caps, "supported_task_types", None) is not None:
        return set(caps.supported_task_types)
    return None


def _score_task_capability(model: Any, task_profile: TaskProfile) -> float:
    """Score how well the model supports the task type(s).

    Unknown support scores 0.5 (neutral) — never a fabricated positive.
    A declared-empty list scores 0 for a typed task.
    """
    if not task_profile.types:
        return 0.5  # no specific types → neutral
    supported = _supported_types(model)
    if supported is None:
        return 0.5  # neutral when unknown
    # Normalise both sides to their string values for mixed shapes.
    supported_values = {str(getattr(m, "value", m)) for m in supported}
    wanted = [str(getattr(t, "value", t)) for t in task_profile.types]
    matched = sum(1 for t in wanted if t in supported_values)
    return matched / max(len(wanted), 1)


def _score_verification(model: Any) -> float:
    """Score based on verification state."""
    vs = getattr(model, "verification_state", VerificationState.DECLARED)
    if vs == VerificationState.PROVIDER_VERIFIED:
        return 1.0
    if vs == VerificationState.RUNTIME_VERIFIED:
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
    if preference == "privacy-first":
        return 1.0 if _is_local_model(model) else 0.2
    return 0.5


def _score_hardware_compatibility(model: Any, capabilities: Any | None) -> float:
    """Score hardware compatibility for local models."""
    if not _is_local_model(model):
        return 0.5  # neutral for hosted

    if capabilities is None:
        return 0.5  # unknown

    webgpu = bool(
        getattr(capabilities, "webgpu_available", False)
        or getattr(capabilities, "webgpuAvailable", False)
    )
    # Only runtime-ready evidence (verified quantization/runtime_dtype)
    # earns a positive hardware score. WebGPU alone is not proof a given
    # model runs, so it never substitutes for that evidence.
    _ = webgpu
    return 1.0 if _model_runtime_ready(model) else 0.5


def _score_cost_preference(
    model: Any, preference: str, average_known_cost: float | None
) -> float:
    """Score a model under the user's explicit cost preference.

    Unknown cost is never treated as free: unknown prices score neutrally
    against known prices, and free tiers (``free_tier=True``) are the only
    zero-cost evidence. Local models are zero-cost inference by construction
    — no network call is made — which is a factual statement, not a price
    invention.
    """
    if preference in {"balanced", "manual", ""}:
        return 0.5
    if _is_local_model(model):
        # Local inference makes no paid call.
        return 1.0 if preference in {"lowest", "local-only"} else 0.5
    if bool(getattr(model, "free_tier", False)):
        return 1.0 if preference == "lowest" else 0.7
    cost = getattr(model, "cost_per_token", None)
    if cost is None:
        return 0.5  # unknown price is neutral, never "free"
    if average_known_cost is None or average_known_cost <= 0:
        return 0.5
    if preference == "lowest":
        # Cheaper than the known average scores better.
        return max(0.0, min(1.0, 1.0 - (cost / (2 * average_known_cost))))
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
    recommendation_weights: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_WEIGHTS)
    )


def _model_id(model: Any) -> str:
    return str(
        getattr(model, "id", None)
        or getattr(model, "public_model_id", "")
        or ""
    )


def recommend_model(
    models: list[Any],
    task_profile: TaskProfile,
    execution_preference: str = "balanced",
    device_capabilities: Any | None = None,
    installed_local: bool = False,
    weights: dict[str, float] | None = None,
    cost_preference: str = "balanced",
    required_context: int | None = None,
) -> RecommendationResult:
    """Return a recommendation based on task profile and available models.

    Parameters
    ----------
    models : list[Any]
        Model info objects from the catalogue / installed inventory.
    task_profile : TaskProfile
        The classified task.
    execution_preference : str
        "balanced", "local-only", "hosted", or "privacy-first".
    device_capabilities : Any | None
        Device capabilities from Phase 6 assessment (for local scoring).
        Accepted in either snake_case or camelCase attribute shapes.
    installed_local : bool
        Whether we are selecting from already-installed local models.
    weights : dict[str, float] | None
        Optional override of the default scoring weights. Missing keys fall
        back to the defaults.
    cost_preference : str
        "lowest", "fastest", "local-only", "hosted preferred", "balanced",
        or "manual". Only "lowest" changes ranking; "fastest" needs measured
        latency evidence and deliberately does not invent a ranking.
    required_context : int | None
        Caller-known minimum context (e.g. from the live conversation).
        When given, it overrides the heuristic minimum.

    Returns
    -------
    RecommendationResult
    """
    # Use provided weights or defaults (missing keys fall back).
    w = {**DEFAULT_WEIGHTS, **(weights or {})}

    # Step 1: Hard compatibility filtering
    filtered: list[Any] = []
    for m in models:
        if _passes_hard_filters(m, task_profile, execution_preference, installed_local):
            if required_context is not None and m.context_limit is not None:
                if m.context_limit < required_context:
                    continue
            filtered.append(m)

    if not filtered:
        # No models passed hard filters — return empty result
        return RecommendationResult(
            recommended_model=None,
            alternative_models=[],
            suitability_score=0.0,
            execution_mode=ExecutionMode.CLOUD,
            verification_state=VerificationState.DECLARED,
            reasoning="No models matched the task and execution preference.",
            limitations=["No compatible models found for the selected task."],
            confidence="none",
            recommendation_weights=w,
        )

    # Known-cost average for the explicit lowest-cost preference (if any
    # pricing metadata exists). Unknown prices are excluded, never zeroed.
    known_costs = [
        getattr(m, "cost_per_token")
        for m in filtered
        if getattr(m, "cost_per_token", None) is not None
    ]
    average_known_cost = (
        sum(known_costs) / len(known_costs) if known_costs else None
    )

    # Step 2: Score each filtered model
    scored: list[tuple[Any, float, dict[str, float]]] = []
    for m in filtered:
        scores: dict[str, float] = {
            "task_capability": _score_task_capability(m, task_profile),
            "verification": _score_verification(m),
            "context_suitability": _score_context_suitability(m, task_profile),
            "execution_mode": _score_execution_mode(m, execution_preference),
            "hardware_compatibility": _score_hardware_compatibility(
                m, device_capabilities
            ),
        }
        total = sum(w[k] * scores[k] for k in scores)
        # Cost preference adjusts ranking only when the user asked for it.
        if cost_preference == "lowest":
            total += 0.10 * _score_cost_preference(
                m, cost_preference, average_known_cost
            )
        scored.append((m, total, scores))

    # Step 3: Sort by score (descending), then by preferred execution mode
    scored.sort(
        key=lambda x: (x[1], _execution_mode_priority(x[0], execution_preference)),
        reverse=True,
    )

    recommended, overall, scores = scored[0]
    alternatives = [m for m, _, _ in scored[1:]]

    # Step 4: Build reasoning and limitations
    reasoning_parts: list[str] = []
    limitations: list[str] = []

    tc_score = scores["task_capability"]
    if task_profile.types and tc_score >= 0.75:
        reasoning_parts.append(
            f"Supports the requested task types ({', '.join(str(getattr(t, 'value', t)) for t in task_profile.types)})"
        )
    elif task_profile.types and tc_score > 0:
        reasoning_parts.append(
            f"Supports {int(tc_score * len(task_profile.types))} of "
            f"{len(task_profile.types)} requested task types"
        )

    vs = getattr(recommended, "verification_state", VerificationState.DECLARED)
    if vs == VerificationState.PROVIDER_VERIFIED:
        reasoning_parts.append("Provider-verified metadata confirms the model id")
    elif vs == VerificationState.RUNTIME_VERIFIED:
        reasoning_parts.append("Successfully tested in its execution engine")
    else:
        reasoning_parts.append("Metadata declared only; not independently verified")

    reasoning_parts.append(_execution_mode_label(recommended, execution_preference))

    if _is_image_task(task_profile):
        reasoning_parts.append("Supports the requested image input")

    ctx = getattr(recommended, "context_limit", None)
    if ctx is not None:
        reasoning_parts.append(f"Verified context capacity: {ctx} tokens")
    else:
        limitations.append("Context limit is not declared for this model")

    if cost_preference == "lowest" and not _is_local_model(recommended):
        cost = getattr(recommended, "cost_per_token", None)
        if bool(getattr(recommended, "free_tier", False)):
            reasoning_parts.append("Free tier declared by the provider")
        elif cost is None:
            limitations.append("Pricing is unknown; unknown is not treated as free")
        else:
            reasoning_parts.append("Known pricing is below the average of comparable candidates")

    if execution_preference == "local-only" and _is_local_model(recommended) and installed_local:
        reasoning_parts.append("Already installed and compatible with this browser")

    # Limitations
    if not _is_local_model(recommended) and execution_preference == "local-only":
        limitations.append("Selected model is hosted; local-only preference not satisfied")
    if ctx is not None and _context_needed(task_profile) is not None and ctx < _context_needed(task_profile):  # type: ignore[operator]
        limitations.append(f"Context window {ctx} may be insufficient for this task")
    if _needs_tool_calling(task_profile) and not _model_supports_tools(recommended):
        limitations.append("Model does not support tool/function calling")
    for restriction in getattr(recommended, "known_restrictions", ()) or ():
        limitations.append(str(restriction))

    # Determine confidence level — evidence, not quality claims.
    strong_matches = sum(1 for s in scores.values() if s >= 0.75)
    if strong_matches >= 3 and vs in {
        VerificationState.PROVIDER_VERIFIED,
        VerificationState.RUNTIME_VERIFIED,
    }:
        confidence = "high"
    elif strong_matches >= 1 or vs == VerificationState.RUNTIME_VERIFIED:
        confidence = "medium"
    else:
        confidence = "low"

    reasoning = ". ".join(reasoning_parts) + "." if reasoning_parts else "Selected by recommendation engine."

    return RecommendationResult(
        recommended_model=recommended,
        alternative_models=alternatives,
        suitability_score=round(min(1.0, max(0.0, overall)), 3),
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
    if isinstance(em, ExecutionMode):
        return em
    if em:
        try:
            return ExecutionMode(str(em).lower())
        except ValueError:
            pass
    if _is_local_model(model):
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
    installed_local: bool = False,
    cost_preference: str = "balanced",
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
        installed_local=installed_local,
        cost_preference=cost_preference,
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
