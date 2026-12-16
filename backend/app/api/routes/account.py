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
    GeneratedImage,
    MemoryEntry,
    Message,
    Profile,
    Project,
    SavedPrompt,
    UsageRecord,
    UserPreference,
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
        "format_version": 3,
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
