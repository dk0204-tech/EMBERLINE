"""Phase 5 model activation and verification tests. All network is avoided."""

from __future__ import annotations

import json

import pytest

from app.core.config import Settings
from app.core.rate_limit import limiter
from app.providers.huggingface import HostedModel
from app.providers.router import ModelRouter
from app.services.model_status import (
    InferenceVerificationStore,
    append_verification,
    attempt_status_for_code,
    catalogue_state,
    configuration_for,
    hub_state,
    status_payload,
)

REPO = "org/Test-Model"
PUBLIC = f"hf:{REPO}"
CHECKED = "2026-12-14T10:00:00Z"


def settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        hf_token="",
        database_url="",
        hub_cache_ttl_seconds=300,
    )
    values.update(overrides)
    return Settings(**values)


def hub_model(**overrides) -> dict[str, object]:
    model: dict[str, object] = {
        "id": REPO,
        "author": "org",
        "task": "text-generation",
        "library": "transformers",
        "licence": "apache-2.0",
        "gated": False,
        "compatibility": "DISCOVERABLE",
        "hosted_ready": False,
        "hosted_available": False,
        "local_candidate": False,
        "provider_count": 0,
        "providers": [],
        "downloads": 1,
        "likes": 1,
    }
    model.update(overrides)
    return model


def executable(**overrides) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": PUBLIC,
        "provider": "huggingface",
        "remote_id": f"{REPO}:together",
        "provider_model_id": "org/test-provider-model",
        "provider_available": None,
        "provider_last_checked": None,
        "verification_status": "verified",
        "unavailable_reason": None,
    }
    entry.update(overrides)
    return entry


def record(**overrides) -> dict[str, object]:
    value: dict[str, object] = {
        "model_id": PUBLIC,
        "repo_id": REPO,
        "provider": "together",
        "provider_model_id": "org/test-provider-model",
        "checked_at": CHECKED,
        "status": "success",
        "response_status": 200,
        "duration_ms": 321,
        "error_code": None,
    }
    value.update(overrides)
    return value


# ------------------------------- lifecycle ----------------------------------


def test_discovered_model_is_not_executable() -> None:
    state = hub_state(hub_model(), None, False, False, False)
    assert state == "DISCOVERED"
    status = status_payload(state, hub_model(), None, None, None, None)
    assert status["readiness"]["discovery_confirmed"] is True
    assert status["readiness"]["hosted_execution_configured"] is False
    assert status["readiness"]["inference_tested"] is False


def test_hosted_ready_and_configuration_required_are_distinct() -> None:
    model = hub_model(
        compatibility="HOSTED READY",
        hosted_ready=True,
        hosted_available=True,
        provider_count=1,
        providers=[{"name": "together", "status": "live"}],
    )
    assert hub_state(model, None, False, False, False) == "HOSTED_READY"
    assert hub_state(model, None, False, True, False) == "CONFIGURATION_REQUIRED"
    assert hub_state(model, None, False, True, True) == "CONFIGURATION_REQUIRED"


def test_gated_and_unsupported_models_are_unavailable() -> None:
    assert hub_state(hub_model(compatibility="GATED"), None, False, False, False) == "UNAVAILABLE"
    assert (
        hub_state(hub_model(compatibility="UNSUPPORTED"), None, False, False, False)
        == "UNAVAILABLE"
    )


def test_configuration_required_has_copyable_snippet_without_secret() -> None:
    model = hub_model(
        compatibility="HOSTED READY",
        hosted_ready=True,
        hosted_available=True,
        provider_count=1,
        providers=[{"name": "together", "status": "live"}],
    )
    config = configuration_for(model)
    assert config is not None
    assert config["allowlist_entry"] == REPO
    assert config["optional_pinned_entry"] == f"{REPO}@together"
    assert f"HF_HOSTED_ALLOWED_MODELS={REPO}" in config["env"]
    assert "TOKEN" not in config["env"]
    assert "hf_" not in config["env"]


