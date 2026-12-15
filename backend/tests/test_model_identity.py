"""Phase 10.0 model identity registry tests (no live provider calls)."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.errors import AppError
from app.providers.huggingface import HostedModel
from app.providers.router import ModelRouter
from app.services.model_identity import (
    CURATED_IDENTITIES,
    CURATED_MODEL_IDS,
    IDENTITY_BY_ID,
    curated_identities_payload,
    resolve_identity_id,
)


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        xai_api_key="xai-key",
        gemini_api_key="gemini-key",
        groq_api_key="groq-key",
        database_url="",
    )
    values.update(overrides)
    return Settings(**values)


def test_exact_four_identities_and_spelling() -> None:
    assert CURATED_MODEL_IDS == ("dk_alpha", "dk_beta", "dk_gamma", "dk_delta")
    for identity in CURATED_IDENTITIES:
        assert identity.label() == identity.id
        assert identity.id == identity.id.lower()
        assert "detla" not in identity.id
        assert identity.id.startswith("dk_")


def test_provider_and_underlying_model_mappings() -> None:
    defaults = {model["id"]: model for model in ModelRouter(settings()).available_models()}
    assert defaults["dk_alpha"]["provider"] == "gemini"
    assert defaults["dk_alpha"]["remote_id"] == "gemini-3.8-flash"
    assert defaults["dk_alpha"]["vision"] is True
    assert defaults["dk_alpha"]["preview"] is False
    assert defaults["dk_beta"]["provider"] == "groq"
    assert defaults["dk_beta"]["remote_id"] == "openai/gpt-oss-120b"
    assert defaults["dk_beta"]["vision"] is False
    assert defaults["dk_gamma"]["provider"] == "groq"
    assert defaults["dk_gamma"]["remote_id"] == "qwen/qwen3.8-27b"
    assert defaults["dk_gamma"]["vision"] is True
    assert defaults["dk_gamma"]["preview"] is True

    custom = {
        model["id"]: model
        for model in ModelRouter(
            settings(gemini_model="gemini-custom", groq_text_model="text-custom")
        ).available_models()
    }
    assert custom["dk_alpha"]["remote_id"] == "gemini-custom"
    assert custom["dk_alpha"]["provider_model_id"] == "gemini-custom"
    assert custom["dk_alpha"]["underlying_model"] == "gemini-custom"
    # Unknown configured IDs must not inherit unsupported vision claims.
    assert custom["dk_alpha"]["vision"] is False
    assert custom["dk_alpha"]["context_window"] == 32_000
    assert custom["dk_beta"]["remote_id"] == "text-custom"
    assert custom["dk_beta"]["vision"] is False
    assert custom["dk_beta"]["curated"] is True
    assert custom["dk_beta"]["identity"] == "dk_beta"
    assert custom["dk_beta"]["document_context"] is True
    assert custom["dk_beta"]["audio_generation"] is False
    assert custom["dk_beta"]["image_generation"] is False


def test_configured_vision_slot_text_model_loses_vision_and_preview_claim() -> None:
    router = ModelRouter(settings(groq_vision_model="openai/gpt-oss-120b"))
    models = {model["id"]: model for model in router.available_models()}
    assert models["dk_gamma"]["vision"] is False
    assert models["dk_gamma"]["preview"] is False
    with pytest.raises(AppError) as error:
        router.resolve("dk_gamma", vision=True)
    assert error.value.code == "model_not_multimodal"
    identity = {item["id"]: item for item in curated_identities_payload(router.settings)}
    assert identity["dk_gamma"]["capabilities"]["image_input"] is False
    assert identity["dk_gamma"]["preview"] is False


def test_local_identity_is_browser_only_and_never_renamed_provider() -> None:
    payload = {item["id"]: item for item in curated_identities_payload(settings())}
    delta = payload["dk_delta"]
    assert delta["provider"] == "browser-local"
    assert delta["runtime"] == "browser-local"
    assert delta["underlying_model"] == "onnx-community/Qwen2.5-0.5B-Instruct"
    assert delta["capabilities"]["local"] is True
    assert delta["capabilities"]["image_input"] is False
    assert "local:qwen2.5-0.5b-instruct" in delta["legacy_ids"]
    router = ModelRouter(settings())
    assert all(model["id"] != "dk_delta" for model in router.available_models())
    with pytest.raises(AppError) as error:
        router.resolve("dk_delta")
    assert error.value.code == "model_local_only"


@pytest.mark.parametrize(
    "legacy,canonical",
    [
        ("gemini-3.8-flash", "dk_alpha"),
        ("groq-text", "dk_beta"),
        ("groq-vision", "dk_gamma"),
        ("local:qwen2.5-0.5b-instruct", "dk_delta"),
    ],
)
def test_legacy_ids_resolve_to_canonical_identity(legacy, canonical) -> None:
    assert resolve_identity_id(legacy, settings()) == canonical
    assert resolve_identity_id(canonical, settings()) == canonical
    assert resolve_identity_id("retired-model", settings()) is None


def test_legacy_chat_ids_still_execute_curated_models() -> None:
    router = ModelRouter(settings())
    provider, remote = router.resolve("gemini-3.8-flash")
    assert provider.name == "gemini"
    assert remote == "gemini-3.8-flash"
    provider, remote = router.resolve("groq-text")
    assert provider.name == "groq"
    assert remote == "openai/gpt-oss-120b"
    info = router.info_for("groq-vision")
    assert info is not None and info["id"] == "dk_gamma"


def test_catalogue_includes_identities_and_feature_capabilities() -> None:
    router = ModelRouter(settings())
    public = router.catalog_public()
    ids = [item["id"] for item in public["identities"]]
    assert ids == ["dk_alpha", "dk_beta", "dk_gamma", "dk_delta"]
    previews = {item["id"]: item["preview"] for item in public["identities"]}
    assert previews == {"dk_alpha": False, "dk_beta": False, "dk_gamma": True, "dk_delta": False}
    feature = public["feature_capabilities"]
    assert feature["image_generation"]["provider"] == "cloudflare"
    assert feature["image_generation"]["user_initiated_only"] is True
    assert feature["audio"]["chat_compatible"] is False
    serialized = str(public)
    for secret in ("gemini-key", "groq-key", "xai-key"):
        assert secret not in serialized


def test_discovered_hosted_models_keep_their_own_identity() -> None:
    router = ModelRouter(
        settings(
            hf_token="hf_test_token",
            hf_hosted_enabled=True,
            hf_hosted_allowed_models="meta-llama/Llama-3.3-70B-Instruct",
        )
    )
    hosted = HostedModel(
        public_id="hf:meta-llama/Llama-3.3-70B-Instruct",
        hf_model_id="meta-llama/Llama-3.3-70B-Instruct",
        provider="together",
        provider_model_id="meta-llama/Llama-3.3-70B-Instruct-Turbo",
        licence="llama3.3",
        vision=False,
        context_window=128_000,
        max_output_tokens=4_096,
        task="conversational",
    )
    router.hf_catalog.replace([hosted], {})
    models = {model["id"]: model for model in router.available_models()}
    assert hosted.public_id in models
    assert models[hosted.public_id]["curated"] is False
    assert models[hosted.public_id]["identity"] == hosted.public_id
    assert models[hosted.public_id]["provider"] == "huggingface"
    assert resolve_identity_id(hosted.public_id, router.settings) is None


def test_xai_provider_and_model_id_are_preserved() -> None:
    router = ModelRouter(settings(xai_model="grok-test"))
    models = {model["id"]: model for model in router.available_models()}
    assert "grok-test" in models
    assert models["grok-test"]["provider"] == "xai"
    assert models["grok-test"]["curated"] is False
    assert models["grok-test"]["vision"] is False
    assert models["grok-test"]["context_window"] == 32_000


def test_missing_provider_configuration_marks_identity_unavailable() -> None:
    payload = {
        item["id"]: item
        for item in curated_identities_payload(settings(groq_api_key="", gemini_api_key=""))
    }
    assert payload["dk_alpha"]["configured"] is False
    assert payload["dk_alpha"]["availability"] == "not_configured"
    assert payload["dk_beta"]["configured"] is False
    assert payload["dk_gamma"]["configured"] is False
    assert payload["dk_delta"]["configured"] is True
    assert payload["dk_delta"]["availability"] == "browser-local"


def test_unknown_and_legacy_identities_are_handled_safely() -> None:
    assert IDENTITY_BY_ID["dk_gamma"].provider == "groq"
    assert resolve_identity_id("DK-Alpha", settings()) is None
    assert resolve_identity_id("dk_detla", settings()) is None
    with pytest.raises(AppError) as error:
        ModelRouter(settings()).resolve("dk_detla")
    assert error.value.code == "model_not_available"
