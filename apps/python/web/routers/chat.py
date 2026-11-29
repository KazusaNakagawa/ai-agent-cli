"""POST /api/chat + GET /api/chat/{job_id}/stream — job-backed Q&A.

The endpoint kicks off the same ``claude`` CLI invocation that
``bin/chat.py`` uses (via the shared ``src.chat_session.build_cmd`` helper)
and streams its stdout line-by-line as Server-Sent Events. As of #123
the streaming is split from the kickoff so a chat answer survives a tab
switch or page reload (Epic #126):

- ``POST /api/chat`` creates a ``ChatJob`` in ``src.chat_job_store``,
  schedules the subprocess on FastAPI's ``BackgroundTasks``, and returns
  ``202 {job_id, status}`` — mirrors ``POST /api/run``.
- The background runner spawns ``claude``, appends each stdout line as
  an SSE-encoded event into the job's bounded replay buffer, then marks
  the job ``done`` / ``failed``.
- ``GET /api/chat/{job_id}/stream`` opens an SSE response that first
  replays every buffered event (so a reconnecting client doesn't miss
  the start of the answer) and then tails new events until the job's
  status is terminal.
- ``DELETE /api/chat/{job_id}`` terminates the subprocess if it's still
  running. The cancel path is idempotent and quiet on already-finished
  jobs.

The subprocess intentionally does **not** die on client SSE disconnect —
a new GET against the same ``job_id`` simply re-attaches and replays.
After completion the job is GC'd from the in-memory store on a grace
timer (default ~120s) so we don't accumulate dead buffers.

Stale-session handling: if a saved session id can no longer be resumed
(claude exits with the sentinel ``"No conversation found"``) the stale
``.sessions/<date>`` file is deleted and a ``stale_session`` SSE event
is appended to the job's buffer. The frontend re-issues the POST, which
creates a fresh session because the file is gone. We do NOT retry
in-stream because once any stdout has been emitted there is no clean
way to "rewind" the SSE stream.

``ANTHROPIC_API_KEY`` propagation follows ``state.read_state().auth_mode``
via ``claude_runner.build_env`` — same toggle used by ``run_claude``.

Stderr is drained in a background thread to avoid a pipe-buffer deadlock
(if stderr ever exceeded the OS pipe buffer ~64KB without being read,
claude would block writing and stdout streaming would stall).

POST /api/chat/notion-import: delegates to the local ``/notion-import``
skill via the ``claude`` CLI (subprocess + ``--output-format stream-json``),
so the skill definition under ``.claude/skills/notion-import/SKILL.md``
remains the single source of truth — no duplicate Python implementation.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src import paths
from src import chat_job_store
from src import config
from src import credentials as cred_mod
from src import journal_store
from src import state as state_mod
from src.chat_session import build_cmd, build_journal_cmd
from src.claude_runner import build_env
from src.claude_stream import StreamState, consume_stream_line
from src.local_llm.briefing_index import retrieve_briefing_context
from src.local_llm.clients import EmbedModelMismatch, OllamaUnavailable
from src.local_llm.config import load_config as load_local_llm_config
from src.local_llm.obsidian_index import retrieve_obsidian_context
from src.local_llm.retriever import build_context_text
from src.logger import get_logger
from src.usage_logger import log_usage
from web.auth import require_bearer

logger = get_logger(__name__)
# apps/python/web/routers/chat.py → repo root is parents[3] (chat.py → routers → web → python → apps → repo).
REPO_ROOT = Path(__file__).resolve().parents[4]
IMAGES_ROOT = paths.INPUT_DIR / "images"
NOTION_URL_RE = re.compile(r"https://www\.notion\.so/[A-Za-z0-9\-]+")
NOTION_IMPORT_TIMEOUT_SEC = 120
# Allow-list of model aliases the user can pick from the UI. Anything else
# is rejected at the schema level so a malicious payload can't make us spawn
# a claude subprocess pinned to an unintended model.
ChatNotionImportModel = Literal["sonnet", "opus", "haiku"]

BRIEFING_DIR = paths.OUTPUT_DIR / "briefing"
SESSIONS_DIR = BRIEFING_DIR / ".sessions"

# Drop a completed chat job from the store this many seconds after its
# subprocess exits. The buffer keeps replay working for a short reconnect
# window; longer than this and we'd accumulate dead buffers in memory.
CHAT_JOB_GC_GRACE_SEC = 120.0
# How long ``_tail_events`` sleeps between polls when waiting for new
# events on a running job. Small enough to feel live, large enough not
# to spin a CPU per attached client.
_TAIL_POLL_INTERVAL_SEC = 0.05

# --output-format stream-json lets us capture the per-call ``usage`` record
# (token counts + cost) that plain-text output discards, so chat/journal turns
# can be surfaced in the usage dashboard. ``--verbose`` is required by the CLI
# for stream-json under ``-p``; ``--include-partial-messages`` preserves the
# incremental (line-by-line) streaming the SSE client already expects.
CHAT_STREAM_FLAGS = [
    "--output-format", "stream-json",
    "--verbose",
    "--include-partial-messages",
]

router = APIRouter(dependencies=[Depends(require_bearer)])


def _validate_image_path(image_path: str | None) -> Path | None:
    """Return resolved Path if image_path is inside IMAGES_ROOT, else raise 400."""
    if image_path is None:
        return None
    resolved = Path(image_path).resolve()
    if not str(resolved).startswith(str(IMAGES_ROOT) + os.sep):
        raise HTTPException(status_code=400, detail="Invalid image path")
    # is_file() (not exists()) so a directory path inside IMAGES_ROOT yields a
    # clean 400 instead of an IsADirectoryError 500 at read_bytes() time.
    if not resolved.is_file():
        raise HTTPException(status_code=400, detail="Image file not found")
    return resolved


# Reading a base64 image requires the stream-json *input* format. The default
# "text" input treats piped stdin as a plain prompt string, so the JSON (and
# the image) is never parsed — claude just sees gibberish. Pairs with the
# stream-json output already in CHAT_STREAM_FLAGS.
IMAGE_INPUT_FLAGS = ["--input-format", "stream-json"]


def chat_tool_flags(trusted_write_dirs: list[str] | None = None) -> list[str]:
    """Limit what a headless chat turn can do (#639).

    A chat reads briefings and web results, so it must not inherit whatever the
    operator's Claude settings pre-approve: `--tools` removes every other
    built-in tool (the shell included), `--strict-mcp-config` loads no MCP server
    or account connector, and skills are off. Journal chat with trusted write
    directories (#414) also gets the file tools; its own flags set the mode.
    """
    tools = "WebSearch,Read,Write,Edit" if trusted_write_dirs else "WebSearch"
    flags = [
        "--tools", tools,
        "--allowedTools", "WebSearch",
        "--strict-mcp-config",
        "--disable-slash-commands",
    ]
    if not trusted_write_dirs:
        flags += ["--permission-mode", "default"]
    return flags

# Images one message may carry. Each upload is capped at 5 MB, so this also
# bounds the base64 payload piped into the CLI.
MAX_IMAGES_PER_MESSAGE = 5

_IMAGE_MEDIA_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
}


def _resolve_image_paths(image_paths: list[str], image_path: str | None) -> list[Path]:
    """Validate every attached image. ``image_path`` is the single-image field
    older clients still send; it is appended after ``image_paths``."""
    raw = [*image_paths, *([image_path] if image_path else [])]
    if len(raw) > MAX_IMAGES_PER_MESSAGE:
        raise HTTPException(
            status_code=400,
            detail=f"At most {MAX_IMAGES_PER_MESSAGE} images per message",
        )
    return [path for path in map(_validate_image_path, raw) if path is not None]


def _build_image_message(img_paths: list[Path], question: str) -> str:
    """Build a stream-json input envelope carrying base64 images + the question.

    The claude CLI's stream-json input expects newline-delimited
    ``{"type":"user","message":{...}}`` objects whose ``content`` uses the
    Messages API block format. One image block per attachment, in order, then
    the question. The trailing newline terminates the record.
    """
    blocks: list[dict] = []
    for img_path in img_paths:
        b64 = base64.b64encode(img_path.read_bytes()).decode()
        ext = img_path.suffix.lstrip(".").lower()
        media = _IMAGE_MEDIA_TYPES.get(ext, "image/png")
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}})
    blocks.append({"type": "text", "text": question})
    return json.dumps({
        "type": "user",
        "message": {"role": "user", "content": blocks},
    }) + "\n"


class ChatBody(BaseModel):
    # Pinned to YYYY-MM-DD so user input can't path-traverse into
    # SESSIONS_DIR (e.g. "../foo").
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    question: str = Field(min_length=1)
    image_path: str | None = None
    image_paths: list[str] = Field(default_factory=list, max_length=MAX_IMAGES_PER_MESSAGE)
    # Opt-in cross-date RAG (#395): searches past briefings via the
    # local-LLM chromadb index and injects matches into the new session's
    # system prompt alongside today's briefing. Off by default so existing
    # clients pay no retrieval cost and see unchanged behavior.
    search_history: bool = False


class ChatPostResponse(BaseModel):
    job_id: str
    status: str


def _journal_workdir() -> Path:
    """Read-only working directory for Journal chat turns (#639).

    ``acceptEdits`` auto-approves writes in the working directory, which would
    otherwise be the app source the server runs. This one is outside the app and
    not writable, so a turn can neither plant settings in it nor "save" a file
    there that nobody would find. It is reused, never recreated: running turns
    keep their cwd, and the CLI keys saved sessions on the path.
    """
    workdir = paths.STATE_DIR / "journal-chat"
    workdir.mkdir(parents=True, exist_ok=True)
    workdir.chmod(0o500)
    return workdir


def _safe_trusted_dirs(dirs: list[str]) -> list[str]:
    """Drop trusted write directories that overlap the app or its secrets (#639).

    Overlap counts both ways: inside a protected directory, or containing one.
    """
    home = Path.home()
    protected = [
        p.resolve()
        for p in (
            paths.APP_ROOT,
            paths.APP_ROOT.parents[1],  # the checkout, or the installed package
            paths.DATA_HOME,
            paths.STATE_DIR,
            home / ".ai-agent",
            home / ".claude",
        )
    ]
    safe = []
    for index, raw in enumerate(dirs):
        path = Path(raw)
        target = path.resolve()
        if path.is_absolute() and not any(
            target.is_relative_to(p) or p.is_relative_to(target) for p in protected
        ):
            safe.append(raw)
        else:
            # The position, not the value: config contents are kept out of logs.
            logger.warning("journal chat: ignoring unsafe trusted_write_dirs entry #%d", index + 1)
    return safe


def _journal_settings_flags(trusted_write_dirs: list[str]) -> list[str]:
    """Which Claude settings a Journal chat turn loads (#639, #644).

    Without trusted directories only web search exists, so the user settings are
    safe to load. With the file tools, an `allow` rule there (such as `Read`)
    would reach outside those directories, so no settings are loaded at all and
    only the chosen model is carried over.
    """
    if not trusted_write_dirs:
        return ["--setting-sources", "user"]
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    try:
        settings = json.loads((Path(config_dir) / "settings.json").read_text(encoding="utf-8"))
        model = settings.get("model")
    except (OSError, ValueError, AttributeError):
        model = None
    flags = ["--setting-sources", ""]
    if isinstance(model, str) and model:
        flags += ["--model", model]
    return flags


def _sse_event(content: str, event: str | None = None) -> bytes:
    """Build a well-formed SSE event from possibly multi-line content.

    Per the SSE spec, multi-line content needs one ``data:`` prefix per
    line; an empty trailing line terminates the event."""
    out: list[str] = []
    if event:
        out.append(f"event: {event}")
    for line in content.splitlines() or [""]:
        out.append(f"data: {line}")
    return ("\n".join(out) + "\n\n").encode("utf-8")



def _run_chat_job(
    job_id: str,
    cmd: list[str],
    session_file: Path,
    env: dict[str, str],
    label: str,
    image_message: str | None = None,
    cwd: Path | None = None,
) -> None:
    """Background task: drive the claude subprocess to completion and
    append each stdout line into the job's replay buffer.

    Always advances the job through running → done / failed regardless of
    exception path. A grace-timer GC is scheduled at the end so memory
    doesn't grow per-request.
    """
    chat_job_store.mark_running(job_id)
    try:
        stdin_mode = subprocess.PIPE if image_message else subprocess.DEVNULL
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=stdin_mode,
            env=env,
            cwd=cwd,
        )
        if image_message:
            if proc.stdin is not None:
                proc.stdin.write(image_message.encode())
                proc.stdin.close()
        chat_job_store.attach_process(job_id, proc)

        # Drain stderr concurrently — without this, a large stderr write would
        # fill the OS pipe buffer, block claude, and stall the stdout iteration.
        stderr_chunks: list[bytes] = []

        def _drain_stderr() -> None:
            assert proc.stderr is not None
            for chunk in iter(lambda: proc.stderr.read(4096), b""):
                stderr_chunks.append(chunk)

        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()

        state = StreamState()
        try:
            assert proc.stdout is not None
            for line_bytes in proc.stdout:
                line = line_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    continue
                for text_line in consume_stream_line(line, state):
                    chat_job_store.append_event(job_id, _sse_event(text_line))
        finally:
            proc.wait()
            stderr_thread.join(timeout=2)
            chat_job_store.detach_process(job_id)

        # Flush the final partial line (a text block with no trailing newline).
        if state.text_buf:
            chat_job_store.append_event(job_id, _sse_event(state.text_buf))
        # Record token usage for this turn (best-effort; must never fail the job).
        if state.usage is not None:
            try:
                log_usage(
                    label=label,
                    usage=state.usage,
                    cost_usd=state.cost_usd,
                    duration_ms=state.duration_ms,
                )
            except Exception:  # noqa: BLE001
                logger.warning("failed to record usage log [%s]", label, exc_info=True)

        if proc.returncode != 0:
            stderr = b"".join(stderr_chunks).decode("utf-8", errors="replace")
            is_resume = "--resume" in cmd
            if is_resume and "No conversation found" in stderr:
                # Stale saved session: drop the file so the next POST creates a
                # fresh one, and tell the client to retry. The job itself is
                # still considered "done" (not "failed") because the user-facing
                # remediation is a quiet retry, not an error to surface.
                session_file.unlink(missing_ok=True)
                chat_job_store.append_event(
                    job_id,
                    _sse_event(
                        "saved session expired; retry the request",
                        event="stale_session",
                    ),
                )
                chat_job_store.mark_done(job_id)
            else:
                chat_job_store.append_event(
                    job_id, _sse_event(stderr.strip(), event="error")
                )
                chat_job_store.mark_failed(
                    job_id, stderr.strip() or "chat subprocess failed"
                )
        else:
            chat_job_store.mark_done(job_id)
    except Exception as exc:
        # Catch-all so a Popen / OSError / etc. before we reach the normal
        # done/failed branches can't leave the job stuck in ``running``.
        logger.exception("chat job %s crashed before normal completion", job_id)
        chat_job_store.append_event(job_id, _sse_event(str(exc), event="error"))
        chat_job_store.mark_failed(job_id, str(exc) or exc.__class__.__name__)
    finally:
        _schedule_gc(job_id, CHAT_JOB_GC_GRACE_SEC)


def _schedule_gc(job_id: str, delay_sec: float) -> None:
    """Schedule the job's removal from the in-memory store after the grace
    period. Daemon timer so it doesn't block uvicorn shutdown."""
    timer = threading.Timer(delay_sec, lambda: chat_job_store.remove_job(job_id))
    timer.daemon = True
    timer.start()


def _tail_events(job_id: str) -> Iterator[bytes]:
    """Yield SSE events from a chat job: first replay every buffered event,
    then poll for new ones until the job reaches a terminal status. Each
    event is tagged with a monotonic seq id (see ``chat_job_store``), so a
    re-attaching client doesn't see duplicates even if the buffer was
    partially drained between attaches in the same connection.
    """
    last_seq = 0
    while True:
        new_events, status = chat_job_store.snapshot_events_since(job_id, last_seq)

        if status is None:
            # GC'd while we were tailing — emit a terminal hint so the
            # client closes cleanly rather than seeing a connection drop.
            yield _sse_event("job no longer available", event="error")
            return

        for seq, event_bytes in new_events:
            yield event_bytes
            last_seq = seq

        if status in ("done", "failed"):
            return

        time.sleep(_TAIL_POLL_INTERVAL_SEC)


@router.post("/chat", status_code=202, response_model=ChatPostResponse)
def post_chat(body: ChatBody, background_tasks: BackgroundTasks) -> ChatPostResponse:
    """Create a chat job and schedule the subprocess. Returns immediately
    with the ``job_id`` so the client can open a GET stream against it."""
    briefing_file = BRIEFING_DIR / f"briefing_{body.date}.md"
    session_file = SESSIONS_DIR / body.date

    if not briefing_file.exists():
        raise HTTPException(status_code=404, detail=f"no briefing for {body.date}")

    history_context: str | None = None
    if body.search_history:
        try:
            chunks = retrieve_briefing_context(load_local_llm_config(), body.question)
        except (OllamaUnavailable, EmbedModelMismatch) as exc:
            raise HTTPException(
                status_code=503,
                detail=f"cross-date briefing search unavailable: {exc}",
            ) from exc
        if chunks:
            history_context = build_context_text(chunks)

    vault_context: str | None = None
    obsidian = config.get_obsidian_config()
    if obsidian:
        # Soft degrade by design: vault RAG is an enhancement, so any failure
        # (Ollama down, collection not built yet) logs and continues without
        # vault context — unlike search_history's explicit 503 contract.
        try:
            vault_chunks = retrieve_obsidian_context(
                load_local_llm_config(),
                body.question,
                vault_path=Path(obsidian.vault_path).expanduser(),
                exclude_dirs=obsidian.exclude_dirs,
            )
            if vault_chunks:
                vault_context = build_context_text(vault_chunks)
        except Exception:
            logger.warning(
                "obsidian vault retrieval failed — continuing without vault context",
                exc_info=True,
            )

    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    img_paths = _resolve_image_paths(body.image_paths, body.image_path)
    image_message: str | None = None
    if img_paths:
        image_message = _build_image_message(img_paths, body.question)
        cmd = [*build_cmd(body.date, briefing_file, session_file, history_context, vault_context), "-p", *IMAGE_INPUT_FLAGS, *CHAT_STREAM_FLAGS, *chat_tool_flags()]
    else:
        cmd = [*build_cmd(body.date, briefing_file, session_file, history_context, vault_context), "-p", body.question, *CHAT_STREAM_FLAGS, *chat_tool_flags()]
    env = build_env(auth_mode=state_mod.read_state().auth_mode)

    job = chat_job_store.create_job()
    background_tasks.add_task(_run_chat_job, job.job_id, cmd, session_file, env, "chat", image_message)
    return ChatPostResponse(job_id=job.job_id, status=job.status)


# Upper bound on the assembled journal context. Caps the size of the
# --append-system-prompt payload (and the token cost) for users with many or
# very long entries. Newest entries are kept; older ones are dropped once the
# budget is exhausted.
JOURNAL_CONTEXT_MAX_CHARS = 40_000


class JournalChatBody(BaseModel):
    question: str = Field(min_length=1)
    # How many most-recent journal days to load as brainstorm context.
    days: int = Field(default=7, ge=1, le=31)
    image_path: str | None = None
    image_paths: list[str] = Field(default_factory=list, max_length=MAX_IMAGES_PER_MESSAGE)


def _gather_journal_context(days: int, max_chars: int | None = None) -> str:
    """Concatenate journal entries from the newest ``days`` dates into a blob.

    Selection is day-based: all entries whose date falls in the most recent
    ``days`` distinct dates are included (a single date may hold several
    per-entry files). Entries are appended newest-first and the blob is capped
    at ``max_chars`` (defaults to the module-level ``JOURNAL_CONTEXT_MAX_CHARS``)
    so a long history can't blow up the prompt; entries past the budget are
    dropped. The whole blob is wrapped as untrusted input by ``build_journal_cmd``.
    """
    if max_chars is None:
        max_chars = JOURNAL_CONTEXT_MAX_CHARS
    # Walk entries newest-first, keeping every entry that belongs to one of the
    # newest ``days`` distinct dates so multiple entries per day are preserved.
    seen_dates: set[str] = set()
    sections: list[str] = []
    total = 0
    for entry_id, _ in journal_store.list_files():
        date = journal_store.date_of(entry_id)
        if date not in seen_dates:
            if len(seen_dates) >= days:
                break
            seen_dates.add(date)
        content = journal_store.read_entry(entry_id)
        if not content:
            continue
        section = content.strip()
        # +2 accounts for the "\n\n" join separator between sections.
        if sections and total + len(section) + 2 > max_chars:
            break
        sections.append(section)
        total += len(section) + 2
    return "\n\n".join(sections)


@router.post("/journal/chat", status_code=202, response_model=ChatPostResponse)
def post_journal_chat(
    body: JournalChatBody, background_tasks: BackgroundTasks
) -> ChatPostResponse:
    """Start a journaling brainstorm chat seeded with recent journal entries.

    Reuses the chat job/stream machinery: the returned ``job_id`` is streamed
    via ``GET /api/chat/{job_id}/stream`` and cancelled via ``DELETE``.
    """
    context = _gather_journal_context(body.days)
    if not context:
        raise HTTPException(status_code=404, detail="no journal entries to brainstorm over")

    today = journal_store.today()
    sessions_dir = journal_store.JOURNAL_DIR / ".sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    session_file = sessions_dir / today

    trusted_write_dirs = _safe_trusted_dirs(config.get_journal_chat_trusted_write_dirs())
    img_paths = _resolve_image_paths(body.image_paths, body.image_path)
    image_message: str | None = None
    if img_paths:
        image_message = _build_image_message(img_paths, body.question)
        cmd = [*build_journal_cmd(today, context, session_file, trusted_write_dirs), "-p", *IMAGE_INPUT_FLAGS, *CHAT_STREAM_FLAGS, *chat_tool_flags(trusted_write_dirs)]
    else:
        cmd = [*build_journal_cmd(today, context, session_file, trusted_write_dirs), "-p", body.question, *CHAT_STREAM_FLAGS, *chat_tool_flags(trusted_write_dirs)]
    env = build_env(auth_mode=state_mod.read_state().auth_mode)

    job = chat_job_store.create_job()
    cmd += _journal_settings_flags(trusted_write_dirs)
    background_tasks.add_task(
        _run_chat_job, job.job_id, cmd, session_file, env, "journal", image_message, _journal_workdir()
    )
    return ChatPostResponse(job_id=job.job_id, status=job.status)


@router.get("/chat/{job_id}/stream")
def get_chat_stream(job_id: str) -> StreamingResponse:
    """Open an SSE stream against a chat job. Replays the full buffer then
    tails until terminal status. 404 if the job doesn't exist (already
    GC'd or never created)."""
    job = chat_job_store.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"chat job not found: {job_id}")
    return StreamingResponse(
        _tail_events(job_id),
        media_type="text/event-stream",
    )


@router.delete("/chat/{job_id}", status_code=204)
def delete_chat(job_id: str) -> None:
    """Cancel an in-flight chat job by terminating its subprocess.

    Idempotent: a 204 comes back even if the job has already finished or
    been GC'd, so the frontend doesn't need to special-case races.
    """
    job = chat_job_store.get_job(job_id)
    if job is None:
        return
    proc = job.process
    if proc is None or proc.poll() is not None:
        # Already exited or was never attached — nothing to terminate.
        return
    try:
        proc.terminate()
    except Exception as exc:
        # If terminate() blew up, the runner's proc.wait() can hang and the
        # job would otherwise stay ``running`` forever — explicitly fail it
        # so the GET stream can close and the GC timer eventually clears it.
        logger.exception("failed to terminate chat subprocess (job_id=%s)", job_id)
        chat_job_store.mark_failed(job_id, f"terminate failed: {exc}")


class ChatNotionImportBody(BaseModel):
    # Same path-traversal guard as ChatBody; the date scopes the briefing page.
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    model: ChatNotionImportModel = "sonnet"


# The /notion-import run feeds untrusted Q&A text (answers can quote web pages)
# to `claude -p`, so it must not bypass permissions. `--tools` cuts the
# built-in tools down to what the skill declares — `--allowedTools` alone only
# adds approvals, and the operator's settings may already allow `Bash(*)` — and
# only the skill's three Notion MCP tools are pre-approved.
NOTION_IMPORT_BUILTIN_TOOLS = ("Write", "Read")
NOTION_UPDATE_TOOL = "mcp__claude_ai_Notion__notion-update-page"
NOTION_IMPORT_MCP_TOOLS = (
    "mcp__claude_ai_Notion__notion-search",
    "mcp__claude_ai_Notion__notion-create-pages",
    "mcp__claude_ai_Notion__notion-update-page",
)


class ChatNotionImportResponse(BaseModel):
    url: str
    summary: str = ""
    # Per-target outcome for the local markdown mirror. The Notion outcome is
    # carried by the HTTP status, so these three fields let the UI report both
    # destinations from a single response. `local_path` is repo-relative.
    local_path: str | None = None
    local_saved: bool = False
    local_error: str | None = None


def _build_skill_prompt(body: ChatNotionImportBody) -> str:
    """Compose the prompt we pass to ``claude -p`` so it runs the skill.

    The skill reads the *preceding assistant answer* as its source of truth,
    so we surface the Q&A inline in the prompt and explicitly call out the
    slash command + the briefing-page hint the skill expects.
    """
    slug = f"chat-{body.date}"
    return (
        f"システムプロンプトの notion-import の手順に従い（topic-slug は `{slug}`、"
        f"今日の日付は {datetime.now():%Y-%m-%d}）、以下の Q&A を Notion の "
        f"「マーケットブリーフィング — {body.date}」ページ末尾に追記してください。\n"
        "対象ページが見つからない場合は SKILL の手順どおり処理を停止し、その旨を簡潔に報告してください。\n\n"
        "## Question\n"
        f"{body.question}\n\n"
        "## Answer\n"
        f"{body.answer}\n"
    )


def _extract_final_text(stream_json_stdout: str) -> str:
    """Pick the final assistant text out of a ``--output-format stream-json`` blob.

    The CLI emits one JSON object per line. The terminal record is
    ``{"type":"result", "subtype":"success"|..., "result":"<text>"}``;
    its ``result`` field is exactly what an interactive ``claude -p`` would
    have printed, which is also where the skill surfaces the final Notion URL.
    """
    final = ""
    for line in stream_json_stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("type") == "result":
            final = obj.get("result", "") or ""
    return final


def _page_was_updated(stream_json_stdout: str) -> bool:
    """True when a Notion page update actually succeeded in the run.

    The final text is not evidence: a run that stopped without writing still
    names pages by URL.
    """
    updates: set[str] = set()
    for line in stream_json_stdout.splitlines():
        try:
            obj = json.loads(line)
            content = obj["message"]["content"]
        except (ValueError, KeyError, TypeError):
            continue
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") == NOTION_UPDATE_TOOL:
                updates.add(block.get("id"))
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in updates:
                if not block.get("is_error"):
                    return True
    return False


def _append_to_local_briefing(date: str, question: str, answer: str) -> Path:
    """Append the Q&A to the local daily briefing markdown file.

    Mirrors the `## 追記:` block the /notion-import skill writes to the Notion
    page, so the local `briefing_<date>.md` stays in sync with Notion. The
    file is created (with its parent dir) if it does not exist yet, so a Q&A
    is never silently dropped for a date with no briefing run.

    ``date`` is already constrained to ``^\\d{4}-\\d{2}-\\d{2}$`` by
    ``ChatNotionImportBody``, so it cannot path-traverse out of BRIEFING_DIR.
    """
    target = BRIEFING_DIR / f"briefing_{date}.md"
    block = (
        f"\n\n---\n\n"
        f"## 追記: QA チャット ({date})\n\n"
        f"**Q:** {question}\n\n"
        f"{answer}\n"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(block)
    return target


def _save_local_briefing(body: ChatNotionImportBody) -> tuple[Path | None, str | None]:
    """Run the local markdown append, returning ``(path, error_message)``.

    The local mirror is the operator-owned artifact and must not depend on the
    Notion round trip, so a filesystem failure is captured and reported rather
    than raised — the caller still gets to attempt (or report) the Notion save.
    """
    try:
        path = _append_to_local_briefing(body.date, body.question, body.answer)
    except OSError as exc:
        logger.warning("failed to append Q&A to local briefing for %s: %s", body.date, exc)
        return None, str(exc)
    logger.info("appended Q&A to local briefing %s", path)
    return path, None


def _display_path(path: Path) -> str:
    """Render a local artifact path for the client without leaking server layout.

    Paths inside the repo become repo-relative; anything else degrades to the
    bare filename. Either form is enough for the operator to find the file,
    while keeping the absolute filesystem layout out of API payloads — the same
    reason ``/briefing/files`` identifies its artifacts by name only.
    """
    for root in (REPO_ROOT, paths.DATA_HOME):
        try:
            return str(path.relative_to(root))
        except ValueError:
            continue
    return path.name


def _skill_workdir() -> Path:
    """Working directory for the ``/notion-import`` skill subprocess.

    The skill writes ``output/<slug>_<date>.md`` relative to its cwd. In the
    clone layout that is the repo root; with a relocated data home
    (``BRIEF_LENS_HOME``) it must be the data home, or the file would land
    inside the installed package instead of ``paths.OUTPUT_DIR``.
    """
    if paths.DATA_HOME != paths.APP_ROOT:
        return paths.DATA_HOME
    return REPO_ROOT


def _notion_import_skill() -> str | None:
    """The user's /notion-import instructions, without the frontmatter.

    Passed as system prompt text because the run loads no settings (#641), which
    also means the CLI does not discover user skills.
    """
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    try:
        text = (Path(config_dir) / "skills" / "notion-import" / "SKILL.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.DOTALL).strip() or None


def _collect_skill_output(workdir: Path) -> None:
    """Move the markdown the run wrote under ``output/`` to its usual place.

    Only regular ``.md`` files: the run's directory is the one place it could
    write, and nothing else from it is trusted.
    """
    produced = [p for p in (workdir / "output").glob("*.md") if p.is_file() and not p.is_symlink()]
    if not produced:
        return
    target = _skill_workdir() / "output"
    try:
        target.mkdir(parents=True, exist_ok=True)
        for path in produced:
            shutil.move(path, target / path.name)
    except OSError:
        logger.warning("failed to keep the notion-import markdown output", exc_info=True)


def _with_local_note(detail: str, local_path: Path | None, local_error: str | None) -> str:
    """Append the local-mirror outcome to a Notion-failure ``detail`` string.

    Notion failures are surfaced as HTTP errors, whose only payload is
    ``detail``. Folding the local outcome in keeps the operator from assuming
    the Q&A was lost when it is in fact already on disk.
    """
    if local_path is not None:
        return f"{detail} The Q&A was still saved locally to {_display_path(local_path)}."
    # `_save_local_briefing` always pairs a missing path with a reason, but an
    # OSError can stringify to "", so never render a bare/empty tail.
    return f"{detail} The local briefing save also failed: {local_error or 'unknown error'}."


@router.post("/chat/notion-import", response_model=ChatNotionImportResponse)
def post_chat_notion_import(body: ChatNotionImportBody) -> ChatNotionImportResponse:
    """Delegate the save to the local `/notion-import` skill via the CLI.

    Status map (the status reflects the *Notion* outcome only):
      400 — NOTION_API_KEY / NOTION_DATABASE_ID not configured
      404 — skill ran but reported no briefing page for the date
      502 — claude CLI failed (non-zero exit, missing binary, timeout, or no URL surfaced)

    The local markdown append runs first and unconditionally, so every save
    lands in ``briefing_<date>.md`` even when Notion is unreachable or not
    configured. The skill itself owns the Notion page lookup + append logic;
    this endpoint only orchestrates the subprocess and surfaces whatever the
    skill reports back.
    """
    # The local mirror is written before anything can raise. `briefing_<date>.md`
    # is the single canonical local target: the skill also drops a per-topic
    # `output/<slug>_<date>.md`, but that file is only produced when the skill
    # run succeeds, which is exactly the case this endpoint cannot rely on.
    local_path, local_error = _save_local_briefing(body)

    # AC: short-circuit with a descriptive message so the UI can tell the
    # operator exactly which credential to set, rather than letting the
    # subprocess fail opaquely deep inside the MCP call.
    api_key = cred_mod.get_credential("NOTION_API_KEY")
    database_id = cred_mod.get_credential("NOTION_DATABASE_ID")
    missing = [
        name
        for name, value in (
            ("NOTION_API_KEY", api_key),
            ("NOTION_DATABASE_ID", database_id),
        )
        if not value
    ]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=_with_local_note(
                f"Notion credentials not configured: {', '.join(missing)}.",
                local_path,
                local_error,
            ),
        )

    claude_path = shutil.which("claude")
    if claude_path is None:
        raise HTTPException(
            status_code=502,
            detail=_with_local_note(
                "claude CLI not found on PATH — install Claude Code to enable Notion save.",
                local_path,
                local_error,
            ),
        )

    skill = _notion_import_skill()
    if skill is None:
        raise HTTPException(
            status_code=502,
            detail=_with_local_note(
                "The /notion-import skill is not installed (~/.claude/skills/notion-import/SKILL.md).",
                local_path,
                local_error,
            ),
        )

    cmd = [
        claude_path,
        "-p",
        _build_skill_prompt(body),
        "--append-system-prompt", skill,
        "--permission-mode", "acceptEdits",
        "--tools", ",".join(NOTION_IMPORT_BUILTIN_TOOLS),
        "--allowedTools", ",".join(NOTION_IMPORT_MCP_TOOLS),
        # No settings: an allow rule there would widen what this run can reach
        # (other connectors, files outside its directory).
        "--setting-sources", "",
        "--output-format", "stream-json",
        "--verbose",
        "--model", body.model,
    ]
    env = build_env(auth_mode=state_mod.read_state().auth_mode)
    # The /notion-import skill currently authenticates via the Notion MCP server
    # (configured in ~/.claude.json), but Python fallbacks like notion-client
    # read these env vars directly. Forwarding them keeps the skill working
    # even if a future revision switches off MCP, and matches what the
    # interactive `claude` CLI sees in the operator's shell.
    env["NOTION_API_KEY"] = api_key
    env["NOTION_DATABASE_ID"] = database_id
    # Account connectors connect asynchronously; wait, or the Notion tools are
    # missing on the first turn.
    env["MCP_CONNECTION_NONBLOCKING"] = "0"

    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="notion-import-", dir=paths.STATE_DIR))
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=NOTION_IMPORT_TIMEOUT_SEC,
            stdin=subprocess.DEVNULL,
            env=env,
            cwd=str(workdir),
        )
    except subprocess.TimeoutExpired:
        logger.error("notion-import skill timed out after %ds", NOTION_IMPORT_TIMEOUT_SEC)
        raise HTTPException(
            status_code=502,
            detail=_with_local_note(
                f"The /notion-import skill did not finish within {NOTION_IMPORT_TIMEOUT_SEC}s.",
                local_path,
                local_error,
            ),
        ) from None
    finally:
        _collect_skill_output(workdir)
        shutil.rmtree(workdir, ignore_errors=True)

    if result.returncode != 0:
        stderr = (result.stderr or "")[:500]
        logger.error("claude CLI exited rc=%d during notion-import: %s", result.returncode, stderr)
        raise HTTPException(
            status_code=502,
            detail=_with_local_note(
                f"claude CLI failed (rc={result.returncode}). Check the server logs.",
                local_path,
                local_error,
            ),
        )

    final_text = _extract_final_text(result.stdout)
    url_match = NOTION_URL_RE.search(final_text)
    if not url_match or not _page_was_updated(result.stdout):
        # The skill ran but didn't surface a Notion URL — most commonly because
        # the target briefing page doesn't exist. SKILL.md explicitly tells the
        # model to "stop and report" in that case, so we map this to 404 and
        # echo the model's report so the operator sees the actual reason.
        snippet = final_text.strip().splitlines()
        report = " ".join(snippet)[:300] if snippet else "(no output)"
        raise HTTPException(
            status_code=404,
            detail=_with_local_note(
                f"Nothing was added to Notion for {body.date} "
                f"(skill report: {report}).",
                local_path,
                local_error,
            ),
        )

    return ChatNotionImportResponse(
        url=url_match.group(0),
        summary=final_text.strip()[:500],
        local_path=_display_path(local_path) if local_path is not None else None,
        local_saved=local_path is not None,
        local_error=local_error,
    )
