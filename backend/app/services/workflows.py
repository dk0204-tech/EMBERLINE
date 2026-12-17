"""Controlled sequential workflow execution.

No loop construct exists. Every workflow has at most eight fixed steps, each
executed once, with explicit input mapping to the run input or an earlier
step. Execution uses the existing ModelRouter providers and generation
profiles; no second provider layer is introduced. Status and step results
come only from real execution. No shell commands, browsing or paid tools run.
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import aclosing, suppress
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ProviderError
from app.database.models import Workflow, WorkflowRun, WorkflowRunStep, WorkflowStep
from app.database.session import session_scope as default_session_scope
from app.providers.base import ChatTurn
from app.services.chat import DEFAULT_SYSTEM_PROMPT
from app.services.context import build_context
from app.services.generation_profiles import resolve_generation_profile

logger = logging.getLogger("emberline.workflows")

MAX_WORKFLOW_STEPS = 8
# Module-level reference allows tests to substitute a disposable session scope.
session_scope = default_session_scope
_cancel_events: dict[str, asyncio.Event] = {}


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
    await session.commit()
    await session.refresh(run)
    return run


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


async def _watch_for_cancel(run_id: str, cancel: asyncio.Event) -> None:
    """Poll the persisted cancel flag so a cancel from another worker is seen."""
    while not cancel.is_set():
        try:
            async with session_scope() as session:
                run = await session.get(WorkflowRun, run_id)
                if run is None or run.cancel_requested or run.status not in {"queued", "running"}:
                    cancel.set()
                    return
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - local cancel still works if a poll fails
            logger.debug("workflow_cancel_poll_failed run=%s", run_id)
        try:
            await asyncio.wait_for(cancel.wait(), timeout=0.2)
        except asyncio.TimeoutError:
            continue


async def execute_workflow_run(run_id: str, router: Any) -> None:
    """Execute a queued run step by step and persist real results."""
    cancel = cancel_event_for(run_id)
    watcher = asyncio.create_task(_watch_for_cancel(run_id, cancel))
    outputs: dict[int, str] = {}
    try:
        async with session_scope() as session:
            run = await session.get(WorkflowRun, run_id)
            if run is None:
                return
            if run.status not in {"queued", "running"}:
                return
            run.status = "running"
            run.started_at = _now()
            await session.commit()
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

        for index, step in enumerate(steps):
            step_row = run_steps[index] if index < len(run_steps) else None
            if cancel.is_set():
                await _finish_cancelled(run_id, run_steps)
                return
            # Cooperative cancellation across processes: re-read the flag.
            async with session_scope() as session:
                run = await session.get(WorkflowRun, run_id)
                if run is None or run.cancel_requested or cancel.is_set():
                    await _finish_cancelled(run_id, run_steps)
                    return
                if step_row is not None:
                    row = await session.get(WorkflowRunStep, step_row.id)
                    if row is not None:
                        row.status = "running"
                        row.started_at = _now()
                        row.input = _step_prompt(
                            instruction=step.instruction,
                            index=index,
                            input_text=input_text,
                            outputs=outputs,
                            input_from=step.input_from,
                        )
                        await session.commit()

            prompt = _step_prompt(
                instruction=step.instruction,
                index=index,
                input_text=input_text,
                outputs=outputs,
                input_from=step.input_from,
            )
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
                            if pending is None:
                                pending = asyncio.create_task(anext(iterator))
                            wait_cancel = asyncio.create_task(cancel.wait())
                            try:
                                done, _ = await asyncio.wait(
                                    {pending, wait_cancel}, return_when=asyncio.FIRST_COMPLETED
                                )
                            finally:
                                wait_cancel.cancel()
                                with suppress(asyncio.CancelledError):
                                    await wait_cancel
                            if pending not in done:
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
                            parts.append(delta)
                    finally:
                        if pending is not None:
                            pending.cancel()
                            with suppress(asyncio.CancelledError, StopAsyncIteration):
                                await pending
                if cancelled or cancel.is_set():
                    async with session_scope() as session:
                        if step_row is not None:
                            row = await session.get(WorkflowRunStep, step_row.id)
                            if row is not None:
                                row.status = "cancelled"
                                row.output = "".join(parts) or None
                                row.finished_at = _now()
                                await session.commit()
                    await _finish_cancelled(run_id, run_steps)
                    return
                text = "".join(parts).strip()
                if not text:
                    raise ProviderError("empty_response", "The model returned an empty step result.", 502)
                outputs[index] = text
                async with session_scope() as session:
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
                await _finish_failed(run_id, run_steps, index, safe_message, cancelled=False)
                return
            except asyncio.CancelledError:
                await _finish_failed(run_id, run_steps, index, "The run was cancelled.", cancelled=True)
                raise
            except Exception as exc:  # noqa: BLE001 - never leak provider internals
                logger.warning("workflow_step_failed run=%s step=%s error=%s", run_id, index, type(exc).__name__)
                await _finish_failed(run_id, run_steps, index, "The step failed. Check the model and try again.", cancelled=False)
                return

        final_output = outputs.get(len(steps) - 1, "")
        async with session_scope() as session:
            run = await session.get(WorkflowRun, run_id)
            if run is not None:
                run.status = "completed"
                run.output = final_output
                run.error = None
                run.finished_at = _now()
                await session.commit()
    except (ProviderError, AppError) as exc:
        await _finish_failed(run_id, [], 0, getattr(exc, "message", "The workflow failed."), cancelled=False)
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflow_run_failed run=%s error=%s", run_id, type(exc).__name__)
        await _finish_failed(run_id, [], 0, "The workflow failed. Check the model and try again.", cancelled=False)
    finally:
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher
        clear_cancel(run_id)


async def _finish_cancelled(run_id: str, run_steps: list[WorkflowRunStep]) -> None:
    async with session_scope() as session:
        run = await session.get(WorkflowRun, run_id)
        if run is not None:
            run.status = "cancelled"
            run.error = "Cancelled by the user."
            run.finished_at = _now()
        rows = (
            await session.execute(
                select(WorkflowRunStep).where(
                    WorkflowRunStep.run_id == run_id, WorkflowRunStep.status == "pending"
                )
            )
        ).scalars().all()
        for row in rows:
            row.status = "cancelled"
            row.finished_at = _now()
        await session.commit()


async def _finish_failed(
    run_id: str,
    run_steps: list[WorkflowRunStep],
    failing_index: int,
    message: str,
    *,
    cancelled: bool,
) -> None:
    async with session_scope() as session:
        run = await session.get(WorkflowRun, run_id)
        if run is not None:
            run.status = "cancelled" if cancelled else "failed"
            run.error = message[:400]
            run.finished_at = _now()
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
                row.finished_at = _now()
            elif row.status == "pending":
                row.status = "cancelled" if cancelled else "pending"
        await session.commit()
