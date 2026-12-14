"""xAI Grok speech-to-text and text-to-speech.

Official endpoints:
- ``POST https://api.x.ai/v1/stt`` (multipart, ``file`` must be last)
- ``POST https://api.x.ai/v1/tts`` (JSON, base64 audio response)
- ``GET  https://api.x.ai/v1/tts/voices`` (live voice metadata)

Only documented voices and languages are offered. A custom voice id is not
accepted from the browser because Emberline has no custom-voice ownership
model.
"""

from __future__ import annotations

import base64
import time

from app.audio.interfaces import (
    AudioModelInfo,
    AudioTask,
    SpeechRequest,
    SpeechResult,
    TranscriptionRequest,
    TranscriptionResult,
    Voice,
)
from app.audio.providers.base import HostedAudioProvider, decode_json, segments_from_words
from app.core.errors import AppError

BASE_URL = "https://api.x.ai/v1"
STT_FORMATS = (
    "wav",
    "mp3",
    "ogg",
    "opus",
    "flac",
    "aac",
    "mp4",
    "m4a",
    "mkv",
    "webm",
    "avi",
    "mov",
)
TTS_LANGUAGES = (
    "auto",
    "en",
    "ar-EG",
    "ar-SA",
    "ar-AE",
    "bn",
    "zh",
    "fr",
    "de",
    "hi",
    "id",
    "it",
    "ja",
    "ko",
    "pt-BR",
    "pt-PT",
    "ru",
    "es-MX",
    "es-ES",
    "tr",
    "vi",
)
# Documented built-ins from the REST reference. The live endpoint is preferred.
BUILTIN_VOICES = tuple(
    Voice(voice_id, voice_id.capitalize(), "en")
    for voice_id in (
        "carina",
        "zagan",
        "helix",
        "orion",
        "luna",
        "iris",
        "altair",
        "zenith",
        "perseus",
        "helios",
        "lux",
        "kepler",
        "rigel",
        "cosmo",
        "celeste",
        "ursa",
        "sirius",
        "lumen",
        "castor",
        "naksh",
        "atlas",
        "ara",
        "eve",
        "leo",
        "rex",
        "sal",
    )
)
VOICE_TTL = 300.0


