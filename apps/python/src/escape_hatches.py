"""Flag lines a change adds that switch a check off without saying why.

Part of the quality gate (``bin/quality-gate.sh``, #706). Only lines the
branch adds are inspected — committed since the merge-base with the base
branch, uncommitted, or in untracked files — so suppressions that already
exist on the base are not reported again. Only source files are read (see
``CODE_SUFFIXES``): prose that explains a marker is not a suppression.

Rules:

* ``@ts-ignore`` / ``@ts-nocheck`` / ``@ts-expect-error``, ``eslint-disable*``
  and ``nosemgrep`` need a reason after ``--`` on the same line.
* ``test.only`` / ``it.only`` / ``describe.only`` are always flagged: a
  focused test silently drops every other test from the run.
* ``test.skip`` / ``it.skip`` / ``describe.skip``, ``pytest.mark.skip(if)``
  and ``pytest.skip`` need ``reason=``, a message string (``pytest.skip``) or
  a ``-- <reason>`` comment.
* A non-zero ``retries:`` in a Playwright config needs a ``-- <reason>``
  comment: retries hide flaky tests.

Usage: ``python -m src.escape_hatches [--base origin/dev] [--repo PATH]``.
Exit 0 when clean, 1 when something is flagged, 2 when git cannot be read.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

# The checker and its tests spell out every marker on purpose.
EXEMPT_PATHS = frozenset(
    {
        "apps/python/src/escape_hatches.py",
        "apps/python/tests/test_escape_hatches.py",
    }
)
CODE_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"})

_REASON = re.compile(r"--\s*[^\s*/]")
_SUPPRESSION = re.compile(r"@ts-(?:ignore|nocheck|expect-error)\b|eslint-disable|\bnosemgrep\b")
_FOCUSED = re.compile(r"\b(?:test|it|describe)(?:\.describe)?\.only\s*\(")
_SKIPPED = re.compile(
    r"\b(?:test|it|describe)(?:\.describe)?\.skip\s*\(|\bpytest\.mark\.skip(?:if)?\b|\bpytest\.skip\s*\("
)
_SKIP_REASON = re.compile(r"\breason\s*=|\bpytest\.skip\(\s*[\"']\s*[^\"'\s]")
_RETRIES = re.compile(r"\bretries\s*:\s*[1-9]")
_PLAYWRIGHT_CONFIG = re.compile(r"^playwright\.config\.[cm]?[jt]s$")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass(frozen=True)
class AddedLine:
    path: str
    lineno: int
    text: str


@dataclass(frozen=True)
class Finding:
    line: AddedLine
    rule: str
    fix: str

    def render(self) -> str:
        return f"{self.line.path}:{self.line.lineno}: {self.rule}: {self.line.text.strip()} — {self.fix}"


def _has_reason(text: str, start: int) -> bool:
    return bool(_REASON.search(text, start))


def _check_line(line: AddedLine) -> Finding | None:
    text = line.text
    if _FOCUSED.search(text):
        return Finding(line, "focused-test", "remove .only before committing")
    if m := _SKIPPED.search(text):
        if not (_SKIP_REASON.search(text) or _has_reason(text, m.end())):
            return Finding(line, "skipped-test", 'give a reason (reason="..." or "-- <reason>")')
    if m := _SUPPRESSION.search(text):
        if not _has_reason(text, m.end()):
            return Finding(line, "suppression", 'add "-- <reason>" after the marker')
    if _PLAYWRIGHT_CONFIG.match(PurePosixPath(line.path).name) and (m := _RETRIES.search(text)):
        if not _has_reason(text, m.end()):
            return Finding(line, "playwright-retries", 'keep retries: 0, or add "-- <reason>"')
    return None


def find_escape_hatches(lines: list[AddedLine]) -> list[Finding]:
    findings = []
    for line in lines:
        if line.path in EXEMPT_PATHS or PurePosixPath(line.path).suffix not in CODE_SUFFIXES:
            continue
        if finding := _check_line(line):
            findings.append(finding)
    return findings


def parse_added_lines(diff: str) -> list[AddedLine]:
    """Return the added lines of a ``git diff -U0`` with new-file line numbers."""
    added: list[AddedLine] = []
    path: str | None = None
    lineno = 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:]
            path = target[2:] if target.startswith("b/") else None
        elif raw.startswith("@@"):
            m = _HUNK.match(raw)
            lineno = int(m.group(1)) if m else 0
        elif raw.startswith("+") and path is not None:
            added.append(AddedLine(path, lineno, raw[1:]))
            lineno += 1
    return added


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def collect_added_lines(repo: Path, base: str) -> list[AddedLine]:
    merge_base = _git(repo, "merge-base", base, "HEAD").strip()
    # Working tree against the merge-base: committed and uncommitted changes.
    diff = _git(repo, "diff", "-U0", "--no-color", "--no-ext-diff", merge_base)
    added = parse_added_lines(diff)
    for rel in _git(repo, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if not rel:
            continue
        try:
            text = (repo / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue  # binary or unreadable: nothing to check
        added.extend(AddedLine(rel, i, t) for i, t in enumerate(text.splitlines(), start=1))
    return added


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="origin/dev", help="branch to diff against (default: origin/dev)")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="repository path (default: cwd)")
    args = parser.parse_args(argv)

    try:
        lines = collect_added_lines(args.repo, args.base)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip().splitlines()
        print(
            f"escape-hatches: cannot diff against {args.base!r} ({detail[-1] if detail else exc})"
            f" — fix: git fetch origin, or pass --base <branch>",
            file=sys.stderr,
        )
        return 2

    findings = find_escape_hatches(lines)
    for finding in findings:
        print(finding.render())
    if findings:
        print(f"escape-hatches: {len(findings)} line(s) switch a check off without a reason")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
