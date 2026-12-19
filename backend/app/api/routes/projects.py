"""Personal projects: CRUD, archive/restore, document references."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_router
from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.models import (
    Conversation,
    Document,
    MemoryEntry,
    Project,
    ProjectDocument,
)
from app.database.session import get_session
from app.providers.router import ModelRouter
from app.schemas.phase11 import (
    ProjectCollectionsUpdate,
    ProjectCreate,
    ProjectDocumentsUpdate,
    ProjectUpdate,
)
from app.services.knowledge import (
    attach_collections_to_project,
    detach_collection_from_project,
    project_knowledge_overview,
    remove_all_project_collections,
)
from app.core.config import get_settings
from app.services.workspace import (
    ensure_profile_row,
    owned_project,
    project_counts,
    project_detail_payload,
    project_summary_payload,
)

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


async def project_list_counts(
    session: AsyncSession, user_id: str, project_ids: list[str] | None = None
) -> dict[str, list[tuple[str, int]]]:
    conv_stmt = (
        select(Conversation.project_id, func.count(Conversation.id))
        .where(Conversation.user_id == user_id, Conversation.project_id.is_not(None))
        .group_by(Conversation.project_id)
    )
    doc_stmt = (
        select(ProjectDocument.project_id, func.count(ProjectDocument.document_id))
        .join(Project, Project.id == ProjectDocument.project_id)
        .where(Project.user_id == user_id)
        .group_by(ProjectDocument.project_id)
    )
    if project_ids is not None:
        if not project_ids:
            return {"conversations": [], "documents": []}
        conv_stmt = conv_stmt.where(Conversation.project_id.in_(project_ids))
        doc_stmt = doc_stmt.where(ProjectDocument.project_id.in_(project_ids))
    conversations = [(str(a), int(b)) for a, b in (await session.execute(conv_stmt)).all()]
    documents = [(str(a), int(b)) for a, b in (await session.execute(doc_stmt)).all()]
    return {"conversations": conversations, "documents": documents}


def _validate_model(model_router: ModelRouter, model: str | None) -> str | None:
    if model in (None, ""):
        return None
    candidate = model.strip()
    if candidate != "dk_delta" and model_router.info_for(candidate) is None:
        raise AppError("invalid_model", "The preferred model is not available on this server.", 400)
    return candidate


@router.get("")
async def list_projects(
    include_archived: bool = Query(default=False),
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    statement = select(Project).where(Project.user_id == user.id)
    if not include_archived:
        statement = statement.where(Project.archived.is_(False))
    projects = list(
        (await session.execute(statement.order_by(Project.updated_at.desc()).limit(200)))
        .scalars()
        .all()
    )
    counts = await project_list_counts(session, user.id, [p.id for p in projects])
    conv_map = dict(counts["conversations"])
    doc_map = dict(counts["documents"])
    return {
        "projects": [
            project_summary_payload(p, conv_map.get(p.id, 0), doc_map.get(p.id, 0)) for p in projects
        ]
    }


@router.post("", status_code=201)
async def create_project(
    payload: ProjectCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    await ensure_profile_row(session, user.id, user.email)
    project = Project(
        user_id=user.id,
        name=payload.name,
        description=payload.description,
        icon=payload.icon or "folder",
        instructions=payload.instructions,
        preferred_model=_validate_model(model_router, payload.preferred_model),
    )
    session.add(project)
    await session.commit()
    await session.refresh(project)
    return project_summary_payload(project, 0, 0)


@router.get("/{project_id}")
async def get_project(
    project_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    project = await owned_project(session, project_id, user.id)
    return await project_detail_payload(session, project)


@router.patch("/{project_id}")
async def update_project(
    project_id: str,
    payload: ProjectUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    project = await owned_project(session, project_id, user.id)
    fields = payload.model_fields_set
    if "name" in fields and payload.name is not None:
        project.name = payload.name
    if "description" in fields and payload.description is not None:
        project.description = payload.description
    if "icon" in fields and payload.icon is not None:
        project.icon = payload.icon or "folder"
    if "instructions" in fields and payload.instructions is not None:
        project.instructions = payload.instructions
    if "preferred_model" in fields:
        project.preferred_model = _validate_model(model_router, payload.preferred_model)
    if "archived" in fields and payload.archived is not None:
        project.archived = payload.archived
    await session.commit()
    await session.refresh(project)
    conversation_count, document_count = await project_counts(session, project.id)
    return project_summary_payload(project, conversation_count, document_count)


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> None:
    project = await owned_project(session, project_id, user.id)
    # Only project links and project-scoped memory are removed. Conversations,
    # documents and global memory stay with the account.
    conversations = (
        await session.execute(
            select(Conversation).where(
                Conversation.project_id == project.id, Conversation.user_id == user.id
            )
        )
    ).scalars().all()
    for conversation in conversations:
        conversation.project_id = None
    links = (
        await session.execute(
            select(ProjectDocument).where(ProjectDocument.project_id == project.id)
        )
    ).scalars().all()
    for link in links:
        await session.delete(link)
    memories = (
        await session.execute(
            select(MemoryEntry).where(
                MemoryEntry.user_id == user.id,
                MemoryEntry.scope == "project",
                MemoryEntry.project_id == project.id,
            )
        )
    ).scalars().all()
    for memory in memories:
        await session.delete(memory)
    # Collection links are removed; collections and documents stay.
    await remove_all_project_collections(session, project.id)
    await session.delete(project)
    await session.commit()


@router.post("/{project_id}/documents", status_code=201)
async def attach_documents(
    project_id: str,
    payload: ProjectDocumentsUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    project = await owned_project(session, project_id, user.id)
    existing_links = set(
        (
            await session.execute(
                select(ProjectDocument.document_id).where(
                    ProjectDocument.project_id == project.id
                )
            )
        ).scalars().all()
    )
    for document_id in dict.fromkeys(payload.document_ids):
        document = await session.get(Document, document_id)
        if document is None or document.user_id != user.id:
            raise AppError("document_not_found", "Document not found.", 404)
        if document_id not in existing_links:
            session.add(ProjectDocument(project_id=project.id, document_id=document_id))
    await session.commit()
    return await project_detail_payload(session, project)


@router.post("/{project_id}/collections", status_code=201)
async def attach_collections(
    project_id: str,
    payload: ProjectCollectionsUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    project = await owned_project(session, project_id, user.id)
    await attach_collections_to_project(session, user.id, project.id, payload.collection_ids)
    return await project_detail_payload(session, project)


@router.delete("/{project_id}/collections/{collection_id}", status_code=200)
async def detach_collection(
    project_id: str,
    collection_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    project = await owned_project(session, project_id, user.id)
    await detach_collection_from_project(session, user.id, project.id, collection_id)
    return await project_detail_payload(session, project)


@router.get("/{project_id}/knowledge")
async def project_knowledge(
    project_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    project = await owned_project(session, project_id, user.id)
    return await project_knowledge_overview(session, user.id, project.id, get_settings())


@router.delete("/{project_id}/documents/{document_id}", status_code=200)
async def detach_document(
    project_id: str,
    document_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    project = await owned_project(session, project_id, user.id)
    link = await session.get(ProjectDocument, (project.id, document_id))
    if link is None:
        raise AppError("document_not_in_project", "Document is not attached to this project.", 404)
    await session.delete(link)
    await session.commit()
    return await project_detail_payload(session, project)