def test_configured_unverified_and_verified_are_distinct() -> None:
    assert catalogue_state("unverified", None, False) == "CONFIGURED_UNVERIFIED"
    assert catalogue_state("verified", None, False) == "MODEL_VERIFIED"
    assert catalogue_state("verified", True, False) == "MODEL_VERIFIED"
    assert catalogue_state("verified", None, True) == "INFERENCE_VERIFIED"
    assert catalogue_state("unavailable", None, False) == "UNAVAILABLE"
    assert catalogue_state("verified", False, True) == "UNAVAILABLE"


def test_unverified_hub_activation_is_configuration_unverified() -> None:
    entry = executable(verification_status="unverified")
    state = hub_state(hub_model(), entry, False, True, True)
    assert state == "CONFIGURED_UNVERIFIED"
    status = status_payload(state, hub_model(), entry, None, None, CHECKED)
    assert status["readiness"]["hosted_execution_configured"] is True
    assert status["readiness"]["model_id_confirmed"] is False
    assert "metadata verification" in status["reasons"][0]


def test_model_verified_never_becomes_inference_verified() -> None:
    entry = executable()
    state = hub_state(hub_model(), entry, False, True, True)
    assert state == "MODEL_VERIFIED"
    status = status_payload(state, hub_model(), entry, None, CHECKED, CHECKED)
    assert status["readiness"]["model_id_confirmed"] is True
    assert status["readiness"]["inference_tested"] is False
    assert status["timestamps"]["inference_verified_at"] is None


def test_inference_verified_requires_matching_success_record() -> None:
    entry = executable()
    state = hub_state(hub_model(), entry, True, True, True)
    status = status_payload(state, hub_model(), entry, record(), CHECKED, CHECKED)
    assert status["state"] == "INFERENCE_VERIFIED"
    assert status["readiness"]["inference_tested"] is True
    assert status["timestamps"]["inference_verified_at"] == CHECKED
    assert status["last_inference_attempt"]["status"] == "success"


def test_provider_outage_wins_over_previous_verification() -> None:
    entry = executable(provider_available=False, unavailable_reason="provider_unavailable")
    state = hub_state(hub_model(), entry, True, True, True)
    assert state == "UNAVAILABLE"
    status = status_payload(state, hub_model(), entry, record(), CHECKED, CHECKED)
    assert status["reasons"] == ["provider_unavailable"]


# --------------------------- verification records --------------------------


def test_record_round_trip_and_validation(tmp_path) -> None:
    target = tmp_path / "verifications.json"
    append_verification(str(target), record())
    store = InferenceVerificationStore(str(target))
    latest = store.latest(PUBLIC, "together", "org/test-provider-model")
    assert latest is not None
    assert latest["status"] == "success"
    assert store.success(PUBLIC, "together", "org/test-provider-model") is not None
    assert store.latest(PUBLIC, "other", "org/test-provider-model") is None
    assert store.latest(PUBLIC, "together", "other-model") is None
    assert json.loads(target.read_text())["verifications"][0]["checked_at"] == CHECKED


def test_record_store_ignores_secrets_prompts_and_malformed_data(tmp_path) -> None:
    target = tmp_path / "verifications.json"
    target.write_text(
        json.dumps(
            {
                "verifications": [
                    {
                        **record(),
                        "prompt": "private prompt",
                        "response": "private answer",
                        "token": "hf_secret",
                        "authorization": "Bearer secret",
                    },
                    {"model_id": "broken"},
                    record(status="not-a-status"),
                ]
            }
        ),
        encoding="utf-8",
    )
    store = InferenceVerificationStore(str(target))
    latest = store.latest(PUBLIC, "together", "org/test-provider-model")
    assert latest is not None
    serialized = json.dumps(latest)
    for value in ("private prompt", "private answer", "hf_secret", "Bearer secret"):
        assert value not in serialized
    assert store.success(PUBLIC, "together", "org/test-provider-model") is not None


def test_store_survives_missing_file() -> None:
    store = InferenceVerificationStore("/does/not/exist/verifications.json")
    assert store.latest(PUBLIC, "together", "org/test-provider-model") is None


