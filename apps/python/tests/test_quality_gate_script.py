"""Tests for bin/quality-gate.sh — stage order, fail-fast and the failure line.

The script runs against a fake repo root (``QUALITY_GATE_ROOT``) whose venv
binaries, ``npm`` and ``uvx`` are stubs that log their argv, so no real
linter or test suite runs here.
"""
import os
import subprocess
from pathlib import Path

import pytest

GATE_SCRIPT = Path(__file__).parents[3] / "bin" / "quality-gate.sh"

STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$STUB_LOG"
if [ -n "$FAIL_ON" ]; then
  case "$(basename "$0") $*" in *"$FAIL_ON"*) exit 3;; esac
fi
exit 0
"""


def _stub(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(STUB, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "repo"
    _stub(root / "apps/python/.venv/bin/pytest")
    _stub(root / "apps/python/.venv/bin/python")
    (root / "apps/web/node_modules").mkdir(parents=True)
    _stub(tmp_path / "bin" / "npm")
    _stub(tmp_path / "bin" / "uvx")
    return root


def _run(root: Path, *args: str, fail_on: str = "", extra_env: dict | None = None):
    log = root.parent / "calls.log"
    env = {
        **os.environ,
        "QUALITY_GATE_ROOT": str(root),
        "PATH": f"{root.parent / 'bin'}:{os.environ['PATH']}",
        "STUB_LOG": str(log),
        "FAIL_ON": fail_on,
        **(extra_env or {}),
    }
    result = subprocess.run(
        ["/bin/bash", str(GATE_SCRIPT), *args], capture_output=True, text=True, env=env
    )
    calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return result, calls


FAST_CALLS = [
    "python -m src.escape_hatches",
    "uvx ruff",
    "npm run lint",
    "pytest",
    "npm run test",
]


def _assert_order(calls: list[str], expected: list[str]) -> None:
    assert len(calls) == len(expected), calls
    for call, prefix in zip(calls, expected):
        assert call.startswith(prefix), (call, prefix)


def test_fast_runs_the_fast_stages_in_order_and_passes(root):
    result, calls = _run(root, "fast")
    assert result.returncode == 0, result.stderr
    _assert_order(calls, FAST_CALLS)
    assert "PASSED (fast)" in result.stdout


def test_full_adds_build_and_isolated_e2e(root):
    result, calls = _run(root, "full")
    assert result.returncode == 0, result.stderr
    _assert_order(calls, [*FAST_CALLS, "npm run build", "npm run test:e2e:isolated"])
    assert "PASSED (full)" in result.stdout


def test_failure_stops_at_that_stage_with_one_fix_line(root):
    result, calls = _run(root, "full", fail_on="pytest -q")
    assert result.returncode == 1
    _assert_order(calls, FAST_CALLS[:4])  # vitest, build, e2e never run
    failure = [line for line in result.stderr.splitlines() if "FAILED" in line]
    assert len(failure) == 1
    assert "FAILED at pytest" in failure[0]
    assert "exit 3" in failure[0]
    assert "fix:" in failure[0]


def test_first_stage_failure_runs_nothing_else(root):
    result, calls = _run(root, "fast", fail_on="escape_hatches")
    assert result.returncode == 1
    assert len(calls) == 1
    assert "FAILED at escape-hatches" in result.stderr


def test_last_stage_failure_is_reported(root):
    result, calls = _run(root, "full", fail_on="test:e2e:isolated")
    assert result.returncode == 1
    assert len(calls) == len(FAST_CALLS) + 2
    assert "FAILED at e2e" in result.stderr


def test_base_branch_is_passed_to_the_escape_hatch_check(root):
    _, calls = _run(root, "fast", extra_env={"QUALITY_GATE_BASE": "origin/main"})
    assert "--base origin/main" in calls[0]


@pytest.mark.parametrize("args", [(), ("slow",), ("fast", "extra")])
def test_bad_arguments_print_usage_and_exit_2(root, args):
    result, calls = _run(root, *args)
    assert result.returncode == 2
    assert "usage:" in result.stderr
    assert calls == []


def test_missing_python_venv_fails_setup_with_install_hint(root):
    (root / "apps/python/.venv/bin/pytest").unlink()
    result, calls = _run(root, "fast")
    assert result.returncode == 1
    assert "FAILED at setup" in result.stderr
    assert "uv venv .venv" in result.stderr
    assert calls == []


def test_missing_web_dependencies_fail_setup_with_install_hint(root):
    (root / "apps/web/node_modules").rmdir()
    result, calls = _run(root, "fast")
    assert result.returncode == 1
    assert "npm ci" in result.stderr
    assert calls == []
