"""One JSON file per workflow run, written on every terminal state (#455)."""
import json
import os
import stat
from unittest.mock import patch

import pytest

from src.workflow import record as workflow_record
from src.workflow.model import InputSpec, Step, Workflow
from src.workflow.runner import run_workflow


def _ok(ctx):
    return "a very long result body that must not be persisted"


def _boom(ctx):
    raise RuntimeError("step exploded")


def _only_record(workflow_id):
    files = list((workflow_record.RUNS_DIR / workflow_id).glob("*.json"))
    assert len(files) == 1
    return files[0], json.loads(files[0].read_text(encoding="utf-8"))


def test_completed_run_writes_one_file_named_by_run_id():
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok), Step("b", _ok)))

    run = run_workflow(wf)

    path, data = _only_record("w")
    assert path.name == f"{run.run_id}.json"
    assert data["run_id"] == run.run_id
    assert data["workflow_id"] == "w"
    assert data["status"] == "done"
    assert data["started_at"] and data["finished_at"]
    assert [s["id"] for s in data["steps"]] == ["a", "b"]


def test_step_entries_carry_duration_and_approval_slot():
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok),))

    run_workflow(wf)

    (step,) = _only_record("w")[1]["steps"]
    assert step["status"] == "done"
    assert isinstance(step["duration_ms"], int)
    assert step["error"] is None
    assert step["approved_at"] is None


def test_step_results_are_not_persisted():
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok),))

    run_workflow(wf)

    text = _only_record("w")[0].read_text(encoding="utf-8")
    assert "results" not in json.loads(text)
    assert "must not be persisted" not in text


def test_inputs_are_persisted():
    wf = Workflow(
        id="w", title="W", steps=(Step("a", _ok),), inputs=(InputSpec("summary", required=True),)
    )

    run_workflow(wf, {"summary": "x"})

    assert _only_record("w")[1]["inputs"] == {"summary": "x"}


def test_failed_run_records_the_failing_step_error():
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok), Step("b", _boom)))

    with pytest.raises(RuntimeError, match="step exploded"):
        run_workflow(wf)

    data = _only_record("w")[1]
    assert data["status"] == "failed"
    assert data["finished_at"]
    failed = [s for s in data["steps"] if s["status"] == "failed"]
    assert failed[0]["id"] == "b"
    assert failed[0]["error"] == "step exploded"


def test_skipped_run_records_the_skip_reason():
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok),), guard=lambda ctx: "already done")

    run_workflow(wf)

    data = _only_record("w")[1]
    assert data["status"] == "skipped"
    assert data["skip_reason"] == "already done"


def test_dry_run_is_recorded_as_dry_run():
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok),))

    run_workflow(wf, dry_run=True)

    assert _only_record("w")[1]["status"] == "dry_run"


def test_each_run_gets_its_own_file():
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok),))

    run_workflow(wf)
    run_workflow(wf)

    assert len(list((workflow_record.RUNS_DIR / "w").glob("*.json"))) == 2


def test_record_files_are_owner_only():
    previous = os.umask(0o022)
    try:
        run_workflow(Workflow(id="w", title="W", steps=(Step("a", _ok),)))
    finally:
        os.umask(previous)

    path, _ = _only_record("w")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_unwritable_record_dir_does_not_abort_a_successful_run(caplog, tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the directory should be")
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok),))

    with patch.object(workflow_record, "RUNS_DIR", blocker / "runs"):
        run = run_workflow(wf)

    assert run.status == "done"
    assert any("run record" in r.message for r in caplog.records if r.levelname == "WARNING")


def test_unwritable_record_dir_keeps_the_original_failure(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    wf = Workflow(id="w", title="W", steps=(Step("a", _boom),))

    with patch.object(workflow_record, "RUNS_DIR", blocker / "runs"):
        with pytest.raises(RuntimeError, match="step exploded"):
            run_workflow(wf)


def test_non_json_inputs_do_not_abort_the_run():
    wf = Workflow(
        id="w", title="W", steps=(Step("a", _ok),), inputs=(InputSpec("when", required=True),)
    )

    run = run_workflow(wf, {"when": {1, 2}})

    assert run.status == "done"


def test_a_raising_guard_is_recorded_as_failed():
    def bad_guard(ctx):
        raise RuntimeError("guard exploded")

    wf = Workflow(id="w", title="W", steps=(Step("a", _ok),), guard=bad_guard)

    with pytest.raises(RuntimeError, match="guard exploded") as exc_info:
        run_workflow(wf)

    data = _only_record("w")[1]
    assert data["status"] == "failed"
    assert data["finished_at"]
    assert exc_info.value.workflow_run_record.status == "failed"


def test_a_lock_failure_is_recorded_as_failed():
    wf = Workflow(id="w", title="W", steps=(Step("a", _ok),))

    with patch("src.workflow.runner.run_lock", side_effect=OSError("no space")):
        with pytest.raises(OSError):
            run_workflow(wf)

    assert _only_record("w")[1]["status"] == "failed"


def test_an_interrupted_run_is_recorded_as_failed():
    def interrupt(ctx):
        raise KeyboardInterrupt

    wf = Workflow(id="w", title="W", steps=(Step("a", interrupt),))

    with pytest.raises(KeyboardInterrupt):
        run_workflow(wf)

    assert _only_record("w")[1]["status"] == "failed"
