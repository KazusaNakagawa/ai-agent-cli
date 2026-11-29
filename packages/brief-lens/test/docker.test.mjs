import assert from "node:assert/strict"
import { existsSync, readFileSync } from "node:fs"
import { test } from "node:test"

// Guards for the Docker setup at the repository root (compose.yaml, Dockerfile).
// Not part of the published package, so skip when run outside a checkout.
const root = new URL("../../../", import.meta.url)
const composePath = new URL("compose.yaml", root)
const dockerfilePath = new URL("Dockerfile", root)
const skip = !existsSync(composePath) || !existsSync(dockerfilePath)

test("compose publishes ports to the host loopback only", { skip }, () => {
  const lines = readFileSync(composePath, "utf8").split("\n")
  const start = lines.findIndex((l) => /^\s+ports:\s*$/.test(l))
  assert.notEqual(start, -1, "compose.yaml must declare ports")
  const ports = []
  for (const line of lines.slice(start + 1)) {
    const m = line.match(/^\s+-\s+"?([^"\s]+)"?\s*$/)
    if (!m) break
    ports.push(m[1])
  }
  assert.ok(ports.length > 0)
  for (const p of ports) assert.match(p, /^127\.0\.0\.1:/, `${p} must bind 127.0.0.1`)
})

test("compose and Dockerfile do not carry an API key or a credentials file", { skip }, () => {
  for (const path of [composePath, dockerfilePath]) {
    const text = readFileSync(path, "utf8")
    // Mentions in comments are explanations; check only instruction lines.
    const code = text.split("\n").filter((l) => !l.trim().startsWith("#")).join("\n")
    assert.doesNotMatch(code, /ANTHROPIC_API_KEY/, `${path.pathname} must not pass the API key`)
    assert.doesNotMatch(code, /\.credentials\.json/, `${path.pathname} must not bake credentials`)
  }
})

test("the host login is never handed to the container", { skip }, () => {
  // A copied login logs the host out as soon as the container refreshes it (#636).
  const compose = readFileSync(composePath, "utf8")
  assert.doesNotMatch(compose, /claude-auth|type: bind/)
  assert.equal(existsSync(new URL("docker/sync-claude-auth.sh", root)), false)
})

test("the container runs as node with no capabilities at all", { skip }, () => {
  assert.match(readFileSync(dockerfilePath, "utf8"), /^USER node$/m)
  const compose = readFileSync(composePath, "utf8")
  assert.match(compose, /cap_drop:\s*\n\s+- ALL/)
  assert.doesNotMatch(compose, /cap_add/)
  assert.match(compose, /no-new-privileges:true/)
})

test("the entrypoint says how to log in when there is no login", { skip }, () => {
  const entrypoint = readFileSync(new URL("docker/entrypoint.sh", root), "utf8")
  assert.match(entrypoint, /docker compose exec brief-lens claude auth login/)
})

test("the image marks itself as a container for the Web UI badge", { skip }, () => {
  assert.match(readFileSync(dockerfilePath, "utf8"), /^(ENV|\s)[^#]*\bBRIEF_LENS_RUNTIME=docker\b/m)
})

const outputOverride = new URL("compose.output.yaml", root)

test("the output override mounts only /data/output and never creates the host folder", { skip }, () => {
  const text = readFileSync(outputOverride, "utf8")
  const targets = [...text.matchAll(/^ +target: (\S+)$/gm)].map((m) => m[1])
  // /data itself holds session-token, .env and the venv.
  assert.deepEqual(targets, ["/data/output"])
  assert.match(text, /^ +create_host_path: false$/m)
})
