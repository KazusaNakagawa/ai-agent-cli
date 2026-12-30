# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> Project overview and user-facing docs: [README.md](README.md) (日本語版: [README.ja.md](README.ja.md)) and [docs/](docs/).

## Layout

Python sources live under `apps/python/`. Root-level `bin/*.sh` scripts (e.g. `bin/workflow.sh`, `bin/chat.sh`) are thin wrappers that `exec` into `apps/python/bin/` for backward compatibility.

## Quick Commands

```bash
# From apps/python/
uv venv .venv                  # Create venv (first time only)
uv pip sync requirements.txt   # Install deps
.venv/bin/pytest -v            # Run tests
uvx ruff check .              # Lint (rules in pyproject.toml; CI: .github/workflows/lint.yml, also runs Semgrep)
uv pip compile requirements.in --universal --python-version 3.11 -o requirements.txt  # Recompile deps

# From repo root
bin/workflow.sh run daily   # Daily briefing, the weekly recap on its day, the chat archive, the input prune, then the model-rate check
bin/chat.sh                 # Launch chat session
bin/cleanup.sh              # List caches, builds and old intermediates; --apply deletes them
bin/quality-gate.sh fast    # Before calling a change done: escape-hatch check, Ruff, ESLint, pytest, Vitest (full adds next build + isolated e2e). Exit code is the verdict
```

## Key Implementation Notes

- **`apps/python/src/claude_runner.py`** is the single entry point for all claude CLI calls. Always use `run_claude()` — never call `subprocess.run(["claude", ...])` directly elsewhere.
- **Subprocess env handling for `ANTHROPIC_API_KEY` is mode-dependent.** `run_claude()` calls `build_env(auth_mode)` based on `state.read_state().auth_mode` (defaults to `"cli"`):
  - `cli`: the key is **stripped** so the claude CLI uses its OAuth session.
  - `api`: the key from `credentials.get_credential("ANTHROPIC_API_KEY")` (Keychain → `.env` fallback) is **injected** into the subprocess env.

  Route new subprocess calls to claude through `build_env(state.read_state().auth_mode)`. Never set `ANTHROPIC_API_KEY` directly in the subprocess env outside this helper.
- **`apps/python/requirements.txt` is auto-generated** — only edit `requirements.in`, then recompile. Always recompile with `--universal --python-version 3.11`: the supported range is 3.11–3.13 (`apps/python/pyproject.toml`), and a lock resolved for one interpreter drops the backports the older CI legs need.
- **`src.config.CONFIG` is lazy.** A module-level `__getattr__` calls `load_config()` on first attribute access — importing `src.config` does **not** read `briefing.json`. Tests that call `load_config()` directly must patch `src.config.CONFIG_PATH`.

## Config File Rules

| File | Purpose | Git |
|---|---|---|
| `apps/python/config/briefing.json` | Real batch execution config (personal data) | Ignored |
| `apps/python/config/briefing.json.example` | Schema documentation and template | Tracked |
| `apps/python/tests/config/briefing.json` | Fixture config for CI and local tests | Tracked |
| `apps/python/config/self_agent_profile.md` | self-agent's persistent persona profile (personal data) | Ignored |
| `apps/python/config/self_agent_profile.md.example` | Schema documentation and template | Tracked |
| `apps/python/config/holdings.json` | Portfolio positions for `bin/portfolio.sh` (personal data) | Ignored |
| `apps/python/config/holdings.json.example` | Schema documentation and template | Tracked |
| `apps/python/config/investment_policy.json` | Optional sell theses, FX levels and allocation limits read by the briefing and `bin/portfolio.sh` (personal data) | Ignored |
| `apps/python/config/investment_policy.json.example` | Schema documentation and template | Tracked |
| `apps/python/config/money_rules.json` | Categorization and transfer rules for `bin/money.sh` (personal data) | Ignored |
| `apps/python/config/money_rules.json.example` | Schema documentation and template | Tracked |

- `apps/python/config/briefing.json`, `holdings.json`, `investment_policy.json` and `money_rules.json` are **never committed**.
  Neither is anything under `input/` or `output/` — raw statements and generated reports stay local.
- **Expected modes:** personal files (`briefing.json`, `holdings.json`, `investment_policy.json`, `money_rules.json`, `self_agent_profile.md`, the loaded `.env`, generated reports, chat archives, uploads) are `0600`; `input/` and `output/` are `0700`. New files are written that way via `src/private_files.py` (`write_private_text`, `ensure_private_dir`). On startup (`bin/workflow.sh`, the web API) a group/world-accessible personal path logs a warning naming the path and mode, and is never changed silently — fix with `chmod 600 <file>` / `chmod 700 <dir>`.
- CI and local `pytest` always load `apps/python/tests/config/briefing.json` — `conftest.py` sets `BRIEFING_CONFIG_PATH` before any import of `src.config`. It also points `INVESTMENT_POLICY_PATH` at a path that never exists, so the real policy file is never read.
- When adding or changing config schema, update both `.example` and `tests/config/briefing.json`.

## UI Verification

- When fixing or changing a screen in `apps/web`, verify the behavior in a real browser via Playwright (`apps/web/e2e/`, or an ad hoc script run from `apps/web` with `node script.mjs` using `@playwright/test`'s `chromium`) instead of relying on code reading alone. Reproduce the reported issue first, then confirm the fix removes it.
- The user's dev server (`bin/serve.sh`: API 8000 + `next dev` 3000) usually runs from this checkout. Never run a second Next.js process against the same `apps/web/.next`: a build or second dev server overwrites it and every page returns 500. Use `NEXT_DIST_DIR=.next-<name>` (gitignored), then `git restore apps/web/next-env.d.ts apps/web/tsconfig.json`, which `next build` rewrites. Do not run `bin/quality-gate.sh full` while the dev server runs. Details: [AGENTS.md](AGENTS.md).
- Before a release, and for any change to a feature that uses an optional dependency (Ollama, OS keychain, Notion, macOS-only tools), run `docs/guides/e2e-checklist.md` in every environment it lists (clone, `npx`, Docker). A PR that adds a feature, screen or external dependency adds its row there, including what the user sees when the dependency is missing.

## Code Style

- **Code comments and docstrings must be written in English** (both Python and TypeScript), unified across the codebase. User-facing chat responses stay in Japanese, but in-code documentation is English only — do not mix languages within a file.
- **`README.md` and `README.ja.md` are a translation pair — edit both in the same commit.** `README.md` is the source of truth; the Japanese file mirrors its structure. Neither is generated, so nothing catches drift automatically. After changing either, confirm the heading count and table-row count still match:
  ```bash
  for f in README.md README.ja.md; do echo "$f: $(grep -c '^## ' $f) headings, $(grep -c '^| ' $f) table rows"; done
  ```

## Git Conventions

Branch naming: `feature/` `fix/` `refactor/` `docs/` `chore/`

Branch flow: `dev` is the working branch. Feature branches fork from `dev`, and PRs target `dev` as base. `main` is synced only via `dev` → `main` PRs.

Commit format ([Conventional Commits](https://www.conventionalcommits.org/)):
```
<type>: <short summary in English>
```

PR: title matches commit format (under 70 chars); body has bullet summary + test plan checklist.

Gate changes go in their own PR with the `gate-change` label: e2e specs, workflows, `bin/quality-gate.sh`, the escape-hatch/protected-path checkers and test fixtures (full list: `apps/python/src/protected_paths.py`). Without the label the `gate` check fails. Never loosen a test or check in the same PR as the change it judges.
