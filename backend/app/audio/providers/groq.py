"""Groq hosted speech-to-text and text-to-speech.

Official endpoints:
- ``POST https://api.groq.com/openai/v1/audio/transcriptions``
- ``POST https://api.groq.com/openai/v1/audio/speech``

Orpheus TTS accepts WAV output and at most 200 characters per request. Those
limits are enforced before any network call.
"""

from __future__ import annotations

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
from app.audio.providers.base import HostedAudioProvider, decode_json, safe_upstream_code
from app.core.errors import AppError

BASE_URL = "https://api.groq.com/openai/v1"
TRANSCRIPTION_FORMATS = ("flac", "mp3", "mp4", "mpeg", "mpga", "m4a", "ogg", "wav", "webm")

ENGLISH_VOICES = (
    Voice("autumn", "Autumn", "en", "English voice"),
    Voice("diana", "Diana", "en", "English voice"),
    Voice("hannah", "Hannah", "en", "English voice"),
    Voice("austin", "Austin", "en", "English voice"),
    Voice("daniel", "Daniel", "en", "English voice"),
    Voice("troy", "Troy", "en", "English voice"),
)
ARABIC_VOICES = (
    Voice("abdullah", "Abdullah", "ar", "Arabic (Saudi) voice"),
    Voice("fahad", "Fahad", "ar", "Arabic (Saudi) voice"),
    Voice("sultan", "Sultan", "ar", "Arabic (Saudi) voice"),
    Voice("lulwa", "Lulwa", "ar", "Arabic (Saudi) voice"),
    Voice("noura", "Noura", "ar", "Arabic (Saudi) voice"),
    Voice("aisha", "Aisha", "ar", "Arabic (Saudi) voice"),
)
TTS_MODELS = {
    "canopylabs/orpheus-v1-english": ENGLISH_VOICES,
    "canopylabs/orpheus-arabic-saudi": ARABIC_VOICES,
}


