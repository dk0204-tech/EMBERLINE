"""Phase 10.1 unified runtime contract tests (pure contract + mocked adapters)."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.providers.base import ChatTurn, ImageInput
from app.providers.router import ModelRouter
from app.runtime.adapters import ImageGenerationAdapter, VisionAdapter, prepare_chat
from app.runtime.capabilities import ModelRuntimeCapabilities, required_modalities, validate_execution
from app.runtime.contracts import ContentPart, ErrorCategory, RuntimeRequest, error_category_for


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        gemini_api_key="gemini-key",
        groq_api_key="groq-key",
        database_url="",
    )
    values.update(overrides)
    return Settings(**values)


def info(**overrides) -> dict[str, object]:
    values: dict[str, object] = {
        "id": "dk_beta",
        "provider": "groq",
        "remote_id": "openai/gpt-oss-120b",
        "text": True,
        "vision": False,
        "streaming": True,
        "document_context": True,
        "execution_mode": "cloud",
        "image_types": [],
    }
    values.update(overrides)
    return values


def request(**overrides) -> RuntimeRequest:
    values: dict[str, object] = {
        "request_id": "req-1",
        "model": "dk_beta",
        "messages": ({"role": "user", "content": "Hello"},),
    }
    values.update(overrides)
    return RuntimeRequest(**values)  # type: ignore[arg-type]


def test_typed_content_parts_validate_inputs() -> None:
    text = ContentPart(type="text", text="hello")
    image = ContentPart(type="image", mime="image/png", data="AAAA")
    doc = ContentPart(type="document", document_id="doc-1")
    transcript = ContentPart(type="audio_transcript", text="hello")
    assert text.type == "text" and image.mime == "image/png"
    assert doc.document_id == "doc-1" and transcript.text == "hello"
    with pytest.raises(ValueError):
        ContentPart(type="text", text="   ")
    with pytest.raises(ValueError):
        ContentPart(type="image", mime="application/pdf", data="AAAA")
    with pytest.raises(ValueError):
        ContentPart(type="image", mime="image/png")
    with pytest.raises(ValueError):
        ContentPart(type="audio", mime="image/png")


def test_valid_text_request_passes_capability_check() -> None:
    caps = validate_execution(info(), request())
    assert isinstance(caps, ModelRuntimeCapabilities)
    assert caps.text_input is True
    inputs, outputs = required_modalities(request())
    assert inputs == {"text"} and outputs == {"text"}


def test_incompatible_image_input_is_rejected_before_provider() -> None:
    req = request(
        content_parts=(ContentPart(type="image", mime="image/png", data="AAAA"),)
    )
    with pytest.raises(AppError) as error:
        validate_execution(info(), req)
    assert error.value.code == "model_not_multimodal"
    assert error_category_for(error.value.code) is ErrorCategory.CAPABILITY_MISMATCH


def test_invalid_image_mime_and_unsupported_type_are_rejected() -> None:
    # Bypass ContentPart validation to simulate malformed metadata.
    part = object.__new__(ContentPart)
    object.__setattr__(part, "type", "image")
    object.__setattr__(part, "mime", "application/pdf")
    object.__setattr__(part, "data", "AAAA")
    object.__setattr__(part, "text", None)
    object.__setattr__(part, "document_id", None)
    object.__setattr__(part, "filename", None)
    object.__setattr__(part, "page", None)
    req = request(content_parts=(part,))
    with pytest.raises(AppError) as error:
        validate_execution(info(vision=True), req)
    assert error.value.code == "invalid_attachment"
    with pytest.raises(AppError) as error:
        validate_execution(info(vision=True), request(content_parts=(part,)))
    assert error.value.code == "invalid_attachment"

    wrong_type = request(content_parts=(ContentPart(type="image", mime="image/png", data="AAAA"),))
    with pytest.raises(AppError) as error:
        validate_execution(info(vision=True, image_types=["image/jpeg"]), wrong_type)
    assert error.value.code == "invalid_attachment"


def test_oversized_text_and_image_are_rejected() -> None:
    huge = request(messages=({"role": "user", "content": "x" * 200_001},))
    with pytest.raises(AppError) as error:
        validate_execution(info(), huge)
    assert error.value.code == "content_too_large"

    big_image = object.__new__(ContentPart)
    object.__setattr__(big_image, "type", "image")
    object.__setattr__(big_image, "mime", "image/png")
    object.__setattr__(big_image, "data", "x" * 15_000_001)
    object.__setattr__(big_image, "text", None)
    object.__setattr__(big_image, "document_id", None)
    object.__setattr__(big_image, "filename", None)
    object.__setattr__(big_image, "page", None)
    with pytest.raises(AppError) as error:
        validate_execution(info(vision=True), request(content_parts=(big_image,)))
    assert error.value.code == "content_too_large"


def test_document_context_audio_and_image_outputs_are_capability_checked() -> None:
    local = info(
        id="dk_delta",
        provider="browser-local",
        execution_mode="browser-local",
        document_context=False,
    )
    with pytest.raises(AppError) as error:
        validate_execution(local, request(model="dk_delta", document_ids=("doc-1",)))
    assert error.value.code == "model_local_only"

    hosted_local_sim = info(document_context=False, provider="groq")
    with pytest.raises(AppError) as error:
        validate_execution(hosted_local_sim, request(document_ids=("doc-1",)))
    assert error.value.code == "unsupported_document_context"

    with pytest.raises(AppError) as error:
        validate_execution(info(), request(output_modality="image"))
    assert error.value.code == "unsupported_output_modality"
    with pytest.raises(AppError) as error:
        validate_execution(info(), request(output_modality="audio"))
    assert error.value.code == "unsupported_output_modality"
    # Audio-derived text is plain text context and is allowed.
    validate_execution(
        info(), request(content_parts=(ContentPart(type="audio_transcript", text="hi"),))
    )
    raw_audio = object.__new__(ContentPart)
    object.__setattr__(raw_audio, "type", "audio")
    object.__setattr__(raw_audio, "mime", "audio/wav")
    object.__setattr__(raw_audio, "data", None)
    object.__setattr__(raw_audio, "text", None)
    object.__setattr__(raw_audio, "document_id", None)
    object.__setattr__(raw_audio, "filename", None)
    object.__setattr__(raw_audio, "page", None)
    with pytest.raises(AppError) as error:
        validate_execution(info(), request(content_parts=(raw_audio,)))
    assert error.value.code == "unsupported_input_modality"
    assert error_category_for(error.value.code) is ErrorCategory.CAPABILITY_MISMATCH


def test_prepare_chat_resolves_identity_task_and_plan() -> None:
    router = ModelRouter(settings())
    prepared = prepare_chat(
        router,
        request_id="req-9",
        model_id="groq-vision",
        messages=[ChatTurn(role="user", content="Summarize this document")],
        document_ids=["doc-1"],
        user_id="user-1",
        allow_fallback=False,
    )
    assert prepared.info["id"] == "dk_gamma"
    assert prepared.diagnostics.identity == "dk_gamma"
    assert prepared.diagnostics.provider == "groq"
    assert prepared.diagnostics.provider_model == "qwen/qwen3.8-27b"
    assert prepared.diagnostics.resolution_source == "explicit"
    assert "verify_document_ownership" in prepared.plan
    assert "retrieve_document_passages" in prepared.plan
    assert prepared.task_profile.includes(
        __import__("app.services.task_classification", fromlist=["TaskType"]).TaskType.DOCUMENT_SUMMARISATION
    )


def test_prepare_chat_rejects_unsupported_image_type_before_provider() -> None:
    router = ModelRouter(settings())
    # Groq vision metadata accepts PNG/JPEG/WebP, not GIF.
    with pytest.raises(AppError) as error:
        prepare_chat(
            router,
            request_id="req-image",
            model_id="dk_gamma",
            messages=[
                ChatTurn(
                    role="user",
                    content="Describe this",
                    images=[ImageInput(mime="image/gif", data="R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==")],
                )
            ],
            document_ids=[],
            user_id=None,
            allow_fallback=False,
        )
    assert error.value.code == "invalid_attachment"
    prepared = prepare_chat(
        router,
        request_id="req-image-ok",
        model_id="dk_gamma",
        messages=[
            ChatTurn(
                role="user",
                content="Describe this",
                images=[ImageInput(mime="image/png", data="AAAA")],
            )
        ],
        document_ids=[],
        user_id=None,
        allow_fallback=False,
    )
    assert prepared.diagnostics.identity == "dk_gamma"


def test_required_modalities_reads_message_images() -> None:
    req = request(messages=({"role": "user", "content": "x", "images": [{"mime": "image/png"}]},))
    inputs, _ = required_modalities(req)
    assert inputs == {"text", "image"}


def test_prepare_chat_unknown_model_and_oversized_messages_fail() -> None:
    router = ModelRouter(settings())
    with pytest.raises(AppError) as error:
        prepare_chat(
            router,
            request_id="req-1",
            model_id="gpt-4o",
            messages=[ChatTurn(role="user", content="hi")],
            document_ids=[],
            user_id=None,
            allow_fallback=False,
        )
    assert error.value.code == "model_not_available"
    with pytest.raises(AppError) as error:
        prepare_chat(
            router,
            request_id="req-1",
            model_id="dk_beta",
            messages=[ChatTurn(role="user", content="x" * 100_000)] * 3,
            document_ids=[],
            user_id=None,
            allow_fallback=False,
        )
    assert error.value.code == "content_too_large"


def test_error_categories_are_normalized() -> None:
    assert error_category_for("provider_auth_failed") is ErrorCategory.AUTHENTICATION
    assert error_category_for("provider_rate_limited") is ErrorCategory.RATE_LIMIT
    assert error_category_for("provider_timeout") is ErrorCategory.TIMEOUT
    assert error_category_for("model_not_multimodal") is ErrorCategory.CAPABILITY_MISMATCH
    assert error_category_for("empty_response") is ErrorCategory.INVALID_PROVIDER_RESPONSE
    assert error_category_for("client_disconnected") is ErrorCategory.CANCELLED
    assert error_category_for("something_unknown") is ErrorCategory.INTERNAL


class _FakeImageProvider:
    configured = True

    async def generate(self, prompt: str, aspect_ratio: str = "1:1"):
        from app.providers.images import GeneratedImage

        return GeneratedImage(
            data=b"RIFFxxxx", mime="image/png", width=16, height=16, model="flux-test"
        )


async def test_image_generation_adapter_requires_explicit_user_action() -> None:
    adapter = ImageGenerationAdapter(_FakeImageProvider())  # type: ignore[arg-type]
    with pytest.raises(AppError) as error:
        await adapter.generate("a cat", "1:1", user_initiated=False)
    assert error.value.code == "image_generation_not_requested"
    image, diagnostics = await adapter.generate("a cat", "1:1")
    assert image.model == "flux-test"
    assert diagnostics.provider == "cloudflare"
    assert diagnostics.output_modality == "image"


class _FakeVisionProvider:
    name = "gemini"

    async def analyze_image(self, image: ImageInput, prompt: str, model: str) -> str:
        assert model == "gemini-3.8-flash"
        return "A red orb."


async def test_vision_adapter_delegates_with_real_model_id() -> None:
    from app.runtime.adapters import VisionAdapter

    class FakeRouter:
        def provider(self, _name: str):
            return _FakeVisionProvider()

    adapter = VisionAdapter(FakeRouter())  # type: ignore[arg-type]
    result = await adapter.analyze(
        info(id="dk_alpha", provider="gemini", remote_id="gemini-3.8-flash", vision=True),
        ImageInput(mime="image/png", data="AAAA"),
        "Describe this",
    )
    assert result.text == "A red orb."
    assert result.diagnostics.input_modalities == ("text", "image")
