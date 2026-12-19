"""Shared ownership helpers and serializers for Phase 11 resources."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.database.models import (
    Conversation,
    Document,
    MemoryEntry,
    Profile,
    Project,
    ProjectDocument,
    PromptVersion,
    SavedPrompt,
    UserPreference,
    Workflow,
    WorkflowRun,
    WorkflowRunStep,
    WorkflowStep,
    Workspace,
)
from app.services.prompts import extract_variables


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


async def ensure_profile_row(session: AsyncSession, user_id: str, email: str | None) -> Profile:
    profile = await session.get(Profile, user_id)
    if profile is None:
        profile = Profile(id=user_id, email=email)
        session.add(profile)
        await session.flush()
    elif email and profile.email != email:
        profile.email = email
    return profile


async def ensure_workspace(session: AsyncSession, user_id: str, email: str | None = None) -> Workspace:
    await ensure_profile_row(session, user_id, email)
    existing = (
        await session.execute(
            select(Workspace).where(Workspace.user_id == user_id).order_by(Workspace.created_at)
        )
    ).scalars().first()
    if existing is not None:
        return existing
    workspace = Workspace(user_id=user_id, name="Personal workspace")
    session.add(workspace)
    await session.flush()
    return workspace


async def ensure_preferences(session: AsyncSession, user_id: str, email: str | None = None) -> UserPreference:
    await ensure_profile_row(session, user_id, email)
    preferences = await session.get(UserPreference, user_id)
    if preferences is None:
        preferences = UserPreference(user_id=user_id)
        session.add(preferences)
        await session.flush()
    return preferences


async def owned_project(session: AsyncSession, project_id: str, user_id: str) -> Project:
    project = await session.get(Project, project_id)
    if project is None or project.user_id != user_id:
        raise AppError("project_not_found", "Project not found.", 404)
    return project


async def owned_prompt(session: AsyncSession, prompt_id: str, user_id: str) -> SavedPrompt:
    prompt = await session.get(SavedPrompt, prompt_id)
    if prompt is None or prompt.user_id != user_id:
        raise AppError("prompt_not_found", "Prompt not found.", 404)
    return prompt


async def owned_workflow(session: AsyncSession, workflow_id: str, user_id: str) -> Workflow:
    workflow = await session.get(Workflow, workflow_id)
    if workflow is None or workflow.user_id != user_id:
        raise AppError("workflow_not_found", "Workflow not found.", 404)
    return workflow


async def owned_memory(session: AsyncSession, memory_id: str, user_id: str) -> MemoryEntry:
    memory = await session.get(MemoryEntry, memory_id)
    if memory is None or memory.user_id != user_id:
        raise AppError("memory_not_found", "Memory entry not found.", 404)
    return memory


def profile_payload(profile: Profile, workspace: Workspace, preferences: UserPreference) -> dict[str, Any]:
    return {
        "profile": {
            "id": profile.id,
            "email": profile.email,
            "display_name": profile.display_name,
            "onboarding_completed": bool(profile.onboarding_completed),
            "created_at": iso(profile.created_at),
        },
        "workspace": {"id": workspace.id, "name": workspace.name},
        "preferences": {
            "theme": preferences.theme,
            "default_response_mode": preferences.default_response_mode,
            "default_model": preferences.default_model,
            "memory_enabled": bool(preferences.memory_enabled),
        },
    }


def memory_payload(row: MemoryEntry) -> dict[str, Any]:
    return {
        "id": row.id,
        "scope": row.scope,
        "project_id": row.project_id,
        "content": row.content,
        "source": row.source,
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def prompt_payload(row: SavedPrompt) -> dict[str, Any]:
    tags = row.tags if isinstance(row.tags, list) else []
    return {
        "id": row.id,
        "title": row.title,
        "description": row.description,
        "body": row.body,
        "category": row.category,
        "tags": [str(tag) for tag in tags],
        "favorite": bool(row.favorite),
        "variables": extract_variables(row.body),
        "current_version": int(row.current_version),
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def prompt_version_payload(row: PromptVersion) -> dict[str, Any]:
    return {
        "version": row.version,
        "title": row.title,
        "body": row.body,
        "created_at": iso(row.created_at),
    }


def workflow_step_payload(row: WorkflowStep) -> dict[str, Any]:
    return {
        "id": row.id,
        "position": row.position,
        "title": row.title,
        "instruction": row.instruction,
        "model": row.model,
        "input_from": row.input_from,
    }


def workflow_payload(row: Workflow, steps: list[WorkflowStep]) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "steps": [workflow_step_payload(step) for step in steps],
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


def run_step_payload(row: WorkflowRunStep) -> dict[str, Any]:
    return {
        "id": row.id,
        "position": row.position,
        "title": row.title,
        "instruction": row.instruction,
        "model": row.model,
        "resolved_model": row.resolved_model,
        "status": row.status,
        "input": row.input,
        "output": row.output,
        "error": row.error,
        "started_at": iso(row.started_at),
        "finished_at": iso(row.finished_at),
    }


def workflow_run_payload(row: WorkflowRun, steps: list[WorkflowRunStep]) -> dict[str, Any]:
    return {
        "id": row.id,
        "workflow_id": row.workflow_id,
        "status": row.status,
        "input": row.input,
        "output": row.output,
        "error": row.error,
        "cancel_requested": bool(row.cancel_requested),
        "attempt": int(row.attempt or 0),
        "retryable": row.status in {"failed", "cancelled", "interrupted"},
        "steps": [run_step_payload(step) for step in steps],
        "created_at": iso(row.created_at),
        "started_at": iso(row.started_at),
        "finished_at": iso(row.finished_at),
    }


async def project_counts(session: AsyncSession, project_id: str) -> tuple[int, int]:
    conversation_count = int(
        (
            await session.execute(
                select(func.count(Conversation.id)).where(Conversation.project_id == project_id)
            )
        ).scalar_one()
    )
    document_count = int(
        (
            await session.execute(
                select(func.count(ProjectDocument.document_id)).where(
                    ProjectDocument.project_id == project_id
                )
            )
        ).scalar_one()
    )
    return conversation_count, document_count


def project_summary_payload(
    project: Project, conversation_count: int, document_count: int
) -> dict[str, Any]:
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "icon": project.icon,
        "preferred_model": project.preferred_model,
        "archived": bool(project.archived),
        "created_at": iso(project.created_at),
        "updated_at": iso(project.updated_at),
        "conversation_count": conversation_count,
        "document_count": document_count,
    }


async def project_detail_payload(session: AsyncSession, project: Project) -> dict[str, Any]:
    conversation_count, document_count = await project_counts(session, project.id)
    payload = project_summary_payload(project, conversation_count, document_count)
    payload["instructions"] = project.instructions
    documents = (
        await session.execute(
            select(Document)
            .join(ProjectDocument, ProjectDocument.document_id == Document.id)
            .where(ProjectDocument.project_id == project.id, Document.user_id == project.user_id)
            .order_by(Document.created_at.desc())
        )
    ).scalars().all()
    payload["documents"] = [
        {
            "id": doc.id,
            "filename": doc.filename,
            "mime": doc.mime,
            "page_count": doc.page_count,
            "chunk_count": doc.chunk_count,
            "created_at": iso(doc.created_at),
        }
        for doc in documents
    ]
    conversations = (
        await session.execute(
            select(Conversation)
            .where(Conversation.project_id == project.id, Conversation.user_id == project.user_id)
            .order_by(Conversation.updated_at.desc())
            .limit(50)
        )
    ).scalars().all()
    payload["conversations"] = [
        {
            "id": item.id,
            "title": item.title,
            "model": item.model,
            "project_id": item.project_id,
            "updated_at": iso(item.updated_at),
            "created_at": iso(item.created_at),
        }
        for item in conversations
    ]
    memories = (
        await session.execute(
            select(MemoryEntry)
            .where(
                MemoryEntry.user_id == project.user_id,
                MemoryEntry.scope == "project",
                MemoryEntry.project_id == project.id,
            )
            .order_by(MemoryEntry.updated_at.desc())
        )
    ).scalars().all()
    payload["memory"] = [memory_payload(item) for item in memories]
    from app.services.knowledge import project_collections_payload

    payload["collections"] = await project_collections_payload(session, project.user_id, project.id)
    return payload
