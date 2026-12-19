"""Phase 11.1 integrity checks for Forge URIs, lineage, datasets and tenant keys."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.audio.router import AudioRouter
from app.auth.deps import AuthUser, user_required
from app.database.base import Base
from app.database.session import get_session
from app.main import app
from app.providers.images import ImageProvider
from app.providers.router import ModelRouter
from app.services.forge_base_models import BASE_MODELS
from app.services.forge_datasets import dataset_hash
from app.services.local_catalogue import LocalModelCatalogue
from app.services.model_hub import ModelHubService
from app.storage.supabase import SupabaseStorage

USER_A = AuthUser(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", email="a@example.com", access_token="a")
USER_B = AuthUser(id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", email="b@example.com", access_token="b")
QWEN3 = "Qwen/Qwen3-4B-Instruct-2507"
REVISION = "cdbee75f17c01a7cc42f958dc650907174af0554"
CHECKSUM = "c" * 64
CARD = (
    "Identity: candidate. Base Model: Qwen3. License: apache-2.0. "
    "Training Method: QLoRA SFT. Evaluation: completed. Limitations: test candidate."
)
ROWS = [
    {
        "messages": [
            {"role": "user", "content": f"Question {index} about unique topic {index * 11}."},
            {"role": "assistant", "content": f"Answer {index} about unique topic {index * 11}."},
        ]
    }
    for index in range(6)
]


@pytest.fixture
async def db_client(settings, tmp_path):
    app.state.router = ModelRouter(settings)
    app.state.images = ImageProvider(settings)
    app.state.audio = AudioRouter(settings)
    app.state.storage = SupabaseStorage(settings)
    app.state.hub = ModelHubService(settings)
    app.state.local_catalogue = LocalModelCatalogue(settings)
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'integrity.db').as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[user_required] = lambda: USER_A
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()
    await engine.dispose()


def as_user(user: AuthUser) -> None:
    app.dependency_overrides[user_required] = lambda: user


async def _experiment(client: AsyncClient, *, run_id: str, status: str = "completed", dataset_id: str | None = None):
    return await client.post(
        "/api/v1/forge/experiments",
        json={
            "run_id": run_id,
            "name": "Candidate",
            "base_model": QWEN3,
            "base_revision": REVISION,
            "dataset_id": dataset_id,
            "status": status,
            "config": {"method": "qlora_sft", "training": {"epochs": 1, "seed": 42}},
            "hardware": {"gpu": "test"},
            "library_versions": {"unsloth": "2026.12.9"},
        },
    )


def _artifact_payload(*, experiment_id: str | None, evaluation_id: str | None, lineage: dict | None = None) -> dict:
    return {
        "experiment_id": experiment_id,
        "evaluation_id": evaluation_id,
        "identity": "emberline:dk_delta-sft-candidate",
        "kind": "adapter",
        "version": "0.1.0",
        "base_model": QWEN3,
        "base_revision": REVISION,
        "artifact_uri": "s3://emberline-artifacts/candidate/adapter",
        "checksum_sha256": CHECKSUM,
        "license": "apache-2.0",
        "license_verified": True,
        "lineage": lineage or {},
        "model_card": CARD,
        "validation_state": "validated",
        "runtime_compatible": True,
        "browser_compatible": False,
        "inference_format": "adapter",
    }


async def test_base_model_registry_matches_training_registry() -> None:
    training = json.loads(
        (Path(__file__).resolve().parents[2] / "training" / "configs" / "base_models.json").read_text(
            encoding="utf-8"
        )
    )
    assert BASE_MODELS == training["models"]


async def test_dataset_hash_matches_contents_and_pii_is_visible(db_client) -> None:
    client = db_client
    rows = ROWS + [
        {
            "messages": [
                {"role": "user", "content": "Email me at person@example.com."},
                {"role": "assistant", "content": "Please do not share private addresses."},
            ]
        }
    ]
    created = await client.post(
        "/api/v1/forge/datasets",
        json={
            "name": "Hashed data",
            "source": "authored",
            "license": "apache-2.0",
            "entries": rows,
            "redact_pii": False,
        },
    )
    assert created.status_code == 201
    dataset = created.json()
    assert dataset["quality_report"]["pii_findings"]["email"] >= 1
    detail = await client.get(f"/api/v1/forge/datasets/{dataset['id']}")
    assert detail.status_code == 200
    entries = detail.json()["entries"]
    assert dataset_hash(entries) == dataset["content_hash"]
    assert any("person@example.com" in json.dumps(entry) for entry in entries)


async def test_artifact_uri_allowlist_rejects_unsafe_references(db_client) -> None:
    client = db_client
    experiment = (await _experiment(client, run_id="uri-run")).json()
    for uri in (
        "file:///etc/passwd",
        "ftp://example.com/artifact",
        "https://user:password@example.com/artifact",
        "local://artifacts/../escape",
        "local://artifacts/run/../../escape",
        "local://other/artifact",
        "s3://bucket/",
        "https://example.com/artifact with space",
        "javascript:alert(1)",
    ):
        response = await client.post(
            "/api/v1/forge/artifacts",
            json={**_artifact_payload(experiment_id=experiment["id"], evaluation_id=None), "artifact_uri": uri},
        )
        assert response.status_code == 422, uri


async def test_lineage_is_derived_from_owned_experiment_and_gate_requires_it(db_client) -> None:
    client = db_client
    dataset = (
        await client.post(
            "/api/v1/forge/datasets",
            json={"name": "Linked data", "source": "authored", "license": "apache-2.0", "entries": ROWS},
        )
    ).json()
    experiment = (await _experiment(client, run_id="real-run", dataset_id=dataset["id"])).json()

    # Client-supplied lineage values cannot override the experiment record.
    forged = await client.post(
        "/api/v1/forge/artifacts",
        json=_artifact_payload(
            experiment_id=experiment["id"],
            evaluation_id=None,
            lineage={
                "base_model": QWEN3,
                "base_revision": REVISION,
                "training_method": "pretraining",
                "run_id": "forged-run",
                "dataset_hash": "f" * 64,
            },
        ),
    )
    assert forged.status_code == 201
    lineage = forged.json()["lineage"]
    assert lineage["run_id"] == "real-run"
    assert lineage["training_method"] == "qlora_sft"
    assert lineage["dataset_hash"] == dataset["content_hash"]
    assert forged.json()["runtime_verified"] is False

    # Artifact base model/revision must match the linked experiment.
    mismatch = await client.post(
        "/api/v1/forge/artifacts",
        json={**_artifact_payload(experiment_id=experiment["id"], evaluation_id=None), "base_revision": "0" * 40},
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == "artifact_base_mismatch"

    # An unlinked artifact has no verifiable lineage and cannot be promotion ready.
    unlinked = await client.post(
        "/api/v1/forge/artifacts",
        json=_artifact_payload(
            experiment_id=None,
            evaluation_id=None,
            lineage={"run_id": "made-up", "dataset_hash": "e" * 64},
        ),
    )
    assert unlinked.status_code == 201
    assert unlinked.json()["lineage"] == {}
    assert unlinked.json()["promotion_ready"] is False
    assert "lineage_complete" in unlinked.json()["promotion_gate_missing"]

    # An incomplete experiment and mismatched evaluation cannot pass the gate.
    running = (await _experiment(client, run_id="running-run", status="running", dataset_id=dataset["id"])).json()
    eval_running = (
        await client.post(
            "/api/v1/forge/evaluations",
            json={
                "experiment_id": running["id"],
                "name": "Eval running",
                "base_model": QWEN3,
                "candidate_model": "emberline:dk_delta-sft-candidate",
                "status": "completed",
                "category_results": {"reasoning": {"baseline": 0.8, "candidate": 0.9}},
                "results": {"baseline": 0.8, "candidate": 0.9},
            },
        )
    ).json()
    artifact_running = await client.post(
        "/api/v1/forge/artifacts",
        json=_artifact_payload(experiment_id=running["id"], evaluation_id=eval_running["id"]),
    )
    assert artifact_running.status_code == 201
    assert artifact_running.json()["promotion_ready"] is False
    assert "lineage_complete" in artifact_running.json()["promotion_gate_missing"]
    blocked = await client.post(
        f"/api/v1/forge/artifacts/{artifact_running.json()['id']}/promote",
        json={"approved_by": "Reviewer", "confirm": True},
    )
    assert blocked.status_code == 409

    good_eval = (
        await client.post(
            "/api/v1/forge/evaluations",
            json={
                "experiment_id": experiment["id"],
                "name": "Good eval",
                "base_model": QWEN3,
                "candidate_model": "emberline:dk_delta-sft-candidate",
                "status": "completed",
                "category_results": {"reasoning": {"baseline": 0.8, "candidate": 0.9}},
                "results": {"baseline": 0.8, "candidate": 0.9},
            },
        )
    ).json()
    mismatched_eval = await client.post(
        "/api/v1/forge/artifacts",
        json=_artifact_payload(experiment_id=experiment["id"], evaluation_id=eval_running["id"]),
    )
    assert mismatched_eval.status_code == 400
    assert mismatched_eval.json()["error"]["code"] == "evaluation_lineage_mismatch"

    # Evaluation base model and curated candidate identity are validated.
    wrong_eval_base = await client.post(
        "/api/v1/forge/evaluations",
        json={
            "experiment_id": experiment["id"],
            "name": "Wrong base",
            "base_model": "Qwen/Qwen2.5-0.5B-Instruct",
            "candidate_model": "emberline:dk_delta-sft-candidate",
            "status": "completed",
            "category_results": {"reasoning": {"baseline": 0.8, "candidate": 0.9}},
        },
    )
    assert wrong_eval_base.status_code == 400
    curated_eval = await client.post(
        "/api/v1/forge/evaluations",
        json={
            "experiment_id": experiment["id"],
            "name": "Curated target",
            "base_model": QWEN3,
            "candidate_model": "dk_delta",
            "status": "completed",
            "category_results": {"reasoning": {"baseline": 0.8, "candidate": 0.9}},
        },
    )
    assert curated_eval.status_code == 400
    assert curated_eval.json()["error"]["code"] == "curated_identity_protected"

    ready = await client.post(
        "/api/v1/forge/artifacts",
        json=_artifact_payload(experiment_id=experiment["id"], evaluation_id=good_eval["id"]),
    )
    assert ready.status_code == 201
    assert ready.json()["promotion_ready"] is True
    assert ready.json()["runtime_verified"] is False


async def test_experiment_run_ids_are_unique_per_user(db_client) -> None:
    client = db_client
    first = await _experiment(client, run_id="shared-run")
    assert first.status_code == 201
    duplicate = await _experiment(client, run_id="shared-run")
    assert duplicate.status_code == 409

    as_user(USER_B)
    foreign = await _experiment(client, run_id="shared-run")
    assert foreign.status_code == 201
    assert foreign.json()["run_id"] == "shared-run"
    listing = await client.get("/api/v1/forge/experiments")
    assert [item["id"] for item in listing.json()["experiments"]] == [foreign.json()["id"]]
    as_user(USER_A)
    assert (await client.get(f"/api/v1/forge/experiments/{foreign.json()['id']}")).status_code == 404
    listing_a = await client.get("/api/v1/forge/experiments")
    assert [item["id"] for item in listing_a.json()["experiments"]] == [first.json()["id"]]
