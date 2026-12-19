"""Account export and durable deletion. Ownership comes from the verified token."""

from __future__ import annotations

import io
import json
import logging
import tarfile
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select

from app.api.deps import get_storage
from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.models import (
    AudioTranscription,
    Conversation,
    DeletionJob,
    Document,
    DocumentChunk,
    ForgeArtifact,
    ForgeDataset,
    ForgeEvaluation,
    ForgeExperiment,
    GeneratedImage,
    MemoryEntry,
    Message,
    Profile,
    Project,
    SavedPrompt,
    UsageRecord,
    UserPreference,
    Workflow,
    WorkflowRun,
    WorkflowRunStep,
    WorkflowStep,
    Workspace,
)
from app.database.session import persistence_available, session_scope
from app.services.account import find_active_job, start_or_resume
from app.storage.supabase import SupabaseStorage

logger = logging.getLogger("emberline.account")
router = APIRouter(prefix="/api/v1/account", tags=["account"])


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


@router.get("/export")
async def export_account(
    user: AuthUser = Depends(user_required),
    storage: SupabaseStorage = Depends(get_storage),
    format: str = Query(default="archive", pattern="^(archive|json)$"),
) -> Response:
    if not persistence_available():
        raise AppError("persistence_not_configured", "Account storage is not configured.", 503)
    missing_images: list[str] = []
    async with session_scope() as session:
        profile = await session.get(Profile, user.id)
        preferences = await session.get(UserPreference, user.id)
        conversations = (
            await session.execute(
                select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.created_at)
            )
        ).scalars().all()
        conversation_payload = []
        for conversation in conversations:
            messages = (
                await session.execute(
                    select(Message)
                    .where(Message.conversation_id == conversation.id)
                    .order_by(Message.created_at)
                )
            ).scalars().all()
            conversation_payload.append(
                {
                    "id": conversation.id,
                    "title": conversation.title,
                    "model": conversation.model,
                    "created_at": _iso(conversation.created_at),
                    "messages": [
                        {
                            "role": message.role,
                            "content": message.content,
                            "attachments": message.attachments,
                            "model": message.model,
                            "created_at": _iso(message.created_at),
                        }
                        for message in messages
                    ],
                }
            )
        images = (
            await session.execute(select(GeneratedImage).where(GeneratedImage.user_id == user.id))
        ).scalars().all()
        image_payload = [
            {
                "id": image.id,
                "prompt": image.prompt,
                "model": image.model,
                "provider": image.provider,
                "status": image.status,
                "storage_path": image.storage_path,
                "mime": image.mime,
                "created_at": _iso(image.created_at),
            }
            for image in images
        ]
        documents = (
            await session.execute(select(Document).where(Document.user_id == user.id))
        ).scalars().all()
        document_payload = []
        for document in documents:
            chunks = (
                await session.execute(
                    select(DocumentChunk)
                    .where(DocumentChunk.document_id == document.id)
                    .order_by(DocumentChunk.chunk_index)
                )
            ).scalars().all()
            document_payload.append(
                {
                    "id": document.id,
                    "filename": document.filename,
                    "mime": document.mime,
                    "page_count": document.page_count,
                    "chunk_count": document.chunk_count,
                    "created_at": _iso(document.created_at),
                    "chunks": [
                        {"page": chunk.page, "index": chunk.chunk_index, "text": chunk.content}
                        for chunk in chunks
                    ],
                }
            )
        usage = (
            await session.execute(select(UsageRecord).where(UsageRecord.user_id == user.id))
        ).scalars().all()
        usage_payload = [
            {"kind": row.kind, "provider": row.provider, "model": row.model, "created_at": _iso(row.created_at)}
            for row in usage
        ]
        workspace = (
            await session.execute(
                select(Workspace).where(Workspace.user_id == user.id).limit(1)
            )
        ).scalar_one_or_none()
        projects = (
            await session.execute(
                select(Project)
                .where(Project.user_id == user.id)
                .order_by(Project.created_at)
            )
        ).scalars().all()
        saved_prompts = (
            await session.execute(
                select(SavedPrompt)
                .where(SavedPrompt.user_id == user.id)
                .order_by(SavedPrompt.created_at)
            )
        ).scalars().all()
        memories = (
            await session.execute(
                select(MemoryEntry)
                .where(MemoryEntry.user_id == user.id)
                .order_by(MemoryEntry.created_at)
            )
        ).scalars().all()
        workflows = (
            await session.execute(
                select(Workflow)
                .where(Workflow.user_id == user.id)
                .order_by(Workflow.created_at)
            )
        ).scalars().all()
        workflow_payload = []
        for workflow in workflows:
            steps = (
                await session.execute(
                    select(WorkflowStep)
                    .where(WorkflowStep.workflow_id == workflow.id)
                    .order_by(WorkflowStep.position)
                )
            ).scalars().all()
            runs = (
                await session.execute(
                    select(WorkflowRun)
                    .where(
                        WorkflowRun.workflow_id == workflow.id,
                        WorkflowRun.user_id == user.id,
                    )
                    .order_by(WorkflowRun.created_at)
                )
            ).scalars().all()
            run_payload = []
            for run in runs:
                run_steps = (
                    await session.execute(
                        select(WorkflowRunStep)
                        .where(WorkflowRunStep.run_id == run.id)
                        .order_by(WorkflowRunStep.position)
                    )
                ).scalars().all()
                run_payload.append(
                    {
                        "id": run.id,
                        "status": run.status,
                        "input": run.input,
                        "output": run.output,
                        "error": run.error,
                        "attempt": run.attempt,
                        "started_at": _iso(run.started_at),
                        "finished_at": _iso(run.finished_at),
                        "created_at": _iso(run.created_at),
                        "steps": [
                            {
                                "position": step.position,
                                "title": step.title,
                                "instruction": step.instruction,
                                "model": step.model,
                                "resolved_model": step.resolved_model,
                                "status": step.status,
                                "input": step.input,
                                "output": step.output,
                                "error": step.error,
                                "started_at": _iso(step.started_at),
                                "finished_at": _iso(step.finished_at),
                            }
                            for step in run_steps
                        ],
                    }
                )
            workflow_payload.append(
                {
                    "id": workflow.id,
                    "name": workflow.name,
                    "description": workflow.description,
                    "created_at": _iso(workflow.created_at),
                    "updated_at": _iso(workflow.updated_at),
                    "steps": [
                        {
                            "position": step.position,
                            "title": step.title,
                            "instruction": step.instruction,
                            "model": step.model,
                            "input_from": step.input_from,
                        }
                        for step in steps
                    ],
                    "runs": run_payload,
                }
            )
        forge_datasets = (
            await session.execute(
                select(ForgeDataset)
                .where(ForgeDataset.user_id == user.id)
                .order_by(ForgeDataset.created_at)
            )
        ).scalars().all()
        forge_experiments = (
            await session.execute(
                select(ForgeExperiment)
                .where(ForgeExperiment.user_id == user.id)
                .order_by(ForgeExperiment.created_at)
            )
        ).scalars().all()
        forge_evaluations = (
            await session.execute(
                select(ForgeEvaluation)
                .where(ForgeEvaluation.user_id == user.id)
                .order_by(ForgeEvaluation.created_at)
            )
        ).scalars().all()
        forge_artifacts = (
            await session.execute(
                select(ForgeArtifact)
                .where(ForgeArtifact.user_id == user.id)
                .order_by(ForgeArtifact.created_at)
            )
        ).scalars().all()
        transcriptions = (
            await session.execute(
                select(AudioTranscription)
                .where(AudioTranscription.user_id == user.id)
                .order_by(AudioTranscription.created_at)
            )
        ).scalars().all()
        transcription_payload = [
            {
                "id": row.id,
                "text": row.transcript,
                "model": row.model,
                "provider": row.provider,
                "language": row.language,
                "duration_ms": row.duration_ms,
                "size_bytes": row.size_bytes,
                "created_at": _iso(row.created_at),
            }
            for row in transcriptions
        ]

    payload = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "format_version": 4,
        "complete": not missing_images,
        "missing_images": missing_images,
        "profile": {
            "id": user.id,
            "email": user.email,
            "display_name": profile.display_name if profile else None,
            "onboarding_completed": bool(profile.onboarding_completed) if profile else False,
        },
        "workspace": {"id": workspace.id, "name": workspace.name} if workspace else None,
        "projects": [
            {
                "id": row.id,
                "name": row.name,
                "description": row.description,
                "icon": row.icon,
                "instructions": row.instructions,
                "preferred_model": row.preferred_model,
                "archived": row.archived,
                "created_at": _iso(row.created_at),
                "updated_at": _iso(row.updated_at),
            }
            for row in projects
        ],
        "saved_prompts": [
            {
                "id": row.id,
                "title": row.title,
                "description": row.description,
                "body": row.body,
                "category": row.category,
                "tags": row.tags,
                "favorite": row.favorite,
                "current_version": row.current_version,
                "created_at": _iso(row.created_at),
                "updated_at": _iso(row.updated_at),
            }
            for row in saved_prompts
        ],
        "memory_entries": [
            {
                "id": row.id,
                "scope": row.scope,
                "project_id": row.project_id,
                "content": row.content,
                "source": row.source,
                "created_at": _iso(row.created_at),
                "updated_at": _iso(row.updated_at),
            }
            for row in memories
        ],
        "workflows": workflow_payload,
        "forge": {
            "datasets": [
                {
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
                    "entries": row.entries,
                    "quality_report": row.quality_report,
                    "created_at": _iso(row.created_at),
                    "updated_at": _iso(row.updated_at),
                }
                for row in forge_datasets
            ],
            "experiments": [
                {
                    "id": row.id,
                    "run_id": row.run_id,
                    "name": row.name,
                    "base_model": row.base_model,
                    "base_revision": row.base_revision,
                    "dataset_id": row.dataset_id,
                    "dataset_version": row.dataset_version,
                    "dataset_hash": row.dataset_hash,
                    "config": row.config,
                    "library_versions": row.library_versions,
                    "hardware": row.hardware,
                    "status": row.status,
                    "loss_history": row.loss_history,
                    "validation_metrics": row.validation_metrics,
                    "checkpoint_paths": row.checkpoint_paths,
                    "error": row.error,
                    "started_at": _iso(row.started_at),
                    "finished_at": _iso(row.finished_at),
                    "created_at": _iso(row.created_at),
                }
                for row in forge_experiments
            ],
            "evaluations": [
                {
                    "id": row.id,
                    "experiment_id": row.experiment_id,
                    "name": row.name,
                    "base_model": row.base_model,
                    "candidate_model": row.candidate_model,
                    "dataset_version": row.dataset_version,
                    "status": row.status,
                    "results": row.results,
                    "category_results": row.category_results,
                    "regression_flags": row.regression_flags,
                    "promotion_eligible": row.promotion_eligible,
                    "created_at": _iso(row.created_at),
                    "completed_at": _iso(row.completed_at),
                }
                for row in forge_evaluations
            ],
            "artifacts": [
                {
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
                    "license_verified": row.license_verified,
                    "lineage": row.lineage,
                    "model_card": row.model_card,
                    "validation_state": row.validation_state,
                    "release_state": row.release_state,
                    "runtime_compatible": row.runtime_compatible,
                    "browser_compatible": row.browser_compatible,
                    "inference_format": row.inference_format,
                    "promoted_by": row.promoted_by,
                    "release_history": row.release_history,
                    "created_at": _iso(row.created_at),
                    "updated_at": _iso(row.updated_at),
                }
                for row in forge_artifacts
            ],
        },
        "preferences": (
            {
                "ball_preset": preferences.ball_preset,
                "animation_quality": preferences.animation_quality,
                "reduced_motion": preferences.reduced_motion,
                "theme": preferences.theme,
                "default_response_mode": preferences.default_response_mode,
                "default_model": preferences.default_model,
                "memory_enabled": preferences.memory_enabled,
            }
            if preferences
            else None
        ),
        "conversations": conversation_payload,
        "images": image_payload,
        "documents": document_payload,
        "audio_transcriptions": transcription_payload,
        "usage": usage_payload,
    }

    if format == "json":
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="emberline-export.json"'},
        )

    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        data = json.dumps(payload, indent=2).encode("utf-8")
        info = tarfile.TarInfo("account.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
        for image in images:
            if not image.storage_path:
                continue
            try:
                raw = await storage.download(user.id, image.storage_path)
            except AppError:
                raw = None
            if raw is None:
                missing_images.append(image.id)
                continue
            suffix = image.storage_path.rsplit(".", 1)[-1] if "." in image.storage_path else "jpg"
            info = tarfile.TarInfo(f"images/{image.id}.{suffix}")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
    if missing_images:
        payload["missing_images"] = missing_images
        payload["complete"] = False
        data = json.dumps(payload, indent=2).encode("utf-8")
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as tar:
            info = tarfile.TarInfo("account.json")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
            for image in images:
                if not image.storage_path or image.id in missing_images:
                    continue
                try:
                    raw = await storage.download(user.id, image.storage_path)
                except AppError:
                    continue
                if raw is None:
                    continue
                suffix = image.storage_path.rsplit(".", 1)[-1] if "." in image.storage_path else "jpg"
                info = tarfile.TarInfo(f"images/{image.id}.{suffix}")
                info.size = len(raw)
                tar.addfile(info, io.BytesIO(raw))
    return Response(
        content=archive.getvalue(),
        media_type="application/gzip",
        headers={"Content-Disposition": 'attachment; filename="emberline-export.tar.gz"'},
    )


def _job_payload(job: DeletionJob | None) -> dict[str, object]:
    if job is None:
        return {"status": "not_started"}
    return {
        "job_id": job.id,
        "status": job.status,
        "attempts": job.attempts,
        "error": job.last_error,
        "completed_at": _iso(job.completed_at),
    }


@router.get("/deletion")
async def deletion_status(user: AuthUser = Depends(user_required)) -> dict[str, object]:
    if not persistence_available():
        raise AppError("persistence_not_configured", "Account storage is not configured.", 503)
    job = await find_active_job(user.id)
    if job is None:
        async with session_scope() as session:
            job = (
                await session.execute(
                    select(DeletionJob)
                    .where(DeletionJob.user_id == user.id)
                    .order_by(DeletionJob.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
    return _job_payload(job)


@router.delete("", status_code=200)
async def delete_account(
    user: AuthUser = Depends(user_required),
    storage: SupabaseStorage = Depends(get_storage),
) -> Response:
    job = await start_or_resume(user.id, storage)
    payload = _job_payload(job)
    status_code = 200 if job.status == "completed" else 202
    return Response(
        status_code=status_code,
        content=json.dumps(payload),
        media_type="application/json",
    )
