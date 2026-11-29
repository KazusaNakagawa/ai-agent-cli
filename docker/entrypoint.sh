#!/bin/sh
# Container entrypoint: prepare the Claude config dir, then start brief-lens.
# The container has its own Claude login, kept in the claude-state volume; the
# host's login is never copied in (see docs/guides/docker.md).
set -eu

CLAUDE_HOME="$HOME/.claude"

umask 077
mkdir -p "$CLAUDE_HOME"

# Without this the CLI may start its first-run wizard instead of answering.
if [ ! -e "$HOME/.claude.json" ]; then
  printf '{"hasCompletedOnboarding":true}\n' > "$HOME/.claude.json"
fi

# An earlier version copied the host's login into this volume; refreshing that copy
# logs the host out (#636). Without the marker, whatever login is here is such a
# copy: remove it once. Logins made after this start are left alone.
if [ ! -e "$CLAUDE_HOME/.own-login" ]; then
  if [ -e "$CLAUDE_HOME/.credentials.json" ]; then
    rm -f "$CLAUDE_HOME/.credentials.json"
    echo "brief-lens: removed a copied host login left by an earlier version (#636)." >&2
  fi
  : > "$CLAUDE_HOME/.own-login"
fi

if [ ! -s "$CLAUDE_HOME/.credentials.json" ]; then
  echo "brief-lens: not logged in to Claude yet. In another terminal, run:" >&2
  echo "  docker compose exec brief-lens claude auth login" >&2
fi

# The API stays on 127.0.0.1 inside the container; only the Web UI is exposed,
# and compose publishes that to the host's loopback.
exec node /opt/brief-lens/bin/brief-lens.mjs --host 0.0.0.0 --no-browser --home "$BRIEF_LENS_HOME" "$@"
