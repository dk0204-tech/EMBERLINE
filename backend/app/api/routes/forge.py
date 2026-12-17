"""Emberline Model Forge registry, Dataset Studio, Evaluation Lab and releases.

This API never starts a training job, downloads model weights, executes user
code or replaces the four curated dk_* identities. Training runs on a separate
GPU environment and records real runs here through the training CLI.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.models import (
    ForgeArtifact,
    ForgeDataset,
    ForgeEvaluation,
    ForgeExperiment,
)
from app.database.session import get_session
from app.schemas.phase11 import (
    ArtifactCreate,
    DatasetCreate,
    DatasetValidateRequest,
    DatasetVersionCreate,
    EvaluationCreate,
    ExperimentCreate,
    PromotionRequest,
    RollbackRequest,
)
from app.services.forge import (
    evaluate_categories,
    evaluation_is_promotion_eligible,
    promotion_gate,
)
from app.services.forge_base_models import (
    BASE_MODELS,
    BROWSER_COMPATIBILITY_NOTE,
    CANDIDATE_IDENTITY_EXAMPLE,
    CURATED_IDENTITIES,
)
from app.services.forge_datasets import (
    build_quality_report,
    normalize_license,
)
from app.services.workspace import ensure_profile_row, iso

router = APIRouter(prefix="/api/v1/forge", tags=["forge"])

SECRET_KEY = re.compile(r"(api[_-]?key|token|secret|password|credential|authorization)", re.I)
REQUIRED_LINEAGE = ("base_model", "base_revision", "training_method", "run_id", "dataset_hash")


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): "[redacted]" if SECRET_KEY.search(str(key)) else _sanitize(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, str) and len(value) > 2000:
        return value[:2000]
    return value


def _public_report(report: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in report.items()
        if key not in {"entries", "normalized_entries", "split_indices"}
    }


def dataset_payload(row: ForgeDataset, *, include_entries: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "source": row.source,
        "license": row.license,
        "license_url": row.license_url,
        "task_category": row.task_category,
        "language": row.language,
        "version": row.version,
        "status": row.status,
        "content_hash": row.content_hash,
        "row_count": row.row_count,
        "quality_report": row.quality_report,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }
    if include_entries:
        entries = row.entries if isinstance(row.entries, list) else []
        payload["entries"] = entries[:50]
        payload["preview_truncated"] = len(entries) > 50
    return payload


def experiment_payload(row: ForgeExperiment) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": row.run_id,
        "name": row.name,
        "base_model": row.base_model,
        "base_revision": row.base_revision,
        "dataset_id": row.dataset_id,
        "dataset_version": row.dataset_version,
        "dataset_hash": row.dataset_hash,
        "config": _sanitize(row.config),
        "library_versions": _sanitize(row.library_versions),
        "hardware": _sanitize(row.hardware),
        "status": row.status,
        "loss_history": row.loss_history,
        "validation_metrics": row.validation_metrics,
        "checkpoint_paths": row.checkpoint_paths,
        "error": row.error,
        "started_at": iso(row.started_at),
        "finished_at": iso(row.finished_at),
        "created_at": iso(row.created_at),
    }


def evaluation_payload(row: ForgeEvaluation) -> dict[str, Any]:
    return {
        "id": row.id,
        "experiment_id": row.experiment_id,
        "name": row.name,
        "base_model": row.base_model,
        "candidate_model": row.candidate_model,
        "dataset_version": row.dataset_version,
        "status": row.status,
        "results": _sanitize(row.results),
        "category_results": _sanitize(row.category_results),
        "regression_flags": row.regression_flags or [],
        "promotion_eligible": bool(row.promotion_eligible),
        "created_at": iso(row.created_at),
        "completed_at": iso(row.completed_at),
    }


def artifact_payload(row: ForgeArtifact, gate: list[str] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": row.id,
        "experiment_id": row.experiment_id,
        "evaluation_id": row.evaluation_id,
        "identity": row.identity,
        "kind": row.kind,
        "version": row.version,
        "base_model": row.base_model,
        "base_revision": row.base_revision,
        "artifact_uri": row.artifact_uri,
        "checksum_sha256": row.checksum_sha256,
        "license": row.license,
        "license_verified": bool(row.license_verified),
        "lineage": _sanitize(row.lineage),
        "model_card": row.model_card,
        "validation_state": row.validation_state,
        "release_state": row.release_state,
        "runtime_compatible": bool(row.runtime_compatible),
        "browser_compatible": bool(row.browser_compatible),
        "runtime_verified": False,
        "runtime_verification_note": (
            "Metadata record only. The backend never downloads or loads artifacts, so promotion "
            "does not prove runtime or browser execution."
        ),
        "inference_format": row.inference_format,
        "promoted_by": row.promoted_by,
        "release_history": row.release_history or [],
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }
    if gate is not None:
        payload["promotion_gate_missing"] = gate
        payload["promotion_ready"] = not gate
    return payload


async def _owned_dataset(session: AsyncSession, dataset_id: str, user_id: str) -> ForgeDataset:
    row = await session.get(ForgeDataset, dataset_id)
    if row is None or row.user_id != user_id:
        raise AppError("dataset_not_found", "Dataset not found.", 404)
    return row


async def _owned_experiment(
    session: AsyncSession, experiment_id: str, user_id: str
) -> ForgeExperiment:
    row = await session.get(ForgeExperiment, experiment_id)
    if row is None or row.user_id != user_id:
        raise AppError("experiment_not_found", "Experiment not found.", 404)
    return row


async def _owned_evaluation(
    session: AsyncSession, evaluation_id: str, user_id: str
) -> ForgeEvaluation:
    row = await session.get(ForgeEvaluation, evaluation_id)
    if row is None or row.user_id != user_id:
        raise AppError("evaluation_not_found", "Evaluation not found.", 404)
    return row


async def _owned_artifact(session: AsyncSession, artifact_id: str, user_id: str) -> ForgeArtifact:
    row = await session.get(ForgeArtifact, artifact_id)
    if row is None or row.user_id != user_id:
        raise AppError("artifact_not_found", "Artifact not found.", 404)
    return row


# ---------------------------------------------------------------- overview


@router.get("/base-models")
async def base_models() -> dict[str, object]:
    return {
        "models": BASE_MODELS,
        "curated_identities": list(CURATED_IDENTITIES),
        "candidate_identity_example": CANDIDATE_IDENTITY_EXAMPLE,
        "browser_compatibility_note": BROWSER_COMPATIBILITY_NOTE,
        "verified_at": "2026-12-16",
    }


@router.get("/overview")
async def overview(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    async def count(model: object) -> int:
        return int(
            (
                await session.execute(
                    select(func.count()).select_from(model).where(model.user_id == user.id)  # type: ignore[attr-defined]
                )
            ).scalar_one()
        )

    datasets = await count(ForgeDataset)
    experiments = await count(ForgeExperiment)
    evaluations = await count(ForgeEvaluation)
    artifacts = await count(ForgeArtifact)

    recent_experiment = (
        await session.execute(
            select(ForgeExperiment)
            .where(ForgeExperiment.user_id == user.id)
            .order_by(ForgeExperiment.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    recent_evaluation = (
        await session.execute(
            select(ForgeEvaluation)
            .where(ForgeEvaluation.user_id == user.id)
            .order_by(ForgeEvaluation.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    artifact_rows = (
        await session.execute(
            select(ForgeArtifact).where(ForgeArtifact.user_id == user.id)
        )
    ).scalars().all()
    eligible: list[str] = []
    for artifact in artifact_rows:
        evaluation = None
        if artifact.evaluation_id:
            candidate = await session.get(ForgeEvaluation, artifact.evaluation_id)
            if candidate is not None and candidate.user_id == user.id:
                evaluation = candidate
        missing = promotion_gate(artifact, evaluation)
        if not missing and artifact.release_state in {"registered", "candidate"}:
            eligible.append(artifact.identity)
    return {
        "counts": {
            "datasets": datasets,
            "experiments": experiments,
            "evaluations": evaluations,
            "artifacts": artifacts,
            "base_models": len(BASE_MODELS),
            "promotion_ready": len(eligible),
        },
        "latest_experiment": experiment_payload(recent_experiment) if recent_experiment else None,
        "latest_evaluation": evaluation_payload(recent_evaluation) if recent_evaluation else None,
        "promotion_ready_identities": eligible,
        "training_environment": {
            "production_api_runs_training": False,
            "external_gpu_required": True,
            "message": (
                "Training is isolated from the production API. Use the training CLI on a "
                "suitable GPU machine, then register real run results here."
            ),
        },
        "browser_compatibility_note": BROWSER_COMPATIBILITY_NOTE,
        "curated_identities_unchanged": list(CURATED_IDENTITIES),
    }


# ---------------------------------------------------------------- datasets


@router.post("/datasets/validate")
async def validate_dataset(
    payload: DatasetValidateRequest,
    user: AuthUser = Depends(user_required),
) -> dict[str, object]:
    report = build_quality_report(
        payload.entries,
        license_value=payload.license,
        license_url=None,
        license_confirmed=False,
        source=payload.source or "validation-preview",
        redact=False,
    )
    return _public_report(report)


@router.get("/datasets")
async def list_datasets(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    rows = (
        await session.execute(
            select(ForgeDataset)
            .where(ForgeDataset.user_id == user.id)
            .order_by(ForgeDataset.updated_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return {"datasets": [dataset_payload(row) for row in rows]}


@router.post("/datasets", status_code=201)
async def create_dataset(
    payload: DatasetCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await ensure_profile_row(session, user.id, user.email)
    report = build_quality_report(
        payload.entries,
        license_value=payload.license,
        license_url=payload.license_url,
        license_confirmed=payload.license_confirmed,
        source=payload.source,
        redact=payload.redact_pii,
    )
    if not report["valid"]:
        raise AppError(
            "dataset_invalid",
            "Dataset validation failed: " + ", ".join(str(item) for item in report["errors"][:8]),
            400,
        )
    dataset = ForgeDataset(
        user_id=user.id,
        name=payload.name,
        description=payload.description,
        source=payload.source.strip(),
        license=normalize_license(payload.license),
        license_url=payload.license_url,
        task_category=payload.task_category.strip() or "general",
        language=payload.language.strip() or "en",
        version=1,
        status="validated",
        content_hash=report["content_hash"],
        row_count=report["row_count"],
        entries=report["entries"],
        quality_report=_public_report(report),
    )
    session.add(dataset)
    await session.commit()
    await session.refresh(dataset)
    return dataset_payload(dataset)


@router.get("/datasets/{dataset_id}")
async def get_dataset(
    dataset_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    dataset = await _owned_dataset(session, dataset_id, user.id)
    return dataset_payload(dataset, include_entries=True)


@router.post("/datasets/{dataset_id}/versions", status_code=201)
async def create_dataset_version(
    dataset_id: str,
    payload: DatasetVersionCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    dataset = await _owned_dataset(session, dataset_id, user.id)
    report = build_quality_report(
        payload.entries,
        license_value=payload.license or dataset.license,
        license_url=payload.license_url or dataset.license_url,
        license_confirmed=payload.license_confirmed
        or normalize_license(payload.license or dataset.license) == dataset.license,
        source=payload.source or dataset.source,
        redact=payload.redact_pii,
    )
    if not report["valid"]:
        raise AppError(
            "dataset_invalid",
            "Dataset validation failed: " + ", ".join(str(item) for item in report["errors"][:8]),
            400,
        )
    dataset.version += 1
    if payload.source:
        dataset.source = payload.source.strip()
    if payload.license:
        dataset.license = normalize_license(payload.license)
    if payload.license_url:
        dataset.license_url = payload.license_url
    dataset.content_hash = report["content_hash"]
    dataset.row_count = report["row_count"]
    dataset.entries = report["entries"]
    dataset.quality_report = _public_report(report)
    dataset.status = "validated"
    await session.commit()
    await session.refresh(dataset)
    return dataset_payload(dataset)


@router.get("/datasets/{dataset_id}/export")
async def export_dataset(
    dataset_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> Response:
    dataset = await _owned_dataset(session, dataset_id, user.id)
    entries = dataset.entries if isinstance(dataset.entries, list) else []
    lines = "\n".join(
        json.dumps({"messages": entry.get("messages", [])}, ensure_ascii=False) for entry in entries
    )
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", dataset.name).strip("-") or "dataset"
    return Response(
        content=lines + ("\n" if lines else ""),
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}-v{dataset.version}.jsonl"'},
    )


@router.delete("/datasets/{dataset_id}", status_code=204)
async def delete_dataset(
    dataset_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> None:
    dataset = await _owned_dataset(session, dataset_id, user.id)
    experiments = (
        await session.execute(
            select(ForgeExperiment).where(ForgeExperiment.dataset_id == dataset.id)
        )
    ).scalars().all()
    for experiment in experiments:
        experiment.dataset_id = None
    await session.delete(dataset)
    await session.commit()


# ---------------------------------------------------------------- experiments


@router.get("/experiments")
async def list_experiments(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    rows = (
        await session.execute(
            select(ForgeExperiment)
            .where(ForgeExperiment.user_id == user.id)
            .order_by(ForgeExperiment.created_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return {"experiments": [experiment_payload(row) for row in rows]}


@router.post("/experiments", status_code=201)
async def register_experiment(
    payload: ExperimentCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await ensure_profile_row(session, user.id, user.email)
    model = next((item for item in BASE_MODELS if item["id"] == payload.base_model), None)
    if model is None:
        raise AppError(
            "unknown_base_model",
            "The base model is not in the verified base-model registry.",
            400,
        )
    if model.get("role") == "inference_export":
        raise AppError(
            "not_training_checkpoint",
            "An inference export is not a training checkpoint. Use the traced source model.",
            400,
        )
    registry_revision = str(model.get("revision") or "")
    if not registry_revision or payload.base_revision != registry_revision:
        raise AppError(
            "base_revision_mismatch",
            "The base model revision does not match the verified registry revision.",
            400,
        )
    existing = (
        await session.execute(
            select(ForgeExperiment).where(
                ForgeExperiment.user_id == user.id, ForgeExperiment.run_id == payload.run_id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError("run_exists", "An experiment with this run id already exists in your workspace.", 409)
    dataset_id = None
    dataset_version = payload.dataset_version
    dataset_hash = payload.dataset_hash
    if payload.dataset_id:
        dataset = await _owned_dataset(session, payload.dataset_id, user.id)
        dataset_id = dataset.id
        if dataset_version is None:
            dataset_version = dataset.version
        if dataset_hash is None:
            dataset_hash = dataset.content_hash
        elif dataset_hash != dataset.content_hash:
            raise AppError(
                "dataset_hash_mismatch",
                "The dataset hash does not match the stored dataset version.",
                400,
            )
    now = datetime.now(timezone.utc)
    experiment = ForgeExperiment(
        user_id=user.id,
        run_id=payload.run_id,
        name=payload.name,
        base_model=payload.base_model,
        base_revision=payload.base_revision,
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        dataset_hash=dataset_hash,
        config=_sanitize(payload.config),
        library_versions=_sanitize(payload.library_versions),
        hardware=_sanitize(payload.hardware),
        status=payload.status,
        loss_history=payload.loss_history,
        validation_metrics=payload.validation_metrics,
        checkpoint_paths=payload.checkpoint_paths,
        error=payload.error,
        started_at=now if payload.status in {"running", "completed", "failed"} else None,
        finished_at=now if payload.status in {"completed", "failed", "cancelled"} else None,
    )
    session.add(experiment)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(
            "run_exists", "An experiment with this run id already exists in your workspace.", 409
        ) from exc
    await session.refresh(experiment)
    return experiment_payload(experiment)


@router.get("/experiments/{experiment_id}")
async def get_experiment(
    experiment_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    experiment = await _owned_experiment(session, experiment_id, user.id)
    return experiment_payload(experiment)


# ---------------------------------------------------------------- evaluations


@router.get("/evaluations")
async def list_evaluations(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    rows = (
        await session.execute(
            select(ForgeEvaluation)
            .where(ForgeEvaluation.user_id == user.id)
            .order_by(ForgeEvaluation.created_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return {"evaluations": [evaluation_payload(row) for row in rows]}


@router.post("/evaluations", status_code=201)
async def register_evaluation(
    payload: EvaluationCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await ensure_profile_row(session, user.id, user.email)
    if payload.candidate_model in CURATED_IDENTITIES:
        raise AppError(
            "curated_identity_protected",
            "An evaluation cannot target or replace a curated dk_* identity.",
            400,
        )
    experiment_id = None
    if payload.experiment_id:
        experiment = await _owned_experiment(session, payload.experiment_id, user.id)
        if payload.base_model != experiment.base_model:
            raise AppError(
                "evaluation_base_mismatch",
                "The evaluation base model does not match the linked experiment.",
                400,
            )
        experiment_id = experiment.id
    evaluated = evaluate_categories(
        payload.category_results, payload.results, payload.regression_flags
    )
    eligible = evaluation_is_promotion_eligible(payload.status, evaluated)
    results = _sanitize(payload.results)
    results["comparison"] = {
        "categories": evaluated["comparisons"],
        "overall": evaluated["overall"],
        "has_critical_regression": evaluated["has_critical_regression"],
        "has_comparison": evaluated["has_comparison"],
    }
    row = ForgeEvaluation(
        user_id=user.id,
        experiment_id=experiment_id,
        name=payload.name,
        base_model=payload.base_model,
        candidate_model=payload.candidate_model,
        dataset_version=payload.dataset_version,
        status=payload.status,
        results=results,
        category_results=_sanitize(payload.category_results),
        regression_flags=evaluated["regression_flags"],
        promotion_eligible=eligible,
        completed_at=datetime.now(timezone.utc) if payload.status == "completed" else None,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return evaluation_payload(row)


@router.get("/evaluations/{evaluation_id}")
async def get_evaluation(
    evaluation_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    row = await _owned_evaluation(session, evaluation_id, user.id)
    return evaluation_payload(row)


# ---------------------------------------------------------------- artifacts


async def _artifact_gate_records(
    session: AsyncSession, artifact: ForgeArtifact, user_id: str
) -> tuple[ForgeExperiment | None, ForgeEvaluation | None]:
    experiment = None
    if artifact.experiment_id:
        candidate = await session.get(ForgeExperiment, artifact.experiment_id)
        if candidate is not None and candidate.user_id == user_id:
            experiment = candidate
    evaluation = None
    if artifact.evaluation_id:
        candidate = await session.get(ForgeEvaluation, artifact.evaluation_id)
        if candidate is not None and candidate.user_id == user_id:
            evaluation = candidate
    return experiment, evaluation


async def _artifact_with_gate(
    session: AsyncSession, artifact: ForgeArtifact, user_id: str
) -> dict[str, Any]:
    experiment, evaluation = await _artifact_gate_records(session, artifact, user_id)
    return artifact_payload(artifact, promotion_gate(artifact, evaluation, experiment))


@router.get("/artifacts")
async def list_artifacts(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    rows = (
        await session.execute(
            select(ForgeArtifact)
            .where(ForgeArtifact.user_id == user.id)
            .order_by(ForgeArtifact.updated_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return {
        "artifacts": [await _artifact_with_gate(session, row, user.id) for row in rows]
    }


@router.post("/artifacts", status_code=201)
async def register_artifact(
    payload: ArtifactCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await ensure_profile_row(session, user.id, user.email)
    if payload.identity in CURATED_IDENTITIES:
        raise AppError(
            "curated_identity_protected",
            "A candidate artifact can never use or replace a curated dk_* identity.",
            400,
        )
    experiment = None
    if payload.experiment_id:
        experiment = await _owned_experiment(session, payload.experiment_id, user.id)
    evaluation = None
    if payload.evaluation_id:
        evaluation = await _owned_evaluation(session, payload.evaluation_id, user.id)
    if experiment is not None:
        if payload.base_model != experiment.base_model or payload.base_revision != experiment.base_revision:
            raise AppError(
                "artifact_base_mismatch",
                "The artifact base model and revision must match the linked experiment.",
                400,
            )
    if evaluation is not None:
        if payload.base_model != evaluation.base_model:
            raise AppError(
                "evaluation_base_mismatch",
                "The artifact base model does not match the linked evaluation.",
                400,
            )
        if experiment is not None and evaluation.experiment_id != experiment.id:
            raise AppError(
                "evaluation_lineage_mismatch",
                "The linked evaluation belongs to a different experiment.",
                400,
            )
    # Core lineage is derived only from the owned experiment record. Client
    # supplied values cannot override it, and an unlinked artifact has no
    # verifiable lineage (and therefore cannot pass the promotion gate).
    if experiment is not None:
        config = experiment.config if isinstance(experiment.config, dict) else {}
        lineage = {
            **(payload.lineage or {}),
            "base_model": experiment.base_model,
            "base_revision": experiment.base_revision,
            "run_id": experiment.run_id,
            "dataset_hash": experiment.dataset_hash or "",
            "training_method": str(config.get("method") or "qlora_sft"),
        }
    else:
        lineage = {}
    artifact = ForgeArtifact(
        user_id=user.id,
        experiment_id=experiment.id if experiment else None,
        evaluation_id=evaluation.id if evaluation else None,
        identity=payload.identity,
        kind=payload.kind,
        version=payload.version,
        base_model=payload.base_model,
        base_revision=payload.base_revision,
        artifact_uri=payload.artifact_uri,
        checksum_sha256=payload.checksum_sha256,
        license=payload.license,
        license_verified=payload.license_verified,
        lineage=_sanitize(lineage),
        model_card=payload.model_card,
        validation_state=payload.validation_state,
        release_state="registered",
        runtime_compatible=payload.runtime_compatible,
        browser_compatible=payload.browser_compatible,
        inference_format=payload.inference_format,
        release_history=[],
    )
    session.add(artifact)
    await session.commit()
    await session.refresh(artifact)
    return await _artifact_with_gate(session, artifact, user.id)


@router.get("/artifacts/{artifact_id}")
async def get_artifact(
    artifact_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    artifact = await _owned_artifact(session, artifact_id, user.id)
    return await _artifact_with_gate(session, artifact, user.id)


@router.post("/artifacts/{artifact_id}/promote")
async def promote_artifact(
    artifact_id: str,
    payload: PromotionRequest,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    artifact = await _owned_artifact(session, artifact_id, user.id)
    if artifact.release_state == "promoted":
        raise AppError("already_promoted", "This artifact is already promoted.", 409)
    if not payload.confirm:
        raise AppError(
            "human_approval_required",
            "Promotion requires explicit human approval. Set confirm=true after review.",
            400,
        )
    experiment, evaluation = await _artifact_gate_records(session, artifact, user.id)
    missing = promotion_gate(artifact, evaluation, experiment)
    if missing:
        raise AppError(
            "promotion_gate_failed",
            "Promotion blocked by: " + ", ".join(missing),
            409,
        )
    history = list(artifact.release_history or [])
    history.append(
        {
            "action": "promoted",
            "by": payload.approved_by,
            "at": datetime.now(timezone.utc).isoformat(),
            "note": payload.note,
        }
    )
    artifact.release_state = "promoted"
    artifact.promoted_by = payload.approved_by
    artifact.release_history = history
    await session.commit()
    await session.refresh(artifact)
    return await _artifact_with_gate(session, artifact, user.id)


@router.post("/artifacts/{artifact_id}/rollback")
async def rollback_artifact(
    artifact_id: str,
    payload: RollbackRequest,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    artifact = await _owned_artifact(session, artifact_id, user.id)
    if artifact.release_state != "promoted":
        raise AppError("not_promoted", "Only a promoted artifact can be rolled back.", 409)
    history = list(artifact.release_history or [])
    history.append(
        {
            "action": "rolled_back",
            "by": payload.approved_by,
            "at": datetime.now(timezone.utc).isoformat(),
            "reason": payload.reason,
        }
    )
    artifact.release_state = "rolled_back"
    artifact.release_history = history
    await session.commit()
    await session.refresh(artifact)
    return await _artifact_with_gate(session, artifact, user.id)
