"""CLI approval gate: prompt, pause with awaiting_approval, resume (#456)."""
import json
from unittest.mock import patch

import pytest

from src.workflow import approval
from src.workflow import record as workflow_record
from src.workflow.cli import main
from src.workflow.model import Step, Workflow
from src.workflow.runner import WorkflowResumeError, resume_workflow, run_workflow


class Calls(list):
    def step(self, name, value=None):
        def _run(ctx):
            self.append(name)
            return value

        return _run


@pytest.fixture
def calls():
    return Calls()


def _wf(calls, wf_id="gated"):
    return Workflow(
        id=wf_id,
        title="Gated",
        steps=(
            Step("prepare", calls.step("prepare", {"plan": [1, 2]})),
            Step("apply", lambda ctx: calls.append(("apply", ctx.results["prepare"])), approval=True),
            Step("notify", calls.step("notify")),
        ),
    )


@pytest.fixture
def tty():
    with patch.object(approval, "is_interactive", return_value=True):
        yield


@pytest.fixture
def no_tty():
    with patch.object(approval, "is_interactive", return_value=False):
        yield


def _saved(run_id, wf_id="gated"):
    return json.loads((workflow_record.RUNS_DIR / wf_id / f"{run_id}.json").read_text())


# --- interactive ------------------------------------------------------------


def test_tty_yes_runs_the_step_and_records_approved_at(calls, tty):
    with patch("builtins.input", return_value="y"):
        run = run_workflow(_wf(calls))

    assert run.status == "done"
    assert [c if isinstance(c, str) else c[0] for c in calls] == ["prepare", "apply", "notify"]
    apply_step = next(s for s in run.steps if s.id == "apply")
    assert apply_step.approved_at
    assert _saved(run.run_id)["steps"][1]["approved_at"]


def test_tty_no_stops_the_run_without_executing_the_step(calls, tty):
    with patch("builtins.input", return_value="n"):
        run = run_workflow(_wf(calls))

    assert run.status == "rejected"
    assert run.finished_at
    assert calls == ["prepare"]
    assert [s.status for s in run.steps] == ["done", "rejected"]
    assert _saved(run.run_id)["status"] == "rejected"


@pytest.mark.parametrize("answer", ["", "maybe", "yes please"])
def test_tty_anything_but_y_or_yes_is_a_no(calls, tty, answer):
    with patch("builtins.input", return_value=answer):
        run = run_workflow(_wf(calls))
    assert run.status == "rejected"


def test_tty_eof_counts_as_no(calls, tty):
    with patch("builtins.input", side_effect=EOFError):
        run = run_workflow(_wf(calls))
    assert run.status == "rejected"


def test_prompt_shows_step_id_and_inputs(calls, tty, capsys):
    from src.workflow.model import InputSpec

    wf = Workflow(
        id="gated",
        title="G",
        inputs=(InputSpec("target"),),
        steps=(Step("apply", calls.step("apply"), approval=True),),
    )
    with patch("builtins.input", return_value="y"):
        run_workflow(wf, {"target": "prod"})

    err = capsys.readouterr().err
    assert "apply" in err and "target" in err and "prod" in err


# --- non-interactive --------------------------------------------------------


def test_non_interactive_pauses_and_never_reads_stdin(calls, no_tty):
    with patch("builtins.input", side_effect=AssertionError("must not block on stdin")):
        run = run_workflow(_wf(calls))

    assert run.status == "awaiting_approval"
    assert run.pending_step == "apply"
    assert run.finished_at is None
    assert calls == ["prepare"]


def test_paused_record_persists_results_for_resume(calls, no_tty):
    run = run_workflow(_wf(calls))

    data = _saved(run.run_id)
    assert data["status"] == "awaiting_approval"
    assert data["pending_step"] == "apply"
    assert data["results"] == {"prepare": {"plan": [1, 2]}}


def test_non_serializable_result_is_an_explicit_error_at_pause(no_tty):
    wf = Workflow(
        id="gated",
        title="G",
        steps=(
            Step("prepare", lambda ctx: object()),
            Step("apply", lambda ctx: None, approval=True),
        ),
    )

    with pytest.raises(approval.ApprovalError, match="prepare"):
        run_workflow(wf)


def test_unwritable_record_at_pause_is_an_error_not_a_silent_loss(tmp_path, no_tty, calls):
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    with patch.object(workflow_record, "RUNS_DIR", blocker / "runs"):
        with pytest.raises(OSError):
            run_workflow(_wf(calls))


# --- approve all ------------------------------------------------------------


def test_approve_all_passes_without_prompting(calls, no_tty):
    with patch("builtins.input", side_effect=AssertionError("no prompt expected")):
        run = run_workflow(_wf(calls), approve_all=True)

    assert run.status == "done"
    assert next(s for s in run.steps if s.id == "apply").approved_at


def test_approve_all_is_off_by_default(calls, no_tty):
    assert run_workflow(_wf(calls)).status == "awaiting_approval"


# --- resume -----------------------------------------------------------------


def test_resume_continues_from_the_pending_step_without_rerunning_done_steps(calls, no_tty):
    wf = _wf(calls)
    paused = run_workflow(wf)

    run = resume_workflow(wf, paused.run_id)

    assert run.run_id == paused.run_id
    assert run.status == "done"
    assert calls[0] == "prepare"
    assert calls.count("prepare") == 1  # not re-executed
    assert ("apply", {"plan": [1, 2]}) in calls  # sees the restored result
    assert calls[-1] == "notify"
    assert [s.id for s in run.steps] == ["prepare", "apply", "notify"]
    assert next(s for s in run.steps if s.id == "apply").approved_at


