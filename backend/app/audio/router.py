"""Audio capability catalogue and explicit model resolution.

The router never chooses a different model than the one requested. A request
that names an unavailable model fails with ``audio_model_unavailable``. When no
model is named, only the operator-configured default is used.
"""

from __future__ import annotations

from app.audio.interfaces import (
    AudioModelInfo,
    AudioRecommendation,
    AudioTask,
    SpeechRequest,
    SpeechResult,
    TranscriptionRequest,
    TranscriptionResult,
    Voice,
)
from app.audio.providers.base import HostedAudioProvider
from app.audio.providers.gemini import GeminiAudioProvider
from app.audio.providers.groq import GroqAudioProvider
from app.audio.providers.huggingface import HuggingFaceAudioProvider
from app.audio.providers.xai import XAIAudioProvider
from app.audio.validation import SUPPORTED_FORMATS
from app.core.config import Settings
from app.core.errors import AppError


class AudioRouter:
    def __init__(
        self,
        settings: Settings,
        providers: list[HostedAudioProvider] | None = None,
    ) -> None:
        self.settings = settings
        self.providers = providers or [
            GroqAudioProvider(settings),
            XAIAudioProvider(settings),
            GeminiAudioProvider(settings),
            HuggingFaceAudioProvider(settings),
        ]

    def models(self, task: AudioTask | None = None) -> tuple[AudioModelInfo, ...]:
        entries: list[AudioModelInfo] = []
        for provider in self.providers:
            entries.extend(provider.models())
        if task is not None:
            entries = [entry for entry in entries if entry.task == task]
        return tuple(entries)

    def find(self, model_id: str) -> AudioModelInfo | None:
        return next((entry for entry in self.models() if entry.id == model_id), None)

    def _default_for(self, task: AudioTask) -> str:
        if task is AudioTask.TRANSCRIPTION:
            return self.settings.audio_default_transcription_model.strip()
        return self.settings.audio_default_speech_model.strip()

    def resolve(self, model_id: str | None, task: AudioTask) -> tuple[HostedAudioProvider, AudioModelInfo]:
        if not self.settings.audio_enabled:
            raise AppError("audio_disabled", "Audio features are disabled on this server.", 503)
        selected = (model_id or "").strip() or self._default_for(task)
        if not selected:
            raise AppError(
                "audio_model_required",
                "Choose an audio model. No default is configured on this server.",
                400,
            )
        info = self.find(selected)
        if info is None:
            raise AppError(
                "audio_model_unavailable",
                "That audio model is not in the executable audio catalogue.",
                400,
            )
        if info.task is not task:
            raise AppError(
                "audio_task_mismatch",
                "The selected model does not support this audio task.",
                400,
            )
        if not info.available:
            reason = info.unavailable_reason or "not_configured"
            raise AppError(
                "audio_model_unavailable",
                f"This audio model is unavailable ({reason}).",
                503,
            )
        provider = next((item for item in self.providers if item.name == info.provider), None)
        if provider is None:
            raise AppError(
                "audio_model_unavailable",
                "The provider for this audio model is not available.",
                503,
            )
        return provider, info

    async def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult:
        provider, info = self.resolve(request.model or None, AudioTask.TRANSCRIPTION)
        resolved = TranscriptionRequest(
            data=request.data,
            mime=request.mime,
            filename=request.filename,
            model=info.remote_model,
            language=request.language,
            prompt=request.prompt,
            keyterms=request.keyterms,
            duration_ms=request.duration_ms,
        )
        return await provider.transcribe(resolved)

    async def synthesize(self, request: SpeechRequest) -> SpeechResult:
        provider, info = self.resolve(request.model or None, AudioTask.SPEECH)
        resolved = SpeechRequest(
            text=request.text,
            model=info.remote_model,
            voice=request.voice,
            language=request.language,
            output_format=request.output_format,
            style=request.style,
        )
        return await provider.synthesize(resolved)

    async def voices(self, model_id: str, *, refresh: bool = False) -> tuple[Voice, ...]:
        provider, info = self.resolve(model_id, AudioTask.SPEECH)
        voices = await provider.list_voices(refresh=refresh)
        if voices:
            return voices
        return info.voices

    def recommendations(
        self,
        task: AudioTask,
        *,
        execution_preference: str = "balanced",
        cost_preference: str = "balanced",
    ) -> list[AudioRecommendation]:
        """Deterministic selection evidence, never an accuracy/quality score.

        There is no measured latency or accuracy dataset in this release, so
        hosted models are not ranked by those properties. Preferences can
        exclude models, but they cannot invent a benchmark.
        """
        entries = self.models(task)
        local_only = execution_preference in ("local-only", "local")
        results: list[AudioRecommendation] = []
        for index, entry in enumerate(entries):
            reasons: list[str] = []
            limitations: list[str] = [
                "No measured accuracy, latency, or quality result is recorded for this model.",
            ]
            score = max(0.1, 1.0 - index * 0.05)
            if entry.available:
                reasons.append("Provider is configured on this server.")
            else:
                reasons.append(f"Unavailable: {entry.unavailable_reason or 'not configured'}.")
                score = 0.0
            if local_only:
                score = 0.0
                limitations.append(
                    "Local-only was requested. No local audio model is executable in this release."
                )
            elif entry.execution_mode == "hosted":
                limitations.append("Audio leaves the server and is sent to the provider.")
            if cost_preference == "lowest":
                limitations.append("No provider price metadata is available for comparison.")
            if execution_preference == "privacy-first":
                limitations.append(
                    "Hosted audio cannot satisfy a strict privacy-first preference by itself."
                )
            results.append(
                AudioRecommendation(
                    model_id=entry.id,
                    task=task,
                    score=score,
                    reasons=tuple(reasons),
                    limitations=tuple(limitations),
                    available=entry.available and not local_only,
                )
            )
        return results

    def public_payload(self, task: AudioTask | None = None) -> dict[str, object]:
        entries = self.models(task)
        return {
            "audio_enabled": self.settings.audio_enabled,
            "configured": self.settings.audio_configuration(),
            "supported_formats": list(SUPPORTED_FORMATS),
            "max_upload_mb": self.settings.audio_max_upload_mb,
            "max_duration_seconds": self.settings.audio_max_duration_seconds,
            "models": [entry.as_dict() for entry in entries],
        }

    async def aclose(self) -> None:
        for provider in self.providers:
            await provider.aclose()
