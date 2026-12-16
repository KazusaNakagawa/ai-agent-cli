"""Tests for src.escape_hatches — the quality gate's check for disabled checks.

Pure parsing and rule matching are tested directly; one test drives the CLI
against a throwaway git repo so the merge-base and untracked-file handling
are exercised end to end.
"""
import subprocess
import sys
from pathlib import Path

import pytest

from src.escape_hatches import AddedLine, find_escape_hatches, parse_added_lines


PYTHON_DIR = Path(__file__).parents[1]


def _check(path: str, text: str):
    return find_escape_hatches([AddedLine(path, 1, text)])


# --- parse_added_lines -------------------------------------------------------


def test_parse_added_lines_reports_path_and_new_line_numbers():
    diff = (
        "diff --git a/app.ts b/app.ts\n"
        "--- a/app.ts\n"
        "+++ b/app.ts\n"
        "@@ -3,0 +4,2 @@ function f() {\n"
        "+const a = 1\n"
        "+const b = 2\n"
        "@@ -10 +12 @@\n"
        "-old\n"
        "+new\n"
    )
    assert parse_added_lines(diff) == [
        AddedLine("app.ts", 4, "const a = 1"),
        AddedLine("app.ts", 5, "const b = 2"),
        AddedLine("app.ts", 12, "new"),
    ]


def test_parse_added_lines_skips_deleted_files():
    diff = (
        "diff --git a/gone.ts b/gone.ts\n"
        "--- a/gone.ts\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-test.only('x', () => {})\n"
    )
    assert parse_added_lines(diff) == []


def test_parse_added_lines_of_empty_diff_is_empty():
    assert parse_added_lines("") == []


# --- suppression comments need a reason ---------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "// @ts-ignore",
        "// @ts-nocheck",
        "// @ts-expect-error",
        "// eslint-disable-next-line react-hooks/exhaustive-deps",
        "/* eslint-disable */",
        "x = f()  # nosemgrep: some.rule",
        "x = f()  # nosemgrep",
    ],
)
def test_suppression_without_reason_is_flagged(text):
    findings = _check("a.ts", text)
    assert len(findings) == 1
    assert "-- <reason>" in findings[0].fix


@pytest.mark.parametrize(
    "text",
    [
        "// @ts-expect-error -- upstream types miss the overload",
        "// eslint-disable-next-line @next/next/no-img-element -- local blob: URL",
        "x = f()  # nosemgrep: some.rule -- fixed https constant",
    ],
)
def test_suppression_with_reason_passes(text):
    assert _check("a.ts", text) == []


def test_empty_reason_after_marker_is_still_flagged():
    # Boundary: "--" with nothing after it is not a reason.
    assert len(_check("a.ts", "// eslint-disable-line --   ")) == 1


# --- focused and skipped tests -------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "test.only('runs alone', async () => {})",
        "it.only('x', () => {})",
        "describe.only('x', () => {})",
        "test.describe.only('x', () => {})",
        "test.only('x', () => {}) // -- debugging",
    ],
)
def test_focused_test_is_always_flagged(text):
    findings = _check("e2e/a.spec.ts", text)
    assert len(findings) == 1
    assert findings[0].rule == "focused-test"


@pytest.mark.parametrize(
    "text",
    [
        "test.skip('x', async () => {})",
        "it.skip('x', () => {})",
        "describe.skip('x', () => {})",
        "@pytest.mark.skip",
        "pytest.skip()",
    ],
)
def test_skip_without_reason_is_flagged(text):
    findings = _check("t.py", text)
    assert len(findings) == 1
    assert findings[0].rule == "skipped-test"


@pytest.mark.parametrize(
    "text",
    [
        '@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")',
        '@pytest.mark.skip(reason="flaky upstream")',
        "test.skip('x', async () => {}) // -- needs macOS keychain",
    ],
)
def test_skip_with_reason_passes(text):
    assert _check("t.py", text) == []


def test_ordinary_lines_pass():
    assert _check("a.py", "skip_count = only_once(retries)") == []


# --- Playwright retries ---------------------------------------------------------


def test_nonzero_playwright_retries_is_flagged():
    findings = _check("apps/web/playwright.config.ts", "  retries: 2,")
    assert [f.rule for f in findings] == ["playwright-retries"]


def test_zero_playwright_retries_passes():
    assert _check("apps/web/playwright.config.ts", "  retries: 0,") == []


def test_retries_outside_playwright_config_is_not_flagged():
    assert _check("apps/web/lib/fetch.ts", "  retries: 2,") == []


def test_playwright_retries_with_reason_passes():
    assert _check("apps/web/playwright.config.ts", "  retries: 1, // -- CI runner cold start") == []


# --- the checker does not flag itself ------------------------------------------


@pytest.mark.parametrize("path", ["docs/guides/testing.md", "README.md", "notes.txt"])
def test_non_code_files_are_not_checked(path):
    # Prose that explains a marker is not a suppression.
    assert _check(path, "It flags `@ts-ignore` and test.only( on a test") == []


@pytest.mark.parametrize("path", ["a.py", "a.ts", "a.tsx", "a.js", "a.jsx", "a.mjs", "a.cjs", "a.mts"])
def test_code_files_are_checked(path):
    assert len(_check(path, "// @ts-ignore")) == 1


def test_checker_sources_are_exempt():
    for path in ("apps/python/src/escape_hatches.py", "apps/python/tests/test_escape_hatches.py"):
        assert _check(path, "// @ts-ignore") == []


# --- CLI against a real repo -----------------------------------------------------


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _run_cli(repo: Path, *args: str):
    return subprocess.run(
        [sys.executable, "-m", "src.escape_hatches", "--repo", str(repo), *args],
        capture_output=True,
        text=True,
        cwd=PYTHON_DIR,
    )


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "dev")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    # A suppression already on the base must not be reported.
    (repo / "old.ts").write_text("// @ts-ignore\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "feature")
    return repo


def test_cli_passes_when_change_adds_no_escape_hatch(repo):
    (repo / "new.ts").write_text("export const a = 1\n", encoding="utf-8")
    result = _run_cli(repo, "--base", "dev")
    assert result.returncode == 0, result.stdout + result.stderr


def test_cli_reports_committed_uncommitted_and_untracked_lines(repo):
    (repo / "committed.ts").write_text("test.only('x', () => {})\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "c")
    (repo / "old.ts").write_text("// @ts-ignore\n// eslint-disable\n", encoding="utf-8")
    (repo / "untracked.py").write_text("ok = 1\n@pytest.mark.skip\n", encoding="utf-8")

    result = _run_cli(repo, "--base", "dev")

    assert result.returncode == 1
    assert "committed.ts:1:" in result.stdout
    assert "old.ts:2:" in result.stdout
    assert "old.ts:1:" not in result.stdout
    assert "untracked.py:2:" in result.stdout


def test_cli_fails_with_fix_hint_when_base_is_unknown(repo):
    result = _run_cli(repo, "--base", "no-such-branch")
    assert result.returncode == 2
    assert "no-such-branch" in result.stderr
