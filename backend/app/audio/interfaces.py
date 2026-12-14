from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Literal


class AudioTask(str, Enum):
    TRANSCRIPTION = "transcription"
    SPEECH = "speech"


@dataclass(frozen=True)
class Voice:
    """A voice explicitly documented or returned by the provider."""

    id: str
    label: str
    language: str | None = None
    description: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "label": self.label,
            "language": self.language,
            "description": self.description,
        }


@dataclass(frozen=True)
class AudioInspection:
    """Validated container facts. No audio bytes are retained here."""

    format: str
    mime: str
    duration_ms: int
    sample_rate: int
    channels: int
    encoding: str
    size_bytes: int


@dataclass(frozen=True)
class TranscriptionRequest:
    data: bytes
    mime: str
    filename: str
    model: str
    language: str | None = None
    prompt: str | None = None
    keyterms: tuple[str, ...] = ()
    duration_ms: int | None = None


@dataclass(frozen=True)
class TranscriptSegment:
    text: str
    start_ms: int | None = None
    end_ms: int | None = None

    def as_dict(self) -> dict[str, object]:
        return {"text": self.text, "start_ms": self.start_ms, "end_ms": self.end_ms}


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    model: str
    provider: str
    language: str | None = None
    duration_ms: int | None = None
    segments: tuple[TranscriptSegment, ...] = ()
    request_id: str | None = None


@dataclass(frozen=True)
class SpeechRequest:
    text: str
    model: str
    voice: str | None = None
    language: str | None = None
    output_format: Literal["wav", "mp3"] = "wav"
    style: str | None = None


@dataclass(frozen=True)
class SpeechResult:
    data: bytes
    mime: str
    model: str
    provider: str
    duration_ms: int | None = None


@dataclass(frozen=True)
class AudioModelInfo:
    """One executable audio model. Availability is verified only by config.

    ``verification`` says which evidence backs the entry. It is never an
    accuracy or quality claim.
    """

    id: str
    label: str
    task: AudioTask
    provider: str
    remote_model: str
    execution_mode: str = "hosted"
    available: bool = False
    unavailable_reason: str | None = None
    formats: tuple[str, ...] = ()
    output_formats: tuple[str, ...] = ()
    max_upload_mb: int | None = None
    max_duration_seconds: float | None = None
    max_text_chars: int | None = None
    voices: tuple[Voice, ...] = ()
    languages: tuple[str, ...] = ()
    verification: str = "provider_documented"
    local_runtime: str | None = None
    restrictions: tuple[str, ...] = field(default_factory=tuple)
    pricing_note: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "label": self.label,
            "task": self.task.value,
            "provider": self.provider,
            "remote_model": self.remote_model,
            "execution_mode": self.execution_mode,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "formats": list(self.formats),
            "output_formats": list(self.output_formats),
            "max_upload_mb": self.max_upload_mb,
            "max_duration_seconds": self.max_duration_seconds,
            "max_text_chars": self.max_text_chars,
            "voices": [voice.as_dict() for voice in self.voices],
            "languages": list(self.languages),
            "verification": self.verification,
            "local_runtime": self.local_runtime,
            "restrictions": list(self.restrictions),
            "pricing_note": self.pricing_note,
        }


@dataclass(frozen=True)
class AudioRecommendation:
    model_id: str
    task: AudioTask
    score: float
    reasons: tuple[str, ...]
    limitations: tuple[str, ...]
    available: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "model_id": self.model_id,
            "task": self.task.value,
            "score": self.score,
            "reasons": list(self.reasons),
            "limitations": list(self.limitations),
            "available": self.available,
        }
