"""Adapter layer that delegates to the existing provider implementations.

No second HTTP client and no duplicated provider payload logic lives here.
Each adapter normalizes inputs, checks capabilities, and returns diagnostics.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from app.audio.interfaces import SpeechRequest, SpeechResult, TranscriptionRequest, TranscriptionResult
from app.audio.router import AudioRouter
from app.core.errors import AppError
from app.providers.base import ChatTurn, ImageInput
from app.providers.images import GeneratedImage, ImageProvider
from app.providers.router import ModelRouter
from app.runtime.capabilities import validate_execution
from app.runtime.contracts import ContentPart, RuntimeDiagnostics, RuntimeRequest
from app.services.task_classification import TaskProfile, classify_task


@dataclass(frozen=True)
class PreparedChat:
    info: dict[str, object]
    task_profile: TaskProfile
    diagnostics: RuntimeDiagnostics
    plan: tuple[str, ...]


def prepare_chat(
    model_router: ModelRouter,
    *,
    request_id: str,
    model_id: str | None,
    messages: list[ChatTurn],
    document_ids: list[str],
    user_id: str | None,
    allow_fallback: bool,
    output_modality: str = "text",
) -> PreparedChat:
    """Resolve the selected identity and validate modalities before calling a model."""
    has_images = any(turn.images for turn in messages)
    info = model_router.resolve_info(model_id, vision=has_images)
    # resolve_info maps legacy aliases and returns the canonical dk identity.
    last_text = messages[-1].content if messages else ""
    task_profile = classify_task(
        last_text,
        has_images=has_images,
        has_documents=bool(document_ids),
        output_modality=output_modality,
    )
    image_parts = tuple(
        ContentPart(type="image", mime=image.mime, data=image.data)
        for turn in messages
        for image in turn.images
    )
    runtime_request = RuntimeRequest(
        request_id=request_id,
        model=str(info["id"]),
        task=task_profile.category.value,
        messages=tuple(
            {
                "role": turn.role,
                "content": turn.content,
                "images": [
                    {"mime": image.mime, "data_len": len(image.data)}
                    for image in turn.images
                ],
            }
            for turn in messages
        ),
        content_parts=image_parts,
        document_ids=tuple(document_ids),
        output_modality=output_modality,
        stream=True,
        user_id=user_id,
        allow_fallback=allow_fallback,
    )
    validate_execution(info, runtime_request)
    plan: list[str] = []
    if document_ids:
        plan.extend(
            [
                "verify_document_ownership",
                "retrieve_document_passages",
                "prepare_document_context",
            ]
        )
    if has_images:
        plan.append("validate_and_prepare_image_input")
    plan.extend(["validate_model_capability", "execute_selected_model", "normalize_response"])
    diagnostics = RuntimeDiagnostics(
        request_id=request_id,
        identity=str(info["id"]),
        provider=str(info["provider"]),
        provider_model=str(info["remote_id"]),
        task=task_profile.types[0].value if task_profile.types else task_profile.category.value,
        input_modalities=(
            tuple(
                value
                for value, enabled in (
                    ("text", True),
                    ("image", has_images),
                    ("document", bool(document_ids)),
                )
                if enabled
            )
        ),
        output_modality=output_modality,
        resolution_source="explicit" if model_id else "default",
        plan=tuple(plan),
    )
    return PreparedChat(
        info=info,
        task_profile=task_profile,
        diagnostics=diagnostics,
        plan=tuple(plan),
    )


@dataclass(frozen=True)
class AdapterResult:
    diagnostics: RuntimeDiagnostics
    text: str = ""
    data: bytes | None = None
    mime: str = ""


class TextGenerationAdapter:
    """Delegates streaming text generation to the existing ChatProvider."""

    def __init__(self, model_router: ModelRouter) -> None:
        self.model_router = model_router

    def provider_for(self, info: dict[str, object]):
        return self.model_router.provider(str(info["provider"]))


class VisionAdapter:
    """Delegates image understanding to the selected provider adapter."""

    def __init__(self, model_router: ModelRouter) -> None:
        self.model_router = model_router

    async def analyze(
        self, info: dict[str, object], image: ImageInput, prompt: str
    ) -> AdapterResult:
        started = time.perf_counter()
        provider = self.model_router.provider(str(info["provider"]))
        text = await provider.analyze_image(image, prompt, str(info["remote_id"]))
        return AdapterResult(
            diagnostics=RuntimeDiagnostics(
                identity=str(info["id"]),
                provider=str(info["provider"]),
                provider_model=str(info["remote_id"]),
                task="image-understanding",
                input_modalities=("text", "image"),
                output_modality="text",
                duration_ms=int((time.perf_counter() - started) * 1000),
            ),
            text=text,
        )


class AudioAdapter:
    """Delegates to the existing typed audio router. No raw audio is retained."""

    def __init__(self, audio_router: AudioRouter) -> None:
        self.audio_router = audio_router

    async def transcribe(self, request: TranscriptionRequest) -> TranscriptionResult:
        result = await self.audio_router.transcribe(request)
        return result

    async def synthesize(self, request: SpeechRequest) -> SpeechResult:
        result = await self.audio_router.synthesize(request)
        return result


class ImageGenerationAdapter:
    """Delegates image generation to the existing Cloudflare adapter."""

    def __init__(self, image_provider: ImageProvider) -> None:
        self.image_provider = image_provider

    async def generate(
        self, prompt: str, aspect_ratio: str, *, user_initiated: bool = True
    ) -> tuple[GeneratedImage, RuntimeDiagnostics]:
        if not user_initiated:
            raise AppError(
                "image_generation_not_requested",
                "Image generation runs only after an explicit user action.",
                400,
            )
        started = time.perf_counter()
        image = await self.image_provider.generate(prompt, aspect_ratio)
        return image, RuntimeDiagnostics(
            identity="",
            provider="cloudflare",
            provider_model=image.model,
            task="image-generation",
            input_modalities=("text",),
            output_modality="image",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
