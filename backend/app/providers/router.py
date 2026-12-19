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
from app.services.generation_profiles import generation_metadata
from app.services.model_identity import (
    curated_identities_payload,
    feature_capabilities_payload,
    hosted_model_profile,
    legacy_ids_for,
    resolve_identity_id,
)
from app.services.model_status import (
    STATUS_LABELS,
    InferenceVerificationStore,
    catalogue_state,
)

VISION_TYPES = ("image/png", "image/jpeg", "image/webp")

logger = logging.getLogger("emberline.router")


def _gemini_models(settings: Settings) -> list[ModelInfo]:
    if not settings.gemini_api_key:
        return []
    profile = hosted_model_profile(settings.gemini_model)
    return [
        ModelInfo(
            id="dk_alpha",
            label="dk_alpha",
            provider="gemini",
            capabilities=ModelCapabilities(
                vision=profile.vision,
                image_types=profile.image_types,
                context_window=profile.context_window,
                max_output_tokens=profile.max_output_tokens,
                document_context=profile.document_context,
            ),
            description="Curated Emberline multimodal model for text and image understanding.",
            free_tier=True,
            identity="dk_alpha",
            curated=True,
            legacy_ids=tuple(dict.fromkeys(("gemini-3.8-flash", settings.gemini_model))),
            preview=profile.preview,
        )
    ]


def _xai_capabilities(model_id: str) -> ModelCapabilities:
    model = model_id.strip()
    if model == "grok-4.7":
        return ModelCapabilities(
            vision=True,
            image_types=VISION_TYPES,
            context_window=500_000,
            max_output_tokens=16_384,
        )
    if model.startswith(("grok-3", "grok-4")):
        # Known Grok family image input, but unknown limits fail conservative.
        return ModelCapabilities(vision=True, image_types=VISION_TYPES)
    return ModelCapabilities()


def _xai_models(settings: Settings) -> list[ModelInfo]:
    if not settings.xai_api_key:
        return []
    return [
        ModelInfo(
            id=settings.xai_model,
            label=f"Grok · {settings.xai_model}",
            provider="xai",
            capabilities=_xai_capabilities(settings.xai_model),
            description="xAI Grok model, configured by XAI_MODEL. Billed through xAI credits.",
            free_tier=False,
        )
    ]


