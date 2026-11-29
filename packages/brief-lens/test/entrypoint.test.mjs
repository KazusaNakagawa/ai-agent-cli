import assert from "node:assert/strict"
import { spawnSync } from "node:child_process"
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { test } from "node:test"

// docker/entrypoint.sh against a throwaway HOME and a fake `node` launcher.
const script = new URL("../../../docker/entrypoint.sh", import.meta.url).pathname
const skip = process.platform === "win32" || !existsSync(script)

const SECRET = "SECRET-TOKEN"

function withHome(body) {
  const home = mkdtempSync(join(tmpdir(), "entrypoint-"))
  try {
    writeFileSync(join(home, "node"), "#!/bin/sh\necho launched\n")
    chmodSync(join(home, "node"), 0o755)
    const claude = join(home, ".claude")
    const start = () => {
      const res = spawnSync("sh", [script], {
        env: { PATH: `${home}:${process.env.PATH}`, HOME: home, BRIEF_LENS_HOME: join(home, "data") },
        encoding: "utf8",
      })
      assert.equal(res.status, 0, res.stderr)
      assert.match(res.stdout, /launched/)
      return res.stdout + res.stderr
    }
    body({ claude, login: join(claude, ".credentials.json"), start })
  } finally {
    rmSync(home, { recursive: true, force: true })
  }
}

test("a login left by the copying version is removed on the first start", { skip }, () => {
  withHome(({ claude, login, start }) => {
    mkdirSync(join(claude, "projects"), { recursive: true })
    writeFileSync(join(claude, "projects", "transcript"), "kept")
    writeFileSync(login, SECRET)
    const out = start()
    assert.equal(existsSync(login), false)
    assert.match(out, /removed a copied host login/)
    assert.match(out, /claude auth login/)
    assert.ok(!out.includes(SECRET))
    assert.equal(readFileSync(join(claude, "projects", "transcript"), "utf8"), "kept")
  })
})

test("a login made after the first start survives later starts", { skip }, () => {
  withHome(({ login, start }) => {
    assert.doesNotMatch(start(), /removed/)
    writeFileSync(login, SECRET)
    const out = start()
    assert.equal(readFileSync(login, "utf8"), SECRET)
    assert.doesNotMatch(out, /removed|not logged in/)
  })
})
