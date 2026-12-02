"""The single executor for every workflow.

``run_workflow`` owns step ordering, skipping, failure policy and the run
record. It deliberately owns nothing else: LLM invocation and its retries stay
in ``src.claude_runner``, and knowledge of any delivery target stays inside the
step that delivers.
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any

from src.logger import get_logger
from src.workflow.lock import run_lock
from src.workflow.model import RunRecord, Step, StepContext, StepRecord, Workflow
from src.workflow.record import save_run

logger = get_logger(__name__)


class WorkflowInputError(ValueError):
    """Raised when supplied inputs do not match a workflow's ``InputSpec``s."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_run_id() -> str:
    """Readable-but-unique id: sorts chronologically, safe as a filename (#455)."""
    return f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"


def resolve_inputs(wf: Workflow, supplied: dict[str, Any] | None) -> dict[str, Any]:
    """Validate ``supplied`` against the workflow's declared inputs.

    Unknown keys are an error rather than being ignored: a mistyped option at
    the CLI would otherwise reach the step as a missing value, and the step
    would fail somewhere much further from the cause.
    """
    supplied = dict(supplied or {})
    declared = {spec.id: spec for spec in wf.inputs}

    unknown = sorted(set(supplied) - set(declared))
    if unknown:
        known = ", ".join(sorted(declared)) or "none"
        raise WorkflowInputError(
            f"workflow {wf.id!r}: unknown input(s) {', '.join(unknown)} (declared: {known})"
        )

    resolved: dict[str, Any] = {}
    missing = []
    for spec in wf.inputs:
        if spec.id in supplied:
            resolved[spec.id] = supplied[spec.id]
        elif spec.required:
            missing.append(spec.id)
        else:
            resolved[spec.id] = spec.default
    if missing:
        raise WorkflowInputError(
            f"workflow {wf.id!r}: missing required input(s) {', '.join(missing)}"
        )
    return resolved


def _run_steps(
    steps: tuple[Step, ...],
    ctx: StepContext,
    record: RunRecord,
    *,
    workflow_id: str,
    skip_all: bool = False,
) -> None:
    """Execute ``steps`` in order, recording each outcome onto ``record``.

    ``skip_all`` records every step as skipped without running it — how a dry
    run disposes of the steps that are not part of the preamble.
    """
    for step in steps:
        if skip_all:
            record.steps.append(StepRecord(step.id, "skipped", skip_reason="dry run"))
            continue
        if step.skip_if is not None and step.skip_if(ctx):
            record.steps.append(StepRecord(step.id, "skipped", skip_reason="skip_if"))
            logger.debug("step skipped: %s.%s (skip_if)", workflow_id, step.id)
            continue

        started = time.monotonic()
        try:
            result = step.run(ctx)
        except Exception as exc:  # noqa: BLE001 — policy decision, re-raised below
            elapsed = int((time.monotonic() - started) * 1000)
            record.steps.append(StepRecord(step.id, "failed", elapsed, error=str(exc)))
            if step.best_effort:
                logger.warning(
                    "step failed (best effort, continuing): %s.%s: %s", workflow_id, step.id, exc
                )
                continue
            record.status = "failed"
            record.finished_at = _now_iso()
            # The CLI prints the exception to stderr only, so without it here
            # the app log names the step but not the cause.
            logger.error("workflow failed: %s at step %s: %s", workflow_id, step.id, exc)
            exc.workflow_run_record = record
            raise

        elapsed = int((time.monotonic() - started) * 1000)
        record.results[step.id] = result
        record.steps.append(StepRecord(step.id, "done", elapsed))
        logger.debug("step done: %s.%s (%dms)", workflow_id, step.id, elapsed)


def _skip(record: RunRecord, reason: str) -> RunRecord:
    record.status = "skipped"
    record.skip_reason = reason
    record.finished_at = _now_iso()
    logger.info("workflow skipped: %s — %s", record.workflow_id, reason)
    return record


def _finish(record: RunRecord, status: str) -> RunRecord:
    record.status = status
    record.finished_at = _now_iso()
    logger.info("workflow %s: %s (run_id=%s)", status, record.workflow_id, record.run_id)
    return record


def run_workflow(
    wf: Workflow,
    inputs: dict[str, Any] | None = None,
    *,
    force: bool = False,
    dry_run: bool = False,
) -> RunRecord:
    """Execute a workflow and return its record.

    Execution order is: every ``preamble`` step, then ``wf.guard``, then the
    rest. Preamble steps are side-effect-free, so running them ahead of the
    guard means a run that turns out to have nothing to do still validates its
    configuration.

    Only one run of a workflow proceeds at a time: while another holds its
    lock, the run is recorded as skipped.

    ``force`` bypasses ``wf.guard``, not the lock. ``dry_run`` runs the preamble
    and skips every other step, so credentials and config can be validated
    without delivering anything; it takes neither the lock nor the guard — there
    is no real work for them to protect.

    A step that raises and is not ``best_effort`` propagates its original
    exception — callers such as ``src.handler`` depend on the exception type
    and message surviving. The run record is attached to that exception as
    ``workflow_run_record`` so the failed run still leaves a trace.
    """
    resolved = resolve_inputs(wf, inputs)

    record = RunRecord(
        run_id=_new_run_id(),
        workflow_id=wf.id,
        status="done",
        started_at=_now_iso(),
        inputs=resolved,
    )
    ctx = StepContext(
        run_id=record.run_id,
        workflow_id=wf.id,
        inputs=resolved,
        results=record.results,
        logger=logger,
        force=force,
    )

    logger.info("workflow start: %s (run_id=%s, dry_run=%s)", wf.id, record.run_id, dry_run)

    try:
        _drive(wf, ctx, record, force=force, dry_run=dry_run)
    except BaseException as exc:
        # A step failure has already marked the record; a guard, lock or
        # interrupt failure has not, and "done" would be a lie.
        if record.finished_at is None:
            record.status = "failed"
            record.finished_at = _now_iso()
            logger.error("workflow failed: %s: %s", wf.id, exc)
        if not hasattr(exc, "workflow_run_record"):
            exc.workflow_run_record = record
        save_run(record)
        raise
    save_run(record)
    return record


def _drive(
    wf: Workflow, ctx: StepContext, record: RunRecord, *, force: bool, dry_run: bool
) -> None:
    """Run the preamble, guard and main steps, leaving the outcome on ``record``."""
    preamble = tuple(step for step in wf.steps if step.preamble)
    main = tuple(step for step in wf.steps if not step.preamble)

    _run_steps(preamble, ctx, record, workflow_id=wf.id)

    if dry_run:
        _run_steps(main, ctx, record, workflow_id=wf.id, skip_all=True)
        _finish(record, "dry_run")
        return

    # Held across the guard and the steps: the guard looks for an artifact that
    # a later step writes, so an overlapping run would otherwise pass it too.
    with run_lock(wf.id) as acquired:
        if not acquired:
            _skip(record, f"another run of {wf.id} is already in progress")
            return
        if wf.guard is not None and not force:
            reason = wf.guard(ctx)
            if reason:
                _skip(record, reason)
                return
        _run_steps(main, ctx, record, workflow_id=wf.id)
        _finish(record, "done")
