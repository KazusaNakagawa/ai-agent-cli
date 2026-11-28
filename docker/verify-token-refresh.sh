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

in_container() {
  docker compose exec -T -u node brief-lens "$@"
}

# Prints "<hash of the refresh token> <1 if the access token is unexpired>".
state() {
  in_container python3 -c '
import hashlib, json, sys, time
o = json.load(open(sys.argv[1]))["claudeAiOauth"]
print(hashlib.sha256(o["refreshToken"].encode()).hexdigest(), int(o["expiresAt"] / 1000 > time.time()))
' "$CRED"
}

before="$(state)"

in_container python3 -c '
import json, sys
p = sys.argv[1]
d = json.load(open(p))
d["claudeAiOauth"]["expiresAt"] = 1000
json.dump(d, open(p, "w"))
' "$CRED"

if ! in_container claude -p "Reply with OK" --model haiku </dev/null >/dev/null; then
  echo "verify-token-refresh: the claude call failed in the container." >&2
  exit 1
fi

after="$(state)"

rotated=no
[ "${before% *}" != "${after% *}" ] && rotated=yes
if [ "${after#* }" != 1 ]; then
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
