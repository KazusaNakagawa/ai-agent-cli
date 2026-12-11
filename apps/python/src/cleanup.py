"""Remove regenerable files from a clone: caches, build output, old intermediates.

Lists what it would remove and deletes only with ``--apply``. Targets are an
explicit allowlist, so a new kind of file is kept until someone adds it here.
Every candidate must also hold only git-ignored files and reach no symlink, so a wrong rule cannot take source code or data outside the clone.

Never targeted: briefings, journal, money, config, input (``input-prune`` owns
that), virtualenvs, node_modules and the RAG index.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

CHART_KEEP_DAYS = 30
PARTIAL_KEEP_DAYS = 7
SDD_DIFF_KEEP_DAYS = 30

# Never descended into while looking for scattered caches.
_SKIP_DIRS = {".git", "node_modules", ".venv", ".next", ".next-pack"}
_CACHE_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache"}
_CACHE_FILES = {".DS_Store", ".coverage"}
_WEB_REPORTS = (
    "playwright-report", "test-results", "e2e/test-results", "e2e/.tmp-home", "tsconfig.tsbuildinfo",
)
_BUILD_DIRS = (".next", ".next-pack")
_CHART_RE = re.compile(r"price-comparison-(\d{8})\.png")
_PARTIAL_RE = re.compile(r".+_(\d{8})-\d{6}(?:-\d{6})?\.md")
# Processes that may be using the web build or e2e output. Anchored on the
# executable so a shell whose command line merely mentions these is not matched.
_BUSY_RE = re.compile(
    r"^(?:\S*/)?(?:next-server\b|node\s.*(?:\bnext (?:dev|start|build)\b|standalone/server\.js|\bplaywright\b))"
)


@dataclass(frozen=True)
class Candidate:
    group: str
    path: Path


def _caches(root: Path) -> Iterator[Path]:
    for base, dirs, files in os.walk(root):
        here = Path(base)
        yield from (here / d for d in dirs if d in _CACHE_DIRS)
        yield from (here / f for f in files if f in _CACHE_FILES)
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS | _CACHE_DIRS]


def _dated(directory: Path, pattern: re.Pattern[str], before: date) -> Iterator[Path]:
    """Files whose *name* carries a date earlier than ``before``."""
    for path in sorted(directory.glob("*")):
        match = pattern.fullmatch(path.name)
        if not match:
            continue
        try:
            day = datetime.strptime(match[1], "%Y%m%d").date()
        except ValueError:
            continue
        if day < before:
            yield path


def find_candidates(root: Path, today: date) -> list[Candidate]:
    web, output, sdd = root / "apps/web", root / "apps/python/output", root / ".superpowers/sdd"
    found = [Candidate("cache", p) for p in _caches(root)]
    found += [Candidate("web-report", web / name) for name in _WEB_REPORTS]
    found += [Candidate("web-build", web / name) for name in _BUILD_DIRS]
    found += [
        Candidate("old-chart", p)
        for p in _dated(output / "charts", _CHART_RE, today - timedelta(days=CHART_KEEP_DAYS))
    ]
    found += [
        Candidate("old-partial", p)
        for p in _dated(output / "partial", _PARTIAL_RE, today - timedelta(days=PARTIAL_KEEP_DAYS))
    ]
    cutoff = today - timedelta(days=SDD_DIFF_KEEP_DAYS)
    found += [
        Candidate("old-sdd-diff", p)
        for p in sorted(sdd.glob("review-*.diff"))
        if date.fromtimestamp(p.lstat().st_mtime) < cutoff
    ]
    return [c for c in found if os.path.lexists(c.path)]


def unsafe_reason(root: Path, path: Path) -> str | None:
    """Why ``path`` must not be deleted, or None when it is safe."""
    relative = path.relative_to(root)
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            return "symlink"
    # Lists tracked files and untracked files that are not ignored. Asking about
    # the contents rather than the directory also covers caches that ignore
    # themselves with an inner .gitignore (pytest, ruff).
    listed = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard",
         "--", f":(literal){relative}"],
        capture_output=True, text=True,
    )
    if listed.returncode != 0:
        return "git check failed"
    if listed.stdout:
        return "holds files git does not ignore"
    return None


def busy_processes() -> list[str] | None:
    """Commands that may be using the build, or None when that cannot be checked."""
    try:
        done = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return [line for line in done.stdout.splitlines() if _BUSY_RE.match(line)]


def _size(path: Path) -> int:
    if not path.is_dir():
        return path.lstat().st_size
    total = 0
    for base, _, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                continue
    return total


def _human(size: float) -> str:
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def run(root: Path, *, apply: bool, today: date) -> int:
    candidates = find_candidates(root, today)
    busy = busy_processes()
    if busy is None or busy:
        detail = "could not list processes" if busy is None else f"in use by: {busy[0][:80]}"
        print(f"skip web-build and web-report ({detail})")
        candidates = [c for c in candidates if c.group not in ("web-build", "web-report")]

    sizes: dict[str, list[int]] = {}
    failed = 0
    for candidate in candidates:
        shown = candidate.path.relative_to(root)
        reason = unsafe_reason(root, candidate.path)
        if reason:
            print(f"skip {shown} ({reason})")
            continue
        size = _size(candidate.path)
        if apply:
            try:
                if candidate.path.is_dir():
                    shutil.rmtree(candidate.path)
                else:
                    candidate.path.unlink()
            except OSError as exc:
                print(f"failed {shown}: {exc}", file=sys.stderr)
                failed += 1
                continue
        # Scattered caches are many and dull; the totals below cover them.
        if candidate.group != "cache":
            print(f"{'deleted' if apply else 'would delete'} [{candidate.group}] {shown} ({_human(size)})")
        sizes.setdefault(candidate.group, []).append(size)

    print()
    for group, values in sizes.items():
        print(f"{group:<14}{len(values):>5} item(s) {_human(sum(values)):>9}")
    total = sum(sum(v) for v in sizes.values())
    print(f"{'freed' if apply else 'reclaimable'}: {_human(total)}")
    if not apply and sizes:
        print("dry run: nothing was deleted. Re-run with --apply to delete.")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cleanup.sh", description="Remove caches, build output and old intermediate files."
    )
    parser.add_argument("--apply", action="store_true", help="delete (default: only list)")
    args = parser.parse_args(argv)
    return run(REPO_ROOT, apply=args.apply, today=date.today())


if __name__ == "__main__":
    sys.exit(main())
