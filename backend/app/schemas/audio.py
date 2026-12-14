from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SpeechSynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=60_000)
    model: str | None = Field(default=None, max_length=200)
    voice: str | None = Field(default=None, max_length=80)
    language: str | None = Field(default=None, max_length=16)
    output_format: Literal["wav", "mp3"] = "wav"
    style: str | None = Field(default=None, max_length=300)


class TranscriptSegmentResponse(BaseModel):
    text: str
    start_ms: int | None = None
    end_ms: int | None = None


class TranscriptionResponse(BaseModel):
    id: str | None = None
    persisted: bool = False
    text: str
    model: str
    provider: str
    language: str | None = None
    duration_ms: int | None = None
    segments: list[TranscriptSegmentResponse] = Field(default_factory=list)


class TranscriptionSummary(BaseModel):
    id: str
    text: str
    model: str
    provider: str
    language: str | None = None
    duration_ms: int | None = None
    size_bytes: int | None = None
    created_at: datetime


class TranscriptionListResponse(BaseModel):
    persistence_enabled: bool
    items: list[TranscriptionSummary] = Field(default_factory=list)
