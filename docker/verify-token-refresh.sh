#!/bin/sh
# Manual check: does a token refresh inside the container break the host login?
# (#636). It forces a refresh by marking the container's copy as expired, so
# there is no need to wait for the real expiry.
#
#   docker/verify-token-refresh.sh --yes
#
# WARNING: with the current design this logs the host `claude` out.
# Needs the running container (docker compose up -d). Never prints a token.
# See docs/guides/docker.md, "Token refresh check".
set -eu

if [ "${1:-}" != "--yes" ]; then
  echo "This forces a token refresh in the container, which can log the host claude out." >&2
  echo "Be ready to run /login on the host, then run: $0 --yes" >&2
  exit 2
fi

cd "$(dirname "$0")/.."
CRED="${BRIEF_LENS_CRED_PATH:-/home/node/.claude/.credentials.json}"
EXPORT="${BRIEF_LENS_AUTH_DIR:-$HOME/.brief-lens-docker/claude-auth}/.credentials.json"

in_container() {
  docker compose exec -T -u node brief-lens "$@"
}

# Prints "<hash of the refresh token> <access token expiry in ms> <1 if unexpired>".
STATE_PY='
import hashlib, json, sys, time
o = json.load(open(sys.argv[1]))["claudeAiOauth"]
e = o.get("expiresAt", 0)
print(hashlib.sha256(o["refreshToken"].encode()).hexdigest(), e, int(e / 1000 > time.time()))
'

set_expiry() {
  in_container python3 -c '
import json, sys
p = sys.argv[1]
d = json.load(open(p))
d["claudeAiOauth"]["expiresAt"] = int(sys.argv[2])
json.dump(d, open(p, "w"))
' "$CRED" "$1"
}

before="$(in_container python3 -c "$STATE_PY" "$CRED")"
before_hash="${before%% *}"
before_expiry="$(echo "$before" | cut -d' ' -f2)"

# A login left in the volume by an earlier run is another token chain: refreshing
# it says nothing about the host and could make a broken design look fixed.
exported="$(python3 -c "$STATE_PY" "$EXPORT")" || {
  echo "verify-token-refresh: cannot read the host export; run docker/sync-claude-auth.sh first." >&2
  exit 1
}
if [ "${exported%% *}" != "$before_hash" ]; then
  echo "verify-token-refresh: the container's login is not the one in the host export." >&2
  echo "  Clean up and start again (see the guide, \"Token refresh check\")." >&2
  exit 1
fi

set_expiry 1000

# A call can refresh the token and then fail, so read the result either way.
call=0
in_container claude -p "Reply with OK" --model haiku </dev/null >&2 || call=$?
[ "$call" = 0 ] || echo "verify-token-refresh: the claude call failed in the container (exit $call)." >&2

after="$(in_container python3 -c "$STATE_PY" "$CRED")"
rotated=no
[ "${after%% *}" != "$before_hash" ] && rotated=yes

if [ "$rotated" = no ] && [ "${after##* }" != 1 ]; then
  # Left expired, the app's next call would refresh long after this check.
  set_expiry "$before_expiry"
  echo "refreshed: no"
  exit 1
fi
echo "refreshed: yes"
echo "refresh token rotated: $rotated"
echo
echo "Now check the host: run \`claude\` there and send one message."
echo "  Asks you to log in -> the container's refresh broke the host login (run /login)."
echo "  Answers normally    -> not proven yet: the host only uses its refresh token"
echo "                         when its own access token expires."
echo "Record the result, then clean up (see the guide)."
[ "$call" = 0 ] || exit 1
