"""Require the gate-change label on a PR that touches the quality gate itself.

Part of the quality gate (#706). The files that decide whether a change is
done — e2e specs, workflows, the gate script and checkers, test fixtures — must
not be loosened in the same PR as the change they judge without anyone
noticing. A PR that touches them is a gate change, labelled as such and
reviewed on its own.

Usage (in CI):
``python -m src.protected_paths --base <sha> --labels-json '["gate-change"]'``.
Exit 0 when nothing protected changed or the label is present, 1 when a
protected file changed without it, 2 on bad input or when git cannot be read.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

LABEL = "gate-change"

PROTECTED = re.compile(
    r"^(?:"
    r"apps/web/e2e/"
    r"|apps/web/playwright\.config\.ts$"
    r"|\.github/(?:workflows|actions)/"
    r"|bin/quality-gate\.sh$"
    r"|apps/python/src/(?:escape_hatches|protected_paths)\.py$"
    r"|apps/python/tests/test_(?:escape_hatches|protected_paths|quality_gate_script)\.py$"
    r"|apps/python/tests/fixtures/"
    r"|scripts/tests/fixtures/"
    r")"
)


def protected_changes(paths: list[str]) -> list[str]:
    return [p for p in paths if PROTECTED.match(p)]


def changed_paths(repo: Path, base: str) -> list[str]:
    # --no-renames lists a move as delete + add, so moving a spec out of
    # apps/web/e2e/ still shows its protected old path.
    out = subprocess.run(
        ["git", "-C", str(repo), "diff", "--name-only", "--no-renames", f"{base}...HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="base commit or branch of the PR")
    parser.add_argument("--labels-json", required=True, help="the PR's label names as a JSON list")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="repository path (default: cwd)")
    args = parser.parse_args(argv)

    try:
        labels = json.loads(args.labels_json)
        if not isinstance(labels, list):
            raise ValueError("not a list")
    except ValueError as exc:
        print(f"protected-paths: --labels-json must be a JSON list of names ({exc})", file=sys.stderr)
        return 2

    try:
        touched = protected_changes(changed_paths(args.repo, args.base))
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip().splitlines()
        print(
            f"protected-paths: cannot diff against {args.base!r} ({detail[-1] if detail else exc})"
            " — fix: fetch with full history (fetch-depth: 0), or pass --base <commit>",
            file=sys.stderr,
        )
        return 2

    if not touched:
        print("protected-paths: no quality-gate file changed")
        return 0
    for path in touched:
        print(path)
    if LABEL in labels:
        print(f"protected-paths: {len(touched)} quality-gate file(s) changed; {LABEL} label present")
        return 0
    print(
        f"protected-paths: {len(touched)} quality-gate file(s) changed without the {LABEL} label"
        f" — fix: move these changes to their own PR and label it {LABEL}"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
