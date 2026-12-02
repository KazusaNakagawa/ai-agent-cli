"""CLI approval gate for steps declared with ``approval=True`` (#456).

The gate answers one question before such a step runs: approved, rejected, or
not decidable right now. A terminal can decide; launchd, cron and a FastAPI
``BackgroundTasks`` job cannot, and must never sit waiting on stdin — they get
``"pending"`` and the runner parks the run until ``resume``.
"""
from __future__ import annotations

import sys
from typing import Any, Literal

Verdict = Literal["approved", "rejected", "pending"]


class ApprovalError(RuntimeError):
    """A run cannot be paused safely, e.g. a prior step's result is not JSON."""


def is_interactive() -> bool:
    """True when a person can answer: stdin is a terminal."""
    return sys.stdin.isatty()


def summarize_inputs(inputs: dict[str, Any]) -> str:
    """One-line ``key=value`` summary of the run inputs for the prompt."""
    if not inputs:
        return "(none)"
    return ", ".join(f"{key}={value!r}" for key, value in inputs.items())


def decide(
    workflow_id: str, step_id: str, inputs: dict[str, Any], *, approve_all: bool
) -> Verdict:
    """Decide whether the approval step ``step_id`` may run now."""
    if approve_all:
        return "approved"
    if not is_interactive():
        return "pending"
    print(f"[{workflow_id}] approval required before step: {step_id}", file=sys.stderr)
    print(f"  inputs: {summarize_inputs(inputs)}", file=sys.stderr)
    try:
        answer = input("  approve? [y/N] ")
    except EOFError:
        return "rejected"
    return "approved" if answer.strip().lower() in ("y", "yes") else "rejected"
