from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.errors import AppError, ProviderUnavailable
from app.providers.router import ModelRouter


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


def test_catalog_distinguishes_all_three_providers() -> None:
    models = ModelRouter(settings()).available_models()
    providers = {model["provider"] for model in models}
    assert providers == {"xai", "gemini", "groq"}
    groq = next(model for model in models if model["id"] == "dk_gamma")
    assert groq["remote_id"] == "qwen/qwen3.8-27b"
    assert groq["vision"] is True
    assert groq["streaming"] is True
    assert groq["text"] is True


def test_only_configured_providers_are_advertised() -> None:
    router = ModelRouter(settings(groq_api_key="", gemini_api_key=""))
    models = router.available_models()
    assert models
    assert {model["provider"] for model in models} == {"xai"}


def test_no_provider_raises_clear_error() -> None:
    router = ModelRouter(settings(xai_api_key="", gemini_api_key="", groq_api_key=""))
    with pytest.raises(ProviderUnavailable) as error:
        router.resolve(None)
    assert "XAI_API_KEY" in error.value.message


def test_vision_request_rejects_text_only_model() -> None:
    router = ModelRouter(settings())
    with pytest.raises(AppError) as error:
        router.resolve("groq-text", vision=True)
    assert error.value.code == "model_not_multimodal"


def test_unknown_model_is_not_silently_replaced() -> None:
    router = ModelRouter(settings())
    with pytest.raises(AppError) as error:
        router.resolve("gpt-4o")
    assert error.value.code == "model_not_available"


def test_fallback_is_off_by_default_and_opt_in_otherwise() -> None:
    router = ModelRouter(settings())
    assert router.fallback_for(vision=True) is None
    allowed = ModelRouter(settings(allow_provider_fallback=True))
    fallback = allowed.fallback_for(vision=True)
    assert fallback is not None
    assert fallback["vision"] is True
    assert fallback["free_tier"] is True


def test_generic_fallback_never_selects_a_paid_provider() -> None:
    allowed = ModelRouter(
        settings(
            allow_provider_fallback=True,
            gemini_api_key="",
            groq_api_key="",
            xai_api_key="xai-key",
        )
    )
    assert allowed.fallback_for(vision=True) is None
    assert allowed.fallback_for(vision=True, allow_paid=True) is not None
