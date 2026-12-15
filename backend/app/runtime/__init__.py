"""Unified multimodal execution runtime (Phase 10.1)."""

from app.runtime.contracts import (
    ContentPart,
    ContentPartType,
    ErrorCategory,
    RuntimeDiagnostics,
    RuntimeRequest,
    RuntimeResponse,
    error_category_for,
)
from app.runtime.capabilities import (
    ModelRuntimeCapabilities,
    required_modalities,
    validate_execution,
)

__all__ = [
    "ContentPart",
    "ContentPartType",
    "ErrorCategory",
    "ModelRuntimeCapabilities",
    "RuntimeDiagnostics",
    "RuntimeRequest",
    "RuntimeResponse",
    "error_category_for",
    "required_modalities",
    "validate_execution",
]
