"""Durable account deletion.

Order matters: collect object paths, delete Storage, delete database rows, then
delete the auth identity. The job row is independent of the profile so a retry
still has the user id after the profile cascade. A job never reports completed
while Storage or Auth cleanup is outstanding.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import delete, select

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database.models import (
    Conversation,
    DeletionJob,
    GeneratedImage,
    Message,
    Profile,
    Workflow,
    WorkflowRun,
    WorkflowRunStep,
    WorkflowStep,
)
from app.database.session import persistence_available, session_scope
from app.storage.supabase import SupabaseStorage

logger = logging.getLogger("emberline.account")


async def find_active_job(user_id: str) -> DeletionJob | None:
    async with session_scope() as session:
        return (
            await session.execute(
                select(DeletionJob)
                .where(DeletionJob.user_id == user_id, DeletionJob.status != "completed")
                .order_by(DeletionJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()


async def create_job(user_id: str) -> DeletionJob:
    paths: list[str] = []
    async with session_scope() as session:
        images = (
            await session.execute(
                select(GeneratedImage.storage_path).where(
                    GeneratedImage.user_id == user_id,
                    GeneratedImage.storage_path.is_not(None),
                )
            )
        ).scalars().all()
        paths.extend(path for path in images if path)
        messages = (
            await session.execute(
                select(Message.attachments)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(Conversation.user_id == user_id, Message.attachments.is_not(None))
            )
        ).scalars().all()
        for attachments in messages:
            for item in attachments or []:
                if isinstance(item, dict) and item.get("path"):
                    paths.append(str(item["path"]))
        job = DeletionJob(
            user_id=user_id,
            status="pending",
            storage_paths=paths,
        )
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return job


async def _delete_auth_user(settings: Settings, user_id: str) -> tuple[bool, str | None]:
    if not (settings.supabase_url and settings.supabase_secret_key):
        return False, "auth_admin_not_configured"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.delete(
                f"{settings.supabase_url.rstrip('/')}/auth/v1/admin/users/{user_id}",
                headers={
                    "apikey": settings.supabase_secret_key,
                },
            )
    except httpx.HTTPError:
        return False, "auth_unreachable"
    if response.status_code in (200, 204, 404):
        return True, None
    return False, f"auth_status_{response.status_code}"


async def process_job(
    job_id: str,
    storage: SupabaseStorage,
    settings: Settings | None = None,
) -> DeletionJob:
    settings = settings or get_settings()
    async with session_scope() as session:
        job = await session.get(DeletionJob, job_id)
        if job is None:
            raise AppError("deletion_job_not_found", "Deletion job not found.", 404)
        if job.status == "completed":
            return job
        job.status = "processing"
        job.attempts += 1
        job.updated_at = datetime.now(timezone.utc)
        await session.commit()
        paths = list(job.storage_paths or [])
        user_id = job.user_id

    storage_failed = False
    for path in paths:
        try:
            await storage.delete(user_id, path)
        except Exception:  # noqa: BLE001 - retry later, keep deleting others
            storage_failed = True
            logger.warning("deletion_storage_failed job=%s", job_id)
    if storage_failed:
        async with session_scope() as session:
            job = await session.get(DeletionJob, job_id)
            if job is None:
                raise AppError("deletion_job_not_found", "Deletion job not found.", 404)
            job.status = "failed"
            job.last_error = "storage_cleanup_incomplete"
            job.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return job

    try:
        async with session_scope() as session:
            profile = await session.get(Profile, user_id)
            if profile is not None:
                # Explicit workflow cleanup so account deletion removes all
                # inputs, step outputs and runs even when DB cascades are off.
                run_ids = select(WorkflowRun.id).where(WorkflowRun.user_id == user_id)
                workflow_ids = select(Workflow.id).where(Workflow.user_id == user_id)
                await session.execute(
                    delete(WorkflowRunStep).where(WorkflowRunStep.run_id.in_(run_ids))
                )
                await session.execute(
                    delete(WorkflowRun).where(WorkflowRun.user_id == user_id)
                )
                await session.execute(
                    delete(WorkflowStep).where(WorkflowStep.workflow_id.in_(workflow_ids))
                )
                await session.execute(delete(Workflow).where(Workflow.user_id == user_id))
                await session.delete(profile)
                await session.commit()
    except Exception:  # noqa: BLE001
        logger.exception("deletion_database_failed job=%s", job_id)
        async with session_scope() as session:
            job = await session.get(DeletionJob, job_id)
            if job is None:
                raise AppError("deletion_job_not_found", "Deletion job not found.", 404)
            job.status = "failed"
            job.last_error = "database_cleanup_failed"
            job.updated_at = datetime.now(timezone.utc)
            await session.commit()
            return job

    auth_ok, auth_error = await _delete_auth_user(settings, user_id)
    async with session_scope() as session:
        job = await session.get(DeletionJob, job_id)
        if job is None:
            raise AppError("deletion_job_not_found", "Deletion job not found.", 404)
        job.updated_at = datetime.now(timezone.utc)
        if auth_ok:
            job.status = "completed"
            job.completed_at = datetime.now(timezone.utc)
            job.last_error = None
        else:
            job.status = "failed"
            job.last_error = auth_error or "auth_cleanup_failed"
        await session.commit()
        return job


async def start_or_resume(user_id: str, storage: SupabaseStorage) -> DeletionJob:
    if not persistence_available():
        raise AppError(
            "persistence_not_configured",
            "Account storage is not configured on the server.",
            503,
        )
    job = await find_active_job(user_id)
    if job is None:
        job = await create_job(user_id)
    return await process_job(job.id, storage)