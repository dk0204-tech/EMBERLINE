"""Profile, personal workspace and real dashboard data."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_router
from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.models import (
    AudioTranscription,
    Conversation,
    Document,
    ForgeArtifact,
    ForgeDataset,
    ForgeEvaluation,
    ForgeExperiment,
    GeneratedImage,
    MemoryEntry,
    Profile,
    Project,
    SavedPrompt,
    UsageRecord,
    UserPreference,
    Workspace,
)
from app.database.session import get_session
from app.providers.router import ModelRouter
from app.schemas.phase11 import ProfileUpdate, WorkspaceUpdate
from app.services.workspace import (
    ensure_preferences,
    ensure_profile_row,
    ensure_workspace,
    iso,
    profile_payload,
    project_counts,
    project_summary_payload,
)
from app.api.routes.projects import project_list_counts

router = APIRouter(tags=["profile"])


async def _bundle(session: AsyncSession, user: AuthUser) -> tuple[Profile, Workspace, UserPreference]:
    profile = await ensure_profile_row(session, user.id, user.email)
    workspace = await ensure_workspace(session, user.id, user.email)
    preferences = await ensure_preferences(session, user.id, user.email)
    return profile, workspace, preferences


@router.get("/api/v1/profile")
async def get_profile(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    profile, workspace, preferences = await _bundle(session, user)
    await session.commit()
    return profile_payload(profile, workspace, preferences)


@router.patch("/api/v1/profile")
async def update_profile(
    payload: ProfileUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    profile, workspace, preferences = await _bundle(session, user)
    fields = payload.model_fields_set
    if "display_name" in fields:
        profile.display_name = payload.display_name
    if "onboarding_completed" in fields and payload.onboarding_completed is not None:
        profile.onboarding_completed = payload.onboarding_completed
    if payload.workspace_name is not None:
        workspace.name = payload.workspace_name
    if payload.preferences is not None:
        prefs = payload.preferences
        pref_fields = prefs.model_fields_set
        if "theme" in pref_fields and prefs.theme is not None:
            preferences.theme = prefs.theme
        if "default_response_mode" in pref_fields and prefs.default_response_mode is not None:
            preferences.default_response_mode = prefs.default_response_mode
        if "memory_enabled" in pref_fields and prefs.memory_enabled is not None:
            preferences.memory_enabled = prefs.memory_enabled
        if "default_model" in pref_fields:
            if prefs.default_model in (None, ""):
                preferences.default_model = None
            else:
                candidate = prefs.default_model.strip()
                if candidate != "dk_delta" and model_router.info_for(candidate) is None:
                    raise AppError(
                        "invalid_model",
                        "The selected default model is not available on this server.",
                        400,
                    )
                preferences.default_model = candidate
    await session.commit()
    await session.refresh(profile)
    await session.refresh(workspace)
    await session.refresh(preferences)
    return profile_payload(profile, workspace, preferences)


@router.patch("/api/v1/workspace")
async def rename_workspace(
    payload: WorkspaceUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    workspace = await ensure_workspace(session, user.id, user.email)
    workspace.name = payload.name
    await session.commit()
    await session.refresh(workspace)
    return {"id": workspace.id, "name": workspace.name}


@router.get("/api/v1/dashboard")
async def dashboard(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    profile, workspace, preferences = await _bundle(session, user)

    recent_conversations = (
        await session.execute(
            select(Conversation)
            .where(Conversation.user_id == user.id, Conversation.archived.is_(False))
            .order_by(Conversation.updated_at.desc())
            .limit(5)
        )
    ).scalars().all()
    recent_documents = (
        await session.execute(
            select(Document)
            .where(Document.user_id == user.id)
            .order_by(Document.created_at.desc())
            .limit(5)
        )
    ).scalars().all()
    favorite_prompts = (
        await session.execute(
            select(SavedPrompt)
            .where(SavedPrompt.user_id == user.id, SavedPrompt.favorite.is_(True))
            .order_by(SavedPrompt.updated_at.desc())
            .limit(5)
        )
    ).scalars().all()
    recent_projects = (
        await session.execute(
            select(Project)
            .where(Project.user_id == user.id, Project.archived.is_(False))
            .order_by(Project.updated_at.desc())
            .limit(5)
        )
    ).scalars().all()
    counts = await project_list_counts(session, user.id, [p.id for p in recent_projects])

    usage_rows = (
        await session.execute(
            select(
                UsageRecord.provider,
                UsageRecord.model,
                func.count(UsageRecord.id).label("uses"),
                func.max(UsageRecord.created_at).label("last_used"),
            )
            .where(UsageRecord.user_id == user.id, UsageRecord.kind == "chat")
            .group_by(UsageRecord.provider, UsageRecord.model)
            .order_by(func.max(UsageRecord.created_at).desc())
            .limit(5)
        )
    ).all()

    async def count(model: object, *conditions: object) -> int:
        return int(
            (
                await session.execute(select(func.count()).select_from(model).where(*conditions))  # type: ignore[arg-type]
            ).scalar_one()
        )

    usage = {
        "chat_requests": await count(UsageRecord, UsageRecord.user_id == user.id, UsageRecord.kind == "chat"),
        "generated_images": await count(GeneratedImage, GeneratedImage.user_id == user.id),
        "transcriptions": await count(AudioTranscription, AudioTranscription.user_id == user.id),
        "recent_models": [
            {
                "provider": row.provider,
                "model": row.model,
                "uses": int(row.uses),
                "last_used": iso(row.last_used),
            }
            for row in usage_rows
        ],
    }
    counts_block = {
        "conversations": await count(Conversation, Conversation.user_id == user.id),
        "projects": await count(Project, Project.user_id == user.id),
        "documents": await count(Document, Document.user_id == user.id),
        "prompts": await count(SavedPrompt, SavedPrompt.user_id == user.id),
        "memories": await count(MemoryEntry, MemoryEntry.user_id == user.id),
    }
    forge_counts = {
        "datasets": await count(ForgeDataset, ForgeDataset.user_id == user.id),
        "experiments": await count(ForgeExperiment, ForgeExperiment.user_id == user.id),
        "evaluations": await count(ForgeEvaluation, ForgeEvaluation.user_id == user.id),
        "artifacts": await count(ForgeArtifact, ForgeArtifact.user_id == user.id),
    }
    latest_experiment = (
        await session.execute(
            select(ForgeExperiment)
            .where(ForgeExperiment.user_id == user.id)
            .order_by(ForgeExperiment.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    latest_artifact = (
        await session.execute(
            select(ForgeArtifact)
            .where(ForgeArtifact.user_id == user.id)
            .order_by(ForgeArtifact.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    await session.commit()

    name = profile.display_name or (profile.email.split("@")[0] if profile.email else "there")
    return {
        "name": name,
        "workspace": {"id": workspace.id, "name": workspace.name},
        "profile": {
            "display_name": profile.display_name,
            "onboarding_completed": bool(profile.onboarding_completed),
        },
        "preferences": {
            "theme": preferences.theme,
            "default_response_mode": preferences.default_response_mode,
            "default_model": preferences.default_model,
            "memory_enabled": bool(preferences.memory_enabled),
        },
        "recent_conversations": [
            {
                "id": item.id,
                "title": item.title,
                "model": item.model,
                "project_id": item.project_id,
                "updated_at": iso(item.updated_at),
            }
            for item in recent_conversations
        ],
        "recent_projects": [
            project_summary_payload(
                item,
                sum(1 for c in counts["conversations"] if c.project_id == item.id),
                sum(1 for c in counts["documents"] if c.project_id == item.id),
            )
            for item in recent_projects
        ],
        "recent_documents": [
            {
                "id": item.id,
                "filename": item.filename,
                "mime": item.mime,
                "page_count": item.page_count,
                "created_at": iso(item.created_at),
            }
            for item in recent_documents
        ],
        "favorite_prompts": [
            {
                "id": item.id,
                "title": item.title,
                "category": item.category,
                "updated_at": iso(item.updated_at),
            }
            for item in favorite_prompts
        ],
        "usage": usage,
        "counts": counts_block,
        "forge": {
            "counts": forge_counts,
            "latest_experiment": (
                {
                    "run_id": latest_experiment.run_id,
                    "name": latest_experiment.name,
                    "status": latest_experiment.status,
                    "base_model": latest_experiment.base_model,
                }
                if latest_experiment
                else None
            ),
            "latest_artifact": (
                {
                    "identity": latest_artifact.identity,
                    "version": latest_artifact.version,
                    "release_state": latest_artifact.release_state,
                }
                if latest_artifact
                else None
            ),
            "training_environment": "external_gpu_required",
        },
    }
