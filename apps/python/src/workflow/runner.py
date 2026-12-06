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
from collections.abc import Callable
from typing import Any

from src.logger import get_logger
from src.workflow.lock import run_lock
from src.workflow.model import RunRecord, Step, StepContext, StepRecord, Workflow
from src.workflow import approval
from src.workflow.record import RUN_ID_RE, load_run, save_run

logger = get_logger(__name__)


class WorkflowInputError(ValueError):
    """Raised when supplied inputs do not match a workflow's ``InputSpec``s."""


class WorkflowResumeError(RuntimeError):
    """Raised when a run cannot be resumed: unknown, malformed or not awaiting."""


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
    approve_all: bool = False,
    pre_approved: str | None = None,
) -> bool:
    """Execute ``steps`` in order, recording each outcome onto ``record``.

    ``skip_all`` records every step as skipped without running it — how a dry
    run disposes of the steps that are not part of the preamble.

    Returns False when the run stopped early at an approval step — parked as
    ``awaiting_approval`` or ``rejected`` — and True when every step was handled.
    ``pre_approved`` names the step a ``resume`` has already approved.
    """
    for step in steps:
        if skip_all:
            record.steps.append(StepRecord(step.id, "skipped", skip_reason="dry run"))
            continue
        if step.skip_if is not None and step.skip_if(ctx):
            record.steps.append(StepRecord(step.id, "skipped", skip_reason="skip_if"))
            logger.debug("step skipped: %s.%s (skip_if)", workflow_id, step.id)
            continue

        approved_at = None
        if step.approval:
            if step.id == pre_approved:
                verdict = "approved"
            else:
                verdict = approval.decide(
                    workflow_id, step.id, ctx.inputs, approve_all=approve_all
                )
            if verdict == "pending":
                record.status = "awaiting_approval"
                record.pending_step = step.id
                logger.info("workflow awaiting approval: %s at step %s", workflow_id, step.id)
                return False
            if verdict == "rejected":
                record.steps.append(StepRecord(step.id, "rejected", skip_reason="not approved"))
                record.status = "rejected"
                record.finished_at = _now_iso()
                logger.info("workflow rejected: %s at step %s", workflow_id, step.id)
                return False
            approved_at = _now_iso()

        started = time.monotonic()
        try:
            result = step.run(ctx)
        except Exception as exc:  # noqa: BLE001 — policy decision, re-raised below
            elapsed = int((time.monotonic() - started) * 1000)
            record.steps.append(
                StepRecord(step.id, "failed", elapsed, error=str(exc), approved_at=approved_at)
            )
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
        record.steps.append(StepRecord(step.id, "done", elapsed, approved_at=approved_at))
        logger.debug("step done: %s.%s (%dms)", workflow_id, step.id, elapsed)
    return True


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
    approve_all: bool = False,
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

    A step declared ``approval=True`` asks a person first. In a terminal that is
    a y/n prompt; anywhere else the run is parked as ``awaiting_approval`` and
    returned, for ``resume_workflow`` to continue. ``approve_all`` passes every
    approval step without asking and is off by default.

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

    return _persisting(
        record,
        lambda: _drive(wf, ctx, record, force=force, dry_run=dry_run, approve_all=approve_all),
    )


def _persisting(record: RunRecord, drive: Callable[[], None]) -> RunRecord:
    """Run ``drive``, then persist ``record`` whether it returns or raises."""
    try:
        drive()
    except BaseException as exc:
        # A step failure has already marked the record; a guard, lock or
        # interrupt failure has not, and "done" would be a lie.
        if record.finished_at is None:
            record.status = "failed"
            record.finished_at = _now_iso()
            logger.error("workflow failed: %s: %s", record.workflow_id, exc)
        if not hasattr(exc, "workflow_run_record"):
            exc.workflow_run_record = record
        save_run(record)
        raise
    save_run(record)
    return record


def _conclude(record: RunRecord, completed: bool) -> None:
    """Settle ``record`` after the main steps: finish it, or park it for approval."""
    if completed:
        _finish(record, "done")
    elif record.status == "awaiting_approval":
        # Best-effort writing would let a parked run vanish, so this one is strict.
        save_run(record, strict=True)


def _drive(
    wf: Workflow,
    ctx: StepContext,
    record: RunRecord,
    *,
    force: bool,
    dry_run: bool,
    approve_all: bool,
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
        _conclude(record, _run_steps(main, ctx, record, workflow_id=wf.id, approve_all=approve_all))


def read_run(run_id: str) -> RunRecord:
    """Load a persisted run for ``resume``, with errors worded for a person."""
    if not RUN_ID_RE.fullmatch(run_id):
        raise WorkflowResumeError(f"invalid run id {run_id!r}")
    try:
        return load_run(run_id)
    except FileNotFoundError:
        raise WorkflowResumeError(f"no run record for {run_id}") from None


def resume_workflow(wf: Workflow, run_id: str, *, approve_all: bool = False) -> RunRecord:
    """Continue a run parked as ``awaiting_approval``.

    Resuming is itself the approval of the step the run stopped at. Steps that
    already have an outcome in the record — done, skipped or best-effort
    failed — are not run again, and the earlier results are restored from the
    record so the pending step sees what it would have seen. The guard is not
    re-evaluated: the run already passed it. A later approval step asks again,
    exactly as in a fresh run.
    """
    record = read_run(run_id)
    if record.workflow_id != wf.id:
        raise WorkflowResumeError(
            f"run {run_id} belongs to workflow {record.workflow_id!r}, not {wf.id!r}"
        )
    if record.status != "awaiting_approval":
        raise WorkflowResumeError(
            f"run {run_id} is {record.status}, not awaiting approval"
        )
    pending = record.pending_step
    if pending not in {step.id for step in wf.steps}:
        raise WorkflowResumeError(
            f"run {run_id} is waiting at step {pending!r}, which {wf.id!r} no longer declares"
        )

    with run_lock(wf.id) as acquired:
        if not acquired:
            raise WorkflowResumeError(f"another run of {wf.id} is in progress; try again later")
        record.status = "done"
        record.pending_step = None
        ctx = StepContext(
            run_id=record.run_id,
            workflow_id=wf.id,
            inputs=record.inputs,
            results=record.results,
            logger=logger,
        )
        decided = {step.id for step in record.steps}
        remaining = tuple(
            step for step in wf.steps if not step.preamble and step.id not in decided
        )
        logger.info("workflow resume: %s (run_id=%s, step=%s)", wf.id, run_id, pending)
        return _persisting(
            record,
            lambda: _conclude(
                record,
                _run_steps(
                    remaining,
                    ctx,
                    record,
                    workflow_id=wf.id,
                    approve_all=approve_all,
                    pre_approved=pending,
                ),
            ),
        )
