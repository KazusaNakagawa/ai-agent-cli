"""Tests for src.protected_paths — the gate-change label rule for the gate's own files."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.protected_paths import LABEL, protected_changes

PYTHON_DIR = Path(__file__).parents[1]


@pytest.mark.parametrize(
    "path",
    [
        "apps/web/e2e/workspace.spec.ts",
        "apps/web/e2e/paths.ts",
        "apps/web/playwright.config.ts",
        ".github/workflows/web.yml",
        ".github/actions/changed-paths/action.yml",
        "bin/quality-gate.sh",
        "apps/python/src/escape_hatches.py",
        "apps/python/src/protected_paths.py",
        "apps/python/tests/test_escape_hatches.py",
        "apps/python/tests/test_protected_paths.py",
        "apps/python/tests/test_quality_gate_script.py",
        "apps/python/tests/fixtures/briefscript/briefing_document.md",
        "scripts/tests/fixtures/cost_state.jsonl",
    ],
)
def test_gate_files_are_protected(path):
    assert protected_changes([path]) == [path]


@pytest.mark.parametrize(
    "path",
    [
        "apps/web/components/screens/ChatForm.tsx",
        "apps/web/tests/config-file-panel.test.tsx",
        "apps/python/src/escape_hatches_helper.py",
        "apps/python/tests/test_chat.py",
        "apps/python/tests/config/briefing.json",  # changes with every schema edit
        "bin/quality-gate.sh.bak",
        "docs/guides/testing.md",
        "README.md",
    ],
)
def test_ordinary_files_are_not_protected(path):
    assert protected_changes([path]) == []


def test_no_changes_means_nothing_protected():
    assert protected_changes([]) == []


# --- CLI against a real repo -----------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def _run_cli(repo: Path, labels: list[str], base: str = "dev"):
    return subprocess.run(
        [
            sys.executable, "-m", "src.protected_paths",
            "--repo", str(repo), "--base", base, "--labels-json", json.dumps(labels),
        ],
        capture_output=True,
        text=True,
        cwd=PYTHON_DIR,
    )


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "apps/web/e2e").mkdir(parents=True)
    (repo / "apps/web/e2e/a.spec.ts").write_text("test('a', () => {})\n", encoding="utf-8")
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    _git(repo, "init", "-q", "-b", "dev")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "feature")
    return repo


def _commit(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "change")


def test_cli_passes_when_no_protected_file_changed(repo):
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    _commit(repo)
    result = _run_cli(repo, [])
    assert result.returncode == 0, result.stdout + result.stderr


def test_cli_fails_without_label_and_names_the_files(repo):
    (repo / "apps/web/e2e/a.spec.ts").write_text("test('a2', () => {})\n", encoding="utf-8")
    _commit(repo)
    result = _run_cli(repo, ["enhancement"])
    assert result.returncode == 1
    assert "apps/web/e2e/a.spec.ts" in result.stdout
    assert LABEL in result.stdout


def test_cli_passes_with_label(repo):
    (repo / "apps/web/e2e/a.spec.ts").write_text("test('b', () => {})\n", encoding="utf-8")
    _commit(repo)
    result = _run_cli(repo, ["enhancement", LABEL])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "apps/web/e2e/a.spec.ts" in result.stdout


def test_cli_catches_a_file_moved_out_of_a_protected_path(repo):
    # A rename would otherwise list only the new, unprotected name.
    (repo / "elsewhere").mkdir()
    _git(repo, "mv", "apps/web/e2e/a.spec.ts", "elsewhere/a.spec.ts")
    _commit(repo)
    result = _run_cli(repo, [])
    assert result.returncode == 1
    assert "apps/web/e2e/a.spec.ts" in result.stdout


def test_cli_rejects_malformed_labels(repo):
    result = subprocess.run(
        [sys.executable, "-m", "src.protected_paths", "--repo", str(repo), "--base", "dev",
         "--labels-json", "not json"],
        capture_output=True, text=True, cwd=PYTHON_DIR,
    )
    assert result.returncode == 2


def test_cli_fails_with_fix_hint_when_base_is_unknown(repo):
    result = _run_cli(repo, [], base="no-such-branch")
    assert result.returncode == 2
    assert "no-such-branch" in result.stderr
