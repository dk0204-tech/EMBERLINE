"""Normalized runtime request, response and event contracts.

The contracts are intentionally small and provider-neutral. Provider adapters
keep their own request formats; the runtime only carries validated modalities,
resolved identities and safe diagnostics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

ContentPartType = Literal[
    "text",
    "image",
    "document",
    "audio",
    "audio_transcript",
    "document_context",
]


class ErrorCategory(str, Enum):
    AUTHENTICATION = "authentication"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    CAPABILITY_MISMATCH = "capability_mismatch"
    INVALID_REQUEST = "invalid_request"
    CONTENT_FILTERED = "content_filtered"
    INVALID_PROVIDER_RESPONSE = "invalid_provider_response"
    CANCELLED = "cancelled"
    INTERNAL = "internal"


_CODE_CATEGORIES: dict[str, ErrorCategory] = {
    "provider_auth_failed": ErrorCategory.AUTHENTICATION,
    "invalid_token": ErrorCategory.AUTHENTICATION,
    "auth_required": ErrorCategory.AUTHENTICATION,
    "provider_rate_limited": ErrorCategory.RATE_LIMIT,
    "rate_limited": ErrorCategory.RATE_LIMIT,
    "provider_timeout": ErrorCategory.TIMEOUT,
    "provider_unavailable": ErrorCategory.PROVIDER_UNAVAILABLE,
    "model_not_multimodal": ErrorCategory.CAPABILITY_MISMATCH,
    "model_not_available": ErrorCategory.CAPABILITY_MISMATCH,
    "model_local_only": ErrorCategory.CAPABILITY_MISMATCH,
    "audio_model_unavailable": ErrorCategory.CAPABILITY_MISMATCH,
    "unsupported_input_modality": ErrorCategory.CAPABILITY_MISMATCH,
    "unsupported_output_modality": ErrorCategory.CAPABILITY_MISMATCH,
    "unsupported_document_context": ErrorCategory.CAPABILITY_MISMATCH,
    "content_filtered": ErrorCategory.CONTENT_FILTERED,
    "empty_response": ErrorCategory.INVALID_PROVIDER_RESPONSE,
    "provider_error": ErrorCategory.INVALID_PROVIDER_RESPONSE,
    "invalid_attachment": ErrorCategory.INVALID_REQUEST,
    "invalid_request": ErrorCategory.INVALID_REQUEST,
    "content_too_large": ErrorCategory.INVALID_REQUEST,
    "validation_error": ErrorCategory.INVALID_REQUEST,
    "cancelled": ErrorCategory.CANCELLED,
    "client_disconnected": ErrorCategory.CANCELLED,
    "web_search_not_configured": ErrorCategory.PROVIDER_UNAVAILABLE,
    "web_search_auth_failed": ErrorCategory.AUTHENTICATION,
    "web_search_rate_limited": ErrorCategory.RATE_LIMIT,
    "web_search_quota_exhausted": ErrorCategory.RATE_LIMIT,
    "web_search_timeout": ErrorCategory.TIMEOUT,
    "web_search_unavailable": ErrorCategory.PROVIDER_UNAVAILABLE,
    "web_search_invalid_response": ErrorCategory.INVALID_PROVIDER_RESPONSE,
    "web_search_url_blocked": ErrorCategory.INVALID_REQUEST,
}


def error_category_for(code: str) -> ErrorCategory:
    if code in _CODE_CATEGORIES:
        return _CODE_CATEGORIES[code]
    if code.startswith("image_"):
        return ErrorCategory.PROVIDER_UNAVAILABLE
    if "timeout" in code:
        return ErrorCategory.TIMEOUT
    if "auth" in code:
        return ErrorCategory.AUTHENTICATION
    if "unavailable" in code:
        return ErrorCategory.PROVIDER_UNAVAILABLE
    if "too_large" in code or "invalid" in code:
        return ErrorCategory.INVALID_REQUEST
    return ErrorCategory.INTERNAL


@dataclass(frozen=True)
class ContentPart:
    """A typed multimodal content part. Secrets never appear here."""

    type: ContentPartType
    text: str | None = None
    mime: str | None = None
    data: str | None = None
    document_id: str | None = None
    filename: str | None = None
    page: int | None = None

    def __post_init__(self) -> None:
        if self.type in ("text", "document_context", "audio_transcript"):
            if not isinstance(self.text, str) or not self.text.strip():
                raise ValueError(f"A {self.type} part needs non-empty text.")
        elif self.type == "image":
            if not self.mime or not self.mime.startswith("image/"):
                raise ValueError("An image part needs an image MIME type.")
            if not self.data:
                raise ValueError("An image part needs base64 data.")
        elif self.type == "document":
            if not self.document_id:
                raise ValueError("A document part needs a document id.")
        elif self.type == "audio":
            if not self.mime or not self.mime.startswith("audio/"):
                raise ValueError("An audio part needs an audio MIME type.")


@dataclass(frozen=True)
class RuntimeRequest:
    request_id: str
    model: str | None
    task: str = "general"
    messages: tuple[dict[str, object], ...] = field(default_factory=tuple)
    content_parts: tuple[ContentPart, ...] = field(default_factory=tuple)
    conversation_id: str | None = None
    attachments: tuple[str, ...] = field(default_factory=tuple)
    document_ids: tuple[str, ...] = field(default_factory=tuple)
    input_modalities: tuple[str, ...] = field(default_factory=tuple)
    output_modality: str = "text"
    generation: dict[str, object] = field(default_factory=dict)
    stream: bool = True
    user_id: str | None = None
    permissions: tuple[str, ...] = field(default_factory=tuple)
    constraints: dict[str, object] = field(default_factory=dict)
    allow_fallback: bool = False

    @property
    def has_images(self) -> bool:
        return any(part.type == "image" for part in self.content_parts) or any(
            isinstance(message.get("images"), list) and bool(message.get("images"))
            for message in self.messages
        )

    @property
    def has_documents(self) -> bool:
        return bool(self.document_ids) or any(
            part.type in ("document", "document_context") for part in self.content_parts
        )

    @property
    def has_audio(self) -> bool:
        return any(part.type in ("audio", "audio_transcript") for part in self.content_parts)


@dataclass(frozen=True)
class RuntimeDiagnostics:
    request_id: str = ""
    identity: str = ""
    provider: str = ""
    provider_model: str = ""
    task: str = "general"
    input_modalities: tuple[str, ...] = ()
    output_modality: str = "text"
    resolution_source: str = ""
    duration_ms: int | None = None
    token_usage: dict[str, int] | None = None
    provider_error_category: str | None = None
    retry_status: str = "none"
    cancellation_status: str = "none"
    plan: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "request_id": self.request_id,
            "identity": self.identity,
            "provider": self.provider,
            "provider_model": self.provider_model,
            "task": self.task,
            "input_modalities": list(self.input_modalities),
            "output_modality": self.output_modality,
            "resolution_source": self.resolution_source,
            "retry_status": self.retry_status,
            "cancellation_status": self.cancellation_status,
            "plan": list(self.plan),
        }
        if self.duration_ms is not None:
            payload["duration_ms"] = self.duration_ms
        if self.token_usage is not None:
            payload["token_usage"] = self.token_usage
        if self.provider_error_category:
            payload["provider_error_category"] = self.provider_error_category
        return payload


@dataclass(frozen=True)
class RuntimeResponse:
    """Normalized response metadata; actual bytes/text stay in the feature path."""

    diagnostics: RuntimeDiagnostics
    content: tuple[ContentPart, ...] = ()
    sources: tuple[dict[str, object], ...] = ()
    warnings: tuple[str, ...] = ()
    error_code: str | None = None
    error_message: str | None = None
    error_category: str | None = None
    status: str = "completed"

    def as_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "diagnostics": self.diagnostics.as_dict(),
            "content": [
                {
                    "type": part.type,
                    "text": part.text,
                    "mime": part.mime,
                    "document_id": part.document_id,
                    "filename": part.filename,
                    "page": part.page,
                }
                for part in self.content
            ],
            "sources": list(self.sources),
            "warnings": list(self.warnings),
            "error": (
                {
                    "code": self.error_code,
                    "message": self.error_message,
                    "category": self.error_category,
                }
                if self.error_code
                else None
            ),
        }
