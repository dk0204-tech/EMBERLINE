"""Phase 12.2 project-collection integration and scoped chat context tests."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.base import Base
from app.database.models import (
    CollectionDocument,
    Document,
    DocumentChunk,
    DocumentCollection,
    Profile,
    ProjectCollection,
)
from app.database.session import get_session
from app.main import app
from app.services.knowledge import (
    detach_collection_from_project,
    project_knowledge_document_ids,
)
from app.services.project_context import resolve_chat_context

USER_A = AuthUser(id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", email="a@example.com", access_token="a")
USER_B = AuthUser(id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", email="b@example.com", access_token="b")


@pytest.fixture
async def db_client(settings, tmp_path):
    db_file = tmp_path / "phase12-knowledge.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_session():
        async with factory() as session:
            yield session

    from app.providers.router import ModelRouter

    app.state.router = ModelRouter(settings)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[user_required] = lambda: USER_A
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, factory, engine
    app.dependency_overrides.clear()
    await engine.dispose()


def as_user(user: AuthUser) -> None:
    app.dependency_overrides[user_required] = lambda: user


async def seed_document(factory, user_id: str, filename: str, content: str) -> str:
    async with factory() as session:
        if await session.get(Profile, user_id) is None:
            session.add(Profile(id=user_id, email=f"{user_id}@example.com"))
            await session.flush()
        document = Document(
            user_id=user_id,
            filename=filename,
            mime="text/plain",
            page_count=1,
            char_count=len(content),
            chunk_count=1,
            indexing_status="indexed",
        )
        session.add(document)
        await session.flush()
        session.add(
            DocumentChunk(document_id=document.id, page=1, chunk_index=0, content=content)
        )
        await session.commit()
        return document.id


async def test_project_collection_attach_detach_ownership_and_overview(db_client) -> None:
    client, factory, _ = db_client
    doc_a = await seed_document(factory, USER_A.id, "lease.txt", "The lease renews in June.")
    doc_b = await seed_document(factory, USER_B.id, "foreign.txt", "Another owner's lease text.")
    project = (await client.post("/api/v1/projects", json={"name": "Lease review"})).json()
    project_id = project["id"]
    collection = (
        await client.post("/api/v1/collections", json={"name": "Lease collection"})
    ).json()
    collection_id = collection["id"]
    foreign_collection = (await client.post("/api/v1/collections", json={"name": "Foreign"})).json()
    # Attach A's document to A's collection; B creates their own collection.
    await client.post(
        f"/api/v1/collections/{collection_id}/documents", json={"document_ids": [doc_a]}
    )
    as_user(USER_B)
    foreign_collection = (
        await client.post("/api/v1/collections", json={"name": "B collection"})
    ).json()
    await client.post(
        f"/api/v1/collections/{foreign_collection['id']}/documents",
        json={"document_ids": [doc_b]},
    )
    as_user(USER_A)

    # Attach collection to project; duplicate attach is idempotent.
    attached = await client.post(
        f"/api/v1/projects/{project_id}/collections",
        json={"collection_ids": [collection_id, collection_id]},
    )
    assert attached.status_code == 201
    assert [item["id"] for item in attached.json()["collections"]] == [collection_id]
    assert attached.json()["collections"][0]["document_count"] == 1
    again = await client.post(
        f"/api/v1/projects/{project_id}/collections",
        json={"collection_ids": [collection_id]},
    )
    assert again.status_code == 201
    assert len(again.json()["collections"]) == 1

    # Foreign collection or project is rejected.
    foreign_attach = await client.post(
        f"/api/v1/projects/{project_id}/collections",
        json={"collection_ids": [foreign_collection["id"]]},
    )
    assert foreign_attach.status_code == 404
    assert foreign_attach.json()["error"]["code"] == "collection_not_found"
    as_user(USER_B)
    assert (
        await client.post(
            f"/api/v1/projects/{project_id}/collections",
            json={"collection_ids": [foreign_collection["id"]]},
        )
    ).status_code == 404
    assert (await client.get(f"/api/v1/projects/{project_id}/knowledge")).status_code == 404
    assert (
        await client.delete(
            f"/api/v1/projects/{project_id}/collections/{collection_id}"
        )
    ).status_code == 404
    as_user(USER_A)

    overview = await client.get(f"/api/v1/projects/{project_id}/knowledge")
    assert overview.status_code == 200
    data = overview.json()
    assert data["total_collections"] == 1
    assert data["total_documents"] == 1
    assert data["indexed_documents"] == 1
    assert data["awaiting_indexing"] == 0
    assert data["failed_indexing"] == 0
    assert data["retrieval"]["available"] is True
    assert data["retrieval"]["lexical_available"] is True
    assert data["retrieval"]["semantic_available"] is False
    assert data["retrieval"]["default_method"] == "lexical"

    # Project chat context includes the collection document only.
    async with factory() as session:
        ctx = await resolve_chat_context(
            session,
            user_id=USER_A.id,
            conversation_id=None,
            project_id=project_id,
            requested_document_ids=[],
            use_memory=False,
        )
    assert ctx.document_ids == [doc_a]
    assert ctx.collection_ids == [collection_id]
    assert ctx.retrieval_scope == "project"

    # Collection scope works only for an attached collection.
    async with factory() as session:
        ctx = await resolve_chat_context(
            session,
            user_id=USER_A.id,
            conversation_id=None,
            project_id=project_id,
            requested_document_ids=[],
            use_memory=False,
            context_scope="collection",
            collection_id=collection_id,
        )
        assert ctx.document_ids == [doc_a]
        assert ctx.context_scope == "collection"
        assert ctx.retrieval_scope == "project+collection"
        with pytest.raises(AppError) as exc:
            await resolve_chat_context(
                session,
                user_id=USER_A.id,
                conversation_id=None,
                project_id=project_id,
                requested_document_ids=[],
                use_memory=False,
                context_scope="collection",
                collection_id=foreign_collection["id"],
            )
        assert exc.value.code == "collection_not_found"

    # Explicit global scope never uses project collection documents.
    async with factory() as session:
        ctx = await resolve_chat_context(
            session,
            user_id=USER_A.id,
            conversation_id=None,
            project_id=project_id,
            requested_document_ids=[],
            use_memory=False,
            context_scope="global",
        )
        assert ctx.document_ids == []
        assert ctx.retrieval_scope == "global"

    # Detach removes the collection from project retrieval but keeps both rows.
    detached = await client.delete(
        f"/api/v1/projects/{project_id}/collections/{collection_id}"
    )
    assert detached.status_code == 200
    assert detached.json()["collections"] == []
    async with factory() as session:
        assert await project_knowledge_document_ids(session, USER_A.id, project_id) == []
        with pytest.raises(AppError):
            await detach_collection_from_project(session, USER_A.id, project_id, collection_id)
        # Collection and document still exist.
        rows = (
            await session.execute(
                DocumentCollection.__table__.select().where(
                    DocumentCollection.id == collection_id
                )
            )
        ).all()
        assert len(rows) == 1
        links = (
            await session.execute(
                CollectionDocument.__table__.select().where(
                    CollectionDocument.collection_id == collection_id
                )
            )
        ).all()
        assert len(links) == 1
        assert await session.get(Document, doc_a) is not None

    # Delete a project with an attached collection: only the link is removed.
    await client.post(
        f"/api/v1/projects/{project_id}/collections",
        json={"collection_ids": [collection_id]},
    )
    assert (await client.delete(f"/api/v1/projects/{project_id}")).status_code == 204
    async with factory() as session:
        links = (await session.execute(ProjectCollection.__table__.select())).all()
        assert len(links) == 0
        assert await session.get(DocumentCollection, collection_id) is not None
        assert await session.get(Document, doc_a) is not None
