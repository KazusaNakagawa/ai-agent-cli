# E2E checklist

A manual pass over every feature in every way the app is installed. Automated
tests (`pytest`, `npm test`, `npm run test:e2e`) run against one environment with
external services stubbed out, so they cannot catch a feature that breaks only
where a dependency is missing — for example, "search past briefings" failing
with a raw HTTP 503 in Docker because Ollama is not in the image.

## When to run it

- Before a `dev` → `main` sync that ships a release (`brief-lens` on npm, the Docker image).
- When a change touches a feature that uses an optional dependency (table below):
  run that feature's rows in every environment.
- When adding a new environment or install method: add a column and run everything.

## How to use it

1. Copy the [run sheet](#run-sheet) into the release PR (or the PR making the change).
2. Tick a row only after doing it in a real browser or shell. Reading code or a
   passing unit test does not count.
3. A row marked **L** (documented limitation) is still checked: confirm the
   failure is the documented one and the user sees a message that says what is
   missing, not a stack trace or a bare status code.
4. If a row fails, file an issue and link it from the PR before merging.

## Environments

| Column | Install | How to start |
|---|---|---|
| **Clone** | macOS, this repository | `bin/serve.sh`; batch jobs via `bin/workflow.sh` |
| **npx** | macOS, `npx brief-lens` (data in `~/.brief-lens/`) | `npx brief-lens` — Web UI only, no `bin/*.sh` |
| **Docker** | `docker compose` on macOS or Linux (data in the `/data` volume) | [docker.md](docker.md) |

Marks: **✓** must work · **L** documented limitation (check the message) · **—** not offered there.

## Optional dependencies

Every feature that needs one of these must keep working, or fail with a clear
message, when it is missing. Run the "when missing" check with it absent.

| Dependency | Used by | Clone | npx | Docker | Required behavior when missing |
|---|---|---|---|---|---|
| Claude CLI login | every model call | ✓ | ✓ | ✓ (login inside the container) | Auth screen says "not logged in"; runs fail with that message |
| Ollama + `bge-m3` | Q&A "search past briefings", briefing indexing, Obsidian vault context, `bin/local_llm.sh` | ✓ if installed | ✓ if installed | L (not in the image) | Indexing and vault context log a warning and continue; "search past briefings" falls back to Claude reading the briefing files (#679) |
| OS keychain | Credentials screen | ✓ | ✓ | L (falls back to `/data/.env`) | Credentials are saved to `.env` from the screen |
| Notion API key + database ID | briefing page, Journal sync, "Save to Notion" | ✓ | ✓ | ✓ | Briefing still writes the local file; a warning says Notion was skipped |
| Discord bot token + channel | briefing notification | ✓ | ✓ | ✓ | Briefing completes; a warning says Discord was skipped |
| macOS `say` | speech audio (`speech.audio`) | ✓ | ✓ | L | Briefing completes without audio |
| `caffeinate`, launchd | scheduled runs, sleep guard | ✓ | — | L | — |
| Chrome / Edge | voice input in Q&A and Journal | ✓ | ✓ | ✓ | Other browsers do not show the mic button |
| Chrome / Edge (recognition + speech synthesis) | Q&A and Journal conversation mode (#717, #719) | ✓ | ✓ | ✓ | Without either API the conversation-mode button is not shown; a denied mic shows an error under the chat and turns the mode off |

## Run sheet

Copy from here into the PR. Fill the environment(s) checked and the date.

```markdown
### E2E checklist (docs/guides/e2e-checklist.md)
Environments: Clone / npx / Docker — checked on YYYY-MM-DD

**Start and auth**
- [ ] App starts and the Web UI opens from the host browser (Clone ✓ / npx ✓ / Docker ✓)
- [ ] Web UI is not reachable from the LAN address (all ✓)
- [ ] Auth screen shows the Claude login; logged out shows a clear message (all ✓)
- [ ] Switching auth mode to `api` with a key works; `cli` mode does not pass `ANTHROPIC_API_KEY` (all ✓)
- [ ] Credentials: save and delete one; storage shown matches the environment (Clone/npx keychain, Docker `.env`)
- [ ] A group/world-readable personal file logs a warning at startup (all ✓)

**Briefing**
- [ ] Run screen: a daily briefing completes and opens in the Briefing screen (all ✓)
- [ ] Briefing body has summary, stories, geopolitics, FX, holdings and sectors (all ✓)
- [ ] Briefing search and opening an older briefing work (all ✓)
- [ ] Notion page created when the key is set; skipped cleanly when not (all ✓)
- [ ] `bin/workflow.sh run daily` completes (Clone ✓ / npx — / Docker —)
- [ ] Discord notification posted when configured; skipped with a warning when not (all ✓)
- [ ] Speech audio produced when `speech.audio` is on (Clone/npx ✓ / Docker L)
- [ ] With `config/investment_policy.json`, the holdings section names a sell condition when today's news touches it and the FX block shows the policy level verdict; without the file the briefing is unchanged (all ✓)

**Language**
- [ ] Config → Appearance switches the whole UI between English and 日本語, and the choice survives a reload; a browser set to Japanese starts in Japanese (all ✓)

**Q&A chat**
- [ ] Question about today's briefing streams an answer (all ✓)
- [ ] Image attachment (paste, drop and picker) is answered (all ✓)
- [ ] "Search past briefings" ticked, asking about an older date: the answer cites that `briefing_YYYY-MM-DD.md`, with Ollama and without it (all ✓)
- [ ] Obsidian vault context used when configured; without Ollama the chat still answers (Clone/npx ✓ / Docker L)
- [ ] "Save to Notion" creates the page and the local copy (all ✓)
- [ ] Reload during an answer, then return: the answer resumes (all ✓)
- [ ] Voice input in Chrome/Edge (all ✓)
- [ ] Conversation mode in Chrome/Edge: a spoken question is sent, the answer is read aloud sentence by sentence, and speaking over it stops the audio and cancels the answer (all ✓, with headphones). The answer is short and spoken-style, and spoken turns are not auto-saved to Notion; the save button still works. A short pause mid-sentence does not split the question in two

**Journal**
- [ ] Create, edit, delete, restore from trash (all ✓)
- [ ] Brainstorm chat answers with recent entries as context (all ✓)
- [ ] Conversation mode in Chrome/Edge: a spoken brainstorm question is answered aloud and the turn is saved to the entry; speaking over it cancels the answer without refilling the box or saving the turn; no button while the journal is empty (all ✓, with headphones)
- [ ] Saving to `trusted_write_dirs` works (Clone/npx ✓ / Docker L: lost on recreate)
- [ ] Sync to Notion when configured (all ✓)

**Config and other screens**
- [ ] Config: edit and save `briefing.json`; first-run seed from the example (all ✓)
- [ ] Portfolio, Watch sectors, Geopolitical screens load and save (all ✓)
- [ ] Portfolio → Investment policy: create, edit and clear the policy; an invalid value names the field and leaves the file unchanged; the saved file is `0600`; with no file the screen shows an empty editor and nothing else changes (all ✓)
- [ ] Monitor shows usage for this environment's own `~/.claude` (Clone/npx ✓ / Docker L)
- [ ] Export downloads the zip (all ✓)
- [ ] Archive the chat history (all ✓)
- [ ] Japanese text renders in charts (all ✓)
- [ ] `bin/cleanup.sh` lists regenerable files and deletes nothing; `--apply` removes them, but keeps the web build and reports while the web server runs (Clone ✓ / npx — / Docker —)

**Failures found**
- (none) / #issue
```

## Keeping it current

- A PR that adds a feature, a screen or an external dependency adds its row here
  in the same PR, including the "when missing" behavior.
- When a limitation is fixed, change its **L** to **✓** here and in the
  [Docker parity table](docker.md#parity-with-a-macos-install).
