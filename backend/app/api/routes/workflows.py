"""Workflow Studio: saved step lists, explicit runs, recovery, retry and delete."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_router
from app.auth.deps import AuthUser, user_required
from app.core.errors import AppError
from app.core.rate_limit import enforce_rate
from app.database.models import Workflow, WorkflowRun, WorkflowRunStep, WorkflowStep
from app.database.session import get_session
from app.providers.router import ModelRouter
from app.schemas.phase11 import WorkflowCreate, WorkflowRunCreate, WorkflowUpdate
from app.services import workflows as workflow_service
from app.services.workspace import (
    ensure_profile_row,
    owned_workflow,
    workflow_payload,
    workflow_run_payload,
)

logger = logging.getLogger("emberline.workflows")
router = APIRouter(tags=["workflows"])
runs_router = APIRouter(prefix="/api/v1/workflow-runs", tags=["workflows"])


def _steps_payload(steps: list[dict[str, object]]) -> dict[str, object]:
    return {"steps": steps}


async def _load_steps(session: AsyncSession, workflow_id: str) -> list[WorkflowStep]:
    return list(
        (
            await session.execute(
                select(WorkflowStep)
                .where(WorkflowStep.workflow_id == workflow_id)
                .order_by(WorkflowStep.position)
            )
        ).scalars().all()
    )


async def _load_run_steps(session: AsyncSession, run_id: str) -> list[WorkflowRunStep]:
    return list(
        (
            await session.execute(
                select(WorkflowRunStep)
                .where(WorkflowRunStep.run_id == run_id)
                .order_by(WorkflowRunStep.position)
            )
        ).scalars().all()
    )


def _schedule_run(request: Request, run_id: str, model_router: ModelRouter) -> None:
    task = asyncio.create_task(workflow_service.execute_workflow_run(run_id, model_router))

    def _log_failure(done: asyncio.Task) -> None:
        if done.cancelled():
            return
        exc = done.exception()
        if exc is not None:
            logger.warning("workflow_background_failed run=%s error=%s", run_id, type(exc).__name__)

    task.add_done_callback(_log_failure)
    request.app.state.workflow_tasks = getattr(request.app.state, "workflow_tasks", set())
    request.app.state.workflow_tasks.add(task)
    task.add_done_callback(request.app.state.workflow_tasks.discard)


@router.get("/api/v1/workflows")
async def list_workflows(
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    rows = (
        await session.execute(
            select(Workflow)
            .where(Workflow.user_id == user.id)
            .order_by(Workflow.updated_at.desc())
            .limit(100)
        )
    ).scalars().all()
    payloads = []
    for row in rows:
        payloads.append(workflow_payload(row, await _load_steps(session, row.id)))
    return {"workflows": payloads}


@router.post("/api/v1/workflows", status_code=201)
async def create_workflow(
    payload: WorkflowCreate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await enforce_model_checks(payload.steps, user, session)
    raw_steps = [step.model_dump() for step in payload.steps]
    workflow_service.validate_steps(raw_steps)
    await ensure_profile_row(session, user.id, user.email)
    workflow = Workflow(user_id=user.id, name=payload.name, description=payload.description)
    session.add(workflow)
    await session.flush()
    for position, step in enumerate(payload.steps):
        session.add(
            WorkflowStep(
                workflow_id=workflow.id,
                position=position,
                title=step.title,
                instruction=step.instruction,
                model=step.model,
                input_from=step.input_from,
            )
        )
    await session.commit()
    await session.refresh(workflow)
    return workflow_payload(workflow, await _load_steps(session, workflow.id))


async def enforce_model_checks(steps: list, user: AuthUser, session: AsyncSession) -> None:
    # Model ids are validated at run time by the router. Here only structural
    # limits are checked; no provider call is made while saving a workflow.
    return None


@router.get("/api/v1/workflows/{workflow_id}")
async def get_workflow(
    workflow_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    workflow = await owned_workflow(session, workflow_id, user.id)
    return workflow_payload(workflow, await _load_steps(session, workflow.id))


@router.patch("/api/v1/workflows/{workflow_id}")
async def update_workflow(
    workflow_id: str,
    payload: WorkflowUpdate,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    workflow = await owned_workflow(session, workflow_id, user.id)
    if payload.name is not None:
        workflow.name = payload.name
    if payload.description is not None:
        workflow.description = payload.description
    if payload.steps is not None:
        raw_steps = [step.model_dump() for step in payload.steps]
        workflow_service.validate_steps(raw_steps)
        old_steps = await _load_steps(session, workflow.id)
        for step in old_steps:
            await session.delete(step)
        await session.flush()
        for position, step in enumerate(payload.steps):
            session.add(
                WorkflowStep(
                    workflow_id=workflow.id,
                    position=position,
                    title=step.title,
                    instruction=step.instruction,
                    model=step.model,
                    input_from=step.input_from,
                )
            )
    await session.commit()
    await session.refresh(workflow)
    return workflow_payload(workflow, await _load_steps(session, workflow.id))


@router.delete("/api/v1/workflows/{workflow_id}", status_code=204)
async def delete_workflow(
    workflow_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> None:
    workflow = await owned_workflow(session, workflow_id, user.id)
    runs = (
        await session.execute(select(WorkflowRun).where(WorkflowRun.workflow_id == workflow.id))
    ).scalars().all()
    for run in runs:
        for step_row in await _load_run_steps(session, run.id):
            await session.delete(step_row)
        await session.delete(run)
    for step in await _load_steps(session, workflow.id):
        await session.delete(step)
    await session.delete(workflow)
    await session.commit()
    for run in runs:
        workflow_service.clear_cancel(run.id)


@router.post("/api/v1/workflows/{workflow_id}/runs", status_code=202)
async def start_run(
    workflow_id: str,
    payload: WorkflowRunCreate,
    request: Request,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    await enforce_rate(request, user.id, "chat")
    # First mark runs whose worker disappeared as interrupted, so a stale
    # active row cannot block a new run indefinitely.
    await workflow_service.recover_stale_runs(session, user_id=user.id)
    workflow = await owned_workflow(session, workflow_id, user.id)
    steps = await _load_steps(session, workflow.id)
    workflow_service.validate_steps(
        [
            {
                "title": step.title,
                "instruction": step.instruction,
                "model": step.model,
                "input_from": step.input_from,
            }
            for step in steps
        ]
    )
    active = (
        await session.execute(
            select(WorkflowRun)
            .where(
                WorkflowRun.workflow_id == workflow.id,
                WorkflowRun.user_id == user.id,
                WorkflowRun.status.in_(("queued", "running")),
            )
            .execution_options(populate_existing=True)
        )
    ).scalars().first()
    if active is not None:
        raise AppError(
            "run_in_progress", "This workflow already has an active run. Wait for it or cancel it.", 409
        )
    run = await workflow_service.create_run(
        session, user_id=user.id, workflow=workflow, steps=steps, input_text=payload.input
    )
    _schedule_run(request, run.id, model_router)
    return workflow_run_payload(run, await _load_run_steps(session, run.id))


@router.get("/api/v1/workflows/{workflow_id}/runs")
async def list_runs(
    workflow_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await workflow_service.recover_stale_runs(session, user_id=user.id)
    workflow = await owned_workflow(session, workflow_id, user.id)
    runs = (
        await session.execute(
            select(WorkflowRun)
            .where(WorkflowRun.workflow_id == workflow.id, WorkflowRun.user_id == user.id)
            .order_by(WorkflowRun.created_at.desc())
            .limit(20)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    return {
        "runs": [workflow_run_payload(run, await _load_run_steps(session, run.id)) for run in runs]
    }


@runs_router.get("/{run_id}")
async def get_run(
    run_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await workflow_service.recover_stale_runs(session, user_id=user.id)
    run = (
        await session.execute(
            select(WorkflowRun)
            .where(WorkflowRun.id == run_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if run is None or run.user_id != user.id:
        raise AppError("run_not_found", "Workflow run not found.", 404)
    return workflow_run_payload(run, await _load_run_steps(session, run.id))


@runs_router.post("/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> dict[str, object]:
    await workflow_service.recover_stale_runs(session, user_id=user.id)
    run = (
        await session.execute(
            select(WorkflowRun)
            .where(WorkflowRun.id == run_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if run is None or run.user_id != user.id:
        raise AppError("run_not_found", "Workflow run not found.", 404)
    if run.status not in {"queued", "running"}:
        return workflow_run_payload(run, await _load_run_steps(session, run.id))
    now = datetime.now(timezone.utc)
    # A queued run with no live worker can be cancelled immediately. If a
    # worker claims it first, the conditional update misses and the persisted
    # cancel flag is still observed by the live worker.
    result = await session.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.user_id == user.id,
            WorkflowRun.status == "queued",
            WorkflowRun.lease_owner.is_(None),
        )
        .values(
            status="cancelled",
            cancel_requested=True,
            error="Cancelled by the user.",
            finished_at=now,
            lease_owner=None,
            lease_expires_at=None,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 1:
        await session.execute(
            update(WorkflowRunStep)
            .where(
                WorkflowRunStep.run_id == run_id,
                WorkflowRunStep.status.in_(("pending", "running")),
            )
            .values(status="cancelled", finished_at=now)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        workflow_service.clear_cancel(run_id)
    else:
        await session.execute(
            update(WorkflowRun)
            .where(
                WorkflowRun.id == run_id,
                WorkflowRun.user_id == user.id,
                WorkflowRun.status.in_(("queued", "running")),
            )
            .values(cancel_requested=True)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        workflow_service.request_cancel(run_id)
    await session.refresh(run)
    return workflow_run_payload(run, await _load_run_steps(session, run.id))


@runs_router.post("/{run_id}/retry", status_code=202)
async def retry_run(
    run_id: str,
    request: Request,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
    model_router: ModelRouter = Depends(get_router),
) -> dict[str, object]:
    await enforce_rate(request, user.id, "chat")
    # Expired leases become interrupted first so they can be retried safely.
    await workflow_service.recover_stale_runs(session, user_id=user.id)
    run = await workflow_service.retry_run(session, run_id=run_id, user_id=user.id)
    _schedule_run(request, run.id, model_router)
    return workflow_run_payload(run, await _load_run_steps(session, run.id))


@runs_router.delete("/{run_id}", status_code=204)
async def delete_run(
    run_id: str,
    user: AuthUser = Depends(user_required),
    session: AsyncSession = Depends(get_session),
) -> None:
    await workflow_service.recover_stale_runs(session, user_id=user.id)
    await workflow_service.delete_run(session, run_id=run_id, user_id=user.id)
