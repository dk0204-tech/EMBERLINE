"""Hugging Face hosted audio transcription.

The router exposes an OpenAI-compatible transcription endpoint. Emberline only
calls it for an explicit operator allowlist; a model cannot become executable
just because discovery found it.
"""

from __future__ import annotations

from app.audio.interfaces import (
    AudioModelInfo,
    AudioTask,
    TranscriptionRequest,
    TranscriptionResult,
    TranscriptSegment,
)
from app.audio.providers.base import HostedAudioProvider, decode_json
from app.core.errors import AppError

ROUTER_BASE = "https://router.huggingface.co/v1"
TRANSCRIPTION_FORMATS = ("flac", "mp3", "m4a", "ogg", "wav", "webm", "mp4")


class HuggingFaceAudioProvider(HostedAudioProvider):
    name = "huggingface"
    label = "Hugging Face"

    @property
    def configured(self) -> bool:
        return bool(self.settings.hf_audio_configured)

    def models(self) -> tuple[AudioModelInfo, ...]:
        available = self.configured
        reason = None if available else "provider_not_configured"
        return tuple(
            AudioModelInfo(
                id=f"huggingface/{repo}",
                label=f"Hugging Face {repo}",
                task=AudioTask.TRANSCRIPTION,
                provider="huggingface",
                remote_model=repo,
                execution_mode="hosted",
                available=available,
                unavailable_reason=reason,
                formats=TRANSCRIPTION_FORMATS,
                max_upload_mb=min(self.settings.audio_max_upload_mb, 20),
                max_duration_seconds=self.settings.audio_max_duration_seconds,
                restrictions=(
                    "Audio is sent to the Hugging Face Inference Providers router.",
                    "This repository must be on the operator's audio allowlist.",
                    "Router availability can change; no fallback to another model is silent.",
                ),
            )
            for repo in self.settings.hf_audio_allowed_models_list
        )

    async def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult:
        if not self.configured:
            raise AppError("provider_unavailable", "Hugging Face audio is not configured.", 503)
        if request.model not in self.settings.hf_audio_allowed_models_list:
            raise AppError(
                "audio_model_unavailable",
                "This Hugging Face audio model is not enabled on this server.",
                400,
            )
        client = await self._get_client()
        fields: dict[str, str | list[str]] = {"model": request.model}
        if request.language:
            fields["language"] = request.language
        try:
            response = await client.post(
                f"{ROUTER_BASE}/audio/transcriptions",
                headers={"Authorization": f"Bearer {self.settings.hf_token}"},
                data=fields,
                files={"file": (request.filename, request.data, request.mime)},
            )
        except Exception as exc:  # noqa: BLE001
            raise self._transport_error(exc) from exc
        if response.status_code != 200:
            raise self._status_error(response.status_code)
        payload = decode_json(response, "huggingface")
        text = payload.get("text")
        if not isinstance(text, str):
            raise AppError("empty_transcription", "Hugging Face returned no transcript.", 502)
        segments: list[TranscriptSegment] = []
        for chunk in payload.get("chunks") or []:
            if not isinstance(chunk, dict):
                continue
            value = chunk.get("text")
            timestamp = chunk.get("timestamp")
            if not isinstance(value, str):
                continue
            start = timestamp[0] if isinstance(timestamp, list) and timestamp else None
            end = timestamp[1] if isinstance(timestamp, list) and len(timestamp) > 1 else None
            segments.append(
                TranscriptSegment(
                    text=value.strip(),
                    start_ms=int(round(start * 1000)) if isinstance(start, (int, float)) else None,
                    end_ms=int(round(end * 1000)) if isinstance(end, (int, float)) else None,
                )
            )
        return TranscriptionResult(
            text=text.strip(),
            model=request.model,
            provider="huggingface",
            language=request.language,
            duration_ms=request.duration_ms,
            segments=tuple(segments),
        )
