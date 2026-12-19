from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.services.generation_profiles import GenerationProfile

from pydantic import BaseModel, Field


class ImageInput(BaseModel):
    mime: str = Field(pattern=r"^image/(png|jpeg|webp|gif)$")
    data: str = Field(min_length=1, max_length=15_000_000, description="Base64 image data")


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(default="", max_length=100_000)
    images: list[ImageInput] = Field(default_factory=list)


@dataclass(frozen=True)
class ModelCapabilities:
    text: bool = True
    vision: bool = False
    streaming: bool = True
    image_types: tuple[str, ...] = ()
    context_window: int = 32_000
    max_output_tokens: int = 4_096
    document_context: bool = True
    audio_input: bool = False
    audio_transcription: bool = False
    audio_generation: bool = False
    image_generation: bool = False
    structured_output: bool = False

    def input_modalities(self) -> tuple[str, ...]:
        return tuple(
            name
            for name, enabled in (
                ("text", self.text),
                ("image", self.vision),
                ("document", self.document_context),
                ("audio", self.audio_input),
            )
            if enabled
        )

    def output_modalities(self) -> tuple[str, ...]:
        return tuple(
            name
            for name, enabled in (
                ("text", self.text),
                ("image", self.image_generation),
                ("audio", self.audio_generation),
            )
            if enabled
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "text": self.text,
            "vision": self.vision,
            "streaming": self.streaming,
            "image_types": list(self.image_types),
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "document_context": self.document_context,
            "audio_input": self.audio_input,
            "audio_transcription": self.audio_transcription,
            "audio_generation": self.audio_generation,
            "image_generation": self.image_generation,
            "structured_output": self.structured_output,
            "input_modalities": list(self.input_modalities()),
            "output_modalities": list(self.output_modalities()),
        }


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    provider: str
    capabilities: ModelCapabilities = field(default_factory=ModelCapabilities)
    description: str = ""
    free_tier: bool = False
    # "cloud" for direct provider APIs, "hosted" for a routing or proxy service.
    execution_mode: str = "cloud"
    identity: str = ""
    curated: bool = False
    legacy_ids: tuple[str, ...] = ()
    preview: bool = False

    @property
    def vision(self) -> bool:
        return self.capabilities.vision

    def as_dict(self) -> dict[str, object]:
        payload = {
            "id": self.id,
            "label": self.label,
            "provider": self.provider,
            "text": self.capabilities.text,
            "vision": self.capabilities.vision,
            "streaming": self.capabilities.streaming,
            "context_window": self.capabilities.context_window,
            "max_output_tokens": self.capabilities.max_output_tokens,
            "image_types": list(self.capabilities.image_types),
            "description": self.description,
            "free_tier": self.free_tier,
            "execution_mode": self.execution_mode,
            "identity": self.identity or self.id,
            "curated": self.curated,
            "legacy_ids": list(self.legacy_ids),
            "preview": self.preview,
            "document_context": self.capabilities.document_context,
            "audio_input": self.capabilities.audio_input,
            "audio_transcription": self.capabilities.audio_transcription,
            "audio_generation": self.capabilities.audio_generation,
            "image_generation": self.capabilities.image_generation,
            "structured_output": self.capabilities.structured_output,
            "input_modalities": list(self.capabilities.input_modalities()),
            "output_modalities": list(self.capabilities.output_modalities()),
        }
        return payload


FINISH_REASON_MAP = {
    "stop": "stop",
    "end_turn": "stop",
    "length": "length",
    "max_tokens": "length",
    "max_output_tokens": "length",
    "tool_calls": "tool_calls",
    "content_filter": "content_filter",
    "safety": "content_filter",
    "prohibited_content": "content_filter",
    "blocklist": "content_filter",
    "recitation": "content_filter",
    "language": "content_filter",
    "other": "other",
}


def normalize_finish_reason(reason: object) -> str | None:
    if not isinstance(reason, str) or not reason.strip():
        return None
    value = reason.strip().lower()
    return FINISH_REASON_MAP.get(value, value[:40])


@dataclass
class StreamResult:
    text: str = ""
    model: str = ""
    provider: str = ""
    finish_reason: str = "stop"
    chunks: int = 0
    meta: dict[str, str] = field(default_factory=dict)


class ChatProvider(ABC):
    name: str

    @abstractmethod
    async def stream_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> AsyncIterator[str]:
        """Yield text deltas from the model.

        The generator owns the upstream HTTP response. Closing the generator
        (``aclose``) must close that response and cancel the provider request.
        """
        raise NotImplementedError

    async def stream_chat(
        self,
        turns: list[ChatTurn],
        model: str,
        system: str | None = None,
        *,
        profile: "GenerationProfile | None" = None,
        on_finish: Callable[[str], None] | None = None,
    ) -> AsyncIterator[str]:
        """Stream text and report a provider finish reason when available.

        The default keeps older providers and test fakes compatible. Providers
        that expose finish reasons override this method to report them.
        """
        async for delta in self.stream_response(turns, model, system):
            yield delta
        if on_finish is not None:
            on_finish("stop")

    async def generate_response(
        self, turns: list[ChatTurn], model: str, system: str | None = None
    ) -> str:
        parts: list[str] = []
        async for delta in self.stream_response(turns, model, system):
            parts.append(delta)
        return "".join(parts)

    async def analyze_image(self, image: ImageInput, prompt: str, model: str) -> str:
        turn = ChatTurn(role="user", content=prompt, images=[image])
        return await self.generate_response([turn], model)

    @abstractmethod
    async def health_check(self) -> bool:
        raise NotImplementedError

    async def model_ids(self) -> set[str] | None:
        """Return upstream model ids from a metadata endpoint, or ``None``.

        Used to verify configured model ids without any generation request.
        ``None`` means the check could not run, not that models are missing.
        """
        return None

    async def model_capabilities(self, model: str) -> ModelCapabilities:
        """Return capabilities for a remote model id. Adapters may override."""
        return ModelCapabilities()

    async def aclose(self) -> None:
        """Release the HTTP client. Optional for injected clients."""
        return None