class XAIAudioProvider(HostedAudioProvider):
    name = "xai"
    label = "xAI"

    def __init__(self, settings, client=None) -> None:
        super().__init__(settings, client)
        self._voices: tuple[Voice, ...] = BUILTIN_VOICES
        self._voices_at = 0.0

    @property
    def configured(self) -> bool:
        return bool(self.settings.xai_api_key)

    def models(self) -> tuple[AudioModelInfo, ...]:
        available = self.configured
        reason = None if available else "provider_not_configured"
        return (
            AudioModelInfo(
                id=f"xai/{self.settings.xai_stt_model}",
                label="xAI Grok Voice Transcribe 2.0",
                task=AudioTask.TRANSCRIPTION,
                provider="xai",
                remote_model=self.settings.xai_stt_model,
                available=available,
                unavailable_reason=reason,
                formats=STT_FORMATS,
                max_upload_mb=500,
                max_duration_seconds=600.0,
                languages=(
                    "ar",
                    "de",
                    "en",
                    "es",
                    "fr",
                    "hi",
                    "it",
                    "ja",
                    "ko",
                    "pt",
                    "ru",
                    "zh",
                ),
                restrictions=(
                    "Audio is sent to xAI for transcription.",
                    "Provider documentation lists a 500 MB upload limit; operator limits are lower.",
                ),
            ),
            AudioModelInfo(
                id="xai/tts",
                label="xAI Grok TTS",
                task=AudioTask.SPEECH,
                provider="xai",
                remote_model="tts",
                available=available,
                unavailable_reason=reason,
                output_formats=("wav", "mp3"),
                max_text_chars=60_000,
                voices=self._voices,
                languages=TTS_LANGUAGES,
                restrictions=(
                    "Audio is synthesized by xAI.",
                    "A language must be selected for every request.",
                ),
            ),
        )

    async def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult:
        if not self.configured:
            raise AppError("provider_unavailable", "xAI is not configured.", 503)
        client = await self._get_client()
        fields: dict[str, str | list[str]] = {"model": request.model}
        if request.language:
            fields["language"] = request.language
        if request.prompt:
            # xAI exposes repeated keyterms, not a free-form prompt.
            fields["keyterm"] = [term[:50] for term in request.keyterms[:100]]
        try:
            response = await client.post(
                f"{BASE_URL}/stt",
                headers={"Authorization": f"Bearer {self.settings.xai_api_key}"},
                data=fields,
                files={"file": (request.filename, request.data, request.mime)},
            )
        except Exception as exc:  # noqa: BLE001
            raise self._transport_error(exc) from exc
        if response.status_code != 200:
            raise self._status_error(response.status_code)
        payload = decode_json(response, "xai")
        text = payload.get("text")
        if not isinstance(text, str):
            raise AppError("empty_transcription", "xAI returned no transcript.", 502)
        language = payload.get("language")
        duration = payload.get("duration")
        return TranscriptionResult(
            text=text.strip(),
            model=request.model,
            provider="xai",
            language=language if isinstance(language, str) else request.language,
            duration_ms=(
                int(round(float(duration) * 1000))
                if isinstance(duration, (int, float))
                else request.duration_ms
            ),
            segments=segments_from_words(payload.get("words") or ()),
        )

    async def synthesize(self, request: SpeechRequest) -> SpeechResult:
        if not self.configured:
            raise AppError("provider_unavailable", "xAI is not configured.", 503)
        voices = await self.list_voices()
        voice = request.voice or "eve"
        if voice not in {item.id for item in voices}:
            raise AppError(
                "voice_unavailable",
                "The selected xAI voice is not in the live voice list.",
                400,
            )
        codec = request.output_format if request.output_format in ("wav", "mp3") else "wav"
        language = request.language or self.settings.xai_tts_language
        if language not in TTS_LANGUAGES:
            raise AppError("language_unsupported", "The selected xAI language is not documented.", 400)
        if len(request.text) > 60_000:
            raise AppError(
                "text_too_long", "xAI TTS accepts at most 60,000 characters.", 422
            )
        client = await self._get_client()
        try:
            response = await client.post(
                f"{BASE_URL}/tts",
                headers={
                    "Authorization": f"Bearer {self.settings.xai_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "text": request.text,
                    "voice_id": voice,
                    "language": language,
                    "output_format": {"codec": codec, "sample_rate": 24_000},
                },
            )
        except Exception as exc:  # noqa: BLE001
            raise self._transport_error(exc) from exc
        if response.status_code != 200:
            raise self._status_error(response.status_code)
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip()
        mime = "audio/wav" if codec == "wav" else "audio/mpeg"
        duration_ms: int | None = None
        if content_type == "application/json":
            payload = decode_json(response, "xai")
            encoded = payload.get("audio")
            if not isinstance(encoded, str) or not encoded:
                raise AppError("empty_response", "xAI returned no audio.", 502)
            try:
                data = base64.b64decode(encoded, validate=True)
            except ValueError as exc:
                raise AppError(
                    "provider_error", "xAI returned invalid audio data.", 502
                ) from exc
            declared = payload.get("content_type")
            if isinstance(declared, str) and declared.startswith("audio/"):
                mime = declared
            duration = payload.get("duration")
            if isinstance(duration, (int, float)):
                duration_ms = int(round(float(duration) * 1000))
        else:
            data = response.content
            if content_type.startswith("audio/"):
                mime = content_type
        if not data:
            raise AppError("empty_response", "xAI returned no audio.", 502)
        return SpeechResult(
            data=data,
            mime=mime,
            model=request.model,
            provider="xai",
            duration_ms=duration_ms,
        )

    async def list_voices(self, *, refresh: bool = False) -> tuple[Voice, ...]:
        if not self.configured:
            return BUILTIN_VOICES
        now = time.monotonic()
        if not refresh and self._voices_at and now - self._voices_at < VOICE_TTL:
            return self._voices
        client = await self._get_client()
        try:
            response = await client.get(
                f"{BASE_URL}/tts/voices",
                headers={"Authorization": f"Bearer {self.settings.xai_api_key}"},
                timeout=10.0,
            )
        except Exception:  # noqa: BLE001 - metadata fallback is safe here
            return self._voices
        if response.status_code != 200:
            return self._voices
        try:
            payload = response.json()
        except ValueError:
            return self._voices
        entries = payload.get("voices") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return self._voices
        voices: list[Voice] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            voice_id = entry.get("voice_id")
            name = entry.get("name")
            if not isinstance(voice_id, str) or not voice_id:
                continue
            language = entry.get("language")
            voices.append(
                Voice(
                    id=voice_id,
                    label=name if isinstance(name, str) and name else voice_id,
                    language=language if isinstance(language, str) else None,
                )
            )
        if voices:
            self._voices = tuple(voices)
            self._voices_at = now
        return self._voices
