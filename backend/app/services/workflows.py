"""Controlled sequential workflow execution with database lease recovery.

No loop construct exists. Every workflow has at most eight fixed steps, each
executed once per attempt, with explicit input mapping to the run input or an
earlier step. Execution uses the existing ModelRouter providers and generation
profiles; no second provider layer is introduced. Status and step results come
only from real execution. No shell commands, browsing or paid tools run.

Crash recovery uses database leases: one worker claims a queued run with a
unique lease token, renews it while alive, and fences every state write on the
token. A run whose lease expired (or a queued run that was never claimed in
time) is marked ``interrupted``. It is never executed automatically a second
time. An explicit user retry resumes from the first unfinished step and keeps
completed step outputs, so paid provider calls for completed steps are not
repeated.

Retry policy: a failed or interrupted step may already have reached the
external model provider before it failed. An explicit user retry can therefore
repeat that unfinished step's provider call. Emberline does not guarantee
exactly-once external provider execution.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import aclosing, suppress
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError, ProviderError
from app.database.models import Workflow, WorkflowRun, WorkflowRunStep, WorkflowStep
from app.database.session import session_scope as default_session_scope
from app.providers.base import ChatTurn
from app.services.chat import DEFAULT_SYSTEM_PROMPT
from app.services.context import build_context
from app.services.generation_profiles import resolve_generation_profile

logger = logging.getLogger("emberline.workflows")

MAX_WORKFLOW_STEPS = 8
ACTIVE_RUN_STATUSES = ("queued", "running")
TERMINAL_RUN_STATUSES = ("completed", "failed", "cancelled", "interrupted")
RETRYABLE_RUN_STATUSES = ("failed", "cancelled", "interrupted")
INTERRUPTED_ERROR = (
    "Interrupted: the worker stopped before this run finished. "
    "Completed steps are kept; retry to continue from the first unfinished step."
)
INTERRUPTED_STEP_ERROR = "Interrupted: the worker stopped before this step finished."
# Module-level reference allows tests to substitute a disposable session scope.
session_scope = default_session_scope
_cancel_events: dict[str, asyncio.Event] = {}
WORKER_ID = f"worker-{uuid.uuid4().hex[:16]}"


def cancel_event_for(run_id: str) -> asyncio.Event:
    event = _cancel_events.get(run_id)
    if event is None:
        event = asyncio.Event()
        _cancel_events[run_id] = event
    return event


def request_cancel(run_id: str) -> None:
    cancel_event_for(run_id).set()


def clear_cancel(run_id: str) -> None:
    _cancel_events.pop(run_id, None)


def validate_steps(steps: list[dict[str, Any]]) -> None:
    if not steps:
        raise AppError("workflow_steps_required", "Add at least one step.", 400)
    if len(steps) > MAX_WORKFLOW_STEPS:
        raise AppError(
            "too_many_workflow_steps",
            f"A workflow may have at most {MAX_WORKFLOW_STEPS} steps.",
            400,
        )
    for index, step in enumerate(steps):
        input_from = step.get("input_from")
        if input_from is None:
            continue
        if not isinstance(input_from, int) or input_from < 0 or input_from >= index:
            raise AppError(
                "invalid_step_dependency",
                f"Step {index + 1} can only take input from an earlier step (0 to {index - 1}).",
                400,
            )
    for index, step in enumerate(steps):
        model = step.get("model")
        if not isinstance(model, str) or not model.strip():
            raise AppError(
                "workflow_model_required",
                f"Step {index + 1} must choose an explicit model. Server-default execution is not allowed.",
                400,
            )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _new_lease_token(worker_id: str | None = None) -> str:
    owner = (worker_id or WORKER_ID)[:80]
    return f"{owner}:{uuid.uuid4().hex[:16]}"


async def create_run(
    session: AsyncSession,
    *,
    user_id: str,
    workflow: Workflow,
    steps: list[WorkflowStep],
    input_text: str,
) -> WorkflowRun:
    run = WorkflowRun(workflow_id=workflow.id, user_id=user_id, status="queued", input=input_text)
    session.add(run)
    await session.flush()
    for step in steps:
        session.add(
            WorkflowRunStep(
                run_id=run.id,
                position=step.position,
                title=step.title,
                instruction=step.instruction,
                model=step.model,
                status="pending",
            )
        )
    try:
        await session.commit()
    except IntegrityError as exc:
        # The partial unique index allows only one active run per workflow.
        await session.rollback()
        raise AppError(
            "run_in_progress",
            "This workflow already has an active run. Wait for it or cancel it.",
            409,
        ) from exc
    await session.refresh(run)
    return run


async def claim_run(
    session: AsyncSession,
    run_id: str,
    *,
    worker_id: str | None = None,
    lease_seconds: int | None = None,
) -> str | None:
    """Atomically claim one queued run. Returns the lease token or None.

    The status transition is the lock: two concurrent workers cannot both
    change ``queued`` to ``running``. A previously claimed or terminal run is
    never claimed again automatically.
    """
    ttl = max(1, int(lease_seconds or get_settings().workflow_lease_seconds))
    now = _now()
    token = _new_lease_token(worker_id)
    result = await session.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.status == "queued",
            WorkflowRun.lease_owner.is_(None),
        )
        .values(
            status="running",
            lease_owner=token,
            lease_expires_at=now + timedelta(seconds=ttl),
            attempt=WorkflowRun.attempt + 1,
            started_at=now,
            finished_at=None,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await session.rollback()
        return None
    await session.commit()
    return token


async def heartbeat_lease(
    session: AsyncSession,
    run_id: str,
    lease_token: str,
    *,
    lease_seconds: int | None = None,
) -> bool:
    """Extend a lease only while this worker still owns the running run."""
    ttl = max(1, int(lease_seconds or get_settings().workflow_lease_seconds))
    result = await session.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.lease_owner == lease_token,
            WorkflowRun.status == "running",
        )
        .values(lease_expires_at=_now() + timedelta(seconds=ttl))
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


async def recover_stale_runs(
    session: AsyncSession,
    *,
    user_id: str | None = None,
    now: datetime | None = None,
    lease_seconds: int | None = None,
    queued_stale_seconds: int | None = None,
) -> list[str]:
    """Mark runs whose worker disappeared as ``interrupted``.

    A run is stale when its lease expired, or when it has no lease and has
    waited longer than the configured grace period. Recovery is fenced by the
    observed lease owner and expiry, so a live worker that renews its lease is
    never interrupted. Completed steps and outputs are preserved. Running steps
    become failed with an explicit interruption error; pending steps stay
    pending for an explicit user retry. The interrupted run is never executed
    automatically.
    """
    settings = get_settings()
    current = _aware(now) or _now()
    queued_grace = max(
        1, int(queued_stale_seconds or settings.workflow_queued_stale_seconds)
    )
    _ = max(1, int(lease_seconds or settings.workflow_lease_seconds))
    query = select(WorkflowRun).where(WorkflowRun.status.in_(ACTIVE_RUN_STATUSES))
    if user_id is not None:
        query = query.where(WorkflowRun.user_id == user_id)
    candidates = list((await session.execute(query.limit(200))).scalars().all())
    recovered: list[str] = []
    for run in candidates:
        expires = _aware(run.lease_expires_at)
        if expires is not None:
            stale = expires <= current
        else:
            reference = _aware(run.started_at or run.created_at) or current
            stale = reference <= current - timedelta(seconds=queued_grace)
        if not stale:
            continue
        conditions = [
            WorkflowRun.id == run.id,
            WorkflowRun.status == run.status,
        ]
        if run.lease_owner is None:
            conditions.append(WorkflowRun.lease_owner.is_(None))
        else:
            conditions.append(WorkflowRun.lease_owner == run.lease_owner)
            if expires is not None:
                conditions.append(WorkflowRun.lease_expires_at <= current)
        result = await session.execute(
            update(WorkflowRun)
            .where(*conditions)
            .values(
                status="interrupted",
                error=INTERRUPTED_ERROR[:400],
                finished_at=current,
                lease_owner=None,
                lease_expires_at=None,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            continue
        await session.execute(
            update(WorkflowRunStep)
            .where(
                WorkflowRunStep.run_id == run.id,
                WorkflowRunStep.status == "running",
            )
            .values(
                status="failed",
                error=INTERRUPTED_STEP_ERROR[:400],
                finished_at=current,
            )
            .execution_options(synchronize_session=False)
        )
        recovered.append(run.id)
    if recovered:
        await session.commit()
    else:
        await session.rollback()
    session.expire_all()
    return recovered


async def retry_run(
    session: AsyncSession, *, run_id: str, user_id: str
) -> WorkflowRun:
    """Atomically queue an interrupted/failed/cancelled run for one user retry.

    Completed steps keep their inputs and outputs. All unfinished steps are
    reset to pending with stale outputs cleared. Only one retry can win; a
    duplicate request receives 409. Completed runs are not retryable.
    """
    run = await session.get(WorkflowRun, run_id)
    if run is None or run.user_id != user_id:
        raise AppError("run_not_found", "Workflow run not found.", 404)
    if run.status in ACTIVE_RUN_STATUSES:
        raise AppError(
            "run_in_progress",
            "This run is still active. Wait for it or cancel it before retrying.",
            409,
        )
    if run.status not in RETRYABLE_RUN_STATUSES:
        raise AppError(
            "run_not_retryable",
            "Completed runs cannot be retried. Start a new run instead.",
            409,
        )
    other_active = (
        await session.execute(
            select(WorkflowRun.id).where(
                WorkflowRun.workflow_id == run.workflow_id,
                WorkflowRun.user_id == user_id,
                WorkflowRun.status.in_(ACTIVE_RUN_STATUSES),
                WorkflowRun.id != run.id,
            )
        )
    ).scalars().first()
    if other_active is not None:
        raise AppError(
            "run_in_progress",
            "This workflow already has an active run. Wait for it or cancel it.",
            409,
        )
    previous_status = run.status
    result = await session.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.user_id == user_id,
            WorkflowRun.status == previous_status,
            WorkflowRun.lease_owner.is_(None),
        )
        .values(
            status="queued",
            error=None,
            output=None,
            cancel_requested=False,
            lease_owner=None,
            lease_expires_at=None,
            started_at=None,
            finished_at=None,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        await session.rollback()
        raise AppError(
            "run_not_retryable",
            "This run changed state and cannot be retried now.",
            409,
        )
    await session.execute(
        update(WorkflowRunStep)
        .where(
            WorkflowRunStep.run_id == run_id,
            WorkflowRunStep.status != "completed",
        )
        .values(
            status="pending",
            input=None,
            output=None,
            error=None,
            resolved_model=None,
            started_at=None,
            finished_at=None,
        )
        .execution_options(synchronize_session=False)
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(
            "run_in_progress",
            "This workflow already has an active run. Wait for it or cancel it.",
            409,
        ) from exc
    await session.refresh(run)
    return run


async def delete_run(
    session: AsyncSession, *, run_id: str, user_id: str
) -> None:
    """Delete one terminal run and its steps for its owner.

    Active runs are not deleted: cancel them first so a live worker is never
    left writing to a removed run. Non-owners receive 404.
    """
    run = await session.get(WorkflowRun, run_id)
    if run is None or run.user_id != user_id:
        raise AppError("run_not_found", "Workflow run not found.", 404)
    if run.status in ACTIVE_RUN_STATUSES:
        raise AppError(
            "run_in_progress",
            "Cancel the active run before deleting it.",
            409,
        )
    # Delete the terminal run first and only remove steps of the row that was
    # actually deleted, so a concurrent retry can never lose kept step outputs.
    result = await session.execute(
        delete(WorkflowRun)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.user_id == user_id,
            WorkflowRun.status.in_(TERMINAL_RUN_STATUSES),
        )
        .returning(WorkflowRun.id)
    )
    deleted_id = result.scalar_one_or_none()
    if deleted_id is None:
        await session.rollback()
        raise AppError("run_active", "The run is still active and was not deleted.", 409)
    await session.execute(
        delete(WorkflowRunStep).where(WorkflowRunStep.run_id == deleted_id)
    )
    await session.commit()
    clear_cancel(run_id)


async def purge_expired_runs(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    retention_days: int | None = None,
    user_id: str | None = None,
    batch_limit: int | None = None,
) -> int:
    """Delete terminal workflow runs older than the retention period.

    Active queued/running runs are never selected. Completed steps/outputs are
    removed only through their terminal run, or when the user or account
    deletes the data explicitly. Returns the number of deleted runs.
    """
    settings = get_settings()
    current = _aware(now) or _now()
    days = max(1, int(retention_days or settings.workflow_retention_days))
    limit = max(1, int(batch_limit or settings.workflow_purge_batch_limit))
    cutoff = current - timedelta(days=days)
    query = (
        select(WorkflowRun.id)
        .where(
            WorkflowRun.status.in_(TERMINAL_RUN_STATUSES),
            func.coalesce(WorkflowRun.finished_at, WorkflowRun.created_at) < cutoff,
        )
        .limit(limit)
    )
    if user_id is not None:
        query = query.where(WorkflowRun.user_id == user_id)
    ids = list((await session.execute(query)).scalars().all())
    if not ids:
        await session.rollback()
        return 0
    # Delete terminal rows first and remove steps only for rows that were
    # actually deleted. A concurrent user retry cannot lose kept step outputs.
    result = await session.execute(
        delete(WorkflowRun)
        .where(
            WorkflowRun.id.in_(ids),
            WorkflowRun.status.in_(TERMINAL_RUN_STATUSES),
            func.coalesce(WorkflowRun.finished_at, WorkflowRun.created_at) < cutoff,
        )
        .returning(WorkflowRun.id)
    )
    deleted_ids = list(result.scalars().all())
    if deleted_ids:
        await session.execute(
            delete(WorkflowRunStep).where(WorkflowRunStep.run_id.in_(deleted_ids))
        )
    await session.commit()
    return len(deleted_ids)


async def run_workflow_maintenance_once() -> dict[str, int]:
    """One fail-soft maintenance pass: recover stale runs, purge expired runs."""
    settings = get_settings()
    if not settings.database_configured:
        return {"recovered": 0, "purged": 0}
    try:
        async with session_scope() as session:
            recovered = await recover_stale_runs(
                session,
                lease_seconds=settings.workflow_lease_seconds,
                queued_stale_seconds=settings.workflow_queued_stale_seconds,
            )
            purged = await purge_expired_runs(
                session,
                retention_days=settings.workflow_retention_days,
                batch_limit=settings.workflow_purge_batch_limit,
            )
        return {"recovered": len(recovered), "purged": purged}
    except Exception as exc:  # noqa: BLE001 - maintenance must not stop the app
        logger.warning("workflow_maintenance_failed error=%s", type(exc).__name__)
        return {"recovered": 0, "purged": 0}


def _step_prompt(
    *,
    instruction: str,
    index: int,
    input_text: str,
    outputs: dict[int, str],
    input_from: int | None,
) -> str:
    if input_from is not None:
        source = outputs.get(input_from, "")
        header = f"Output from step {input_from + 1}"
    elif index == 0:
        source = input_text
        header = "Workflow input"
    else:
        source = outputs.get(index - 1, "")
        header = "Output from the previous step"
    return f"{instruction}\n\n---\n{header}:\n{source}"


async def _watch_for_cancel(
    run_id: str,
    cancel: asyncio.Event,
    lease_lost: asyncio.Event,
    lease_token: str,
    lease_seconds: int,
) -> None:
    """Renew the lease and poll persisted cancellation/cancel ownership."""
    heartbeat_every = max(0.2, min(5.0, lease_seconds / 3.0))
    next_heartbeat = time.monotonic() + heartbeat_every
    while not cancel.is_set() and not lease_lost.is_set():
        try:
            async with session_scope() as session:
                run = await session.get(WorkflowRun, run_id)
                if (
                    run is None
                    or run.lease_owner != lease_token
                    or run.status != "running"
                ):
                    lease_lost.set()
                    return
                if run.cancel_requested:
                    cancel.set()
                    return
                if time.monotonic() >= next_heartbeat:
                    ok = await heartbeat_lease(
                        session, run_id, lease_token, lease_seconds=lease_seconds
                    )
                    if not ok:
                        await session.rollback()
                        lease_lost.set()
                        return
                    await session.commit()
                    next_heartbeat = time.monotonic() + heartbeat_every
                else:
                    await session.rollback()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - local cancel still works if a poll fails
            logger.debug("workflow_cancel_poll_failed run=%s", run_id)
        try:
            await asyncio.wait_for(cancel.wait(), timeout=0.2)
        except asyncio.TimeoutError:
            continue


async def _finish_cancelled(
    run_id: str, lease_token: str | None, *, lease_seconds: int | None = None
) -> None:
    if lease_token is None:
        return
    ttl = max(1, int(lease_seconds or get_settings().workflow_lease_seconds))
    now = _now()
    async with session_scope() as session:
        if not await heartbeat_lease(session, run_id, lease_token, lease_seconds=ttl):
            await session.rollback()
            return
        result = await session.execute(
            update(WorkflowRun)
            .where(
                WorkflowRun.id == run_id,
                WorkflowRun.lease_owner == lease_token,
                WorkflowRun.status == "running",
            )
            .values(
                status="cancelled",
                error="Cancelled by the user.",
                finished_at=now,
                lease_owner=None,
                lease_expires_at=None,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            await session.rollback()
            return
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


async def _finish_failed(
    run_id: str,
    lease_token: str | None,
    failing_index: int,
    message: str,
    *,
    cancelled: bool,
    lease_seconds: int | None = None,
) -> None:
    if lease_token is None:
        return
    ttl = max(1, int(lease_seconds or get_settings().workflow_lease_seconds))
    now = _now()
    async with session_scope() as session:
        if not await heartbeat_lease(session, run_id, lease_token, lease_seconds=ttl):
            await session.rollback()
            return
        result = await session.execute(
            update(WorkflowRun)
            .where(
                WorkflowRun.id == run_id,
                WorkflowRun.lease_owner == lease_token,
                WorkflowRun.status == "running",
            )
            .values(
                status="cancelled" if cancelled else "failed",
                error=message[:400],
                finished_at=now,
                lease_owner=None,
                lease_expires_at=None,
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            await session.rollback()
            return
        rows = list(
            (
                await session.execute(
                    select(WorkflowRunStep)
                    .where(WorkflowRunStep.run_id == run_id)
                    .order_by(WorkflowRunStep.position)
                )
            ).scalars().all()
        )
        for row in rows:
            if row.position == failing_index and row.status in {"pending", "running"}:
                row.status = "cancelled" if cancelled else "failed"
                row.error = message[:400]
                row.finished_at = now
            elif row.status == "pending" and cancelled:
                row.status = "cancelled"
                row.finished_at = now
        await session.commit()


async def execute_workflow_run(
    run_id: str,
    router: Any,
    *,
    worker_id: str | None = None,
    lease_seconds: int | None = None,
) -> None:
    """Claim a queued run, execute unfinished steps and persist real results.

    The claim is atomic and only the lease holder may write run state. Existing
    completed steps are loaded and skipped, so a user retry never repeats an
    already completed provider call. Unfinished or failed steps can be repeated
    on an explicit user retry; no exactly-once external execution is claimed.
    If the lease is lost, this worker stops without overwriting recovered state.
    """
    settings = get_settings()
    ttl = max(1, int(lease_seconds or settings.workflow_lease_seconds))
    cancel = cancel_event_for(run_id)
    lease_lost = asyncio.Event()
    lease_token: str | None = None
    watcher: asyncio.Task[Any] | None = None
    try:
        async with session_scope() as session:
            lease_token = await claim_run(
                session, run_id, worker_id=worker_id, lease_seconds=ttl
            )
            if lease_token is None:
                return
            run = await session.get(WorkflowRun, run_id)
            if run is None:
                return
            workflow = await session.get(Workflow, run.workflow_id)
            steps = list(
                (
                    await session.execute(
                        select(WorkflowStep)
                        .where(WorkflowStep.workflow_id == run.workflow_id)
                        .order_by(WorkflowStep.position)
                    )
                ).scalars().all()
            )
            run_steps = list(
                (
                    await session.execute(
                        select(WorkflowRunStep)
                        .where(WorkflowRunStep.run_id == run_id)
                        .order_by(WorkflowRunStep.position)
                    )
                ).scalars().all()
            )
            input_text = run.input
            if workflow is None:
                raise AppError("workflow_not_found", "Workflow not found.", 404)
            if not steps or len(steps) > MAX_WORKFLOW_STEPS:
                raise AppError("invalid_workflow", "The workflow step list is not valid.", 400)
            # Keep completed step outputs so a retry resumes safely.
            outputs: dict[int, str] = {
                row.position: row.output or ""
                for row in run_steps
                if row.status == "completed"
            }

        watcher = asyncio.create_task(
            _watch_for_cancel(run_id, cancel, lease_lost, lease_token, ttl)
        )

        for index, step in enumerate(steps):
            step_row = run_steps[index] if index < len(run_steps) else None
            if cancel.is_set():
                await _finish_cancelled(run_id, lease_token, lease_seconds=ttl)
                return
            if lease_lost.is_set():
                return
            if step_row is not None and step_row.status == "completed":
                continue
            prompt = _step_prompt(
                instruction=step.instruction,
                index=index,
                input_text=input_text,
                outputs=outputs,
                input_from=step.input_from,
            )
            should_cancel = False
            # Re-read persisted cancel/lease state and mark this step running.
            async with session_scope() as session:
                run = await session.get(WorkflowRun, run_id)
                if (
                    run is None
                    or run.lease_owner != lease_token
                    or run.status != "running"
                ):
                    lease_lost.set()
                    return
                if run.cancel_requested or cancel.is_set():
                    should_cancel = True
                else:
                    if not await heartbeat_lease(
                        session, run_id, lease_token, lease_seconds=ttl
                    ):
                        await session.rollback()
                        lease_lost.set()
                        return
                    if step_row is not None:
                        row = await session.get(WorkflowRunStep, step_row.id)
                        if row is not None and row.status != "completed":
                            row.status = "running"
                            row.started_at = _now()
                            row.input = prompt
                            row.error = None
                            row.output = None
                            row.resolved_model = None
                            row.finished_at = None
                    await session.commit()
            if should_cancel:
                await _finish_cancelled(run_id, lease_token, lease_seconds=ttl)
                return

            try:
                info = router.resolve_info(step.model, vision=False)
                provider = router.provider(str(info["provider"]))
                remote_model = str(info["remote_id"])
                model_id = str(info["id"])
                profile = resolve_generation_profile(
                    model_id,
                    str(info["provider"]),
                    remote_model,
                    context_window=int(info["context_window"]),
                    max_output_tokens=int(info["max_output_tokens"]),
                    mode="balanced",
                    length="standard",
                )
                turns = [ChatTurn(role="user", content=prompt)]
                plan = build_context(
                    turns,
                    profile.context_window,
                    profile.max_output_tokens,
                    system_text=DEFAULT_SYSTEM_PROMPT,
                    image_tokens=profile.image_tokens_per_image,
                )
                parts: list[str] = []
                stream_factory = getattr(provider, "stream_chat", None)
                if stream_factory is not None:
                    stream = stream_factory(
                        plan.turns, remote_model, DEFAULT_SYSTEM_PROMPT, profile=profile
                    )
                else:  # pragma: no cover - older provider doubles
                    stream = provider.stream_response(plan.turns, remote_model, DEFAULT_SYSTEM_PROMPT)
                cancelled = False
                async with aclosing(stream) as stream_it:
                    iterator = stream_it.__aiter__()
                    pending: asyncio.Task[Any] | None = None
                    try:
                        while True:
                            if cancel.is_set():
                                cancelled = True
                                break
                            if lease_lost.is_set():
                                break
                            if pending is None:
                                pending = asyncio.create_task(anext(iterator))
                            wait_cancel = asyncio.create_task(cancel.wait())
                            wait_lost = asyncio.create_task(lease_lost.wait())
                            try:
                                done, _ = await asyncio.wait(
                                    {pending, wait_cancel, wait_lost},
                                    return_when=asyncio.FIRST_COMPLETED,
                                )
                            finally:
                                wait_cancel.cancel()
                                wait_lost.cancel()
                                with suppress(asyncio.CancelledError):
                                    await wait_cancel
                                with suppress(asyncio.CancelledError):
                                    await wait_lost
                            if pending not in done:
                                if lease_lost.is_set():
                                    break
                                cancelled = True
                                break
                            task = pending
                            pending = None
                            try:
                                delta = task.result()
                            except StopAsyncIteration:
                                break
                            if cancel.is_set():
                                cancelled = True
                                break
                            if lease_lost.is_set():
                                break
                            parts.append(delta)
                    finally:
                        if pending is not None:
                            pending.cancel()
                            with suppress(asyncio.CancelledError, StopAsyncIteration):
                                await pending
                if lease_lost.is_set():
                    return
                if cancelled or cancel.is_set():
                    async with session_scope() as session:
                        run = await session.get(WorkflowRun, run_id)
                        if (
                            run is None
                            or run.lease_owner != lease_token
                            or run.status != "running"
                        ):
                            return
                        if step_row is not None:
                            row = await session.get(WorkflowRunStep, step_row.id)
                            if row is not None:
                                row.status = "cancelled"
                                row.output = "".join(parts) or None
                                row.finished_at = _now()
                                await session.commit()
                    await _finish_cancelled(run_id, lease_token, lease_seconds=ttl)
                    return
                text = "".join(parts).strip()
                if not text:
                    raise ProviderError("empty_response", "The model returned an empty step result.", 502)
                outputs[index] = text
                async with session_scope() as session:
                    run = await session.get(WorkflowRun, run_id)
                    if (
                        run is None
                        or run.lease_owner != lease_token
                        or run.status != "running"
                    ):
                        lease_lost.set()
                        return
                    if not await heartbeat_lease(
                        session, run_id, lease_token, lease_seconds=ttl
                    ):
                        await session.rollback()
                        lease_lost.set()
                        return
                    if step_row is not None:
                        row = await session.get(WorkflowRunStep, step_row.id)
                        if row is not None:
                            row.status = "completed"
                            row.resolved_model = model_id
                            row.output = text
                            row.error = None
                            row.finished_at = _now()
                    await session.commit()
            except (ProviderError, AppError) as exc:
                safe_message = getattr(exc, "message", None) or "The step failed."
                await _finish_failed(
                    run_id, lease_token, index, safe_message, cancelled=False, lease_seconds=ttl
                )
                return
            except asyncio.CancelledError:
                await _finish_failed(
                    run_id,
                    lease_token,
                    index,
                    "The run was cancelled.",
                    cancelled=True,
                    lease_seconds=ttl,
                )
                raise
            except Exception as exc:  # noqa: BLE001 - never leak provider internals
                logger.warning("workflow_step_failed run=%s step=%s error=%s", run_id, index, type(exc).__name__)
                await _finish_failed(
                    run_id,
                    lease_token,
                    index,
                    "The step failed. Check the model and try again.",
                    cancelled=False,
                    lease_seconds=ttl,
                )
                return

        if lease_lost.is_set():
            return
        final_output = outputs.get(len(steps) - 1, "")
        now = _now()
        async with session_scope() as session:
            if not await heartbeat_lease(session, run_id, lease_token, lease_seconds=ttl):
                await session.rollback()
                return
            result = await session.execute(
                update(WorkflowRun)
                .where(
                    WorkflowRun.id == run_id,
                    WorkflowRun.lease_owner == lease_token,
                    WorkflowRun.status == "running",
                )
                .values(
                    status="completed",
                    output=final_output,
                    error=None,
                    finished_at=now,
                    lease_owner=None,
                    lease_expires_at=None,
                )
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                await session.rollback()
                return
            await session.commit()
    except (ProviderError, AppError) as exc:
        await _finish_failed(
            run_id,
            lease_token,
            0,
            getattr(exc, "message", "The workflow failed."),
            cancelled=False,
            lease_seconds=ttl,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflow_run_failed run=%s error=%s", run_id, type(exc).__name__)
        await _finish_failed(
            run_id,
            lease_token,
            0,
            "The workflow failed. Check the model and try again.",
            cancelled=False,
            lease_seconds=ttl,
        )
    finally:
        if watcher is not None:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
        # Only the worker that claimed the run owns its local cancel event.
        if lease_token is not None:
            clear_cancel(run_id)
