from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.database.base import Base
from app.database.session import get_session
from app.main import app
from app.services.conversations import owned_conversation, save_turn

USER_A = AuthUser(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", email="a@example.com", access_token="a")
USER_B = AuthUser(id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", email="b@example.com", access_token="b")


@pytest.fixture
async def db_client():
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[user_required] = lambda: USER_A

    class _FakeStorage:
        async def signed_url(self, user_id: str, path: str) -> str:
            return ""

    app.state.storage = _FakeStorage()
    from httpx import ASGITransport

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, factory, engine
    app.dependency_overrides.clear()
    await engine.dispose()


async def test_create_list_rename_delete(db_client) -> None:
    client, _, _ = db_client
    created = await client.post("/api/v1/conversations", json={"title": "First light"})
    assert created.status_code == 201
    conversation_id = created.json()["id"]

    listing = await client.get("/api/v1/conversations")
    assert listing.status_code == 200
    assert [c["id"] for c in listing.json()["conversations"]] == [conversation_id]

    renamed = await client.patch(
        f"/api/v1/conversations/{conversation_id}", json={"title": "Renamed thread"}
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Renamed thread"

    deleted = await client.delete(f"/api/v1/conversations/{conversation_id}")
    assert deleted.status_code == 204
    assert (await client.get(f"/api/v1/conversations/{conversation_id}")).status_code == 404


async def test_owner_only_access(db_client, monkeypatch) -> None:
    client, factory, _ = db_client
    created = await client.post("/api/v1/conversations", json={"title": "Private"})
    conversation_id = created.json()["id"]

    app.dependency_overrides[user_required] = lambda: USER_B
    response = await client.get(f"/api/v1/conversations/{conversation_id}")
    assert response.status_code == 404
    assert (await client.patch(f"/api/v1/conversations/{conversation_id}", json={"title": "x"})).status_code == 404
    assert (await client.delete(f"/api/v1/conversations/{conversation_id}")).status_code == 404
    app.dependency_overrides[user_required] = lambda: USER_A


async def test_save_turn_and_ownership_service(db_client) -> None:
    _, factory, _ = db_client
    async with factory() as session:
        conversation_id = await save_turn(
            session, USER_A.id, USER_A.email, None, "What is Emberline?", "A warm AI workspace.", "gemini-3.8-flash", None
        )
    assert conversation_id
    async with factory() as session:
        conversation = await owned_conversation(session, conversation_id, USER_A.id)
        assert conversation.title == "What is Emberline?"
        with pytest.raises(AppError) as error:
            await owned_conversation(session, conversation_id, USER_B.id)
        assert error.value.status_code == 404


async def test_conversation_detail_returns_persisted_messages(db_client) -> None:
    client, factory, _ = db_client
    async with factory() as session:
        conversation_id = await save_turn(
            session,
            USER_A.id,
            USER_A.email,
            None,
            "When does the lease renew?",
            "It renews in June [S1].",
            "dk_alpha",
            None,
            assistant_attachments=[
                {
                    "type": "document_source",
                    "document_id": "d1",
                    "filename": "lease.txt",
                    "page": 2,
                    "snippet": "The lease renews in June.",
                }
            ],
        )
    response = await client.get(f"/api/v1/conversations/{conversation_id}")
    assert response.status_code == 200
    detail = response.json()
    assert detail["message_count"] == 2
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    source = detail["messages"][1]["attachments"][0]
    assert source["type"] == "document_source"
    assert source["page"] == 2


async def test_guest_turn_is_not_persisted(db_client) -> None:
    _, factory, _ = db_client
    async with factory() as session:
        assert await save_turn(session, None, None, None, "hi", "hello", "m", None) is None
