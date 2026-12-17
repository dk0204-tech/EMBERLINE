"""Phase 11.2 workflow lease recovery, retry, retention and ownership tests."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.audio.router import AudioRouter
from app.auth.deps import AuthUser, user_required
from app.core.config import Settings
from app.core.errors import ProviderError
from app.database.base import Base
from app.database.models import (
    DeletionJob,
    Profile,
    Workflow,
    WorkflowRun,
    WorkflowRunStep,
    WorkflowStep,
)
from app.database.session import get_session
from app.main import app
from app.providers.images import ImageProvider
from app.providers.router import ModelRouter
from app.services import account as account_service
from app.services import workflows as workflow_service
from app.services.local_catalogue import LocalModelCatalogue
from app.services.model_hub import ModelHubService
from app.storage.supabase import SupabaseStorage

USER_A = AuthUser(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", email="a@example.com", access_token="a")
USER_B = AuthUser(id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", email="b@example.com", access_token="b")


class FakeProvider:
    def __init__(self, router: "FakeRouter") -> None:
        self.router = router

    async def stream_chat(self, turns, remote_model, system, profile=None):
        self.router.calls += 1
        call_number = self.router.calls
        if self.router.fail_on_call == call_number:
            raise ProviderError("fake_provider_error", "The fake provider failed.", 502)
        prompt = turns[-1].content if hasattr(turns[-1], "content") else str(turns[-1])
        yield f"answer-{call_number}: {prompt[-120:]}"


class FakeRouter:
    def __init__(self, fail_on_call: int | None = None) -> None:
        self.calls = 0
        self.fail_on_call = fail_on_call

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
async def _scope(factory):
    async with factory() as session:
        yield session


@pytest.fixture
async def workflow_env(settings, tmp_path, monkeypatch):
    app.state.router = ModelRouter(settings)
    app.state.images = ImageProvider(settings)
    app.state.audio = AudioRouter(settings)
    app.state.storage = SupabaseStorage(settings)
    app.state.hub = ModelHubService(settings)
    app.state.local_catalogue = LocalModelCatalogue(settings)
    db_file = tmp_path / "workflow-recovery-test.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(workflow_service, "session_scope", lambda: _scope(factory))
    monkeypatch.setattr(account_service, "session_scope", lambda: _scope(factory))

    async def override_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[user_required] = lambda: USER_A
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, factory, settings
    app.dependency_overrides.clear()
    await engine.dispose()


def as_user(user: AuthUser) -> None:
    app.dependency_overrides[user_required] = lambda: user


async def _wait_for_run(client: AsyncClient, run_id: str, timeout: float = 5.0) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    last: dict = {}
    while asyncio.get_running_loop().time() < deadline:
        response = await client.get(f"/api/v1/workflow-runs/{run_id}")
        last = response.json()
        if last.get("status") not in {"queued", "running"}:
            return last
        await asyncio.sleep(0.05)
    raise AssertionError(f"Workflow run did not finish in time: {last}")


async def _create_workflow(client: AsyncClient, name: str = "Three step") -> str:
    response = await client.post(
        "/api/v1/workflows",
        json={
            "name": name,
            "description": "Recovery test",
            "steps": [
                {"title": "One", "instruction": "First instruction", "model": "model-0"},
                {"title": "Two", "instruction": "Second instruction", "model": "model-1", "input_from": 0},
                {"title": "Three", "instruction": "Third instruction", "model": "model-2", "input_from": 1},
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _seed_run(
    factory,
    workflow_id: str,
    *,
    user_id: str = USER_A.id,
    status: str = "queued",
    input_text: str = "secret input",
    created_at: datetime | None = None,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    lease_owner: str | None = None,
    lease_expires_at: datetime | None = None,
    attempt: int = 0,
    output: str | None = None,
    step_statuses: tuple[str, ...] = ("pending", "pending", "pending"),
) -> tuple[str, list[str]]:
    async with factory() as session:
        run = WorkflowRun(
            workflow_id=workflow_id,
            user_id=user_id,
            status=status,
            input=input_text,
            output=output,
            attempt=attempt,
            lease_owner=lease_owner,
            lease_expires_at=lease_expires_at,
            created_at=created_at or datetime.now(timezone.utc),
            started_at=started_at,
            finished_at=finished_at,
        )
        session.add(run)
        await session.flush()
        step_ids: list[str] = []
        for position, step_status in enumerate(step_statuses):
            step = WorkflowRunStep(
                run_id=run.id,
                position=position,
                title=f"Step {position + 1}",
                instruction=f"Instruction {position + 1}",
                model=f"model-{position}",
                status=step_status,
                input=f"prompt {position + 1}" if step_status != "pending" else None,
                output=f"paid output {position + 1}" if step_status == "completed" else None,
                resolved_model=f"model-{position}" if step_status == "completed" else None,
                started_at=started_at if step_status != "pending" else None,
                finished_at=started_at if step_status == "completed" else None,
            )
            session.add(step)
            await session.flush()
            step_ids.append(step.id)
        await session.commit()
        return run.id, step_ids


async def test_workflow_claim_recovery_and_retry_preserve_completed(workflow_env) -> None:
    client, factory, _ = workflow_env
    workflow_id = await _create_workflow(client)
    queued_id, _ = await _seed_run(factory, workflow_id, input_text="queued secret")

    # Two concurrent workers race to claim the same queued run: one wins.
    async def _claim(worker: str) -> str | None:
        async with factory() as session:
            return await workflow_service.claim_run(
                session, queued_id, worker_id=worker, lease_seconds=2
            )

    claims = await asyncio.gather(_claim("worker-one"), _claim("worker-two"))
    assert sum(token is not None for token in claims) == 1
    async with factory() as session:
        run_row = await session.get(WorkflowRun, queued_id)
        assert run_row is not None
        assert run_row.status == "running"
        assert run_row.attempt == 1
        assert run_row.lease_owner == next(token for token in claims if token)

    # A run already running is never claimed again automatically.
    async with factory() as session:
        assert await workflow_service.claim_run(session, queued_id, worker_id="worker-three") is None

    # Simulate a worker dying after step 1 completed and step 2 was running.
    now = datetime.now(timezone.utc)
    async with factory() as session:
        run_row = await session.get(WorkflowRun, queued_id)
        assert run_row is not None
        run_row.lease_owner = "dead-worker:lease"
        run_row.lease_expires_at = now - timedelta(seconds=5)
        run_row.started_at = now - timedelta(seconds=20)
        step_rows = (
            await session.execute(
                select(WorkflowRunStep)
                .where(WorkflowRunStep.run_id == queued_id)
                .order_by(WorkflowRunStep.position)
            )
        ).scalars().all()
        step_rows[0].status = "completed"
        step_rows[0].output = "paid first output"
        step_rows[0].resolved_model = "model-0"
        step_rows[0].finished_at = now - timedelta(seconds=10)
        step_rows[1].status = "running"
        step_rows[1].input = "second prompt"
        step_rows[1].started_at = now - timedelta(seconds=8)
        await session.commit()

    # GET triggers recovery and reports the interrupted run honestly.
    response = await client.get(f"/api/v1/workflow-runs/{queued_id}")
    assert response.status_code == 200
    interrupted = response.json()
    assert interrupted["status"] == "interrupted"
    assert interrupted["retryable"] is True
    assert interrupted["attempt"] == 1
    assert "Interrupted" in interrupted["error"]
    assert interrupted["steps"][0]["status"] == "completed"
    assert interrupted["steps"][0]["output"] == "paid first output"
    assert interrupted["steps"][1]["status"] == "failed"
    assert interrupted["steps"][2]["status"] == "pending"

    # Recovery never auto-executes: an interrupted run cannot be claimed.
    async with factory() as session:
        assert await workflow_service.claim_run(session, queued_id, worker_id="worker-auto") is None

    # Ownership: another user cannot read, recover, retry, cancel or delete it.
    as_user(USER_B)
    assert (await client.get(f"/api/v1/workflow-runs/{queued_id}")).status_code == 404
    assert (await client.post(f"/api/v1/workflow-runs/{queued_id}/retry")).status_code == 404
    assert (await client.post(f"/api/v1/workflow-runs/{queued_id}/cancel")).status_code == 404
    assert (await client.delete(f"/api/v1/workflow-runs/{queued_id}")).status_code == 404
    as_user(USER_A)

    # Two simultaneous user retries: exactly one is accepted.
    router = FakeRouter()
    app.state.router = router
    retry_responses = await asyncio.gather(
        client.post(f"/api/v1/workflow-runs/{queued_id}/retry"),
        client.post(f"/api/v1/workflow-runs/{queued_id}/retry"),
    )
    assert sorted(response.status_code for response in retry_responses) == [202, 409]

    finished = await _wait_for_run(client, queued_id)
    assert finished["status"] == "completed"
    assert finished["attempt"] == 2
    assert finished["steps"][0]["output"] == "paid first output"
    assert finished["steps"][1]["status"] == "completed"
    assert finished["steps"][2]["status"] == "completed"
    assert "paid first output" in finished["steps"][1]["input"]
    # Only steps 2 and 3 called the provider; completed step 1 was not repeated.
    assert router.calls == 2
    assert finished["output"] == finished["steps"][2]["output"]

    # A completed run cannot be retried again.
    again = await client.post(f"/api/v1/workflow-runs/{queued_id}/retry")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "run_not_retryable"

    # Failed runs are retryable too, and preserve completed steps.
    app.state.router = FakeRouter(fail_on_call=2)
    started = await client.post(f"/api/v1/workflows/{workflow_id}/runs", json={"input": "fail second"})
    assert started.status_code == 202
    failed = await _wait_for_run(client, started.json()["id"])
    assert failed["status"] == "failed"
    assert failed["steps"][0]["status"] == "completed"
    assert failed["steps"][1]["status"] == "failed"
    first_output = failed["steps"][0]["output"]
    retry_router = FakeRouter()
    app.state.router = retry_router
    retried = await client.post(f"/api/v1/workflow-runs/{failed['id']}/retry")
    assert retried.status_code == 202
    recovered = await _wait_for_run(client, failed["id"])
    assert recovered["status"] == "completed"
    assert recovered["steps"][0]["output"] == first_output
    assert retry_router.calls == 2


async def test_workflow_live_worker_heartbeat_prevents_recovery(workflow_env) -> None:
    client, factory, _ = workflow_env
    workflow_id = await _create_workflow(client, "Heartbeat")
    run_id, _ = await _seed_run(factory, workflow_id, status="queued", input_text="live run")

    class SlowProvider:
        def __init__(self, router: "SlowRouter") -> None:
            self.router = router

        async def stream_chat(self, turns, remote_model, system, profile=None):
            self.router.calls += 1
            yield "partial "
            await asyncio.sleep(0.6)
            yield f"done-{self.router.calls}"

    class SlowRouter(FakeRouter):
        def provider(self, name: str):
            return SlowProvider(self)

    router = SlowRouter()
    task = asyncio.create_task(
        workflow_service.execute_workflow_run(
            run_id, router, worker_id="live-worker", lease_seconds=1
        )
    )
    deadline = asyncio.get_running_loop().time() + 2.0
    while asyncio.get_running_loop().time() < deadline:
        async with factory() as session:
            row = await session.get(WorkflowRun, run_id)
            if row is not None and row.status == "running":
                break
        await asyncio.sleep(0.02)
    # Longer than the one-second lease: the heartbeat must keep the run live.
    await asyncio.sleep(1.3)
    live = await client.get(f"/api/v1/workflow-runs/{run_id}")
    assert live.json()["status"] in {"queued", "running"}
    await asyncio.wait_for(task, timeout=6.0)
    final = (await client.get(f"/api/v1/workflow-runs/{run_id}")).json()
    assert final["status"] == "completed"
    assert router.calls == 3


async def test_workflow_retention_delete_and_ownership(workflow_env) -> None:
    client, factory, _ = workflow_env
    workflow_id = await _create_workflow(client, "Retention")
    as_user(USER_B)
    other_workflow_id = await _create_workflow(client, "Retention B")
    as_user(USER_A)
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=40)

    old_a, old_a_steps = await _seed_run(
        factory,
        workflow_id,
        status="completed",
        input_text="old sensitive input A",
        created_at=old,
        finished_at=old,
        output="old output",
        step_statuses=("completed", "completed", "completed"),
    )
    failed_a, _ = await _seed_run(
        factory,
        workflow_id,
        status="failed",
        input_text="old failed input",
        created_at=old,
        finished_at=old,
    )
    interrupted_a, _ = await _seed_run(
        factory,
        workflow_id,
        status="interrupted",
        input_text="old interrupted input",
        created_at=old,
        finished_at=old,
    )
    old_b, _ = await _seed_run(
        factory,
        other_workflow_id,
        user_id=USER_B.id,
        status="completed",
        input_text="old sensitive input B",
        created_at=old,
        finished_at=old,
    )
    recent_a, recent_steps = await _seed_run(
        factory,
        workflow_id,
        status="completed",
        input_text="recent input",
        created_at=now - timedelta(days=1),
        finished_at=now - timedelta(days=1),
        step_statuses=("completed", "completed", "completed"),
    )
    old_running, running_steps = await _seed_run(
        factory,
        workflow_id,
        status="running",
        input_text="old active input",
        created_at=old,
        started_at=old,
        lease_owner="live-worker:lease",
        lease_expires_at=now + timedelta(hours=1),
        step_statuses=("completed", "running", "pending"),
    )
    old_queued, _ = await _seed_run(
        factory,
        workflow_id,
        status="queued",
        input_text="old queued input",
        created_at=old,
        step_statuses=("pending", "pending", "pending"),
    )

    # User-scoped purge removes only that user's expired terminal run.
    async with factory() as session:
        deleted_b = await workflow_service.purge_expired_runs(
            session, now=now, retention_days=30, user_id=USER_B.id
        )
    assert deleted_b == 1
    async with factory() as session:
        assert await session.get(WorkflowRun, old_b) is None
        assert await session.get(WorkflowRun, old_a) is not None

    # Global purge removes expired terminal runs and their steps only.
    async with factory() as session:
        purged = await workflow_service.purge_expired_runs(
            session, now=now, retention_days=30
        )
    assert purged == 3
    async with factory() as session:
        for run_id in (old_a, failed_a, interrupted_a):
            assert await session.get(WorkflowRun, run_id) is None
        for step_id in old_a_steps:
            assert await session.get(WorkflowRunStep, step_id) is None
        # Active runs are never purged, even when old.
        assert await session.get(WorkflowRun, old_running) is not None
        assert await session.get(WorkflowRun, old_queued) is not None
        for step_id in running_steps:
            assert await session.get(WorkflowRunStep, step_id) is not None
        assert await session.get(WorkflowRun, recent_a) is not None

    # Ownership and individual run deletion.
    as_user(USER_B)
    assert (await client.delete(f"/api/v1/workflow-runs/{recent_a}")).status_code == 404
    assert (await client.delete(f"/api/v1/workflow-runs/{old_running}")).status_code == 404
    as_user(USER_A)
    # Active runs cannot be deleted until cancelled.
    active_delete = await client.delete(f"/api/v1/workflow-runs/{old_running}")
    assert active_delete.status_code == 409
    # Recent queued run can be cancelled immediately, then deleted.
    queued_id, _ = await _seed_run(
        factory,
        workflow_id,
        status="queued",
        input_text="fresh queued",
        created_at=now,
        step_statuses=("pending", "pending", "pending"),
    )
    assert (await client.delete(f"/api/v1/workflow-runs/{queued_id}")).status_code == 409
    cancelled = await client.post(f"/api/v1/workflow-runs/{queued_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert (await client.delete(f"/api/v1/workflow-runs/{queued_id}")).status_code == 204
    assert (await client.get(f"/api/v1/workflow-runs/{queued_id}")).status_code == 404

    # Owner deletes their own terminal run and its step outputs.
    deleted = await client.delete(f"/api/v1/workflow-runs/{recent_a}")
    assert deleted.status_code == 204
    assert (await client.get(f"/api/v1/workflow-runs/{recent_a}")).status_code == 404
    async with factory() as session:
        for step_id in recent_steps:
            assert await session.get(WorkflowRunStep, step_id) is None
        assert await session.get(WorkflowRun, old_running) is not None


async def test_workflow_maintenance_pass_recovers_and_purges(workflow_env, monkeypatch) -> None:
    client, factory, settings = workflow_env
    workflow_id = await _create_workflow(client, "Maintenance")
    now = datetime.now(timezone.utc)
    stale_run, _ = await _seed_run(
        factory,
        workflow_id,
        status="running",
        created_at=now - timedelta(hours=1),
        started_at=now - timedelta(hours=1),
        lease_owner="dead-worker:lease",
        lease_expires_at=now - timedelta(minutes=5),
        step_statuses=("completed", "running", "pending"),
    )
    old_run, _ = await _seed_run(
        factory,
        workflow_id,
        status="completed",
        created_at=now - timedelta(days=40),
        finished_at=now - timedelta(days=40),
        step_statuses=("completed", "completed", "completed"),
    )
    maintenance_settings = Settings(
        _env_file=None,
        database_url="sqlite+aiosqlite:///maintenance-placeholder.db",
        workflow_retention_days=30,
        workflow_maintenance_interval_seconds=300,
    )
    monkeypatch.setattr(workflow_service, "get_settings", lambda: maintenance_settings)
    result = await workflow_service.run_workflow_maintenance_once()
    assert result == {"recovered": 1, "purged": 1}
    async with factory() as session:
        stale_row = await session.get(WorkflowRun, stale_run)
        assert stale_row is not None and stale_row.status == "interrupted"
        assert await session.get(WorkflowRun, old_run) is None


async def test_account_deletion_removes_workflow_data_and_keeps_other_user(workflow_env, monkeypatch) -> None:
    client, factory, _ = workflow_env
    workflow_a = await _create_workflow(client, "Account A")
    run_a, run_a_steps = await _seed_run(
        factory,
        workflow_a,
        status="completed",
        input_text="A private input",
        finished_at=datetime.now(timezone.utc),
        step_statuses=("completed", "pending", "pending"),
    )
    as_user(USER_B)
    workflow_b = await _create_workflow(client, "Account B")
    run_b, run_b_steps = await _seed_run(
        factory,
        workflow_b,
        user_id=USER_B.id,
        status="completed",
        input_text="B private input",
        finished_at=datetime.now(timezone.utc),
        step_statuses=("completed", "pending", "pending"),
    )
    as_user(USER_A)

    async def _fake_auth_delete(settings, user_id):
        return True, None

    monkeypatch.setattr(account_service, "_delete_auth_user", _fake_auth_delete)

    class _FakeStorage:
        async def delete(self, user_id: str, path: str) -> None:
            return None

    job = await account_service.create_job(USER_A.id)
    processed = await account_service.process_job(job.id, _FakeStorage(), settings=None)
    assert processed.status == "completed"

    async with factory() as session:
        assert await session.get(Profile, USER_A.id) is None
        assert await session.get(DeletionJob, job.id) is not None
        assert (
            await session.execute(select(func.count()).select_from(Workflow).where(Workflow.user_id == USER_A.id))
        ).scalar_one() == 0
        assert (
            await session.execute(select(func.count()).select_from(WorkflowRun).where(WorkflowRun.user_id == USER_A.id))
        ).scalar_one() == 0
        for step_id in run_a_steps:
            assert await session.get(WorkflowRunStep, step_id) is None
        assert await session.get(WorkflowRun, run_a) is None
        # The other user's workflow data is untouched.
        assert await session.get(Workflow, workflow_b) is not None
        assert await session.get(WorkflowRun, run_b) is not None
        for step_id in run_b_steps:
            assert await session.get(WorkflowRunStep, step_id) is not None