def _groq_models(settings: Settings) -> list[ModelInfo]:
    if not settings.groq_api_key:
        return []
    entries: list[ModelInfo] = []
    for identity, legacy, remote, description in (
        (
            "dk_beta",
            "groq-text",
            settings.groq_text_model,
            "Curated Emberline fast text model for general conversation and code.",
        ),
        (
            "dk_gamma",
            "groq-vision",
            settings.groq_vision_model,
            "Curated Emberline vision model for image understanding and documents.",
        ),
    ):
        profile = hosted_model_profile(remote)
        entries.append(
            ModelInfo(
                id=identity,
                label=identity,
                provider="groq",
                capabilities=ModelCapabilities(
                    vision=profile.vision,
                    image_types=profile.image_types,
                    context_window=profile.context_window,
                    max_output_tokens=profile.max_output_tokens,
                    document_context=profile.document_context,
                ),
                description=description,
                free_tier=True,
                identity=identity,
                curated=True,
                legacy_ids=(legacy,),
                preview=profile.preview,
            )
        )
    return entries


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
        # Model verification comes from provider metadata endpoints only.
        self._verification: dict[tuple[str, str], tuple[str, float]] = {}
        self._verification_lock = asyncio.Lock()
        self.inference_verification = InferenceVerificationStore(
            settings.hf_inference_verification_file
        )
        # At most one background catalogue refresh runs at a time.
        self._discovery_task: asyncio.Task[None] | None = None
        # Forced refreshes are single-flight and rate limited by the caller.
        self._forced_refresh_lock = asyncio.Lock()
        self._forced_health_lock = asyncio.Lock()
        self._last_forced_refresh = 0.0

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
                if model.identity == "dk_beta"
                else self.settings.groq_vision_model
            )
            pairs.append((model, remote))
        pairs.extend(
            (info, hosted.routing_model)
            for info, hosted in _huggingface_models(self.settings, self.hf_catalog)
        )
        return pairs

    def _provider_available(self, provider: str) -> bool | None:
        health = self._health.get(provider)
        if not health or not health.get("configured"):
            return None
        return bool(health.get("available"))

    def _verification_status(self, provider: str, model_id: str, remote_id: str) -> str:
        """Return verified, unverified or unavailable from cached metadata.

        A model is never marked unavailable only because it was not checked.
        """
        if provider == "huggingface":
            if self.hf_catalog.get(model_id) is None:
                return "unavailable"
            return "verified" if self.hf_catalog.checked_at() else "unverified"
        entry = self._verification.get((provider, remote_id))
        if entry is None:
            return "unverified"
        status, checked = entry
        if time.monotonic() - checked > max(30, self.settings.provider_health_ttl_seconds):
            return "unverified"
        return status

    def _verification_checked_at(self, provider: str, remote_id: str) -> str | None:
        if provider == "huggingface":
            return self.hf_catalog.checked_at()
        entry = self._verification.get((provider, remote_id))
        if entry is None:
            return None
        checked = entry[1]
        wall = time.time() - max(0.0, time.monotonic() - checked)
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wall))

    def available_models(self) -> list[dict[str, object]]:
        result: list[dict[str, object]] = []
        for info, remote_id in self._catalog():
            payload = info.as_dict()
            payload["remote_id"] = remote_id
            payload["underlying_model"] = remote_id
            payload["configured"] = True
            provider_name = str(payload["provider"])
            payload["generation"] = generation_metadata(
                info.identity or info.id,
                provider_name,
                remote_id,
                context_window=info.capabilities.context_window,
                max_output_tokens=info.capabilities.max_output_tokens,
            )
            provider_available = self._provider_available(provider_name)
            verification = self._verification_status(provider_name, info.id, remote_id)
            execution_status, unavailable_reason = self._execution_state(
                provider_available, verification
            )
            payload["provider_available"] = provider_available
            payload["model_verified"] = verification == "verified"
            payload["verification_status"] = verification
            payload["execution_status"] = execution_status
            payload["unavailable_reason"] = unavailable_reason
            # Separate levels. Metadata never proves that inference works.
            payload["connectivity_verified"] = provider_available
            payload["model_id_verified"] = (
                verification == "verified" if provider_name != "huggingface" else False
            )
            payload["hosted_mapping_validated"] = (
                verification == "verified" if provider_name == "huggingface" else None
            )
            provider_model_id = remote_id
            inference_provider = provider_name
            if info.curated:
                payload["provider_model_id"] = remote_id
                # Frontend can show concise provider metadata without secrets.
                payload["curated_provider"] = provider_name
            if provider_name == "huggingface":
                hosted = self.hf_catalog.get(info.id)
                if hosted is not None:
                    provider_model_id = hosted.provider_model_id
                    inference_provider = hosted.provider
                    payload["provider_model_id"] = hosted.provider_model_id
                    payload["hosted_provider"] = hosted.provider
                    payload["provider_status"] = "live"
                    payload["licence"] = hosted.licence
            inference = self.inference_verification.latest(
                info.id, inference_provider, provider_model_id
            )
            inference_success = (
                inference if inference and inference.get("status") == "success" else None
            )
            state = catalogue_state(
                verification, provider_available, inference_success is not None
            )
            payload["inference_verified"] = inference_success is not None
            payload["inference_verified_at"] = (
                inference_success.get("checked_at") if inference_success else None
            )
            payload["last_inference_attempt"] = inference
            payload["verification_checked_at"] = self._verification_checked_at(
                provider_name, remote_id
            )
            health = self._health.get(provider_name)
            payload["provider_last_checked"] = (
                health.get("last_checked") if isinstance(health, dict) else None
            )
            payload["status"] = state
            payload["status_label"] = STATUS_LABELS.get(state, state)
            payload["status_reason"] = (
                payload["unavailable_reason"]
                if state == "UNAVAILABLE"
                else "metadata verification is incomplete"
                if state == "CONFIGURED_UNVERIFIED"
                else None
            )
            payload["verification_level"] = (
                "inference"
                if inference_success is not None
                else self._verification_level(
                    provider_name, verification, provider_available
                )
            )
            result.append(payload)
        return result

    @staticmethod
    def _execution_state(
        provider_available: bool | None, verification: str
    ) -> tuple[str, str | None]:
        """Return execution_status and the reason when it is not available.

        A configured model is never called available until metadata verified
        its id. It stays selectable in every state except a known failure.
        """
        if provider_available is False:
            return "unavailable", "provider_unavailable"
        if verification == "unavailable":
            return "unavailable", "model_id_missing"
        if verification == "verified":
            return "available", None
        return "configured_unverified", None

    @staticmethod
    def _verification_level(
        provider: str, verification: str, provider_available: bool | None
    ) -> str:
        if verification != "verified":
            return "connectivity" if provider_available is True else "none"
        return "hosted_mapping" if provider == "huggingface" else "model_id"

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
        canonical = resolve_identity_id(model_id, self.settings) or model_id
        for model in self.available_models():
            if model["id"] == canonical:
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
        if model_id:
            canonical = resolve_identity_id(model_id, self.settings)
            if canonical == "dk_delta":
                raise AppError(
                    "model_local_only",
                    "dk_delta runs locally in your browser and cannot execute on the server.",
                    400,
                )
            if canonical is None:
                # Non-curated executable entries (xAI, hosted Hugging Face ids)
                # keep their own stable ids and are never renamed.
                if any(str(m["id"]) == model_id for m in models):
                    canonical = model_id
                else:
                    known_ids = [str(m["id"]) for m in models]
                    raise AppError(
                        "model_not_available",
                        f"Model '{model_id}' is not enabled. Available: {', '.join(known_ids)}.",
                        400,
                    )
            chosen = canonical
        else:
            chosen = self.default_model(vision)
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

    def fallback_for(
        self,
        vision: bool,
        exclude: str | None = None,
        *,
        allow_paid: bool = False,
    ) -> dict[str, object] | None:
        """Return a different configured model with the same capability, if allowed.

        The generic fallback switch never authorizes a paid provider switch.
        A non-free candidate needs a separate explicit paid consent path.
        """
        if not self.settings.allow_provider_fallback:
            return None
        for candidate in self._preferred():
            if vision and not candidate["vision"]:
                continue
            if exclude and candidate["id"] == exclude:
                continue
            if not allow_paid and candidate.get("free_tier") is not True:
                continue
            return candidate
        return None

    def model_id_for(self, model_id: str | None, vision: bool = False) -> str:
        if model_id:
            return resolve_identity_id(model_id, self.settings) or model_id
        return self.default_model(vision) or ""

    def catalog_public(self) -> dict[str, object]:
        return {
            "models": self.available_models(),
            "identities": curated_identities_payload(self.settings),
            "feature_capabilities": feature_capabilities_payload(self.settings),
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
                "stale": self.hf_catalog.stale(
                    float(self.settings.provider_health_ttl_seconds)
                ),
                "refreshing": self._catalog_refreshing(),
                "last_error": self.hf_catalog.last_error(),
            },
        }

    def _catalog_refreshing(self) -> bool:
        return self._discovery_task is not None and not self._discovery_task.done()

    async def ensure_huggingface_catalog(self, refresh: bool = False) -> None:
        """Keep the hosted catalogue fresh without blocking model listing.

        A normal call returns the cached catalogue at once and starts one
        background refresh when the cache is stale. ``refresh=True`` is the
        explicit operator request and waits for the result.
        """
        provider = self.providers.get("huggingface")
        if not isinstance(provider, HuggingFaceProvider) or not provider.configured:
            return
        if refresh:
            await self.force_huggingface_refresh()
            return
        if not self.hf_catalog.stale(float(self.settings.provider_health_ttl_seconds)):
            return
        if self._catalog_refreshing():
            return
        self._discovery_task = asyncio.ensure_future(self._background_refresh())

    async def force_huggingface_refresh(self) -> None:
        """Run one explicit refresh. Never runs concurrently with another.

        The caller applies the strict per-identity rate limit. A cooldown also
        stops a second outbound refresh in a tight loop.
        """
        provider = self.providers.get("huggingface")
        if not isinstance(provider, HuggingFaceProvider) or not provider.configured:
            return
        interval = max(0.0, float(self.settings.refresh_min_interval_seconds))
        if interval and self._last_forced_refresh:
            remaining = interval - (time.monotonic() - self._last_forced_refresh)
            if remaining > 0:
                raise AppError(
                    "refresh_too_soon",
                    f"A forced refresh ran recently. Try again in {int(remaining) + 1} seconds.",
                    429,
                )
        if self._forced_refresh_lock.locked():
            raise AppError(
                "refresh_in_progress", "A forced refresh is already running.", 409
            )
        await self._forced_refresh_lock.acquire()
        try:
            await self._refresh_huggingface_catalog()
            self._last_forced_refresh = time.monotonic()
        finally:
            self._forced_refresh_lock.release()

    async def _background_refresh(self) -> None:
        try:
            await self._refresh_huggingface_catalog()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - listing must never break
            # Log the class only: an upstream message can contain request details.
            logger.warning(
                "huggingface_background_refresh_failed error=%s", type(exc).__name__
            )

    async def _refresh_huggingface_catalog(self) -> None:
        provider = self.providers.get("huggingface")
        if not isinstance(provider, HuggingFaceProvider) or not provider.configured:
            return
        try:
            await asyncio.wait_for(provider.discover(), timeout=25.0)
        except asyncio.TimeoutError:
            self.hf_catalog.mark_failure("hf_timeout")
            logger.warning("huggingface_discovery_timeout")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - discovery must not break startup or listing
            self.hf_catalog.mark_failure("hf_discovery_failed")
            # No exception text: it can echo upstream request details.
            logger.warning("huggingface_discovery_failed error=%s", type(exc).__name__)

    async def wait_for_catalog_refresh(self) -> None:
        """Wait for the running background refresh, if there is one."""
        task = self._discovery_task
        if task is None:
            return
        try:
            await task
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - caller only wants the result
            return

    async def verify_models(self) -> None:
        """Check configured model ids against provider metadata endpoints.

        No inference request is made. A failed metadata call leaves every
        model unverified instead of claiming that it is unavailable.
        """
        async with self._verification_lock:
            now = time.monotonic()
            for name, provider in self.providers.items():
                if name == "huggingface" or not getattr(provider, "configured", False):
                    continue
                try:
                    ids = await asyncio.wait_for(provider.model_ids(), timeout=10.0)
                except Exception:  # noqa: BLE001 - verification must never raise
                    ids = None
                for info, remote_id in self._catalog():
                    if info.provider != name:
                        continue
                    if ids is None:
                        status = "unverified"
                    elif remote_id in ids:
                        status = "verified"
                    else:
                        status = "unavailable"
                    self._verification[(name, remote_id)] = (status, now)

    async def health(self, refresh: bool = False) -> dict[str, object]:
        now = time.monotonic()
        ttl = max(30, self.settings.provider_health_ttl_seconds)
        if not refresh and self._health and now - self._health_checked < ttl:
            return dict(self._health)
        if refresh:
            if self._forced_health_lock.locked():
                raise AppError(
                    "refresh_in_progress", "A forced refresh is already running.", 409
                )
            await self._forced_health_lock.acquire()
        try:
            return await self._health_pass(now)
        finally:
            if refresh:
                self._forced_health_lock.release()

    async def _health_pass(self, now: float) -> dict[str, object]:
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
            verified = [
                model
                for model in models
                if model.get("verification_status") == "verified"
            ]
            inference_verified = [
                model for model in models if model.get("inference_verified")
            ]
            return name, {
                "configured": True,
                "available": available,
                "credentials_valid": available,
                "model_verified": bool(verified),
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
                    {
                        "id": model["id"],
                        "remote_id": model["remote_id"],
                        "vision": model["vision"],
                        "model_verified": model["model_verified"],
                        "verification_status": model["verification_status"],
                        "execution_status": model["execution_status"],
                        "status": model["status"],
                        "status_label": model["status_label"],
                        "inference_verified": model["inference_verified"],
                        "inference_verified_at": model["inference_verified_at"],
                    }
                    for model in models
                ],
                "inference_verified": bool(inference_verified),
                "last_checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }

        await self.verify_models()

        configured = self.settings.provider_configuration()
        results = await asyncio.gather(
            *(check(name, provider, configured[name]) for name, provider in self.providers.items())
        )
        self._health = dict(results)
        self._health_checked = now
        return dict(self._health)

    async def close(self) -> None:
        task = self._discovery_task
        self._discovery_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001 - shutdown is best effort
                pass
        for provider in self.providers.values():
            await provider.aclose()
