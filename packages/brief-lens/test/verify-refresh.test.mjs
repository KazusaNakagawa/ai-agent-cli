import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { chmodSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { test } from "node:test"

// docker/verify-token-refresh.sh against a fake `docker` and `claude`: no
// container, no real login.
const script = new URL("../../../docker/verify-token-refresh.sh", import.meta.url).pathname
const checkout = existsSync(new URL("../../../compose.yaml", import.meta.url))
const skip = !checkout || spawnSync("python3", ["--version"]).status !== 0

const ACCESS = "SECRET-ACCESS"
const REFRESH = "SECRET-REFRESH"

// `claude` is what the fake does when called: "refresh", "refresh-then-fail",
// "nothing" or "fail". `exported` is the refresh token in the host export.
function run(args, claude = "refresh", exported = REFRESH) {
  const dir = mkdtempSync(join(tmpdir(), "verify-refresh-"))
  try {
    const cred = join(dir, "cred.json")
    const expiry = Date.now() + 3_600_000
    writeFileSync(cred, JSON.stringify({ claudeAiOauth: { accessToken: ACCESS, refreshToken: REFRESH, expiresAt: expiry } }))
    writeFileSync(join(dir, ".credentials.json"), JSON.stringify({ claudeAiOauth: { refreshToken: exported } }))
    const calls = join(dir, "calls")
    const bin = (name, body) => {
      writeFileSync(join(dir, name), `#!/bin/sh\n${body}\n`)
      chmodSync(join(dir, name), 0o755)
    }
    // Drop everything up to the service name, then run the rest locally.
    bin("docker", `echo "$*" >> "${calls}"\nwhile [ "$1" != brief-lens ]; do shift; done; shift\nexec "$@"`)
    const refresh = `python3 -c 'import json,time;p="${cred}";d=json.load(open(p));d["claudeAiOauth"].update(refreshToken="new",expiresAt=int(time.time()*1000)+3600000);json.dump(d,open(p,"w"))'\necho OK`
    const behaviours = { refresh, "refresh-then-fail": `${refresh}\necho "rate limited"\nexit 1`, fail: "exit 1", nothing: "echo OK" }
    bin("claude", behaviours[claude])
    const res = spawnSync("sh", [script, ...args], {
      env: { PATH: `${dir}:${process.env.PATH}`, BRIEF_LENS_CRED_PATH: cred, BRIEF_LENS_AUTH_DIR: dir },
      encoding: "utf8",
    })
    return {
      status: res.status,
      output: res.stdout + res.stderr,
      called: existsSync(calls),
      restored: JSON.parse(readFileSync(cred, "utf8")).claudeAiOauth.expiresAt === expiry,
    }
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

test("refuses to run without --yes and touches nothing", { skip }, () => {
  const r = run([])
  assert.notEqual(r.status, 0)
  assert.equal(r.called, false)
  assert.match(r.output, /log(s|ged)? .*out/i)
})

test("reports a refresh and a rotated refresh token without printing tokens", { skip }, () => {
  const r = run(["--yes"])
  assert.equal(r.status, 0, r.output)
  assert.match(r.output, /refreshed: yes/)
  assert.match(r.output, /refresh token rotated: yes/)
  assert.match(r.output, /\/login/)
  assert.ok(!r.output.includes(ACCESS) && !r.output.includes(REFRESH))
})

test("fails when the container did not refresh", { skip }, () => {
  const r = run(["--yes"], "nothing")
  assert.notEqual(r.status, 0)
  assert.match(r.output, /refreshed: no/)
  // Left expired, the app would refresh later, long after the check ended.
  assert.equal(r.restored, true)
})

test("fails when the claude call fails", { skip }, () => {
  const r = run(["--yes"], "fail")
  assert.notEqual(r.status, 0)
  assert.match(r.output, /claude call failed/)
  assert.equal(r.restored, true)
})

test("still reports the refresh when the call fails afterwards", { skip }, () => {
  const r = run(["--yes"], "refresh-then-fail")
  assert.notEqual(r.status, 0)
  assert.match(r.output, /claude call failed/)
  assert.match(r.output, /rate limited/)
  assert.match(r.output, /refreshed: yes/)
  assert.match(r.output, /\/login/)
  assert.equal(r.restored, false)
})

test("aborts when the container holds another login than the host export", { skip }, () => {
  const r = run(["--yes"], "refresh", "from-an-earlier-run")
  assert.notEqual(r.status, 0)
  assert.match(r.output, /not the one in the host export/)
  assert.doesNotMatch(r.output, /refreshed:/)
  assert.equal(r.restored, true)
})
