from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError, ProviderError
from app.database.base import Base
from app.database.models import Conversation, Document, DocumentChunk, WorkflowRun
from app.database.session import get_session
from app.main import app
from app.audio.router import AudioRouter
from app.providers.images import ImageProvider
from app.providers.router import ModelRouter
from app.services.local_catalogue import LocalModelCatalogue
from app.services.model_hub import ModelHubService
from app.services.project_context import resolve_chat_context
from app.storage.supabase import SupabaseStorage

USER_A = AuthUser(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", email="a@example.com", access_token="a")
USER_B = AuthUser(id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", email="b@example.com", access_token="b")

QWEN3_REVISION = "cdbee75f17c01a7cc42f958dc650907174af0554"
VALID_CHECKSUM = "a" * 64
COMPLETE_CARD = (
    "Identity: emberline:dk_delta-sft-candidate. Base Model: Qwen3-4B-Instruct-2507. "
    "License: apache-2.0. Training Method: QLoRA SFT. Evaluation: completed. "
    "Limitations: fine-tuned candidate, not foundation pretraining."
)

ENTRY = {
    "messages": [
        {"role": "system", "content": "You are a precise assistant."},
        {"role": "user", "content": "Say ready."},
        {"role": "assistant", "content": "Ready."},
    ]
}


@pytest.fixture
async def db_client(settings, tmp_path):
    app.state.router = ModelRouter(settings)
    app.state.images = ImageProvider(settings)
    app.state.audio = AudioRouter(settings)
    app.state.storage = SupabaseStorage(settings)
    app.state.hub = ModelHubService(settings)
    app.state.local_catalogue = LocalModelCatalogue(settings)
    db_file = tmp_path / "phase11-test.db"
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


# ---------------------------------------------------------------- profile / onboarding


async def test_profile_onboarding_and_dashboard(db_client) -> None:
    client, _, _ = db_client
    profile = await client.get("/api/v1/profile")
    assert profile.status_code == 200
    body = profile.json()
    assert body["profile"]["onboarding_completed"] is False
    assert body["workspace"]["name"] == "Personal workspace"
    assert body["preferences"]["memory_enabled"] is False

    updated = await client.patch(
        "/api/v1/profile",
        json={
            "display_name": "  Alex  ",
            "workspace_name": "Research desk",
            "onboarding_completed": True,
            "preferences": {
                "theme": "light",
                "default_response_mode": "deep",
                "memory_enabled": False,
            },
        },
    )
    assert updated.status_code == 200
    saved = updated.json()
    assert saved["profile"]["display_name"] == "Alex"
    assert saved["profile"]["onboarding_completed"] is True
    assert saved["workspace"]["name"] == "Research desk"
    assert saved["preferences"] == {
        "theme": "light",
        "default_response_mode": "deep",
        "default_model": None,
        "memory_enabled": False,
    }

    bad_model = await client.patch("/api/v1/profile", json={"preferences": {"default_model": "not-a-model"}})
    assert bad_model.status_code == 400

    renamed = await client.patch("/api/v1/workspace", json={"name": "Forge desk"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Forge desk"

    dashboard = await client.get("/api/v1/dashboard")
    assert dashboard.status_code == 200
    data = dashboard.json()
    assert data["name"] == "Alex"
    assert data["counts"]["projects"] == 0
    assert data["usage"]["chat_requests"] == 0
    assert data["forge"]["training_environment"] == "external_gpu_required"

    # Ownership: user B sees their own fresh profile, not A's workspace or display name.
    as_user(USER_B)
    other = (await client.get("/api/v1/profile")).json()
    assert other["profile"]["display_name"] is None
    assert other["workspace"]["name"] == "Personal workspace"


# ---------------------------------------------------------------- projects and isolation


async def test_project_lifecycle_and_cross_user_rejection(db_client) -> None:
    client, factory, _ = db_client
    created = await client.post(
        "/api/v1/projects",
        json={
            "name": "ORION",
            "description": "Research project",
            "icon": "flask",
            "instructions": "Use only project sources.",
        },
    )
    assert created.status_code == 201
    project = created.json()
    project_id = project["id"]
    assert project["name"] == "ORION" and project["conversation_count"] == 0

    conversation = await client.post(
        "/api/v1/conversations", json={"title": "Kickoff", "project_id": project_id}
    )
    assert conversation.status_code == 201
    conversation_id = conversation.json()["id"]
    assert conversation.json()["project_id"] == project_id

    renamed = await client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "ORION II", "instructions": "Cite project documents.", "archived": True},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "ORION II" and renamed.json()["archived"] is True

    archived_list = await client.get("/api/v1/projects?include_archived=true")
    assert [p["id"] for p in archived_list.json()["projects"]] == [project_id]
    assert (await client.get("/api/v1/projects")).json()["projects"] == []

    restored = await client.patch(f"/api/v1/projects/{project_id}", json={"archived": False})
    assert restored.status_code == 200 and restored.json()["archived"] is False

    # User B cannot read, change or delete user A's project.
    as_user(USER_B)
    assert (await client.get(f"/api/v1/projects/{project_id}")).status_code == 404
    assert (await client.patch(f"/api/v1/projects/{project_id}", json={"name": "stolen"})).status_code == 404
    assert (await client.delete(f"/api/v1/projects/{project_id}")).status_code == 404
    assert (await client.get(f"/api/v1/conversations/{conversation_id}")).status_code == 404
    as_user(USER_A)

    # Deleting the project detaches conversations but does not delete them.
    deleted = await client.delete(f"/api/v1/projects/{project_id}")
    assert deleted.status_code == 204
    async with factory() as session:
        conversation_row = await session.get(Conversation, conversation_id)
        assert conversation_row is not None
        assert conversation_row.project_id is None


async def test_project_document_ownership_and_attach_detach(db_client) -> None:
    client, factory, _ = db_client
    project = (await client.post("/api/v1/projects", json={"name": "Docs"})).json()
    project_id = project["id"]

    async with factory() as session:
        own_doc = Document(user_id=USER_A.id, filename="a.pdf", mime="application/pdf", page_count=2, char_count=10, chunk_count=1)
        foreign_doc = Document(user_id=USER_B.id, filename="b.pdf", mime="application/pdf", page_count=1, char_count=5, chunk_count=1)
        session.add_all([own_doc, foreign_doc])
        await session.commit()
        own_id, foreign_id = own_doc.id, foreign_doc.id

    attached = await client.post(f"/api/v1/projects/{project_id}/documents", json={"document_ids": [own_id]})
    assert attached.status_code == 201
    assert [doc["id"] for doc in attached.json()["documents"]] == [own_id]

    forbidden = await client.post(f"/api/v1/projects/{project_id}/documents", json={"document_ids": [foreign_id]})
    assert forbidden.status_code == 404

    detached = await client.delete(f"/api/v1/projects/{project_id}/documents/{own_id}")
    assert detached.status_code == 200
    assert detached.json()["documents"] == []


async def test_project_context_isolation_and_memory_preference(db_client) -> None:
    client, factory, _ = db_client
    p1 = (await client.post("/api/v1/projects", json={"name": "P1", "instructions": "Instruction ONE"})).json()
    p2 = (await client.post("/api/v1/projects", json={"name": "P2", "instructions": "Instruction TWO"})).json()

    async with factory() as session:
        d1 = Document(user_id=USER_A.id, filename="one.pdf", mime="application/pdf")
        d2 = Document(user_id=USER_A.id, filename="two.pdf", mime="application/pdf")
        foreign = Document(user_id=USER_B.id, filename="foreign.pdf", mime="application/pdf")
        session.add_all([d1, d2, foreign])
        await session.flush()
        await session.commit()
        d1_id, d2_id, foreign_id = d1.id, d2.id, foreign.id

    assert (await client.post(f"/api/v1/projects/{p1['id']}/documents", json={"document_ids": [d1_id]})).status_code == 201
    assert (await client.post(f"/api/v1/projects/{p2['id']}/documents", json={"document_ids": [d2_id]})).status_code == 201

    # A project cannot pull in a foreign document or another user's document.
    assert (
        await client.post(f"/api/v1/projects/{p2['id']}/documents", json={"document_ids": [foreign_id]})
    ).status_code == 404

    async with factory() as session:
        ctx = await resolve_chat_context(
            session,
            user_id=USER_A.id,
            conversation_id=None,
            project_id=p1["id"],
            requested_document_ids=[],
            use_memory=True,
        )
    assert ctx.project_instructions == "Instruction ONE"
    assert ctx.document_ids == [d1_id]

    async with factory() as session:
        with pytest.raises(AppError):
            await resolve_chat_context(
                session,
                user_id=USER_A.id,
                conversation_id=None,
                project_id=p1["id"],
                requested_document_ids=[d2_id],
                use_memory=True,
            )

    # Project memory stays in that project; global memory is separate.
    assert (
        await client.patch("/api/v1/profile", json={"preferences": {"memory_enabled": True}})
    ).status_code == 200
    mem_project = await client.post(
        "/api/v1/memory",
        json={"content": "P1 decision: use metric units.", "scope": "project", "project_id": p1["id"]},
    )
    assert mem_project.status_code == 201
    mem_global = await client.post(
        "/api/v1/memory", json={"content": "Prefer short answers.", "scope": "global"}
    )
    assert mem_global.status_code == 201

    async with factory() as session:
        ctx = await resolve_chat_context(
            session, user_id=USER_A.id, conversation_id=None, project_id=p1["id"],
            requested_document_ids=[], use_memory=True,
        )
    assert "Prefer short answers." in ctx.memory_text
    assert "P1 decision" in ctx.memory_text
    # Requesting P2 docs while P1 conversation exists is rejected by conversation-scoped context.
    conv = (await client.post("/api/v1/conversations", json={"title": "P1 chat", "project_id": p1["id"]})).json()
    async with factory() as session:
        with pytest.raises(AppError):
            await resolve_chat_context(
                session, user_id=USER_A.id, conversation_id=conv["id"], project_id=p2["id"],
                requested_document_ids=[], use_memory=True,
            )

    # Disabling memory removes memory from chat context.
    await client.patch("/api/v1/profile", json={"preferences": {"memory_enabled": False}})
    async with factory() as session:
        ctx = await resolve_chat_context(
            session, user_id=USER_A.id, conversation_id=None, project_id=p2["id"],
            requested_document_ids=[], use_memory=True,
        )
    assert ctx.memory_text == ""
    assert ctx.project_instructions == "Instruction TWO"
    assert ctx.document_ids == [d2_id]


# ---------------------------------------------------------------- prompts


async def test_prompt_crud_versions_render_duplicate_and_isolation(db_client) -> None:
    client, _, _ = db_client
    created = await client.post(
        "/api/v1/prompts",
        json={
            "title": "Brief",
            "description": "Writes a brief",
            "body": "Topic: {{topic}}. Format: {{output_format}}. Literal: {{7*7}}.",
            "category": "research",
            "tags": ["brief", "brief", "research"],
            "favorite": True,
        },
    )
    assert created.status_code == 201
    prompt = created.json()
    assert prompt["current_version"] == 1
    assert prompt["variables"] == ["topic", "output_format"]
    assert prompt["tags"] == ["brief", "research"]

    rendered = await client.post(
        f"/api/v1/prompts/{prompt['id']}/render", json={"values": {"topic": "Fusion"}}
    )
    assert rendered.status_code == 200
    result = rendered.json()
    assert "Topic: Fusion." in result["rendered"]
    # Missing variables stay visible; template expressions are never evaluated.
    assert "{{output_format}}" in result["rendered"]
    assert "{{7*7}}" in result["rendered"]
    assert result["missing_variables"] == ["output_format"]

    updated = await client.patch(
        f"/api/v1/prompts/{prompt['id']}", json={"body": "Write about {{topic}}.", "favorite": False}
    )
    assert updated.status_code == 200
    assert updated.json()["current_version"] == 2
    assert updated.json()["favorite"] is False

    detail = await client.get(f"/api/v1/prompts/{prompt['id']}")
    assert detail.status_code == 200
    assert [v["version"] for v in detail.json()["versions"]] == [2, 1]

    restored = await client.post(f"/api/v1/prompts/{prompt['id']}/restore/1")
    assert restored.status_code == 200
    assert restored.json()["current_version"] == 3
    assert "{{output_format}}" in restored.json()["body"]

    duplicate = await client.post(f"/api/v1/prompts/{prompt['id']}/duplicate", json={"title": "Brief copy"})
    assert duplicate.status_code == 201
    assert duplicate.json()["title"] == "Brief copy"
    assert duplicate.json()["favorite"] is False

    listed = await client.get("/api/v1/prompts?q=brief&category=research")
    assert listed.status_code == 200
    assert listed.json()["total"] == 2

    as_user(USER_B)
    assert (await client.get(f"/api/v1/prompts/{prompt['id']}")).status_code == 404
    assert (await client.patch(f"/api/v1/prompts/{prompt['id']}", json={"title": "x"})).status_code == 404
    assert (await client.post(f"/api/v1/prompts/{prompt['id']}/render", json={"values": {}})).status_code == 404
    assert (await client.delete(f"/api/v1/prompts/{prompt['id']}")).status_code == 404
    as_user(USER_A)

    assert (await client.delete(f"/api/v1/prompts/{prompt['id']}")).status_code == 204


# ---------------------------------------------------------------- workflows


class FakeProvider:
    def __init__(self, router: "FakeRouter") -> None:
        self.router = router

    async def stream_chat(self, turns, remote_model, system, profile=None):
        self.router.calls += 1
        call_number = self.router.calls
        if self.router.fail_on_call == call_number:
            raise ProviderError("fake_provider_error", "The fake provider failed.", 502)
        prompt = turns[-1].content if hasattr(turns[-1], "content") else str(turns[-1])
        if self.router.slow:
            yield "partial "
            await asyncio.sleep(0.35)
            yield "late"
            return
        yield f"answer-{call_number}: {prompt[-80:]}"


class FakeRouter:
    def __init__(self, fail_on_call: int | None = None, slow: bool = False) -> None:
        self.calls = 0
        self.fail_on_call = fail_on_call
        self.slow = slow

    def resolve_info(self, model, vision: bool = False):
        return {
            "id": model or "fake-model",
            "provider": "fake",
            "remote_id": "fake-remote",
            "context_window": 8192,
            "max_output_tokens": 512,
        }

    def provider(self, name: str):
        return FakeProvider(self)


@asynccontextmanager
async def _workflow_scope(factory):
    async with factory() as session:
        yield session


async def _wait_for_run(client: AsyncClient, run_id: str, timeout: float = 4.0) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    last = {}
    while asyncio.get_running_loop().time() < deadline:
        response = await client.get(f"/api/v1/workflow-runs/{run_id}")
        last = response.json()
        if last.get("status") not in {"queued", "running"}:
            return last
        await asyncio.sleep(0.05)
    raise AssertionError(f"Workflow run did not finish in time: {last}")


async def test_workflow_validation_execution_failure_and_cancel(db_client, monkeypatch) -> None:
    client, factory, _ = db_client
    import app.services.workflows as workflow_service

    monkeypatch.setattr(workflow_service, "session_scope", lambda: _workflow_scope(factory))
    app.state.router = FakeRouter()

    # Invalid dependency and oversized step lists are rejected.
    bad_dep = await client.post(
        "/api/v1/workflows",
        json={"name": "Bad", "steps": [{"title": "One", "instruction": "x", "input_from": 0}]},
    )
    assert bad_dep.status_code == 400
    too_many = await client.post(
        "/api/v1/workflows",
        json={
            "name": "Too many",
            "steps": [{"title": f"S{i}", "instruction": "x"} for i in range(9)],
        },
    )
    assert too_many.status_code == 422

    created = await client.post(
        "/api/v1/workflows",
        json={
            "name": "Two step",
            "description": "Fake router test",
            "steps": [
                {"title": "Analyse", "instruction": "Analyse the input.", "model": "model-a"},
                {"title": "Summarise", "instruction": "Summarise.", "model": "model-b", "input_from": 0},
            ],
        },
    )
    assert created.status_code == 201
    workflow = created.json()
    workflow_id = workflow["id"]

    as_user(USER_B)
    assert (await client.get(f"/api/v1/workflows/{workflow_id}")).status_code == 404
    assert (await client.post(f"/api/v1/workflows/{workflow_id}/runs", json={"input": "x"})).status_code == 404
    as_user(USER_A)

    started = await client.post(f"/api/v1/workflows/{workflow_id}/runs", json={"input": "ORION context"})
    assert started.status_code == 202
    run = await _wait_for_run(client, started.json()["id"])
    assert run["status"] == "completed"
    assert run["steps"][0]["status"] == "completed"
    assert run["steps"][1]["status"] == "completed"
    assert run["steps"][0]["resolved_model"] == "model-a"
    assert run["steps"][1]["resolved_model"] == "model-b"
    assert "ORION context" in run["steps"][0]["input"]
    assert "Output from step 1" in run["steps"][1]["input"]
    assert run["steps"][0]["output"] in run["steps"][1]["input"]
    assert run["output"] == run["steps"][1]["output"]

    # Failure stops the run and records the real error.
    app.state.router = FakeRouter(fail_on_call=1)
    failed_start = await client.post(f"/api/v1/workflows/{workflow_id}/runs", json={"input": "fail please"})
    assert failed_start.status_code == 202
    failed = await _wait_for_run(client, failed_start.json()["id"])
    assert failed["status"] == "failed"
    assert failed["steps"][0]["status"] == "failed"
    assert failed["steps"][1]["status"] == "pending"
    assert "fake provider failed" in (failed["error"] or "").lower()

    # Cancellation is cooperative and reflected in the stored run.
    app.state.router = FakeRouter(slow=True)
    cancel_start = await client.post(f"/api/v1/workflows/{workflow_id}/runs", json={"input": "slow"})
    assert cancel_start.status_code == 202
    cancel_run_id = cancel_start.json()["id"]
    await asyncio.sleep(0.1)
    cancelled = await client.post(f"/api/v1/workflow-runs/{cancel_run_id}/cancel")
    assert cancelled.status_code == 200
    final = await _wait_for_run(client, cancel_run_id)
    assert final["status"] == "cancelled"

    # Simulate a cancel request handled by another worker/process: only the
    # persisted flag changes, with no in-process cancel event.
    app.state.router = FakeRouter(slow=True)
    remote_start = await client.post(f"/api/v1/workflows/{workflow_id}/runs", json={"input": "slow remote"})
    assert remote_start.status_code == 202
    remote_run_id = remote_start.json()["id"]
    deadline = asyncio.get_running_loop().time() + 2.0
    while asyncio.get_running_loop().time() < deadline:
        if (await client.get(f"/api/v1/workflow-runs/{remote_run_id}")).json()["status"] == "running":
            break
        await asyncio.sleep(0.02)
    async with factory() as session:
        run_row = await session.get(WorkflowRun, remote_run_id)
        assert run_row is not None
        run_row.cancel_requested = True
        await session.commit()
    remote_final = await _wait_for_run(client, remote_run_id)
    assert remote_final["status"] == "cancelled"
    assert remote_final["cancel_requested"] is True

    # Workflow steps without an explicit model are rejected (no hidden default provider).
    missing_model = await client.post(
        "/api/v1/workflows",
        json={"name": "No model", "steps": [{"title": "One", "instruction": "x"}]},
    )
    assert missing_model.status_code == 400
    assert missing_model.json()["error"]["code"] == "workflow_model_required"


# ---------------------------------------------------------------- memory


async def test_memory_crud_clear_and_ownership(db_client) -> None:
    client, _, _ = db_client
    project = (await client.post("/api/v1/projects", json={"name": "Memory project"})).json()
    missing_project = await client.post(
        "/api/v1/memory", json={"content": "orphan", "scope": "project"}
    )
    assert missing_project.status_code == 400

    global_entry = await client.post("/api/v1/memory", json={"content": "Global note", "source": "manual"})
    assert global_entry.status_code == 201
    global_id = global_entry.json()["id"]

    project_entry = await client.post(
        "/api/v1/memory",
        json={"content": "Project note", "scope": "project", "project_id": project["id"], "source": "project-note"},
    )
    assert project_entry.status_code == 201

    as_user(USER_B)
    foreign_project = await client.post(
        "/api/v1/memory", json={"content": "steal", "scope": "project", "project_id": project["id"]}
    )
    assert foreign_project.status_code == 404
    assert (await client.patch(f"/api/v1/memory/{global_id}", json={"content": "x"})).status_code == 404
    assert (await client.delete(f"/api/v1/memory/{global_id}")).status_code == 404
    assert (await client.get("/api/v1/memory")).json()["entries"] == []
    as_user(USER_A)

    edited = await client.patch(f"/api/v1/memory/{global_id}", json={"content": "Updated global note"})
    assert edited.status_code == 200 and edited.json()["content"] == "Updated global note"

    listed = await client.get("/api/v1/memory?scope=project")
    assert listed.status_code == 200
    assert [entry["content"] for entry in listed.json()["entries"]] == ["Project note"]
    assert listed.json()["memory_enabled"] is False

    cleared = await client.delete(f"/api/v1/memory?scope=project&project_id={project['id']}")
    assert cleared.status_code == 200
    assert cleared.json()["deleted"] == 1

    remaining = await client.get("/api/v1/memory")
    assert [entry["id"] for entry in remaining.json()["entries"]] == [global_id]

    assert (await client.delete(f"/api/v1/memory/{global_id}")).status_code == 204
    assert (await client.get("/api/v1/memory")).json()["entries"] == []


# ---------------------------------------------------------------- search isolation


async def test_search_only_returns_owned_items(db_client) -> None:
    client, factory, _ = db_client
    await client.post("/api/v1/projects", json={"name": "Rocket project", "description": "rocket science"})
    await client.post("/api/v1/prompts", json={"title": "Rocket prompt", "body": "rocket body"})
    async with factory() as session:
        doc = Document(user_id=USER_A.id, filename="rocket-a.pdf", mime="application/pdf")
        session.add(doc)
        await session.flush()
        session.add(DocumentChunk(document_id=doc.id, page=1, chunk_index=0, content="rocket data owned by A"))
        await session.commit()

    as_user(USER_B)
    await client.post("/api/v1/projects", json={"name": "Rocket B", "description": "rocket B"})
    async with factory() as session:
        doc_b = Document(user_id=USER_B.id, filename="rocket-b.pdf", mime="application/pdf")
        session.add(doc_b)
        await session.flush()
        session.add(DocumentChunk(document_id=doc_b.id, page=1, chunk_index=0, content="rocket data owned by B"))
        await session.commit()

    result_a = await client.get("/api/v1/search?q=rocket")
    result_b = await client.get("/api/v1/search?q=rocket")
    # Both calls currently execute as USER_B; switch explicitly below.
    assert all("b.pdf" in item["title"] or "Rocket B" in item["title"] for item in result_b.json()["results"])
    assert result_a.status_code == 200

    as_user(USER_A)
    result_a = await client.get("/api/v1/search?q=rocket")
    titles = [item["title"] for item in result_a.json()["results"]]
    assert "Rocket project" in titles and "Rocket prompt" in titles and "rocket-a.pdf" in titles
    assert all("B" not in title and "b.pdf" not in title for title in titles)

    assert (await client.get("/api/v1/search?q=")).status_code == 422


# ---------------------------------------------------------------- forge datasets


DATASET_ROWS = [
    {"messages": [
        {"role": "system", "content": "You are precise."},
        {"role": "user", "content": f"Question {index} about topic {index * 7}."},
        {"role": "assistant", "content": f"Answer {index} about topic {index * 7}."},
    ]}
    for index in range(6)
]
DATASET_ROWS.append(
    {"messages": [
        {"role": "user", "content": "Contact me at person@example.com or 555-123-4567."},
        {"role": "assistant", "content": "Noted, please avoid sharing personal data here."},
    ]}
)


async def test_dataset_validation_license_dedup_pii_splits_and_versions(db_client) -> None:
    client, _, _ = db_client

    unknown_license = await client.post(
        "/api/v1/forge/datasets",
        json={"name": "Bad license", "source": "authored", "license": "unknown", "entries": [ENTRY]},
    )
    assert unknown_license.status_code == 400

    missing_source = await client.post(
        "/api/v1/forge/datasets",
        json={"name": "No source", "source": "", "license": "apache-2.0", "entries": [ENTRY]},
    )
    assert missing_source.status_code == 422

    invalid_role = await client.post(
        "/api/v1/forge/datasets",
        json={
            "name": "Bad role",
            "source": "authored",
            "license": "apache-2.0",
            "entries": [{"messages": [{"role": "tool", "content": "x"}, {"role": "assistant", "content": "y"}]}],
        },
    )
    assert invalid_role.status_code == 400

    # Exact duplicate rows are reported, PII is detected, splits sum to valid rows.
    entries = DATASET_ROWS + [DATASET_ROWS[0]]
    preview = await client.post(
        "/api/v1/forge/datasets/validate",
        json={"entries": entries, "license": "apache-2.0", "source": "authored"},
    )
    assert preview.status_code == 200
    report = preview.json()
    assert report["valid"] is True
    assert report["row_count"] == 8
    assert report["duplicate_rows"]
    assert report["pii_findings"]["email"] >= 1
    assert report["split_integrity"] is True
    assert sum(report["splits"].values()) == 8

    created = await client.post(
        "/api/v1/forge/datasets",
        json={
            "name": "Authored SFT v1",
            "description": "Licensed test data",
            "source": "Internal authored examples",
            "license": "apache-2.0",
            "license_url": "https://www.apache.org/licenses/LICENSE-2.0",
            "license_confirmed": True,
            "task_category": "general",
            "language": "en",
            "entries": entries,
            "redact_pii": True,
        },
    )
    assert created.status_code == 201
    dataset = created.json()
    dataset_id = dataset["id"]
    assert dataset["version"] == 1
    assert dataset["status"] == "validated"
    assert len(dataset["content_hash"]) == 64
    assert dataset["quality_report"]["split_integrity"] is True

    detail = await client.get(f"/api/v1/forge/datasets/{dataset_id}")
    assert detail.status_code == 200
    stored_text = json.dumps(detail.json()["entries"])
    assert "person@example.com" not in stored_text
    assert "555-123-4567" not in stored_text
    assert "[REDACTED_EMAIL]" in stored_text

    version = await client.post(
        f"/api/v1/forge/datasets/{dataset_id}/versions",
        json={"entries": DATASET_ROWS[:6], "license_confirmed": False},
    )
    assert version.status_code == 201
    assert version.json()["version"] == 2
    assert version.json()["row_count"] == 6
    assert version.json()["content_hash"] != dataset["content_hash"]

    exported = await client.get(f"/api/v1/forge/datasets/{dataset_id}/export")
    assert exported.status_code == 200
    lines = [line for line in exported.text.splitlines() if line.strip()]
    assert len(lines) == 6
    assert "messages" in json.loads(lines[0])

    as_user(USER_B)
    assert (await client.get(f"/api/v1/forge/datasets/{dataset_id}")).status_code == 404
    assert (await client.delete(f"/api/v1/forge/datasets/{dataset_id}")).status_code == 404
    as_user(USER_A)

    assert (await client.delete(f"/api/v1/forge/datasets/{dataset_id}")).status_code == 204


# ---------------------------------------------------------------- forge experiments / evaluation / registry


async def test_forge_experiment_evaluation_registry_promotion_and_rollback(db_client) -> None:
    client, _, _ = db_client

    base = await client.get("/api/v1/forge/base-models")
    assert base.status_code == 200
    base_body = base.json()
    assert set(base_body["curated_identities"]) == {"dk_alpha", "dk_beta", "dk_gamma", "dk_delta"}
    assert base_body["candidate_identity_example"] == "emberline:dk_delta-sft-candidate"
    qwen = next(model for model in base_body["models"] if model["id"] == "Qwen/Qwen3-4B-Instruct-2507")
    assert qwen["revision"] == QWEN3_REVISION
    assert qwen["license"] == "apache-2.0"

    dataset = (
        await client.post(
            "/api/v1/forge/datasets",
            json={
                "name": "SFT data",
                "source": "authored",
                "license": "apache-2.0",
                "entries": DATASET_ROWS[:6],
            },
        )
    ).json()

    unknown_model = await client.post(
        "/api/v1/forge/experiments",
        json={
            "run_id": "run-unknown",
            "name": "Unknown",
            "base_model": "Qwen/Does-Not-Exist-9B",
            "base_revision": "7ae557604adf67be50417f59c2c2f167def9a775",
        },
    )
    assert unknown_model.status_code == 400

    wrong_revision = await client.post(
        "/api/v1/forge/experiments",
        json={
            "run_id": "run-rev",
            "name": "Bad revision",
            "base_model": "Qwen/Qwen3-4B-Instruct-2507",
            "base_revision": "0000000000000000000000000000000000000000",
        },
    )
    assert wrong_revision.status_code == 400

    experiment_response = await client.post(
        "/api/v1/forge/experiments",
        json={
            "run_id": "dk_delta-sft-candidate-v0",
            "name": "Candidate v0",
            "base_model": "Qwen/Qwen3-4B-Instruct-2507",
            "base_revision": QWEN3_REVISION,
            "dataset_id": dataset["id"],
            "status": "completed",
            "config": {"method": "qlora_sft", "training": {"epochs": 1, "seed": 42}},
            "hardware": {"gpu": "test", "vram_gb": 16},
            "library_versions": {"unsloth": "2026.12.9"},
            "validation_metrics": {"eval_loss": 0.42},
        },
    )
    assert experiment_response.status_code == 201
    experiment = experiment_response.json()
    assert experiment["dataset_hash"] == dataset["content_hash"]

    # Critical regression blocks promotion eligibility.
    regressed = await client.post(
        "/api/v1/forge/evaluations",
        json={
            "experiment_id": experiment["id"],
            "name": "Regression check",
            "base_model": "Qwen/Qwen3-4B-Instruct-2507",
            "candidate_model": "emberline:dk_delta-sft-candidate",
            "status": "completed",
            "category_results": {
                "reasoning": {"baseline": 0.80, "candidate": 0.85},
                "refusal_correctness": {"baseline": 1.0, "candidate": 0.5},
            },
            "results": {"baseline": 0.9, "candidate": 0.7},
        },
    )
    assert regressed.status_code == 201
    reg = regressed.json()
    assert reg["promotion_eligible"] is False
    assert any(flag.startswith("critical:") for flag in reg["regression_flags"])

    good = await client.post(
        "/api/v1/forge/evaluations",
        json={
            "experiment_id": experiment["id"],
            "name": "Candidate v0 evaluation",
            "base_model": "Qwen/Qwen3-4B-Instruct-2507",
            "candidate_model": "emberline:dk_delta-sft-candidate",
            "dataset_version": "SFT data v1",
            "status": "completed",
            "category_results": {
                "instruction_following": {"baseline": 0.80, "candidate": 0.90},
                "reasoning": {"baseline": 0.70, "candidate": 0.75},
            },
            "results": {"baseline": 0.75, "candidate": 0.83},
        },
    )
    assert good.status_code == 201
    good_eval = good.json()
    assert good_eval["promotion_eligible"] is True
    assert good_eval["results"]["comparison"]["has_critical_regression"] is False

    curated_identity = await client.post(
        "/api/v1/forge/artifacts",
        json={
            "identity": "dk_delta",
            "kind": "adapter",
            "version": "1.0.0",
            "base_model": "Qwen/Qwen3-4B-Instruct-2507",
            "base_revision": QWEN3_REVISION,
            "artifact_uri": "s3://emberline-artifacts/run/adapter",
            "checksum_sha256": VALID_CHECKSUM,
            "license": "apache-2.0",
            "license_verified": True,
            "model_card": COMPLETE_CARD,
            "validation_state": "validated",
            "runtime_compatible": True,
            "inference_format": "adapter",
        },
    )
    assert curated_identity.status_code == 422

    base_artifact_payload = {
        "experiment_id": experiment["id"],
        "evaluation_id": good_eval["id"],
        "identity": "emberline:dk_delta-sft-candidate",
        "kind": "adapter",
        "version": "0.1.0",
        "base_model": "Qwen/Qwen3-4B-Instruct-2507",
        "base_revision": QWEN3_REVISION,
        "artifact_uri": "s3://emberline-artifacts/dk_delta-v0/adapter",
        "checksum_sha256": VALID_CHECKSUM,
        "license": "apache-2.0",
        "license_verified": True,
        "lineage": {
            "base_model": "Qwen/Qwen3-4B-Instruct-2507",
            "base_revision": QWEN3_REVISION,
            "training_method": "qlora_sft",
            "run_id": experiment["run_id"],
            "dataset_hash": dataset["content_hash"],
        },
        "model_card": COMPLETE_CARD,
        "validation_state": "validated",
        "runtime_compatible": True,
        "browser_compatible": False,
        "inference_format": "adapter",
    }

    # Missing model card fails the promotion gate.
    missing_card = await client.post(
        "/api/v1/forge/artifacts",
        json={**base_artifact_payload, "version": "0.0.9", "model_card": ""},
    )
    assert missing_card.status_code == 201
    assert missing_card.json()["promotion_ready"] is False
    assert "model_card_complete" in missing_card.json()["promotion_gate_missing"]
    blocked = await client.post(
        f"/api/v1/forge/artifacts/{missing_card.json()['id']}/promote",
        json={"approved_by": "Alex", "confirm": True},
    )
    assert blocked.status_code == 409

    artifact_response = await client.post("/api/v1/forge/artifacts", json=base_artifact_payload)
    assert artifact_response.status_code == 201
    artifact = artifact_response.json()
    assert artifact["promotion_ready"] is True
    assert artifact["release_state"] == "registered"
    assert artifact["promotion_gate_missing"] == []
    assert artifact["browser_compatible"] is False

    no_confirm = await client.post(
        f"/api/v1/forge/artifacts/{artifact['id']}/promote",
        json={"approved_by": "Alex", "confirm": False},
    )
    assert no_confirm.status_code == 400

    promoted = await client.post(
        f"/api/v1/forge/artifacts/{artifact['id']}/promote",
        json={"approved_by": "Alex", "confirm": True, "note": "Reviewed evaluation."},
    )
    assert promoted.status_code == 200
    assert promoted.json()["release_state"] == "promoted"
    assert promoted.json()["runtime_verified"] is False
    assert "does not prove runtime" in promoted.json()["runtime_verification_note"]
    assert promoted.json()["promoted_by"] == "Alex"
    assert promoted.json()["release_history"][-1]["action"] == "promoted"

    as_user(USER_B)
    assert (await client.get(f"/api/v1/forge/artifacts/{artifact['id']}")).status_code == 404
    assert (
        await client.post(
            f"/api/v1/forge/artifacts/{artifact['id']}/rollback",
            json={"approved_by": "Bob", "reason": "x"},
        )
    ).status_code == 404
    as_user(USER_A)

    rolled = await client.post(
        f"/api/v1/forge/artifacts/{artifact['id']}/rollback",
        json={"approved_by": "Alex", "reason": "Safety review"},
    )
    assert rolled.status_code == 200
    assert rolled.json()["release_state"] == "rolled_back"
    assert rolled.json()["runtime_verified"] is False
    assert rolled.json()["release_history"][-1]["action"] == "rolled_back"

    overview = await client.get("/api/v1/forge/overview")
    assert overview.status_code == 200
    counts = overview.json()["counts"]
    assert counts["datasets"] == 1
    assert counts["experiments"] == 1
    assert counts["evaluations"] == 2
    assert counts["artifacts"] == 2
    assert overview.json()["training_environment"]["production_api_runs_training"] is False
    assert overview.json()["curated_identities_unchanged"] == ["dk_alpha", "dk_beta", "dk_gamma", "dk_delta"]


# ---------------------------------------------------------------- static migration and postgres gate


def test_phase11_migration_has_rls_and_down_path() -> None:
    from pathlib import Path

    migration = Path(__file__).resolve().parents[1] / "migrations" / "004_phase11_workspace.sql"
    text = migration.read_text(encoding="utf-8")
    assert "-- +goose Up" in text and "-- +goose Down" in text
    for table in (
        "workspaces",
        "projects",
        "project_documents",
        "memory_entries",
        "saved_prompts",
        "prompt_versions",
        "workflows",
        "workflow_steps",
        "workflow_runs",
        "workflow_run_steps",
        "forge_datasets",
        "forge_experiments",
        "forge_evaluations",
        "forge_artifacts",
    ):
        assert f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY" in text
        assert f"DROP POLICY IF EXISTS" in text and f"ON {table}" in text
    assert "ADD COLUMN IF NOT EXISTS project_id" in text
    assert "DROP COLUMN IF EXISTS project_id" in text


async def test_export_includes_phase11_data(db_client, monkeypatch) -> None:
    client, factory, _ = db_client
    import app.api.routes.account as account_route

    monkeypatch.setattr(account_route, "persistence_available", lambda: True)
    monkeypatch.setattr(account_route, "session_scope", lambda: _workflow_scope(factory))
    await client.patch("/api/v1/profile", json={"display_name": "Exporter", "workspace_name": "Export WS"})
    await client.post("/api/v1/projects", json={"name": "Export project"})
    await client.post("/api/v1/prompts", json={"title": "Export prompt", "body": "hello"})
    await client.post("/api/v1/memory", json={"content": "Export memory"})
    export_workflow = await client.post(
        "/api/v1/workflows",
        json={
            "name": "Export workflow",
            "steps": [{"title": "Step", "instruction": "Do it", "model": "dk_alpha"}],
        },
    )
    assert export_workflow.status_code == 201, export_workflow.text
    response = await client.get("/api/v1/account/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/gzip") or "octet-stream" in response.headers["content-type"]
    import gzip
    import io
    import tarfile

    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(response.content)), mode="r:") as archive:
        export_json = archive.extractfile("account.json")
        assert export_json is not None
        payload = json.loads(export_json.read().decode("utf-8"))
    assert payload["format_version"] == 4
    assert payload["profile"]["display_name"] == "Exporter"
    assert payload["workspace"]["name"] == "Export WS"
    assert payload["projects"][0]["name"] == "Export project"
    assert payload["saved_prompts"][0]["title"] == "Export prompt"
    assert payload["memory_entries"][0]["content"] == "Export memory"
    assert payload["workflows"][0]["name"] == "Export workflow"
    assert payload["workflows"][0]["steps"][0]["title"] == "Step"
    assert payload["forge"]["datasets"] == []
    assert set(payload["forge"].keys()) == {
        "datasets",
        "experiments",
        "evaluations",
        "artifacts",
    }
