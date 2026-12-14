"""Gemini Gemini-3.8 TTS through the Interactions API.

Confirmed official contract (unary):
``POST https://generativelanguage.googleapis.com/v1beta/interactions``
with ``response_format: {"type": "audio"}`` and
``generation_config.speech_config``. Unary output is a complete WAV file at
24 kHz mono, base64-encoded in the last ``model_output`` audio block.
"""

from __future__ import annotations

import base64

from app.audio.interfaces import (
    AudioModelInfo,
    AudioTask,
    SpeechRequest,
    SpeechResult,
    Voice,
)
from app.audio.providers.base import HostedAudioProvider, decode_json
from app.core.errors import AppError

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
VOICES = tuple(
    Voice(voice.lower(), voice, None, description)
    for voice, description in (
        ("Zephyr", "Bright"),
        ("Puck", "Upbeat"),
        ("Charon", "Informative"),
        ("Kore", "Firm"),
        ("Fenrir", "Excitable"),
        ("Leda", "Youthful"),
        ("Orus", "Firm"),
        ("Aoede", "Breezy"),
        ("Callirrhoe", "Easy-going"),
        ("Autonoe", "Bright"),
        ("Enceladus", "Breathy"),
        ("Iapetus", "Clear"),
        ("Umbriel", "Easy-going"),
        ("Algieba", "Smooth"),
        ("Despina", "Smooth"),
        ("Erinome", "Clear"),
        ("Algenib", "Gravelly"),
        ("Rasalgethi", "Informative"),
        ("Laomedeia", "Upbeat"),
        ("Achernar", "Soft"),
        ("Alnilam", "Firm"),
        ("Schedar", "Even"),
        ("Gacrux", "Mature"),
        ("Pulcherrima", "Forward"),
        ("Achird", "Friendly"),
        ("Zubenelgenubi", "Casual"),
        ("Vindemiatrix", "Gentle"),
        ("Sadachbia", "Lively"),
        ("Sadaltager", "Knowledgeable"),
        ("Sulafat", "Warm"),
    )
)
VOICE_BY_ID = {voice.id: voice for voice in VOICES}


class GeminiAudioProvider(HostedAudioProvider):
    name = "gemini"
    label = "Gemini"

    @property
    def configured(self) -> bool:
        return bool(self.settings.gemini_api_key)

    def models(self) -> tuple[AudioModelInfo, ...]:
        available = self.configured
        reason = None if available else "provider_not_configured"
        return tuple(
            AudioModelInfo(
                id=f"gemini/{model}",
                label=f"Gemini {model}",
                task=AudioTask.SPEECH,
                provider="gemini",
                remote_model=model,
                available=available,
                unavailable_reason=reason,
                output_formats=("wav",),
                max_text_chars=8_000,
                voices=VOICES,
                restrictions=(
                    "Text is sent to Gemini for speech synthesis.",
                    "Unary output is WAV; Emberline does not request streaming PCM.",
                    "TTS accepts text-only input and produces audio-only output.",
                ),
            )
            for model in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
        )

    async def synthesize(self, request: SpeechRequest) -> SpeechResult:
        if not self.configured:
            raise AppError("provider_unavailable", "Gemini is not configured.", 503)
        voice_id = (request.voice or "kore").lower()
        voice = VOICE_BY_ID.get(voice_id)
        if voice is None:
            raise AppError(
                "voice_unavailable",
                "The selected Gemini voice is not a documented prebuilt voice.",
                400,
            )
        if len(request.text) > 8_000:
            raise AppError(
                "text_too_long", "Gemini TTS accepts at most 8,000 characters.", 422
            )
        text_block: dict[str, object] = {
            "type": "text",
            "text": request.text,
        }
        if request.style:
            text_block["annotations"] = [
                {"type": "speech_metadata", "style": request.style[:300]}
            ]
        body = {
            "model": request.model,
            "input": [{"type": "user_input", "content": [text_block]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": voice.label}]},
            # Do not ask Gemini to retain the prompt or generated audio.
            "store": False,
        }
        client = await self._get_client()
        try:
            response = await client.post(
                f"{BASE_URL}/interactions",
                headers={
                    "x-goog-api-key": self.settings.gemini_api_key,
                    "Content-Type": "application/json",
                },
                json=body,
            )
        except Exception as exc:  # noqa: BLE001
            raise self._transport_error(exc) from exc
        if response.status_code != 200:
            raise self._status_error(response.status_code)
        payload = decode_json(response, "gemini")
        audio: dict[str, object] | None = None
        steps = payload.get("steps")
        if isinstance(steps, list):
            for step in steps:
                if not isinstance(step, dict) or step.get("type") != "model_output":
                    continue
                content = step.get("content")
                if not isinstance(content, list):
                    continue
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "audio":
                        audio = block
        if audio is None or not isinstance(audio.get("data"), str) or not audio["data"]:
            raise AppError("empty_response", "Gemini returned no audio.", 502)
        try:
            data = base64.b64decode(audio["data"], validate=True)
        except ValueError as exc:
            raise AppError("provider_error", "Gemini returned invalid audio data.", 502) from exc
        mime = audio.get("mime_type")
        if not isinstance(mime, str) or not mime.startswith("audio/"):
            mime = "audio/wav"
        return SpeechResult(
            data=data,
            mime=mime,
            model=request.model,
            provider="gemini",
        )
