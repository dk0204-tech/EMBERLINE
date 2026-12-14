"""Model capability profiles for the Emberline orchestration engine.

Structured profiles describing what each executable model can do,
with three evidence categories: PROVIDER VERIFIED, RUNTIME VERIFIED,
and DECLARED. Unknown stays unknown.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class VerificationState(Enum):
    """Three evidence categories for model capabilities."""
    PROVIDER_VERIFIED = "provider_verified"      # Directly supported by provider metadata
    RUNTIME_VERIFIED = "runtime_verified"        # Successfully tested in execution engine
    DECLARED = "declared"                        # Supplied by metadata, not independently verified


class ExecutionMode(Enum):
    """Where a model runs."""
    CLOUD = "cloud"
    HOSTED = "hosted"
    LOCAL = "local"


@dataclass
class ModelCapabilityProfile:
    """Structured capability profile for one executable model."""
    public_model_id: str
    provider: str
    execution_mode: ExecutionMode
    supported_task_types: tuple[str, ...] = field(default_factory=tuple)
    supported_input_types: tuple[str, ...] = field(default_factory=tuple)
    vision_capable: bool = False
    streaming_supported: bool = True
    context_limit: int | None = None
    max_output_tokens: int | None = None
    tool_function_calling: bool = False
    quantization: str | None = None  # e.g. "q4f16", "int8"
    runtime_backend: str | None = None  # e.g. "transformers.js", "onnxruntime-web"
    hardware_requirements: dict[str, Any] | None = field(default_factory=dict)
    verification_state: VerificationState = VerificationState.DECLARED
    known_restrictions: tuple[str, ...] = field(default_factory=tuple)
    hosted_model_id: str | None = None  # For hosted mappings
    cost_per_token: float | None = None  # When pricing metadata exists
    last_cost_refresh: float | None = None  # When pricing was last updated


@dataclass
class ModelSuitability:
    """Result of scoring a model for a task."""
    model_id: str
    score: float  # 0.0 to 1.0, heuristic recommendation only
    execution_mode: ExecutionMode
    verification_state: VerificationState
    reasons: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    confidence: str = "low"  # low, medium, high — evidence level