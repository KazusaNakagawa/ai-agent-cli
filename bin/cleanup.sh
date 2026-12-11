#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# No .env sourcing here: cleanup touches only local files and needs no credentials.
exec "$PROJECT_ROOT/apps/python/bin/cleanup.sh" "$@"
