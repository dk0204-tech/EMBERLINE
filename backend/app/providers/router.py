from __future__ import annotations

import asyncio
import logging
import time

from app.core.config import Settings
from app.core.errors import AppError, ProviderUnavailable
from app.providers.base import ChatProvider, ModelCapabilities, ModelInfo
from app.providers.gemini import GeminiProvider
from app.providers.groq import GroqProvider
from app.providers.huggingface import (
    PUBLIC_ID_PREFIX,
    HostedModel,
    HuggingFaceProvider,
    HostedModelCatalog,
)
from app.providers.xai import XAIProvider

VISION_TYPES = ("image/png", "image/jpeg", "image/webp")

logger = logging.getLogger("emberline.router")


def _gemini_models(settings: Settings) -> list[ModelInfo]:
    if not settings.gemini_api_key:
        return []
    return [
        ModelInfo(
            id=settings.gemini_model,
            label=f"Gemini · {settings.gemini_model}",
            provider="gemini",
            capabilities=ModelCapabilities(
                vision=True,
                image_types=("image/png", "image/jpeg", "image/webp", "image/gif"),
                context_window=1_048_576,
                max_output_tokens=8_192,
            ),
            description="Google Gemini multimodal model, configured by GEMINI_MODEL.",
            free_tier=True,
        )
    ]


def _xai_models(settings: Settings) -> list[ModelInfo]:
    if not settings.xai_api_key:
        return []
    return [
        ModelInfo(
            id=settings.xai_model,
            label=f"Grok · {settings.xai_model}",
            provider="xai",
            capabilities=ModelCapabilities(
                vision=settings.xai_model.startswith("grok-4") or settings.xai_model.startswith("grok-3"),
                image_types=VISION_TYPES,
                context_window=500_000,
                max_output_tokens=16_384,
            ),
            description="xAI Grok model, configured by XAI_MODEL. Billed through xAI credits.",
            free_tier=False,
        )
    ]


def _groq_models(settings: Settings) -> list[ModelInfo]:
    if not settings.groq_api_key:
        return []
    return [
        ModelInfo(
            id="groq-text",
            label="Groq · text",
            provider="groq",
            capabilities=ModelCapabilities(
                vision=False,
                context_window=131_072,
                max_output_tokens=8_192,
            ),
            description=f"Groq text model: {settings.groq_text_model}.",
            free_tier=True,
        ),
        ModelInfo(
            id="groq-vision",
            label="Groq · vision",
            provider="groq",
            capabilities=ModelCapabilities(
                vision=True,
                image_types=VISION_TYPES,
                context_window=131_072,
                max_output_tokens=8_192,
            ),
            description=f"Groq multimodal model: {settings.groq_vision_model}.",
            free_tier=True,
        ),
    ]


def _huggingface_models(
    settings: Settings, catalog: HostedModelCatalog
) -> list[tuple[ModelInfo, HostedModel]]:
    if not settings.hf_hosted_configured:
        return []
    pairs: list[tuple[ModelInfo, HostedModel]] = []
    for hosted in catalog.models():
        pairs.append(
            (
                ModelInfo(
                    id=hosted.public_id,
                    label=f"Hugging Face · {hosted.hf_model_id}",
                    provider="huggingface",
                    capabilities=ModelCapabilities(
                        vision=hosted.vision,
                        image_types=VISION_TYPES if hosted.vision else (),
                        context_window=hosted.context_window,
                        max_output_tokens=hosted.max_output_tokens,
                    ),
                    description=(
                        f"Served by {hosted.provider} through Hugging Face Inference Providers "
                        f"(provider model {hosted.provider_model_id}, licence {hosted.licence})."
                    ),
                    free_tier=False,
                    execution_mode="hosted",
                ),
                hosted,
            )
        )
    return pairs


