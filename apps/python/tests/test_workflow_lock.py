"""Only one run of a workflow may be in flight at a time (#464, #510)."""
import importlib
import os
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from src.workflow import lock
from src.workflow.model import Step, Workflow
from src.workflow.runner import run_workflow

APP_ROOT = Path(__file__).resolve().parents[1]
IN_PROGRESS = "another run of w is already in progress"


def _workflow(run, *, workflow_id="w", guard=None, preamble=None):
    steps = (Step("work", run),)
    if preamble is not None:
        steps = (Step("check", preamble, preamble=True), *steps)
    return Workflow(id=workflow_id, title=workflow_id, steps=steps, guard=guard)


@pytest.mark.parametrize("force", [False, True])
def test_an_overlapping_run_is_skipped_even_when_forced(force):
    """Why: force bypasses the guard, not the lock; two forced runs are what it is for."""
    calls = []
    inner = []

    def work(ctx):
        calls.append(1)
        inner.append(run_workflow(wf, force=force))

    wf = _workflow(work)

    assert run_workflow(wf).status == "done"
    assert calls == [1]
    assert inner[0].status == "skipped"
    assert inner[0].skip_reason == IN_PROGRESS
    assert inner[0].finished_at


def test_the_guard_is_not_consulted_while_the_lock_is_held():
    """Why: the check-then-act is only safe if the check happens inside the lock."""
    guarded = []
    wf = _workflow(lambda ctx: None, guard=lambda ctx: guarded.append(1))

    with lock.run_lock("w"):
        record = run_workflow(wf)

    assert record.skip_reason == IN_PROGRESS
    assert guarded == []


def test_other_workflows_are_not_blocked():
    with lock.run_lock("other"):
        assert run_workflow(_workflow(lambda ctx: None)).status == "done"


def test_a_dry_run_ignores_the_lock():
    """Why: it does no real work, so there is nothing to duplicate."""
    with lock.run_lock("w"):
        assert run_workflow(_workflow(lambda ctx: None), dry_run=True).status == "dry_run"


@pytest.mark.parametrize("where", ["step", "guard"])
def test_the_lock_is_released_after_a_failure(where):
    def boom(ctx):
        raise RuntimeError("boom")

    failing = _workflow(boom) if where == "step" else _workflow(lambda ctx: None, guard=boom)

    with pytest.raises(RuntimeError):
        run_workflow(failing)

    assert run_workflow(_workflow(lambda ctx: None)).status == "done"


def test_the_lock_is_released_after_a_guard_skip():
    run_workflow(_workflow(lambda ctx: None, guard=lambda ctx: "done already"))

    assert run_workflow(_workflow(lambda ctx: None)).status == "done"


def test_a_killed_process_does_not_leave_a_stale_lock():
    """Why: a lock that outlives its process would suppress the workflow for good."""
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys, time\n"
            "from pathlib import Path\n"
            "from src.workflow import lock\n"
            "lock.LOCK_DIR = Path(sys.argv[1])\n"
            "with lock.run_lock('w'):\n"
            "    print('locked', flush=True)\n"
            "    time.sleep(60)\n",
            str(lock.LOCK_DIR),
        ],
        cwd=APP_ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "locked"
        assert run_workflow(_workflow(lambda ctx: None)).status == "skipped"
    finally:
        holder.kill()
        holder.wait()
        holder.stdout.close()

    assert run_workflow(_workflow(lambda ctx: None)).status == "done"


def test_lock_files_are_owner_only():
    previous = os.umask(0o022)
    try:
        with lock.run_lock("w"):
            pass
    finally:
        os.umask(previous)

    assert stat.S_IMODE((lock.LOCK_DIR / "w.lock").stat().st_mode) == 0o600
    assert stat.S_IMODE(lock.LOCK_DIR.stat().st_mode) == 0o700


def test_without_fcntl_the_run_proceeds_unlocked(monkeypatch):
    monkeypatch.setattr(lock, "fcntl", None)

    with lock.run_lock("w") as first, lock.run_lock("w") as second:
        assert first and second


@pytest.mark.parametrize(
    ("entry_point", "workflow_id"),
    [("src.handler.lambda_handler", "briefing"), ("src.weekly_handler.weekly_handler", "weekly")],
)
def test_entry_points_report_a_locked_out_run_as_skipped(entry_point, workflow_id):
    """Why: neither "already generated today" nor "no pages" is what happened."""
    module_name, function_name = entry_point.rsplit(".", 1)
    function = getattr(importlib.import_module(module_name), function_name)

    with patch(f"{module_name}.step_preflight"), lock.run_lock(workflow_id):
        response = function()

    assert response == {
        "statusCode": 200,
        "body": f"skipped (another run of {workflow_id} is already in progress)",
    }
