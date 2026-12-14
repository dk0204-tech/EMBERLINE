"""Typed audio intelligence domain.

Audio is deliberately separate from ``ChatProvider`` and chat completions. A
provider advertises only the audio tasks and parameters its official API
documents. Nothing in this package routes audio through a text model.
"""

from app.audio.interfaces import (
    AudioModelInfo,
    AudioTask,
    SpeechRequest,
    SpeechResult,
    TranscriptionRequest,
    TranscriptionResult,
    TranscriptSegment,
    Voice,
)

__all__ = [
    "AudioModelInfo",
    "AudioTask",
    "SpeechRequest",
    "SpeechResult",
    "TranscriptionRequest",
    "TranscriptionResult",
    "TranscriptSegment",
    "Voice",
]