def test_resume_drops_persisted_results_once_the_run_is_done(calls, no_tty):
    wf = _wf(calls)
    paused = run_workflow(wf)
    resume_workflow(wf, paused.run_id)

    data = _saved(paused.run_id)
    assert data["status"] == "done"
    assert "results" not in data
    assert data["finished_at"]


def test_resume_pauses_again_at_a_later_approval_step(calls, no_tty):
    wf = Workflow(
        id="gated",
        title="G",
        steps=(
            Step("one", calls.step("one", 1), approval=True),
            Step("two", calls.step("two", 2), approval=True),
        ),
    )
    paused = run_workflow(wf)

    again = resume_workflow(wf, paused.run_id)

    assert again.status == "awaiting_approval"
    assert again.pending_step == "two"
    assert calls == ["one"]
    assert _saved(paused.run_id)["results"] == {"one": 1}


def test_resume_does_not_rerun_skipped_steps(calls, no_tty):
    wf = Workflow(
        id="gated",
        title="G",
        steps=(
            Step("maybe", calls.step("maybe"), skip_if=lambda ctx: True),
            Step("apply", calls.step("apply"), approval=True),
        ),
    )
    paused = run_workflow(wf)
    run = resume_workflow(wf, paused.run_id)

    assert calls == ["apply"]
    assert [s.status for s in run.steps] == ["skipped", "done"]


def test_resume_failure_is_recorded_and_raised(no_tty):
    def boom(ctx):
        raise RuntimeError("apply exploded")

    wf = Workflow(id="gated", title="G", steps=(Step("apply", boom, approval=True),))
    paused = run_workflow(wf)

    with pytest.raises(RuntimeError, match="apply exploded"):
        resume_workflow(wf, paused.run_id)

    assert _saved(paused.run_id)["status"] == "failed"


def test_resume_refuses_a_run_that_is_not_awaiting(calls, tty):
    with patch("builtins.input", return_value="y"):
        done = run_workflow(_wf(calls))

    with pytest.raises(WorkflowResumeError, match="not awaiting approval"):
        resume_workflow(_wf(calls), done.run_id)


def test_resume_refuses_an_unknown_run_id(calls):
    with pytest.raises(WorkflowResumeError, match="no run record"):
        resume_workflow(_wf(calls), "20260101-000000-abcdef")


@pytest.mark.parametrize("bad", ["../x", "a/b", "..", "x"])
def test_resume_rejects_a_run_id_that_is_not_a_run_id(calls, bad):
    with pytest.raises(WorkflowResumeError, match="invalid run id"):
        resume_workflow(_wf(calls), bad)


def test_resume_refuses_a_record_of_another_workflow(calls, no_tty):
    paused = run_workflow(_wf(calls, "gated"))
    other = Workflow(id="other", title="O", steps=(Step("apply", calls.step("x"), approval=True),))

    with pytest.raises(WorkflowResumeError, match="belongs to workflow"):
        resume_workflow(other, paused.run_id)


def test_resume_is_serialized_with_other_runs(calls, no_tty):
    wf = _wf(calls)
    paused = run_workflow(wf)

    from contextlib import contextmanager

    @contextmanager
    def busy(workflow_id):
        yield False

    with patch("src.workflow.runner.run_lock", busy):
        with pytest.raises(WorkflowResumeError, match="in progress"):
            resume_workflow(wf, paused.run_id)
    assert _saved(paused.run_id)["status"] == "awaiting_approval"


# --- model ------------------------------------------------------------------


def test_a_preamble_step_cannot_require_approval():
    with pytest.raises(ValueError, match="preamble"):
        Step("p", lambda ctx: None, preamble=True, approval=True)


def test_dry_run_never_prompts(calls, no_tty):
    with patch("builtins.input", side_effect=AssertionError("no prompt")):
        run = run_workflow(_wf(calls), dry_run=True)
    assert run.status == "dry_run"


# --- CLI --------------------------------------------------------------------


@pytest.fixture
def registered(calls):
    wf = _wf(calls)
    with (
        patch("src.workflow.registry.resolve", return_value=wf),
        patch("src.workflow.registry.discover", return_value={"gated": wf}),
    ):
        yield wf


def test_cli_run_reports_a_paused_run_and_how_to_resume(registered, no_tty, capsys):
    assert main(["run", "gated"]) == 0

    out = capsys.readouterr().out
    assert "awaiting approval" in out and "apply" in out
    assert "workflow.sh resume" in out


def test_cli_run_approve_all(registered, no_tty, capsys):
    assert main(["run", "gated", "--approve-all"]) == 0
    assert "done" in capsys.readouterr().out


def test_cli_resume_completes_the_run(registered, no_tty, capsys):
    main(["run", "gated"])
    (path,) = (workflow_record.RUNS_DIR / "gated").glob("*.json")

    assert main(["resume", path.stem]) == 0

    assert "done" in capsys.readouterr().out
    assert json.loads(path.read_text())["status"] == "done"


def test_cli_resume_unknown_run_id_fails_cleanly(registered, capsys):
    assert main(["resume", "20260101-000000-abcdef"]) == 1
    assert "no run record" in capsys.readouterr().err


def test_cli_resume_needs_a_run_id(capsys):
    with pytest.raises(SystemExit):
        main(["resume"])


def test_cli_rejection_exits_cleanly(registered, tty, capsys):
    with patch("builtins.input", return_value="n"):
        assert main(["run", "gated"]) == 0
    assert "rejected" in capsys.readouterr().out
