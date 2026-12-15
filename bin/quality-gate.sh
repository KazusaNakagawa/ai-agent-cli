#!/usr/bin/env bash
# One local entry point that says whether a change is done (#706).
#
#   bin/quality-gate.sh fast   escape-hatch check, Ruff, ESLint, pytest, Vitest
#   bin/quality-gate.sh full   fast + next build + the isolated Playwright e2e run
#
# Stages run in order and stop at the first failure, which is reported as one
# line: which stage, how it failed, and how to fix it. The exit code is the
# verdict — 0 passed, 1 a stage failed, 2 bad usage.
#
# Env: QUALITY_GATE_BASE   branch the escape-hatch check diffs against
#                          (default origin/dev)
#      QUALITY_GATE_ROOT   repository root (default: this script's repo; tests
#                          point it at a fake tree)
set -uo pipefail

ROOT="${QUALITY_GATE_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
PY_DIR="$ROOT/apps/python"
WEB_DIR="$ROOT/apps/web"
BASE="${QUALITY_GATE_BASE:-origin/dev}"
# Same version as .github/workflows/lint.yml, so local and CI agree.
RUFF="ruff@0.17.5"

usage() {
    echo "usage: bin/quality-gate.sh fast|full" >&2
    exit 2
}

[ $# -eq 1 ] || usage
MODE="$1"
case "$MODE" in fast | full) ;; *) usage ;; esac

fail() {
    echo "quality-gate: FAILED at $1 ($2) — fix: $3" >&2
    exit 1
}

# stage <name> <dir> <fix hint> <command...>
stage() {
    local name="$1" dir="$2" hint="$3"
    shift 3
    echo "==> $name: $*"
    (cd "$dir" && "$@")
    local status=$?
    [ "$status" -eq 0 ] || fail "$name" "\`$*\` exit $status" "$hint"
}

[ -x "$PY_DIR/.venv/bin/pytest" ] ||
    fail setup "no Python venv in apps/python" "cd apps/python && uv venv .venv && uv pip sync requirements.txt"
[ -d "$WEB_DIR/node_modules" ] ||
    fail setup "no node_modules in apps/web" "cd apps/web && npm ci"
command -v uvx >/dev/null 2>&1 || fail setup "uvx not on PATH" "install uv (https://docs.astral.sh/uv/)"
command -v npm >/dev/null 2>&1 || fail setup "npm not on PATH" "install Node.js 24"

stage escape-hatches "$PY_DIR" \
    'fix each line listed above as its hint says (most need "-- <reason>")' \
    env PYTHONPATH="$PY_DIR" .venv/bin/python -m src.escape_hatches --repo "$ROOT" --base "$BASE"
stage ruff "$PY_DIR" "fix the lines listed above (uvx $RUFF check --fix . handles the safe ones)" \
    uvx "$RUFF" check .
stage eslint "$WEB_DIR" "fix the lines listed above (cd apps/web && npm run lint)" \
    npm run lint
stage pytest "$PY_DIR" "fix the failing tests listed above (cd apps/python && .venv/bin/pytest -x)" \
    .venv/bin/pytest -q
stage vitest "$WEB_DIR" "fix the failing tests listed above (cd apps/web && npm run test)" \
    npm run test

if [ "$MODE" = full ]; then
    stage build "$WEB_DIR" "fix the type or build error above (cd apps/web && npm run build)" \
        npm run build
    stage e2e "$WEB_DIR" "open the report at the \"copy kept at\" path above (traces are in its e2e/test-results) and fix the failing spec" \
        npm run test:e2e:isolated
fi

echo "quality-gate: PASSED ($MODE)"
