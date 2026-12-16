"""Capability validation for the unified runtime.

Compatibility is a hard filter. The runtime checks the actual capability
metadata of the selected catalogue entry before any provider call.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.errors import AppError
from app.runtime.contracts import RuntimeRequest

MAX_IMAGE_BASE64_CHARS = 15_000_000
MAX_IMAGES_PER_REQUEST = 3
MAX_TOTAL_TEXT_CHARS = 200_000


@dataclass(frozen=True)
class ModelRuntimeCapabilities:
    text_input: bool = True
    text_output: bool = True
    image_input: bool = False
    document_context: bool = True
    audio_input: bool = False
    audio_transcription: bool = False
    audio_generation: bool = False
    image_generation: bool = False
    streaming: bool = True
    structured_output: bool = False
    local: bool = False
    image_types: tuple[str, ...] = ()

    @classmethod
    def from_catalogue(cls, info: dict[str, object]) -> "ModelRuntimeCapabilities":
        image_types = info.get("image_types")
        return cls(
            text_input=bool(info.get("text", True)),
            text_output=bool(info.get("text", True)),
            image_input=bool(info.get("vision", False)),
            document_context=bool(info.get("document_context", True)),
            audio_input=bool(info.get("audio_input", False)),
            audio_transcription=bool(info.get("audio_transcription", False)),
            audio_generation=bool(info.get("audio_generation", False)),
            image_generation=bool(info.get("image_generation", False)),
            streaming=bool(info.get("streaming", True)),
            structured_output=bool(info.get("structured_output", False)),
            local=info.get("execution_mode") == "browser-local"
            or info.get("provider") == "browser-local",
            image_types=tuple(str(item) for item in image_types)
            if isinstance(image_types, (list, tuple))
            else (),
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "text_input": self.text_input,
            "text_output": self.text_output,
            "image_input": self.image_input,
            "document_context": self.document_context,
            "audio_input": self.audio_input,
            "audio_transcription": self.audio_transcription,
            "audio_generation": self.audio_generation,
            "image_generation": self.image_generation,
            "streaming": self.streaming,
            "structured_output": self.structured_output,
            "local": self.local,
        }


def required_modalities(request: RuntimeRequest) -> tuple[set[str], set[str]]:
    """Return required input and output modalities for a request."""
    inputs: set[str] = set()
    if request.messages:
        inputs.add("text")
        if any(
            isinstance(message.get("images"), list) and bool(message.get("images"))
            for message in request.messages
        ):
            inputs.add("image")
    for part in request.content_parts:
        if part.type in ("text", "audio_transcript", "document_context"):
            inputs.add("text")
        elif part.type == "image":
            inputs.add("image")
        elif part.type in ("document", "document_context"):
            inputs.add("document")
        elif part.type == "audio":
            inputs.add("audio")
    if request.document_ids:
        inputs.add("document")
    if not inputs:
        inputs.add("text")
    outputs = {request.output_modality or "text"}
    return inputs, outputs


def validate_execution(
    info: dict[str, object], request: RuntimeRequest
) -> ModelRuntimeCapabilities:
    """Reject incompatible model/task combinations before provider execution."""
    caps = ModelRuntimeCapabilities.from_catalogue(info)
    if caps.local:
        raise AppError(
            "model_local_only",
            "This model runs in the browser and cannot execute on the server.",
            400,
        )
    inputs, outputs = required_modalities(request)

    if "text" in inputs and not caps.text_input:
        raise AppError(
            "unsupported_input_modality",
            "The selected model does not accept text input.",
            400,
        )
    if "image" in inputs and not caps.image_input:
        raise AppError(
            "model_not_multimodal",
            "The selected model cannot read images. Choose a vision model.",
            400,
        )
    if "document" in inputs and not caps.document_context:
        raise AppError(
            "unsupported_document_context",
            "The selected model cannot receive document context. Choose a hosted text or vision model.",
            400,
        )
    if "audio" in inputs and not caps.audio_input:
        raise AppError(
            "unsupported_input_modality",
            "Chat models do not accept raw audio. Use the Audio workspace to transcribe first.",
            400,
        )

    image_parts = [part for part in request.content_parts if part.type == "image"]
    if len(image_parts) > MAX_IMAGES_PER_REQUEST:
        raise AppError(
            "content_too_large",
            "A chat request can include at most three images.",
            413,
        )

    for part in image_parts:
        if not part.mime or not part.mime.startswith("image/"):
            raise AppError("invalid_attachment", "The image MIME type is not valid.", 422)
        if caps.image_types and part.mime not in caps.image_types:
            raise AppError(
                "invalid_attachment",
                "The selected model does not accept this image type.",
                422,
            )
        if part.data and len(part.data) > MAX_IMAGE_BASE64_CHARS:
            raise AppError("content_too_large", "The image attachment is too large.", 413)

    text_total = 0
    for message in request.messages:
        content = message.get("content")
        if isinstance(content, str):
            text_total += len(content)
    for part in request.content_parts:
        if isinstance(part.text, str):
            text_total += len(part.text)
    if text_total > MAX_TOTAL_TEXT_CHARS:
        raise AppError(
            "content_too_large",
            "The request text is too large. Shorten it and try again.",
            413,
        )

    for output in outputs:
        if output == "text" and not caps.text_output:
            raise AppError(
                "unsupported_output_modality",
                "The selected model does not produce text output.",
                400,
            )
        if output == "audio" and not caps.audio_generation:
            raise AppError(
                "unsupported_output_modality",
                "The selected chat model does not generate audio. Use the Audio workspace.",
                400,
            )
        if output == "image" and not caps.image_generation:
            raise AppError(
                "unsupported_output_modality",
                "Chat models do not generate images. Use Image Studio.",
                400,
            )
        if output not in ("text", "audio", "image"):
            raise AppError(
                "unsupported_output_modality",
                "The requested output modality is not supported.",
                400,
            )
    return caps