class ModelRouter:
    """Allowlisted models only. Never switch provider silently."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.hf_catalog = HostedModelCatalog()
        self.providers: dict[str, ChatProvider] = {
            "xai": XAIProvider(settings),
            "gemini": GeminiProvider(settings),
            "groq": GroqProvider(settings),
            "huggingface": HuggingFaceProvider(settings, catalog=self.hf_catalog),
        }
        self._health: dict[str, dict[str, object]] = {}
        self._health_checked = 0.0

    def provider(self, name: str) -> ChatProvider:
        if name not in self.providers:
            raise ProviderUnavailable()
        return self.providers[name]

    def _catalog(self) -> list[tuple[ModelInfo, str]]:
        pairs: list[tuple[ModelInfo, str]] = []
        for model in _gemini_models(self.settings):
            pairs.append((model, self.settings.gemini_model))
        for model in _xai_models(self.settings):
            pairs.append((model, self.settings.xai_model))
        for model in _groq_models(self.settings):
            remote = (
                self.settings.groq_text_model
                if model.id == "groq-text"
                else self.settings.groq_vision_model
            )
            pairs.append((model, remote))
        pairs.extend(
            (info, hosted.routing_model)
            for info, hosted in _huggingface_models(self.settings, self.hf_catalog)
        )
        return pairs

    def available_models(self) -> list[dict[str, object]]:
        result: list[dict[str, object]] = []
        for info, remote_id in self._catalog():
            payload = info.as_dict()
            payload["remote_id"] = remote_id
            payload["configured"] = True
            if payload["provider"] == "huggingface":
                hosted = self.hf_catalog.get(info.id)
                if hosted is not None:
                    payload["provider_model_id"] = hosted.provider_model_id
                    payload["provider_status"] = "live"
                    payload["licence"] = hosted.licence
            result.append(payload)
        return result

    def _preferred(self) -> list[dict[str, object]]:
        """Default order: Gemini, xAI, Groq, Hugging Face. Only configured models."""
        models = self.available_models()
        order = {"gemini": 0, "xai": 1, "groq": 2, "huggingface": 3}
        default_hosted = f"{PUBLIC_ID_PREFIX}{self.settings.hf_hosted_default_model.strip()}"

        def key(item: dict[str, object]) -> tuple[int, int, str]:
            hosted_first = (
                0
                if str(item["id"]) == default_hosted and item["provider"] == "huggingface"
                else 1
            )
            return order.get(str(item["provider"]), 9), hosted_first, str(item["id"])

        return sorted(models, key=key)

    def default_model(self, vision: bool = False) -> str | None:
        for model in self._preferred():
            if vision and not model["vision"]:
                continue
            return str(model["id"])
        return None

    def default_model_info(self, vision: bool = False) -> dict[str, object] | None:
        for model in self._preferred():
            if vision and not model["vision"]:
                continue
            return model
        return None

    def info_for(self, model_id: str) -> dict[str, object] | None:
        for model in self.available_models():
            if model["id"] == model_id:
                return model
        return None

    def resolve(self, model_id: str | None, vision: bool = False) -> tuple[ChatProvider, str]:
        model = self.resolve_info(model_id, vision)
        return self.provider(str(model["provider"])), str(model["remote_id"])

    def resolve_info(self, model_id: str | None, vision: bool = False) -> dict[str, object]:
        models = self.available_models()
        if not models:
            raise ProviderUnavailable(
                "No AI provider is configured. Add XAI_API_KEY, GEMINI_API_KEY, GROQ_API_KEY "
                "or HF_TOKEN with HF_HOSTED_ENABLED=true on the server."
            )
        chosen = model_id or self.default_model(vision)
        for model in models:
            if model["id"] != chosen:
                continue
            if vision and not model["vision"]:
                raise AppError(
                    "model_not_multimodal",
                    "The selected model cannot read images. Choose a vision model.",
                    400,
                )
            return model
        known_ids = [str(m["id"]) for m in models]
        raise AppError(
            "model_not_available",
            f"Model '{model_id}' is not enabled. Available: {', '.join(known_ids)}.",
            400,
        )

    def fallback_for(self, vision: bool) -> dict[str, object] | None:
        """Return a different configured model with the same capability, if allowed."""
        if not self.settings.allow_provider_fallback:
            return None
        return self.default_model_info(vision)

    def model_id_for(self, model_id: str | None, vision: bool = False) -> str:
        if model_id:
            return model_id
        return self.default_model(vision) or ""

    def catalog_public(self) -> dict[str, object]:
        return {
            "models": self.available_models(),
            "default": self.default_model(),
            "default_vision": self.default_model(vision=True),
            "fallback_enabled": self.settings.allow_provider_fallback,
            "hosted_discovery": {
                "enabled": self.settings.hf_hosted_configured,
                "models": [
                    {
                        "id": hosted.public_id,
                        "provider": hosted.provider,
                        "provider_model_id": hosted.provider_model_id,
                        "licence": hosted.licence,
                    }
                    for hosted in self.hf_catalog.models()
                ],
                "errors": self.hf_catalog.errors(),
                "last_checked": self.hf_catalog.checked_at(),
            },
        }

    async def ensure_huggingface_catalog(self, refresh: bool = False) -> None:
        """Refresh the validated hosted catalog. Never raises."""
        provider = self.providers.get("huggingface")
        if not isinstance(provider, HuggingFaceProvider) or not provider.configured:
            return
        if not refresh and not self.hf_catalog.stale(
            float(self.settings.provider_health_ttl_seconds)
        ):
            return
        try:
            await asyncio.wait_for(provider.discover(), timeout=25.0)
        except Exception:  # noqa: BLE001 - discovery must not break startup or listing
            logger.exception("huggingface_discovery_failed")

    async def health(self, refresh: bool = False) -> dict[str, object]:
        now = time.monotonic()
        ttl = max(30, self.settings.provider_health_ttl_seconds)
        if not refresh and self._health and now - self._health_checked < ttl:
            return dict(self._health)

        async def check(name: str, provider: ChatProvider, configured: bool) -> tuple[str, dict[str, object]]:
            models = [
                model
                for model in self.available_models()
                if model["provider"] == name
            ]
            if not configured:
                return name, {
                    "configured": False,
                    "available": False,
                    "credentials_valid": False,
                    "model_verified": False,
                    "error": "No API key configured.",
                    "capabilities": [],
                    "models": [],
                    "last_checked": None,
                }
            available = False
            error: str | None = None
            try:
                available = await asyncio.wait_for(provider.health_check(), timeout=12.0)
            except Exception:  # noqa: BLE001 - provider health must never raise
                available = False
            if not available:
                error = "Provider did not answer the health check."
            return name, {
                "configured": True,
                "available": available,
                "credentials_valid": available,
                "model_verified": False,
                "error": error,
                "capabilities": sorted(
                    {
                        capability
                        for model in models
                        for capability in ("text", "vision", "streaming")
                        if model.get(capability)
                    }
                ),
                "models": [
                    {"id": model["id"], "remote_id": model["remote_id"], "vision": model["vision"]}
                    for model in models
                ],
                "last_checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }

        configured = self.settings.provider_configuration()
        results = await asyncio.gather(
            *(check(name, provider, configured[name]) for name, provider in self.providers.items())
        )
        self._health = dict(results)
        self._health_checked = now
        return dict(self._health)

    async def close(self) -> None:
        for provider in self.providers.values():
            await provider.aclose()
