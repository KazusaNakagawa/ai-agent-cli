# Testing

## Quality gate

`bin/quality-gate.sh` runs every local check in one command and stops at the
first failure, printing one line: the stage, how it failed and how to fix it.
The exit code is the verdict (0 passed, 1 a stage failed, 2 bad usage).

```bash
bin/quality-gate.sh fast   # escape-hatch check, Ruff, ESLint, pytest, Vitest
bin/quality-gate.sh full   # fast + next build + npm run test:e2e:isolated
```

The escape-hatch check (`apps/python/src/escape_hatches.py`) reads only the
lines the branch adds since its merge-base with `origin/dev` (set
`QUALITY_GATE_BASE` for another base), including uncommitted and untracked
source files (`.py`, `.ts`, `.js` and their variants). It flags `@ts-ignore` / `@ts-nocheck` / `@ts-expect-error`,
`eslint-disable*` and `nosemgrep` without a `-- <reason>` after the marker,
any `.only(` on a test, a skipped test without a reason, and a non-zero
`retries:` in a Playwright config.

On every PR, `.github/workflows/gate.yml` runs the same escape-hatch check
against the PR's base, and `apps/python/src/protected_paths.py` fails the
`gate` check when the PR touches the gate itself without the `gate-change`
label. Protected: `apps/web/e2e/`, `apps/web/playwright.config.ts`,
`.github/workflows/`, `.github/actions/`, `bin/quality-gate.sh`, the two
checkers and their tests, `apps/python/tests/fixtures/` and
`scripts/tests/fixtures/`. Put such changes in their own PR and label it;
adding the label re-runs the check. `apps/python/tests/config/briefing.json`
is deliberately not protected: every config schema change updates it.

## Python (`apps/python`)

```bash
cd apps/python
.venv/bin/pytest -v                              # all tests
.venv/bin/pytest tests/test_claude_runner.py -v  # specific module
```

### Supported Python versions

The supported range is **3.11–3.13**, declared as `requires-python` in
`apps/python/pyproject.toml`. `.github/workflows/pytest.yml` runs the whole
suite once per version through a `strategy.matrix`, with `fail-fast: false` so
one failing version does not mask the others. The matrix legs report as
`pytest (3.11)`…`pytest (3.13)`; a separate `test` job aggregates them into the
single required status check that `dev` protects.

`tests/test_python_version_support.py` fails if the declared range, the CI
matrix and the versions named in `README.md` / `README.ja.md` ever disagree — so
widening or narrowing support means changing `requires-python` and the matrix
together, not just the prose.

To reproduce another leg locally:

```bash
uv venv --python 3.11 .venv-311
uv pip sync requirements.txt --python .venv-311/bin/python
.venv-311/bin/pytest -v
```

`conftest.py` sets `BRIEFING_CONFIG_PATH` to `apps/python/tests/config/briefing.json`
before any import of `src.config`, so tests never read the personal
`config/briefing.json`.

| Test file | Coverage |
|---|---|
| `test_claude_runner.py` | `run_claude()` — CLI discovery, timeout, error handling, env masking |
| `test_generator_briefing.py` | Context builders, parallel execution, degraded mode |
| `test_config.py` | `load_config()` validation (watch_sectors, tickers) |
| `test_notion.py` | Notion page creation, markdown→block conversion |
| `test_api_usage_monitor.py` | `/api/usage/monitor` — aggregation, date filters, response cache |

## Web (`apps/web`)

```bash
cd apps/web
npm test              # vitest run — component and store unit tests
npm run test:watch    # vitest in watch mode
npm run test:e2e      # playwright (e2e/) — boots its own FastAPI + Next.js
npm run lint          # eslint (flat config: eslint.config.mjs)
```

The Playwright config launches both servers itself with `HOME` pointed at a
throwaway tmp dir, so `~/.ai-agent` (state.json, session token) and the personal
`briefing.json` are never touched by an e2e run.

CI runs the same config, unchanged, in the `e2e` job of
`.github/workflows/web.yml` (Chromium only, `retries: 0`). The job always
starts so its `e2e` status is always reported, and runs the suite only when
`apps/web/`, `apps/python/web/`, `apps/python/src/` or
`apps/python/requirements.txt` changed. On failure the HTML report and traces
are uploaded as the `playwright-report` artifact (kept 14 days).

Per `CLAUDE.md`, screen changes are verified in a real browser via Playwright —
reproduce the reported issue first, then confirm the fix removes it.

## Manual E2E across environments

Automated tests run in one environment with external services stubbed. Before a
release, and for any change to a feature with an optional dependency (Ollama,
keychain, Notion, macOS-only tools), run [e2e-checklist.md](e2e-checklist.md)
in the clone, `npx` and Docker setups.

## Dependency management

```bash
# After adding a package to requirements.in
uv pip compile requirements.in --universal --python-version 3.11 -o requirements.txt
uv pip sync requirements.txt
```

`requirements.txt` is auto-generated — only edit `requirements.in`.

`--universal --python-version 3.11` resolves one lock file that is valid across
the whole supported range instead of only the interpreter that ran the compile.
Without it, the lock omits the backports the older legs need (`backports.tarfile`
for `keyring` on 3.11, `tomli`, `zipp`) and those CI legs fail on import.
