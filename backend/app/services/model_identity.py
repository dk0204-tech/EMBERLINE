"""Canonical Emberline curated model identities.

Phase 10 gives the four curated Emberline models stable public identities.
The identities are aliases: every provider call still receives the real
configured provider model identifier. Discovery (Hugging Face Hub) and
browser-local managed installs keep their own identifiers.

This module is the single Python source of truth. The frontend mirror lives in
``frontend/lib/model-identity.ts``. A test in both languages checks the same
ids, providers, slots, and capability flags.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from app.core.config import Settings

CURATED_MODEL_IDS: tuple[str, ...] = ("dk_alpha", "dk_beta", "dk_gamma", "dk_delta")

LOCAL_MODEL_REPO = "onnx-community/Qwen2.5-0.5B-Instruct"
LEGACY_LOCAL_MODEL_ID = "local:qwen2.5-0.5b-instruct"

GEMINI_IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")
GROQ_IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")


@dataclass(frozen=True)
class HostedModelProfile:
    """Capability facts for one known configured hosted model ID."""

    vision: bool
    image_types: tuple[str, ...]
    context_window: int
    max_output_tokens: int
    preview: bool = False
    document_context: bool = True


# Unknown configured model IDs fail closed for optional capabilities (vision,
# context size and preview status). They remain usable for plain text chat.
CONSERVATIVE_HOSTED_PROFILE = HostedModelProfile(
    vision=False,
    image_types=(),
    context_window=32_000,
    max_output_tokens=4_096,
)

KNOWN_HOSTED_PROFILES: dict[str, HostedModelProfile] = {
    "gemini-3.8-flash": HostedModelProfile(
        vision=True,
        image_types=GEMINI_IMAGE_TYPES,
        context_window=1_048_576,
        max_output_tokens=65_536,
    ),
    "openai/gpt-oss-120b": HostedModelProfile(
        vision=False,
        image_types=(),
        context_window=131_072,
        max_output_tokens=65_536,
    ),
    # Groq marks Qwen 3.8 27B as a Preview model.
    "qwen/qwen3.8-27b": HostedModelProfile(
        vision=True,
        image_types=GROQ_IMAGE_TYPES,
        context_window=131_072,
        max_output_tokens=16_384,
        preview=True,
    ),
}


def hosted_model_profile(model_id: str) -> HostedModelProfile:
    """Return verified metadata only for known model IDs; otherwise fail closed."""
    return KNOWN_HOSTED_PROFILES.get(model_id.strip(), CONSERVATIVE_HOSTED_PROFILE)


@dataclass(frozen=True)
class ModelCapabilitySet:
    """Explicit capability flags. False means not implemented or not proven."""

    text_input: bool = True
    text_output: bool = True
    image_input: bool = False
    image_output: bool = False
    audio_input: bool = False
    audio_transcription: bool = False
    audio_generation: bool = False
    image_generation: bool = False
    document_context: bool = True
    streaming: bool = True
    structured_output: bool = False
    local: bool = False

    def as_dict(self) -> dict[str, bool]:
        return {
            "text_input": self.text_input,
            "text_output": self.text_output,
            "image_input": self.image_input,
            "image_output": self.image_output,
            "audio_input": self.audio_input,
            "audio_transcription": self.audio_transcription,
            "audio_generation": self.audio_generation,
            "image_generation": self.image_generation,
            "document_context": self.document_context,
            "streaming": self.streaming,
            "structured_output": self.structured_output,
            "local": self.local,
        }

    def input_modalities(self) -> tuple[str, ...]:
        values: list[str] = []
        if self.text_input:
            values.append("text")
        if self.image_input:
            values.append("image")
        if self.document_context:
            values.append("document")
        if self.audio_input:
            values.append("audio")
        return tuple(values)

    def output_modalities(self) -> tuple[str, ...]:
        values: list[str] = []
        if self.text_output:
            values.append("text")
        if self.image_output or self.image_generation:
            values.append("image")
        if self.audio_generation:
            values.append("audio")
        return tuple(values)


@dataclass(frozen=True)
class CuratedModelIdentity:
    id: str
    slot: str
    provider: str
    runtime: str
    description: str
    underlying_setting: str
    underlying_default: str
    legacy_ids: tuple[str, ...]
    capabilities: ModelCapabilitySet

    def label(self) -> str:
        return self.id


_HOSTED_TEXT = ModelCapabilitySet(
    text_input=True,
    text_output=True,
    image_input=False,
    document_context=True,
    streaming=True,
)

_HOSTED_VISION = ModelCapabilitySet(
    text_input=True,
    text_output=True,
    image_input=True,
    document_context=True,
    streaming=True,
)

_LOCAL_TEXT = ModelCapabilitySet(
    text_input=True,
    text_output=True,
    image_input=False,
    document_context=False,
    streaming=True,
    local=True,
)

CURATED_IDENTITIES: tuple[CuratedModelIdentity, ...] = (
    CuratedModelIdentity(
        id="dk_alpha",
        slot="gemini",
        provider="gemini",
        runtime="hosted",
        description="Curated multimodal model for text and image understanding.",
        underlying_setting="gemini_model",
        underlying_default="gemini-3.8-flash",
        legacy_ids=("gemini-3.8-flash",),
        capabilities=_HOSTED_VISION,
    ),
    CuratedModelIdentity(
        id="dk_beta",
        slot="groq_text",
        provider="groq",
        runtime="hosted",
        description="Curated fast text model for general conversation and code.",
        underlying_setting="groq_text_model",
        underlying_default="openai/gpt-oss-120b",
        legacy_ids=("groq-text",),
        capabilities=_HOSTED_TEXT,
    ),
    CuratedModelIdentity(
        id="dk_gamma",
        slot="groq_vision",
        provider="groq",
        runtime="hosted",
        description="Curated vision and document model for image understanding.",
        underlying_setting="groq_vision_model",
        underlying_default="qwen/qwen3.8-27b",
        legacy_ids=("groq-vision",),
        capabilities=_HOSTED_VISION,
    ),
    CuratedModelIdentity(
        id="dk_delta",
        slot="local_qwen",
        provider="browser-local",
        runtime="browser-local",
        description="Curated local text model that runs in this browser only.",
        underlying_setting="local_model_repo",
        underlying_default=LOCAL_MODEL_REPO,
        legacy_ids=(LEGACY_LOCAL_MODEL_ID,),
        capabilities=_LOCAL_TEXT,
    ),
)

IDENTITY_BY_ID: dict[str, CuratedModelIdentity] = {
    identity.id: identity for identity in CURATED_IDENTITIES
}


def underlying_model_for(identity: CuratedModelIdentity, settings: Settings) -> str:
    if identity.slot == "local_qwen":
        return LOCAL_MODEL_REPO
    return str(getattr(settings, identity.underlying_setting, identity.underlying_default))


def effective_capabilities(
    identity: CuratedModelIdentity, settings: Settings
) -> ModelCapabilitySet:
    """Align identity capability claims with the configured underlying model."""
    if identity.runtime == "browser-local":
        return identity.capabilities
    profile = hosted_model_profile(underlying_model_for(identity, settings))
    return replace(identity.capabilities, image_input=profile.vision)


def legacy_ids_for(identity: CuratedModelIdentity, settings: Settings) -> tuple[str, ...]:
    values = list(identity.legacy_ids)
    if identity.slot == "gemini":
        configured = settings.gemini_model.strip()
        if configured and configured not in values:
            values.insert(0, configured)
    return tuple(values)


def resolve_identity_id(model_id: str | None, settings: Settings) -> str | None:
    """Map a public identity or a legacy model id to its canonical dk id."""
    if not model_id:
        return None
    value = model_id.strip()
    if value in IDENTITY_BY_ID:
        return value
    for identity in CURATED_IDENTITIES:
        if value in legacy_ids_for(identity, settings):
            return identity.id
    return None


def identity_for(model_id: str | None, settings: Settings) -> CuratedModelIdentity | None:
    canonical = resolve_identity_id(model_id, settings)
    return IDENTITY_BY_ID.get(canonical) if canonical else None


def is_curated_identity(model_id: str | None, settings: Settings) -> bool:
    return resolve_identity_id(model_id, settings) is not None


def curated_identities_payload(settings: Settings) -> list[dict[str, object]]:
    """Public, secret-free metadata for every curated identity."""
    entries: list[dict[str, object]] = []
    for identity in CURATED_IDENTITIES:
        local = identity.runtime == "browser-local"
        underlying = underlying_model_for(identity, settings)
        profile = None if local else hosted_model_profile(underlying)
        capabilities = effective_capabilities(identity, settings)
        if local:
            configured = True
            availability = "browser-local"
        else:
            configured = bool(
                settings.gemini_api_key
                if identity.provider == "gemini"
                else settings.groq_api_key
            )
            availability = "configured" if configured else "not_configured"
        entries.append(
            {
                "id": identity.id,
                "label": identity.label(),
                "description": identity.description,
                "provider": identity.provider,
                "runtime": identity.runtime,
                "slot": identity.slot,
                "underlying_model": underlying,
                "legacy_ids": list(legacy_ids_for(identity, settings)),
                "configured": configured,
                "availability": availability,
                "preview": bool(profile.preview) if profile else False,
                "capabilities": capabilities.as_dict(),
                "input_modalities": list(capabilities.input_modalities()),
                "output_modalities": list(capabilities.output_modalities()),
            }
        )
    return entries


def feature_capabilities_payload(settings: Settings) -> dict[str, object]:
    """Non-chat capabilities stay separate from chat-model selection."""
    return {
        "image_generation": {
            "provider": "cloudflare",
            "model": settings.cloudflare_image_model,
            "configured": bool(settings.cloudflare_account_id and settings.cloudflare_api_token),
            "user_initiated_only": True,
            "curated_identity": None,
            "capabilities": {
                "text_input": True,
                "image_output": True,
                "image_generation": True,
                "chat_compatible": False,
            },
        },
        "audio": {
            "transcription_models": [
                "groq/whisper-large-v3",
                "groq/whisper-large-v3-turbo",
                "xai/grok-voice-transcribe-2.0",
            ],
            "speech_models": [
                "groq/canopylabs/orpheus-v1-english",
                "groq/canopylabs/orpheus-arabic-saudi",
                "xai/tts",
                "gemini/gemini-3.8-flash-tts",
                "gemini/gemini-3.8-flash-lite-tts",
            ],
            "chat_compatible": False,
            "requires_explicit_user_action": True,
        },
    }
