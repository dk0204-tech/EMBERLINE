from __future__ import annotations

import pytest

from app.core.errors import AppError, ProviderUnavailable
from app.core.config import Settings
from app.providers.router import ModelRouter


def router(**kwargs) -> ModelRouter:
    defaults = {"_env_file": None, "gemini_api_key": "", "groq_api_key": "", "database_url": ""}
    defaults.update(kwargs)
    return ModelRouter(Settings(**defaults))


def test_no_provider_configured() -> None:
    r = router()
    assert r.available_models() == []
    with pytest.raises(ProviderUnavailable):
        r.resolve(None)


def test_only_configured_provider_is_listed() -> None:
    r = router(groq_api_key="gsk-test")
    ids = [m["id"] for m in r.available_models()]
    assert ids == ["dk_beta", "dk_gamma"]
    assert r.default_model() == "dk_beta"


def test_unknown_model_is_rejected() -> None:
    r = router(gemini_api_key="key")
    with pytest.raises(AppError) as error:
        r.resolve("gpt-4o-paid")
    assert error.value.code == "model_not_available"
    assert error.value.status_code == 400


def test_vision_requires_vision_model() -> None:
    r = router(groq_api_key="gsk-test")
    with pytest.raises(AppError) as error:
        r.resolve("groq-text", vision=True)
    assert error.value.code == "model_not_multimodal"


def test_resolve_maps_public_id_to_remote_model() -> None:
    r = router(gemini_api_key="key", gemini_model="gemini-3.8-flash")
    provider, remote = r.resolve("dk_alpha", vision=True)
    assert provider.name == "gemini"
    assert remote == "gemini-3.8-flash"
    # Legacy ids keep resolving to the same curated identity.
    provider, legacy_remote = r.resolve("gemini-3.8-flash", vision=True)
    assert provider.name == "gemini"
    assert legacy_remote == "gemini-3.8-flash"


def test_disabled_gemini_is_not_silently_replaced() -> None:
    r = router(groq_api_key="gsk-test")
    with pytest.raises(AppError) as error:
        r.resolve("gemini-3.8-flash")
    assert error.value.code == "model_not_available"
