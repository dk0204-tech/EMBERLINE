from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal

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

    def as_dict(self) -> dict[str, object]:
        return {
            "text": self.text,
            "vision": self.vision,
            "streaming": self.streaming,
            "image_types": list(self.image_types),
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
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

    @property
    def vision(self) -> bool:
        return self.capabilities.vision

    def as_dict(self) -> dict[str, object]:
        return {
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
        }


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