def test_failed_record_does_not_verify_inference(tmp_path) -> None:
    target = tmp_path / "verifications.json"
    append_verification(
        str(target),
        record(status="timeout", response_status=504, error_code="hf_timeout"),
    )
    router_settings = settings(
        hf_token="token",
        hf_hosted_enabled=True,
        hf_hosted_allowed_models=REPO,
        hf_inference_verification_file=str(target),
    )
    router = ModelRouter(router_settings)
    router.hf_catalog.replace(
        [
            HostedModel(
                public_id=PUBLIC,
                hf_model_id=REPO,
                provider="together",
                provider_model_id="org/test-provider-model",
                task="text-generation",
                licence="apache-2.0",
            )
        ],
        {},
    )
    model = router.available_models()[0]
    assert model["inference_verified"] is False
    assert model["status"] == "MODEL_VERIFIED"
    assert model["last_inference_attempt"]["status"] == "timeout"


def test_success_record_reaches_inference_verified_in_catalogue(tmp_path) -> None:
    target = tmp_path / "verifications.json"
    append_verification(str(target), record())
    router = ModelRouter(
        settings(
            hf_token="token",
            hf_hosted_enabled=True,
            hf_hosted_allowed_models=REPO,
            hf_inference_verification_file=str(target),
        )
    )
    router.hf_catalog.replace(
        [
            HostedModel(
                public_id=PUBLIC,
                hf_model_id=REPO,
                provider="together",
                provider_model_id="org/test-provider-model",
                task="text-generation",
                licence="apache-2.0",
            )
        ],
        {},
    )
    model = router.available_models()[0]
    assert model["inference_verified"] is True
    assert model["inference_verified_at"] == CHECKED
    assert model["status"] == "INFERENCE_VERIFIED"
    assert model["status_label"] == "Inference verified"


def test_provider_mismatch_does_not_verify_inference(tmp_path) -> None:
    target = tmp_path / "verifications.json"
    append_verification(str(target), record(provider="deepinfra"))
    router = ModelRouter(
        settings(
            hf_token="token",
            hf_hosted_enabled=True,
            hf_hosted_allowed_models=REPO,
            hf_inference_verification_file=str(target),
        )
    )
    router.hf_catalog.replace(
        [
            HostedModel(
                public_id=PUBLIC,
                hf_model_id=REPO,
                provider="together",
                provider_model_id="org/test-provider-model",
                task="text-generation",
                licence="apache-2.0",
            )
        ],
        {},
    )
    model = router.available_models()[0]
    assert model["inference_verified"] is False
    assert model["status"] == "MODEL_VERIFIED"


def test_catalogue_outage_keeps_valid_status() -> None:
    router = ModelRouter(
        settings(hf_token="token", hf_hosted_enabled=True, hf_hosted_allowed_models=REPO)
    )
    router.hf_catalog.replace(
        [
            HostedModel(
                public_id=PUBLIC,
                hf_model_id=REPO,
                provider="together",
                provider_model_id="org/test-provider-model",
                task="text-generation",
                licence="apache-2.0",
            )
        ],
        {},
    )
    router.hf_catalog.mark_failure("hf_timeout")
    model = router.available_models()[0]
    assert model["status"] == "MODEL_VERIFIED"
    assert router.hf_catalog.last_error() == "hf_timeout"


# ------------------------------- API route ----------------------------------


class FakeHub:
    cache_ttl = 300

    def __init__(self, model: dict[str, object] | None = None) -> None:
        self.model = model or hub_model(
            compatibility="HOSTED READY",
            hosted_ready=True,
            hosted_available=True,
            provider_count=1,
            providers=[{"name": "together", "status": "live"}],
        )

    async def model_detail(self, _: str) -> dict[str, object]:
        return {
            "model": self.model,
            "repository_url": f"https://huggingface.co/{REPO}",
            "cached": False,
        }

    async def discover(self, **_kwargs: object) -> dict[str, object]:
        return {
            "items": [self.model],
            "next_cursor": None,
            "page_size": 1,
            "total": None,
            "sort": "downloads",
            "filters": {},
            "cached": False,
        }