class GroqAudioProvider(HostedAudioProvider):
    name = "groq"
    label = "Groq"

    @property
    def configured(self) -> bool:
        return bool(self.settings.groq_api_key)

    def models(self) -> tuple[AudioModelInfo, ...]:
        available = self.configured
        reason = None if available else "provider_not_configured"
        entries = [
            AudioModelInfo(
                id=f"groq/{self.settings.groq_asr_model}",
                label=f"Groq {self.settings.groq_asr_model}",
                task=AudioTask.TRANSCRIPTION,
                provider="groq",
                remote_model=self.settings.groq_asr_model,
                available=available,
                unavailable_reason=reason,
                formats=TRANSCRIPTION_FORMATS,
                max_upload_mb=25,
                max_duration_seconds=600.0,
                restrictions=(
                    "Audio is sent to Groq for transcription.",
                    "Upload limit shown is the documented free-tier limit; operator config may be lower.",
                ),
            ),
            AudioModelInfo(
                id="groq/whisper-large-v3-turbo",
                label="Groq whisper-large-v3-turbo",
                task=AudioTask.TRANSCRIPTION,
                provider="groq",
                remote_model="whisper-large-v3-turbo",
                available=available,
                unavailable_reason=reason,
                formats=TRANSCRIPTION_FORMATS,
                max_upload_mb=25,
                max_duration_seconds=600.0,
                restrictions=("Audio is sent to Groq for transcription.",),
            ),
        ]
        for model, voices in TTS_MODELS.items():
            entries.append(
                AudioModelInfo(
                    id=f"groq/{model}",
                    label=f"Groq {model.rsplit('/', 1)[-1]}",
                    task=AudioTask.SPEECH,
                    provider="groq",
                    remote_model=model,
                    available=available,
                    unavailable_reason=reason,
                    output_formats=("wav",),
                    max_text_chars=200,
                    voices=voices,
                    restrictions=(
                        "Audio is synthesized by Groq.",
                        "Orpheus accepts at most 200 characters per request.",
                        "Only WAV output is documented for this model.",
                    ),
                )
            )
        return tuple(entries)

    async def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult:
        if not self.configured:
            raise AppError("provider_unavailable", "Groq is not configured.", 503)
        client = await self._get_client()
        fields: dict[str, str | list[str]] = {
            "model": request.model,
            "response_format": "verbose_json",
            "temperature": "0",
        }
        if request.language:
            fields["language"] = request.language
        if request.prompt:
            fields["prompt"] = request.prompt[:1000]
        try:
            response = await client.post(
                f"{BASE_URL}/audio/transcriptions",
                headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                data=fields,
                files={"file": (request.filename, request.data, request.mime)},
            )
        except Exception as exc:  # noqa: BLE001 - mapped below
            raise self._transport_error(exc) from exc
        if response.status_code != 200:
            raise self._status_error(response.status_code, safe_upstream_code(response))
        payload = decode_json(response, "groq")
        text = payload.get("text")
        if not isinstance(text, str):
            raise AppError("empty_transcription", "Groq returned no transcript.", 502)
        segments: list[TranscriptSegment] = []
        for segment in payload.get("segments") or []:
            if not isinstance(segment, dict):
                continue
            value = segment.get("text")
            if not isinstance(value, str):
                continue
            start = segment.get("start")
            end = segment.get("end")
            segments.append(
                TranscriptSegment(
                    text=value.strip(),
                    start_ms=int(round(start * 1000)) if isinstance(start, (int, float)) else None,
                    end_ms=int(round(end * 1000)) if isinstance(end, (int, float)) else None,
                )
            )
        language = payload.get("language")
        duration = payload.get("duration")
        return TranscriptionResult(
            text=text.strip(),
            model=request.model,
            provider="groq",
            language=language if isinstance(language, str) else request.language,
            duration_ms=(
                int(round(float(duration) * 1000))
                if isinstance(duration, (int, float))
                else request.duration_ms
            ),
            segments=tuple(segments),
        )

    async def synthesize(self, request: SpeechRequest) -> SpeechResult:
        if not self.configured:
            raise AppError("provider_unavailable", "Groq is not configured.", 503)
        voices = TTS_MODELS.get(request.model)
        if voices is None:
            raise AppError(
                "audio_model_unavailable",
                "This Groq speech model is not available in Emberline.",
                400,
            )
        if request.output_format != "wav":
            raise AppError(
                "audio_format_unsupported",
                "Groq Orpheus supports only WAV output.",
                400,
            )
        if len(request.text) > 200:
            raise AppError(
                "text_too_long",
                "Groq Orpheus accepts at most 200 characters per request.",
                422,
            )
        voice = request.voice or voices[0].id
        if voice not in {item.id for item in voices}:
            raise AppError(
                "voice_unavailable",
                "The selected voice is not documented for this model.",
                400,
            )
        client = await self._get_client()
        try:
            response = await client.post(
                f"{BASE_URL}/audio/speech",
                headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                json={
                    "model": request.model,
                    "input": request.text,
                    "voice": voice,
                    "response_format": "wav",
                },
            )
        except Exception as exc:  # noqa: BLE001
            raise self._transport_error(exc) from exc
        if response.status_code != 200:
            raise self._status_error(response.status_code, safe_upstream_code(response))
        if not response.content:
            raise AppError("empty_response", "Groq returned no audio.", 502)
        # Groq Orpheus is documented as WAV. Reject HTML/JSON error pages and
        # other non-WAV bodies, including files without the WAVE form marker.
        if (
            len(response.content) < 12
            or response.content[:4] not in (b"RIFF", b"RF64")
            or response.content[8:12] != b"WAVE"
        ):
            raise AppError(
                "provider_error",
                "Groq returned an invalid audio response.",
                502,
            )
        return SpeechResult(
            data=response.content,
            mime="audio/wav",
            model=request.model,
            provider="groq",
        )
