"""Data model for declarative workflows.

A workflow is a business process declared once as a ``Workflow`` instance in a
module under ``src/workflow/definitions/``. The runner (``src.workflow.runner``)
is the only thing that knows how to execute one, so adding a process means
adding a definition rather than another handler and shell script.

Structural invariants are enforced in ``__post_init__`` rather than by the
runner: a malformed definition then fails when the registry imports its module,
not on the morning that workflow first runs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from logging import Logger
from typing import Any, Callable, Literal

_WORKFLOW_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")

StepStatus = Literal["done", "skipped", "failed", "rejected"]
RunStatus = Literal[
    "done", "skipped", "failed", "dry_run", "awaiting_approval", "rejected"
]


@dataclass
class StepContext:
    """Everything a step is allowed to see.

    Steps communicate only through ``results`` keyed by the producing step's id.
    There is deliberately no shared mutable scratch space: a step that needs a
    value must name the step it came from, which keeps the dependency visible
    in the definition.

    ``force`` is a fact about the run rather than a step's output, which is why
    it sits here and not in ``results``. Only a step that starts another
    workflow needs it — the composite ``daily`` definition would otherwise
    accept ``--force`` at the CLI and silently drop it before the children.
    ``dry_run`` is deliberately absent: the runner never reaches a non-preamble
    step on a dry run, so a step could never observe it being true.
    """

    run_id: str
    workflow_id: str
    inputs: dict[str, Any]
    results: dict[str, Any]
    logger: Logger
    force: bool = False


@dataclass(frozen=True)
class Step:
    """One unit of work in a workflow.

    ``best_effort`` marks a step whose failure must not sink the run — the
    Chroma indexing in the briefing pipeline is the original example. Anything
    else that raises fails the run and propagates.

    ``preamble`` marks a side-effect-free step — credential preflight,
    validation. Being free of side effects has two consequences, and the field
    carries both: a preamble step runs *before* the guard, because checking the
    configuration is worth doing even on a run that turns out to have nothing
    to do; and it is the only kind of step a dry run executes, because it
    cannot deliver anything. Preamble steps must be declared first.

    ``approval`` makes the runner ask a person before the step executes (CLI
    approval gate, #456). A run that cannot ask parks itself as
    ``awaiting_approval`` and is continued by ``resume_workflow``.

    There is intentionally no ``timeout`` field. Steps run in-process and a
    wall-clock limit could not actually interrupt arbitrary Python, so the field
    would look enforced without being enforced. LLM timeouts already belong to
    ``src.claude_runner.run_claude``.
    """

    id: str
    run: Callable[[StepContext], Any]
    best_effort: bool = False
    preamble: bool = False
    skip_if: Callable[[StepContext], bool] | None = None
    approval: bool = False

    def __post_init__(self) -> None:
        if not self.id or not self.id.strip():
            raise ValueError("step id must not be blank")
        if self.approval and self.preamble:
            # A preamble step has no side effects, so there is nothing to approve,
            # and it runs before the guard, where a pause would be premature.
            raise ValueError(f"step {self.id!r}: a preamble step cannot require approval")


@dataclass(frozen=True)
class InputSpec:
    """A workflow-specific parameter.

    Runner-level switches (``force``, ``dry_run``) are not declared here — they
    apply to every workflow and are passed to ``run_workflow`` directly. What a
    workflow declares is only what is specific to it, which is what lets the CLI
    (and, later, a web form) collect inputs without knowing the workflow.
    """

    id: str
    required: bool = False
    default: Any = None
    help: str = ""

    def __post_init__(self) -> None:
        if not self.id or not self.id.strip():
            raise ValueError("input id must not be blank")
        if self.required and self.default is not None:
            raise ValueError(
                f"input {self.id!r}: required inputs must not carry a default — "
                "the default would satisfy the requirement and it could never fail"
            )


@dataclass(frozen=True)
class Workflow:
    """A named, ordered sequence of steps.

    ``guard`` returns a human-readable reason to skip the whole run, or ``None``
    to proceed. It is how idempotency lands in the model: the briefing's
    "already generated today" check is a guard, and ``force`` bypasses it.
    """

    id: str
    title: str
    steps: tuple[Step, ...]
    inputs: tuple[InputSpec, ...] = ()
    guard: Callable[[StepContext], str | None] | None = None

    def __post_init__(self) -> None:
        if not self.id or not self.id.strip():
            raise ValueError("workflow id must not be blank")
        # The id names a directory under output/ (run records, locks), so it
        # must not be able to point anywhere else.
        if not _WORKFLOW_ID_RE.fullmatch(self.id):
            raise ValueError(
                f"workflow id {self.id!r} must be lowercase letters, digits, '-' or '_'"
            )
        if not self.steps:
            raise ValueError(f"workflow {self.id!r} must declare at least one step")
        seen: set[str] = set()
        main_started = False
        for step in self.steps:
            if step.id in seen:
                raise ValueError(f"workflow {self.id!r}: duplicate step id {step.id!r}")
            seen.add(step.id)
            # Preamble steps run before the guard, so declaring one after a
            # normal step would put the declared order and the executed order
            # out of step — reject it rather than silently reordering.
            if step.preamble and main_started:
                raise ValueError(
                    f"workflow {self.id!r}: preamble step {step.id!r} must be declared "
                    "before every non-preamble step"
                )
            main_started = main_started or not step.preamble


@dataclass
class StepRecord:
    """Outcome of one step within a run."""

    id: str
    status: StepStatus
    duration_ms: int = 0
    error: str | None = None
    skip_reason: str | None = None
    approved_at: str | None = None  # set by the approval gate (#456)


@dataclass
class RunRecord:
    """Outcome of one workflow run.

    ``results`` is in-memory only — it can hold a whole briefing body, and the
    record is meant to stay small enough to keep forever. ``src.workflow.record``
    persists every field except this one — except while the run is
    ``awaiting_approval``, when ``resume`` needs the earlier steps' results.
    """

    run_id: str
    workflow_id: str
    status: RunStatus
    started_at: str
    inputs: dict[str, Any] = field(default_factory=dict)
    steps: list[StepRecord] = field(default_factory=list)
    finished_at: str | None = None
    skip_reason: str | None = None
    pending_step: str | None = None  # the approval step an awaiting run stopped at
    results: dict[str, Any] = field(default_factory=dict)