async def test_detail_exposes_configuration_and_no_secret(client, settings) -> None:
    from app.main import app

    settings.hf_token = "phase5-secret-token"
    limiter.clear()
    app.state.hub = FakeHub()
    response = await client.get(f"/api/v1/models/discover/{REPO}")
    assert response.status_code == 200
    body = response.json()
    assert body["executable"] is False
    assert body["status"]["state"] == "HOSTED_READY"
    assert body["activation"]["mode"] == "allowlist_required"
    assert body["activation"]["configuration"]["allowlist_entry"] == REPO
    assert "phase5-secret-token" not in response.text
    assert "HF_TOKEN" not in body["activation"]["configuration"]["env"]


async def test_search_cards_receive_execution_status(client, settings) -> None:
    from app.main import app

    settings.hf_token = "token"
    settings.hf_hosted_enabled = True
    settings.hf_hosted_allowed_models = REPO
    router = ModelRouter(settings)
    router.hf_catalog.replace(
        [
            HostedModel(
                public_id=PUBLIC,
                hf_model_id=REPO,
                provider="together",
                provider_model_id="org/test-provider-model",
                task="text-generation",
                licence="apache-2.0",
            )
        ],
        {},
    )
    app.state.router = router
    app.state.hub = FakeHub()
    limiter.clear()
    response = await client.get("/api/v1/models/discover")
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["execution"]["executable"] is True
    assert item["execution"]["state"] == "MODEL_VERIFIED"
    assert item["execution"]["inference_verified"] is False


async def test_no_frontend_activation_route_exists(client, settings) -> None:
    from app.main import app

    app.state.hub = FakeHub()
    limiter.clear()
    response = await client.post(f"/api/v1/models/discover/{REPO}/activate")
    assert response.status_code in (404, 405)
    assert "activated" not in response.text.lower()


async def test_detail_with_inference_record_is_verified(client, settings, tmp_path) -> None:
    from app.main import app

    target = tmp_path / "verifications.json"
    append_verification(str(target), record())
    settings.hf_token = "token"
    settings.hf_hosted_enabled = True
    settings.hf_hosted_allowed_models = REPO
    settings.hf_inference_verification_file = str(target)
    router = ModelRouter(settings)
    router.hf_catalog.replace(
        [
            HostedModel(
                public_id=PUBLIC,
                hf_model_id=REPO,
                provider="together",
                provider_model_id="org/test-provider-model",
                task="text-generation",
                licence="apache-2.0",
            )
        ],
        {},
    )
    app.state.router = router
    app.state.hub = FakeHub()
    limiter.clear()
    response = await client.get(f"/api/v1/models/discover/{REPO}")
    assert response.status_code == 200
    body = response.json()
    assert body["status"]["state"] == "INFERENCE_VERIFIED"
    assert body["status"]["readiness"]["inference_tested"] is True
    assert body["status"]["timestamps"]["inference_verified_at"] == CHECKED


@pytest.mark.parametrize(
    "code,expected",
    [
        ("provider_auth_failed", "auth_failed"),
        ("hf_insufficient_credits", "insufficient_credits"),
        ("model_not_available", "model_unavailable"),
        ("hf_model_gated", "model_unavailable"),
        ("hf_timeout", "timeout"),
        ("provider_timeout", "timeout"),
        ("provider_rate_limited", "rate_limited"),
        ("something_else", "failed"),
    ],
)
def test_inference_attempt_categories(code: str, expected: str) -> None:
    assert attempt_status_for_code(code) == expected


@pytest.mark.parametrize(
    "verification,available,expected",
    [
        ("unverified", None, "CONFIGURED_UNVERIFIED"),
        ("verified", None, "MODEL_VERIFIED"),
        ("unavailable", None, "UNAVAILABLE"),
        ("verified", False, "UNAVAILABLE"),
    ],
)
def test_catalogue_state_matrix(verification, available, expected) -> None:
    assert catalogue_state(verification, available, False) == expected
