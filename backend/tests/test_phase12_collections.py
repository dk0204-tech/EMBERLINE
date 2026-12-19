"""Phase 12 route tests: owner-scoped Knowledge Library collections.

Covers the collections API that the Phase 12 frontend now uses:
create, list, rename, add/remove documents, scoped search and delete.
Uses an in-memory SQLite database and the existing auth dependency override.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.deps import AuthUser, user_required
from app.database.base import Base
from app.database.models import Document, DocumentChunk, DocumentCollection, Profile
from app.database.session import get_session
from app.main import app

USER_A = AuthUser(id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", email="a@example.com", access_token="a")
USER_B = AuthUser(id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", email="b@example.com", access_token="b")


@pytest.fixture
async def db_client(settings, tmp_path):
    db_file = tmp_path / "phase12-collections.db"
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
        )
        session.add(document)
        await session.flush()
        session.add(
            DocumentChunk(
                document_id=document.id,
                page=1,
                chunk_index=0,
                content=content,
            )
        )
        await session.commit()
        return document.id


async def test_collection_crud_ownership_and_scoped_search(db_client) -> None:
    client, factory, _ = db_client
    doc_a = await seed_document(factory, USER_A.id, "alpha.txt", "The contract renews automatically in June.")
    doc_b = await seed_document(factory, USER_B.id, "beta.txt", "The contract belongs to another owner.")

    # Create (name normalised) and list.
    created = await client.post("/api/v1/collections", json={"name": "  Contract review  "})
    assert created.status_code == 200
    collection = created.json()
    assert collection["name"] == "Contract review"
    assert collection["document_ids"] == []
    collection_id = collection["id"]

    listed = await client.get("/api/v1/collections")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["collections"]] == [collection_id]

    # Rename.
    renamed = await client.patch(
        f"/api/v1/collections/{collection_id}", json={"name": "Renewals"}
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Renewals"

    # Add own document. Foreign document rejected without adding anything.
    added = await client.post(
        f"/api/v1/collections/{collection_id}/documents", json={"document_ids": [doc_a]}
    )
    assert added.status_code == 200
    assert added.json()["document_ids"] == [doc_a]

    foreign_add = await client.post(
        f"/api/v1/collections/{collection_id}/documents", json={"document_ids": [doc_b]}
    )
    assert foreign_add.status_code == 404
    assert foreign_add.json()["error"]["code"] == "document_not_found"

    # Scoped lexical search returns the owned document only.
    searched = await client.post(
        f"/api/v1/collections/{collection_id}/search",
        json={"query": "contract renews", "mode": "lexical"},
    )
    assert searched.status_code == 200
    body = searched.json()
    assert body["searched_documents"] == 1
    assert body["hits"], "expected a lexical hit inside the collection"
    assert {hit["document_id"] for hit in body["hits"]} == {doc_a}
    assert all(hit["filename"] == "alpha.txt" for hit in body["hits"])

    # User B cannot see or change User A's collection.
    as_user(USER_B)
    assert (await client.get("/api/v1/collections")).json()["collections"] == []
    assert (
        await client.patch(f"/api/v1/collections/{collection_id}", json={"name": "Stolen"})
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/collections/{collection_id}/documents", json={"document_ids": [doc_b]}
        )
    ).status_code == 404
    assert (
        await client.post(
            f"/api/v1/collections/{collection_id}/search",
            json={"query": "contract", "mode": "lexical"},
        )
    ).status_code == 404
    assert (await client.delete(f"/api/v1/collections/{collection_id}")).status_code == 404

    # Owner removes the document: collection is empty and search reports no documents.
    as_user(USER_A)
    removed = await client.request(
        "DELETE",
        f"/api/v1/collections/{collection_id}/documents",
        json={"document_ids": [doc_a]},
    )
    assert removed.status_code == 200
    assert removed.json()["document_ids"] == []

    empty_search = await client.post(
        f"/api/v1/collections/{collection_id}/search",
        json={"query": "contract renews", "mode": "lexical"},
    )
    assert empty_search.status_code == 200
    assert empty_search.json()["searched_documents"] == 0
    assert empty_search.json()["hits"] == []

    # Deleting a collection keeps the owned document.
    deleted = await client.delete(f"/api/v1/collections/{collection_id}")
    assert deleted.status_code == 204
    assert (await client.get("/api/v1/collections")).json()["collections"] == []
    documents = await client.get("/api/v1/documents")
    assert documents.status_code == 200
    assert [doc["id"] for doc in documents.json()["documents"]] == [doc_a]
