# Running brief-lens in Docker

Run the Web UI in a container. The container has its own Claude login: you sign in once
inside it, with the same paid Claude plan as on the host. No `ANTHROPIC_API_KEY` is
involved, and the host's login is neither read nor copied.

> **Status:** written for [#622](https://github.com/KazusaNakagawa/ai-agent-cli/issues/622).
> Checked on a macOS host with Rancher Desktop. Docker Desktop is still unproven — see
> [Verification status](#verification-status).

## Quick start

Requires Docker (Docker Desktop or Rancher Desktop on macOS).

```bash
docker compose up --build -d
docker compose exec brief-lens claude auth login   # once
```

The login command prints a URL. Open it in your browser, approve, and paste the code back
into the terminal (not anywhere else). Then open <http://localhost:3000>. Stop with
`docker compose down`; the login stays in a volume.

The first start installs the Python environment into the data volume and takes a few
minutes; later starts are quick.

Use another host port with `BRIEF_LENS_PORT=3100 docker compose up`.

**Upgrading from the version that copied the host login** (`docker/sync-claude-auth.sh`):
rebuild with `docker compose up --build -d`. On its first start the new container removes
the copied login from the volume (transcripts are kept), then log in as above. Delete the
exported file on the host yourself: `rm -r ~/.brief-lens-docker/claude-auth`.

## How Claude is reached

The Linux `claude` CLI pinned in the `Dockerfile` keeps its own OAuth login in
`/home/node/.claude`, in the `claude-state` volume. It renews its tokens there without
touching the host's login.

An earlier version copied the host's login into the container. That was dropped because a
token refresh in the container logged the host `claude` out
([#636](https://github.com/KazusaNakagawa/ai-agent-cli/issues/636)).

## Security posture

- The Web UI is published as `127.0.0.1:3000` only, so it is reachable from the host's
  loopback but not from the LAN. The API is not published; inside the container it
  stays on `127.0.0.1` and the Web UI proxies to it.
- Inside the container the Web UI binds `0.0.0.0` (the launcher's `--host`), because a
  published port cannot reach a process bound to the container's loopback. That is only
  safe together with the loopback-only publish above — don't change the `ports` entry to
  `"3000:3000"`. A test (`packages/brief-lens/test/docker.test.mjs`) fails if it does.
- The Web UI's own request guard (`apps/web/lib/request-guard.ts`) is called from the API
  routes (`app/api/**`) and rejects a request whose `Host` is not `localhost`, `127.0.0.1`
  or `[::1]`. The HTML shell of a page is still served, but every data call behind it gets a
  403. Open `http://localhost:3000`; a LAN address or `host.docker.internal` does not work
  even if the port were published more widely.
- The container runs as the unprivileged `node` user with every capability dropped and
  `no-new-privileges` set.
- No secret is baked into the image; `.dockerignore` keeps personal config, `.env`,
  `input/` and `output/` out of the build context.
- The login is stored in the `claude-state` volume (file mode 0600), readable by anyone who
  can control Docker on this machine. It grants more than model access: your claude.ai
  connectors are reachable with it. `docker compose down` keeps it; to remove it, run
  `docker compose down` and `docker volume rm brief-lens_claude-state` (this also deletes
  the container's Claude transcripts, which the Monitor screen reads).

## Data

| Volume | Mounted at | Holds |
|---|---|---|
| `brief-lens-data` | `/data` (`BRIEF_LENS_HOME`) | config, briefings, journal, uploads, venv, session token |
| `claude-state` | `/home/node/.claude` | the container's Claude login, config and transcripts |

Back up or inspect the data with `docker run --rm -v brief-lens_brief-lens-data:/data
alpine ls /data`. `docker compose down -v` deletes both volumes.

### Opening the output folder on the host

The Workspace screen picks folders through the browser, so it only sees host folders. To
browse and edit the container's briefings, journal and charts, add the
`compose.output.yaml` override, which mounts `/data/output` (and nothing else of `/data`)
from `~/brief-lens-output`, or from `BRIEF_LENS_OUTPUT_DIR`:

```bash
mkdir -p ~/brief-lens-output && chmod 700 ~/brief-lens-output
# Only if the container already has output you want to keep (it must be running):
docker compose cp brief-lens:/data/output/. ~/brief-lens-output/
docker compose -f compose.yaml -f compose.output.yaml up -d
```

Then press the folder button in Workspace and choose `~/brief-lens-output`.

- The mount hides what the data volume holds under `output/`; it is not deleted, and
  starting without the override shows it again. Copy first as above to carry it over.
- Pass both `-f` options each time, or `export COMPOSE_FILE=compose.yaml:compose.output.yaml`.
- Create the folder yourself first: compose stops rather than create it as root.
- Keep it 0700: it becomes `/data/output`, and the app warns on start when others can read it.
- **macOS:** checked with Rancher Desktop, where the container and your user can read and
  edit each other's files. A file created on the host may take a moment to appear in a
  directory listing inside the container. Docker Desktop is not checked.
- **Linux:** the app runs as uid 1000 and writes files as 0600, so this works as is only
  if your uid is 1000. Other uids are not supported.

### Discord / Notion credentials

There is no keyring in the container, so the Credentials screen saves values as plain text
in `/data/.env` (mode 0600) and says so. They apply without a restart. Values may use
letters, digits and `. _ : / + = -`. Enter the value alone: a pasted `NAME=value` line is
saved as is, and the entry then stays "Not synced to Notion".

To copy several from a file instead:

```bash
docker compose exec -T brief-lens sh -c 'umask 077; cat > /data/.env' < my.env
docker compose restart
```

This replaces the whole file. A `/data/.env` that an earlier version of this guide left
owned by root cannot be read by the app; give it back with
`docker run --rm -v brief-lens_brief-lens-data:/data alpine chown 1000:1000 /data/.env`.
`my.env` uses the variable names of [`.env.example`](../../.env.example).
Put only the services you want the container to post to in it.

## Parity with a macOS install

"Yes" means seen working on macOS with Rancher Desktop (2026-11-28 to 30).

| Item | Expected in the container | Verified |
|---|---|---|
| Briefing run (incl. WebSearch) | works with the container's login | yes (2026-12-07) |
| Q&A chat | works with the container's login | yes |
| Chat attachments | stored under `/data/input` | yes (image) |
| Journal | stored under `/data/output`; brainstorm works with the container's login | yes |
| Journal chat saving files (`trusted_write_dirs`) | directories under `/data` or `~/.claude` are ignored; any other directory is not on a volume | limitation: such files are lost when the container is recreated |
| Monitor | shows **only the container's own** usage: it reads `~/.claude/projects/` of the container, not the host's | limitation |
| Search past briefings | Ollama is not in the image, so the chat searches the briefing files itself with read-only file tools confined to the briefing directory (keyword search instead of embeddings) | yes (2026-12-06) |
| Briefing indexing, Obsidian vault context | not available: they need Ollama. Both only log a warning and are skipped | limitation |
| Credentials without a keyring | saved from the Credentials screen to `/data/.env` | yes |
| Journal sync to Notion | needs `NOTION_API_KEY` and `NOTION_DATABASE_ID_JOURNAL` | yes |
| Save to Notion from chat | needs `NOTION_API_KEY` and `NOTION_DATABASE_ID` | yes |
| Japanese text in charts | `fonts-noto-cjk` is installed | yes |
| Scheduled runs | not supported: `power.py` and the `caffeinate` wrappers are macOS only, and the scheduling wrappers (`bin/*.sh`, launchd) are not in the image | limitation |

## Verification status

Checked on macOS (arm64) with Rancher Desktop, with a real Claude login:

- `docker compose up --build` works as written and the Web UI opens from the host browser.
- The port is published on `127.0.0.1` only; the Mac's own LAN address is refused, and an
  API request with a foreign `Host` gets a 403.
- The app runs as uid 1000 with no capabilities.
- A login made inside the container with `claude auth login` answers calls, renews itself
  after a forced expiry, and leaves the host `claude` working (see below).
- Q&A and Journal chat, each with an image attachment, succeed with the container's own
  login.
- A full briefing run (generation, chart, Notion delivery) succeeds with the container's
  own login, and `ANTHROPIC_API_KEY` is absent from the container env (2026-12-07).

Checked earlier in a Linux sandbox with a Docker daemon (image built from this `Dockerfile` with
three substitutions, listed below; run with the capability set `compose.yaml` had at the time):

- The build stage (`npm ci` + `scripts/build.mjs`), the pinned `claude` CLI install, and the
  first-run Python environment (`uv` with `UV_PYTHON_PREFERENCE=only-system`) all work.
- The app comes up and the container reports `healthy`.
- The API listens on `127.0.0.1` only; the Web UI on `0.0.0.0` inside the container.
- The Web UI answers for `Host: localhost` and returns 403 for a LAN address and for
  `host.docker.internal`.

The `docker` workflow (`.github/workflows/docker.yml`) repeats the build and boot on every
relevant PR with the real `Dockerfile` and `compose.yaml` — including the `apt` and `uv`
layers — and checks the published port, that the runner's LAN address is refused, the host
guard, the unprivileged user, that a login survives recreating the container, Python 3.11-3.13, the `claude` CLI and the CJK
fonts. It never calls Claude; the real login was checked by hand on macOS (above).

Not covered by the manual sandbox run, because of the sandbox: `apt-get` (the network policy blocked
`deb.debian.org`) was replaced by copying Python 3.11 and its libraries from the official
`python` image, so the `python3` / `fonts-noto-cjk` install line is untested; `uv` came from the
host instead of `ghcr.io/astral-sh/uv` (blocked), so that pull is untested; and the container
used host networking, so the `127.0.0.1:3000:3000` publish was not exercised. The launcher's
`--host` option, the compose guards and the shell scripts are also covered by unit tests and
by running them against a throwaway `HOME`.

The `docker` workflow checks this on a Linux runner: the image builds as written (`apt`
packages and the `uv` image pull included), the Web UI answers on the published loopback
port, and the runner's LAN address is refused.

Still to prove:

1. Docker Desktop. It publishes ports through its own VM, so repeat the checks above there.
2. A look from another device on the LAN (`http://<host-ip>:3000` should be refused).

## Token refresh check

**Results (2026-11-29, macOS, Rancher Desktop).** With the copied host login, a forced
refresh in the container made the host `claude` require `/login`. With a login made inside
the container, the same forced refresh left the host answering normally, and the two held
different refresh tokens. Not yet seen: the host's own refresh afterwards.

To repeat it, with the container running and logged in:

1. `docker/verify-token-refresh.sh --yes`. It marks the container's login as expired,
   makes one small Claude call, and reports whether the token was refreshed and whether
   the refresh token changed. It prints no token.
2. On the host, run `claude` and send one message. Being asked to log in is a failure. A
   normal answer is not yet a pass: use it again after the host's own token has expired
   (several hours).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Not logged in` | Run `docker compose exec brief-lens claude auth login`. |
| The host `claude` asks for `/login` after using the container | The container still runs an earlier version that copies the host login. See "Upgrading" in [Quick start](#quick-start). |
| `port is already allocated` | Another process uses 3000: `BRIEF_LENS_PORT=3100 docker compose up`. |
| The log says `localhost:3000` although you set `BRIEF_LENS_PORT` | The log shows the port inside the container. Open the host port you set. |
| Container stays "starting" for minutes on first run | The Python environment is being installed into `/data`; follow `docker compose logs -f`. |
