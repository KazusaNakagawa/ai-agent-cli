"""Tests for /api/chat — job-backed POST + GET /stream + DELETE.

Phase-1 contract (#123 / #126):
- ``POST /api/chat`` returns ``202 {job_id, status}`` and schedules the
  subprocess on FastAPI's BackgroundTasks.
- ``GET /api/chat/{job_id}/stream`` replays the buffered events and then
  tails until the job is terminal.
- ``DELETE /api/chat/{job_id}`` terminates the subprocess if still running.

In test mode httpx's TestClient runs the BackgroundTask synchronously
before yielding the response back to the test, so by the time POST
returns the FakePopen has already completed and the job is ``done`` —
which makes the GET-stream assertions deterministic without sleeps.
"""
import asyncio
import base64
import io
import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src import chat_job_store, credentials, state as state_mod

pytestmark = pytest.mark.usefixtures("isolated_state")


def _delta_line(text: str) -> bytes:
    """Build one --output-format stream-json line carrying an assistant
    ``text_delta`` (the user-facing output the SSE stream surfaces)."""
    return (
        json.dumps(
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": text},
                },
            }
        )
        + "\n"
    ).encode("utf-8")


def _result_line(
    *, usage: dict | None = None, cost_usd: float | None = None,
    duration_ms: int | None = None, result: str = "",
) -> bytes:
    """Build the terminal stream-json ``result`` record (carries usage)."""
    rec: dict = {"type": "result", "subtype": "success", "result": result}
    if usage is not None:
        rec["usage"] = usage
    if cost_usd is not None:
        rec["total_cost_usd"] = cost_usd
    if duration_ms is not None:
        rec["duration_ms"] = duration_ms
    return (json.dumps(rec) + "\n").encode("utf-8")


@pytest.fixture(autouse=True)
def reset_chat_store():
    chat_job_store._reset_for_tests()
    yield
    chat_job_store._reset_for_tests()


@pytest.fixture
def briefing_setup(tmp_path, monkeypatch):
    """Create a briefing dir + briefing file. Re-points the router's
    location constants so the test owns the filesystem."""
    briefing_dir = tmp_path / "output" / "briefing"
    briefing_dir.mkdir(parents=True)
    briefing_file = briefing_dir / "briefing_2026-05-30.md"
    briefing_file.write_text("== test briefing ==")
    sessions_dir = briefing_dir / ".sessions"
    sessions_dir.mkdir()

    monkeypatch.setattr("web.routers.chat.BRIEFING_DIR", briefing_dir)
    monkeypatch.setattr("web.routers.chat.SESSIONS_DIR", sessions_dir)
    return briefing_dir


class FakePopen:
    """Stand-in for ``subprocess.Popen`` for the chat router tests.

    Iterates the given ``stdout_lines`` from ``proc.stdout``, exposes the
    given stderr/returncode after ``wait()``, and supports ``poll()`` +
    ``terminate()`` so the DELETE path can exercise the running-vs-finished
    distinction.
    """

    def __init__(
        self,
        cmd,
        stdout_lines: list[bytes] | None = None,
        stderr: bytes = b"",
        returncode: int = 0,
        **kwargs,
    ):
        self.cmd = cmd
        self.kwargs = kwargs
        self.stdout = iter(stdout_lines or [])
        self.stderr = io.BytesIO(stderr)
        self._returncode = returncode
        self.returncode = None
        self.terminated = False

    def wait(self):
        self.returncode = self._returncode
        return self._returncode

    def poll(self):
        # None until ``wait()`` flips it, mirroring real Popen semantics.
        return self.returncode

    def terminate(self):
        self.terminated = True


def _make_popen(stdout_lines=None, stderr=b"", returncode=0):
    """Return a factory closure suitable for monkeypatching subprocess.Popen.

    Records every invocation in ``calls`` for assertions."""
    calls = []

    def factory(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return FakePopen(cmd, stdout_lines=stdout_lines, stderr=stderr, returncode=returncode)

    factory.calls = calls
    return factory


async def _post_and_drain_stream(client, body) -> tuple[str, str]:
    """POST /api/chat, then GET the stream and return ``(job_id, sse_body)``.

    Asserts the POST returned 202 + a non-empty job_id along the way."""
    post = await client.post("/api/chat", json=body)
    assert post.status_code == 202, post.text
    job_id = post.json()["job_id"]
    assert job_id
    stream = await client.get(f"/api/chat/{job_id}/stream")
    assert stream.status_code == 200
    return job_id, stream.text


# ---------------------------------------------------------------------------
# POST /api/chat — kickoff
# ---------------------------------------------------------------------------


async def test_post_chat_returns_202_with_job_id(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    response = await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["job_id"]
    assert body["status"] in ("pending", "running", "done")
    # The job exists in the store after the background task runs.
    assert chat_job_store.get_job(body["job_id"]) is not None


async def test_post_chat_404_when_briefing_missing(authed_client, briefing_setup):
    response = await authed_client.post(
        "/api/chat",
        json={"date": "2099-12-31", "question": "Q?"},
    )
    assert response.status_code == 404


async def test_post_chat_rejects_invalid_date_format(authed_client, briefing_setup):
    """Path-traversal guard: anything that doesn't match YYYY-MM-DD must 422
    before reaching the filesystem."""
    bad_dates = ["../foo", "2026-05", "2026-5-30", "2026-05-30/extra", "abcd-ef-gh"]
    for bad in bad_dates:
        response = await authed_client.post(
            "/api/chat",
            json={"date": bad, "question": "Q?"},
        )
        assert response.status_code == 422, f"expected 422 for date={bad!r}"


async def test_post_chat_rejects_empty_question(authed_client, briefing_setup):
    response = await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": ""},
    )
    assert response.status_code == 422


async def test_post_chat_requires_bearer(async_client, briefing_setup):
    response = await async_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# Subprocess invocation — preserved from the pre-#123 contract
# ---------------------------------------------------------------------------


async def test_chat_first_request_creates_new_session_with_briefing_context(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )

    assert len(factory.calls) == 1
    cmd, _kwargs = factory.calls[0]
    assert "--session-id" in cmd
    assert "--append-system-prompt" in cmd
    prompt_idx = cmd.index("--append-system-prompt") + 1
    assert "== test briefing ==" in cmd[prompt_idx]
    assert "-p" in cmd
    assert cmd[cmd.index("-p") + 1] == "Q?"

    session_file = briefing_setup / ".sessions" / "2026-05-30"
    assert session_file.exists()


async def test_chat_resume_uses_saved_session_id(
    authed_client, briefing_setup, monkeypatch
):
    session_file = briefing_setup / ".sessions" / "2026-05-30"
    session_file.write_text("saved-uuid-xyz")

    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )

    cmd, _ = factory.calls[0]
    assert "--resume" in cmd
    assert "saved-uuid-xyz" in cmd
    assert "--append-system-prompt" not in cmd


# ---------------------------------------------------------------------------
# search_history — cross-date RAG opt-in (#395)
# ---------------------------------------------------------------------------


async def test_post_chat_default_skips_history_retrieval(
    authed_client, briefing_setup, monkeypatch
):
    """search_history defaults to False: existing clients see unchanged
    behavior and pay no retrieval cost."""
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    called = []
    monkeypatch.setattr(
        "web.routers.chat.retrieve_briefing_context",
        lambda *a, **kw: called.append(1) or [],
    )

    await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "Q?"}
    )

    assert called == []


async def test_post_chat_search_history_injects_retrieved_context(
    authed_client, briefing_setup, monkeypatch
):
    from src.local_llm.retriever import RetrievedChunk

    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr(
        "web.routers.chat.retrieve_briefing_context",
        lambda cfg, question, **kw: [
            RetrievedChunk(
                source_path="briefing_2026-05-01.md",
                start_line=1, end_line=5,
                text="NVDA surged 5% on earnings", distance=0.1,
            ),
        ],
    )

    await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "NVDA?", "search_history": True},
    )

    cmd, _ = factory.calls[0]
    prompt = cmd[cmd.index("--append-system-prompt") + 1]
    assert "NVDA surged 5% on earnings" in prompt
    assert "briefing_2026-05-01.md" in prompt


async def test_post_chat_search_history_no_matches_still_creates_session(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr(
        "web.routers.chat.retrieve_briefing_context", lambda cfg, question, **kw: []
    )

    response = await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?", "search_history": True},
    )

    assert response.status_code == 202
    cmd, _ = factory.calls[0]
    assert "--session-id" in cmd  # session still created normally


def _retrieval_raising(exc):
    def _raise(cfg, question, **kw):
        raise exc
    return _raise


def _ollama_unavailable():
    from src.local_llm.clients import OllamaUnavailable
    return OllamaUnavailable("Cannot reach Ollama. Run 'ollama serve' to start it.")


def _embed_mismatch():
    from src.local_llm.clients import EmbedModelMismatch
    return EmbedModelMismatch("collection was built with another embed model")


@pytest.mark.parametrize("make_exc", [_ollama_unavailable, _embed_mismatch])
async def test_post_chat_search_history_without_ollama_lets_claude_read_briefings(
    authed_client, briefing_setup, monkeypatch, tmp_path, make_exc
):
    """#679: no 503 — the turn gets read-only file tools inside the briefing dir."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(
        '{"model": "sonnet", "permissions": {"allow": ["Read"]}}', encoding="utf-8"
    )
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr("web.routers.chat.retrieve_briefing_context", _retrieval_raising(make_exc()))

    response = await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?", "search_history": True},
    )

    assert response.status_code == 202
    cmd, kwargs = factory.calls[0]
    # Confined by the working directory: reads elsewhere need a permission a
    # headless turn cannot get.
    assert kwargs["cwd"] == briefing_setup
    assert cmd[cmd.index("--tools") + 1] == "WebSearch,Read,Grep,Glob"
    assert cmd[cmd.index("--allowedTools") + 1] == "WebSearch"
    assert cmd[cmd.index("--permission-mode") + 1] == "default"
    assert "--strict-mcp-config" in cmd
    # No settings, so a user `allow: Read` cannot widen the file tools; only
    # the model is carried over.
    assert cmd[cmd.index("--setting-sources") + 1] == ""
    assert cmd[cmd.index("--model") + 1] == "sonnet"
    # One system prompt only: the CLI keeps just the last --append-system-prompt.
    assert cmd.count("--append-system-prompt") == 1
    prompt = cmd[cmd.index("--append-system-prompt") + 1]
    assert "== test briefing ==" in prompt
    assert "briefing_YYYY-MM-DD.md" in prompt


async def test_post_chat_search_history_without_ollama_on_resume_still_sends_the_hint(
    authed_client, briefing_setup, monkeypatch
):
    (briefing_setup / ".sessions" / "2026-05-30").write_text("saved-uuid-xyz")
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr(
        "web.routers.chat.retrieve_briefing_context", _retrieval_raising(_ollama_unavailable())
    )

    await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?", "search_history": True},
    )

    cmd, kwargs = factory.calls[0]
    assert "--resume" in cmd
    assert cmd.count("--append-system-prompt") == 1
    assert "briefing_YYYY-MM-DD.md" in cmd[cmd.index("--append-system-prompt") + 1]
    assert kwargs["cwd"] == briefing_setup


async def test_post_chat_with_retrieval_keeps_web_search_only(
    authed_client, briefing_setup, monkeypatch
):
    """With Ollama working, the turn is unchanged: no file tools, default cwd."""
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr("web.routers.chat.retrieve_briefing_context", lambda cfg, q, **kw: [])

    await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?", "search_history": True},
    )

    cmd, kwargs = factory.calls[0]
    assert cmd[cmd.index("--tools") + 1] == "WebSearch"
    assert "--setting-sources" not in cmd
    assert kwargs.get("cwd") is None


async def test_chat_subprocess_env_strips_anthropic_api_key_in_cli_mode(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-stripped")

    await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )

    _, kwargs = factory.calls[0]
    assert "ANTHROPIC_API_KEY" not in kwargs["env"]


async def test_chat_subprocess_env_includes_keychain_key_in_api_mode(
    authed_client, briefing_setup, monkeypatch
):
    state_mod.write_state(state_mod.State(auth_mode="api"))

    store = {("ai-agent", "ANTHROPIC_API_KEY"): "from-keychain"}

    class _Fake:
        def get_password(self, service, name):
            return store.get((service, name))

        def set_password(self, service, name, value):
            store[(service, name)] = value

        def delete_password(self, service, name):
            store.pop((service, name), None)

    monkeypatch.setattr(credentials, "_backend", _Fake())
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )

    _, kwargs = factory.calls[0]
    assert kwargs["env"].get("ANTHROPIC_API_KEY") == "from-keychain"


# ---------------------------------------------------------------------------
# GET /api/chat/{job_id}/stream — replay + tail
# ---------------------------------------------------------------------------


async def test_chat_stream_returns_sse_content_type(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen(stdout_lines=[_delta_line("hello"), _result_line()])
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    _, _ = await _post_and_drain_stream(
        authed_client, {"date": "2026-05-30", "question": "Q?"}
    )
    # Re-attach to assert the content-type explicitly (the helper already
    # consumed the body once but we just need the header here).
    job = next(iter(chat_job_store._store.values()))  # only one in this test
    stream = await authed_client.get(f"/api/chat/{job.job_id}/stream")
    assert stream.headers["content-type"].startswith("text/event-stream")


async def test_chat_stream_replays_stdout_lines_as_data_events(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen(
        stdout_lines=[_delta_line("line1\nline2\nline3"), _result_line()]
    )
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    _, body = await _post_and_drain_stream(
        authed_client, {"date": "2026-05-30", "question": "Q?"}
    )

    assert "data: line1\n\n" in body
    assert "data: line2\n\n" in body
    assert "data: line3\n\n" in body


async def test_chat_cmd_includes_stream_json_flags(
    authed_client, briefing_setup, monkeypatch
):
    """The chat subprocess must request stream-json output so usage (token
    counts) is captured, while keeping incremental partial-message streaming."""
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "Q?"}
    )

    cmd, _ = factory.calls[0]
    assert "stream-json" in cmd
    assert "--verbose" in cmd
    assert "--include-partial-messages" in cmd


async def test_chat_logs_usage_with_chat_label(
    authed_client, briefing_setup, monkeypatch
):
    """A completed chat turn records a usage-log entry labeled ``chat`` with the
    token counts / cost from the stream-json ``result`` record."""
    captured: list[dict] = []
    monkeypatch.setattr(
        "web.routers.chat.log_usage", lambda **kw: captured.append(kw)
    )
    usage = {
        "input_tokens": 10,
        "output_tokens": 20,
        "cache_read_input_tokens": 5,
        "cache_creation_input_tokens": 3,
    }
    factory = _make_popen(
        stdout_lines=[
            _delta_line("the answer"),
            _result_line(usage=usage, cost_usd=0.012, duration_ms=1234),
        ]
    )
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    _, body = await _post_and_drain_stream(
        authed_client, {"date": "2026-05-30", "question": "Q?"}
    )

    assert "data: the answer\n\n" in body
    assert len(captured) == 1
    assert captured[0]["label"] == "chat"
    assert captured[0]["usage"]["output_tokens"] == 20
    assert captured[0]["cost_usd"] == 0.012
    assert captured[0]["duration_ms"] == 1234


async def test_chat_stream_supports_concurrent_attaches(
    authed_client, briefing_setup, monkeypatch
):
    """Two simultaneous GET streams against the same job both see the full
    transcript. Guards the snapshot path against deque-mutation races and
    confirms a second attach isn't starved by the first."""
    factory = _make_popen(stdout_lines=[_delta_line("x\ny"), _result_line()])
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    post = await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )
    assert post.status_code == 202
    job_id = post.json()["job_id"]

    first, second = await asyncio.gather(
        authed_client.get(f"/api/chat/{job_id}/stream"),
        authed_client.get(f"/api/chat/{job_id}/stream"),
    )
    assert first.status_code == 200
    assert second.status_code == 200
    for line in ("x", "y"):
        assert f"data: {line}\n\n" in first.text
        assert f"data: {line}\n\n" in second.text


async def test_chat_job_marked_failed_when_popen_raises(
    authed_client, briefing_setup, monkeypatch
):
    """If ``subprocess.Popen`` itself raises, the job must end up ``failed``
    (rather than leaking in ``running``) and the SSE stream must surface an
    ``error`` event so clients close cleanly instead of polling forever."""
    def _boom(*args, **kwargs):
        raise FileNotFoundError("claude binary missing")

    monkeypatch.setattr("web.routers.chat.subprocess.Popen", _boom)

    response = await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    job = chat_job_store.get_job(job_id)
    assert job is not None
    assert job.status == "failed"
    assert "claude binary missing" in (job.error or "")

    stream = await authed_client.get(f"/api/chat/{job_id}/stream")
    assert stream.status_code == 200
    assert "event: error" in stream.text
    assert "claude binary missing" in stream.text


async def test_chat_stream_can_be_reattached_to_replay_buffer(
    authed_client, briefing_setup, monkeypatch
):
    """Survives a client disconnect: a second GET against the same job_id
    sees every event from the start. This is the core #112 / #126 win —
    a tab switch or page reload no longer drops the in-flight answer."""
    factory = _make_popen(stdout_lines=[_delta_line("a\nb"), _result_line()])
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    job_id, first = await _post_and_drain_stream(
        authed_client, {"date": "2026-05-30", "question": "Q?"}
    )
    second = await authed_client.get(f"/api/chat/{job_id}/stream")
    assert second.status_code == 200
    body = second.text

    # Both attaches receive the full transcript.
    for line in ("a", "b"):
        assert f"data: {line}\n\n" in first
        assert f"data: {line}\n\n" in body


async def test_get_chat_stream_404_when_job_unknown(authed_client, briefing_setup):
    response = await authed_client.get("/api/chat/does-not-exist/stream")
    assert response.status_code == 404


async def test_chat_stream_strips_trailing_cr_from_stdout_lines(
    authed_client, briefing_setup, monkeypatch
):
    """Windows-style \\r\\n JSON-line endings must not leak into the SSE event."""
    # Terminate each stream-json line with \r\n to mimic a Windows pipe.
    factory = _make_popen(
        stdout_lines=[
            _delta_line("hello world\nline2").rstrip(b"\n") + b"\r\n",
            _result_line(),
        ]
    )
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    _, body = await _post_and_drain_stream(
        authed_client, {"date": "2026-05-30", "question": "Q?"}
    )
    assert "\r\n\n" not in body
    assert "data: hello world\n\n" in body
    assert "data: line2\n\n" in body


async def test_chat_stream_stale_session_deletes_file_and_emits_event(
    authed_client, briefing_setup, monkeypatch
):
    session_file = briefing_setup / ".sessions" / "2026-05-30"
    session_file.write_text("stale-uuid")

    factory = _make_popen(
        stderr=b"No conversation found with session ID: stale-uuid\n",
        returncode=1,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    _, body = await _post_and_drain_stream(
        authed_client, {"date": "2026-05-30", "question": "Q?"}
    )

    assert "event: stale_session" in body
    assert not session_file.exists()


async def test_chat_stream_other_subprocess_error_emits_error_event(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen(stderr=b"auth failed", returncode=1)
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    _, body = await _post_and_drain_stream(
        authed_client, {"date": "2026-05-30", "question": "Q?"}
    )

    assert "event: error" in body
    assert "auth failed" in body


async def test_chat_stream_multi_line_stderr_emits_one_data_per_line(
    authed_client, briefing_setup, monkeypatch
):
    """Per SSE spec, an event with multi-line content needs one `data:` prefix
    per line — a single `data:` with embedded \\n breaks compliant parsers."""
    factory = _make_popen(stderr=b"err line 1\nerr line 2\nerr line 3", returncode=1)
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    _, body = await _post_and_drain_stream(
        authed_client, {"date": "2026-05-30", "question": "Q?"}
    )
    assert "event: error\n" in body
    assert "data: err line 1\n" in body
    assert "data: err line 2\n" in body
    assert "data: err line 3\n" in body


# ---------------------------------------------------------------------------
# DELETE /api/chat/{job_id} — cancel
# ---------------------------------------------------------------------------


async def test_delete_chat_terminates_running_subprocess(authed_client):
    """Setting up a job directly (skip POST) gives us a Popen handle whose
    ``poll()`` still returns ``None`` so the cancel path actually fires."""
    job = chat_job_store.create_job()
    fake = MagicMock(spec=["poll", "terminate"])
    fake.poll.return_value = None
    chat_job_store.attach_process(job.job_id, fake)

    response = await authed_client.delete(f"/api/chat/{job.job_id}")
    assert response.status_code == 204
    fake.terminate.assert_called_once()


async def test_delete_chat_idempotent_when_subprocess_already_exited(authed_client):
    job = chat_job_store.create_job()
    fake = MagicMock(spec=["poll", "terminate"])
    fake.poll.return_value = 0  # already exited
    chat_job_store.attach_process(job.job_id, fake)

    response = await authed_client.delete(f"/api/chat/{job.job_id}")
    assert response.status_code == 204
    fake.terminate.assert_not_called()


async def test_delete_chat_idempotent_when_job_missing(authed_client):
    response = await authed_client.delete("/api/chat/does-not-exist")
    assert response.status_code == 204


# ---------------------------------------------------------------------------
# Grace-timer GC after completion
# ---------------------------------------------------------------------------


async def test_chat_job_is_gc_after_grace_period(
    authed_client, briefing_setup, monkeypatch
):
    # Tiny grace so the test doesn't have to wait. The runner reads
    # CHAT_JOB_GC_GRACE_SEC from the module namespace at call time, so
    # patching the module attribute before POST takes effect.
    monkeypatch.setattr("web.routers.chat.CHAT_JOB_GC_GRACE_SEC", 0.05)

    factory = _make_popen(stdout_lines=[b"hi\n"])
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    post = await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?"},
    )
    job_id = post.json()["job_id"]
    assert chat_job_store.get_job(job_id) is not None

    # Poll instead of one fixed sleep: a fixed 0.25s wait is flaky on
    # busy CI where Timer scheduling can be delayed past that window.
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if chat_job_store.get_job(job_id) is None:
            break
        time.sleep(0.05)
    assert chat_job_store.get_job(job_id) is None


# ---------------------------------------------------------------------------
# POST /api/chat/notion-import — local mirror + Notion API append (#655)
# ---------------------------------------------------------------------------


@pytest.fixture
def local_briefing_dir(tmp_path, monkeypatch):
    """Point the router's BRIEFING_DIR at a tmp dir so the notion-import
    success path doesn't append to the real apps/python/output/briefing."""
    d = tmp_path / "output" / "briefing"
    d.mkdir(parents=True)
    monkeypatch.setattr("web.routers.chat.BRIEFING_DIR", d)
    return d


def _seed_notion_creds():
    from src import credentials as cred_mod
    cred_mod.set_credential("NOTION_API_KEY", "k-test")
    cred_mod.set_credential("NOTION_DATABASE_ID", "db-test")


def test_display_path_is_repo_relative_and_never_absolute(tmp_path):
    """Reported paths must not expose the absolute server filesystem layout."""
    from web.routers.chat import BRIEFING_DIR, REPO_ROOT, _display_path

    inside = BRIEFING_DIR / "briefing_2026-05-30.md"
    assert _display_path(inside) == "apps/python/output/briefing/briefing_2026-05-30.md"
    assert str(REPO_ROOT) not in _display_path(inside)

    # A dir outside the repo (as in these tests' tmp fixture) degrades to the
    # bare filename rather than falling back to the absolute path.
    outside = tmp_path / "output" / "briefing" / "briefing_2026-05-30.md"
    assert _display_path(outside) == "briefing_2026-05-30.md"


class TestChatWithImagePath:
    async def test_post_chat_with_image_uses_stdin_pipe(
        self, authed_client, briefing_setup, monkeypatch, tmp_path
    ):
        """POST /api/chat with image_path starts subprocess with stdin=PIPE and -p -."""
        import subprocess as sp

        # Point IMAGES_ROOT at a tmp dir so the test stays hermetic — no stray
        # file is written under the real apps/python/input/images tree.
        images_root = tmp_path / "images"
        date_dir = images_root / "2026-06-26"
        date_dir.mkdir(parents=True, exist_ok=True)
        img = date_dir / "test-vision.png"
        img.write_bytes(b"PNG_FAKE_DATA")
        monkeypatch.setattr("web.routers.chat.IMAGES_ROOT", images_root)

        captured: dict = {}

        def factory(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["stdin"] = kwargs.get("stdin")
            return FakePopen(cmd, stdout_lines=[], **kwargs)

        monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

        response = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Describe this image", "image_path": str(img)},
        )

        assert response.status_code == 202
        assert captured["stdin"] == sp.PIPE
        cmd = captured["cmd"]
        # Image goes through stream-json input so the CLI parses the base64
        # envelope from stdin instead of treating it as a text prompt.
        assert "-p" in cmd
        assert "--input-format" in cmd
        assert cmd[cmd.index("--input-format") + 1] == "stream-json"


class TestChatVision:
    async def test_post_chat_rejects_traversal_image_path(self, authed_client, briefing_setup):
        """image_path outside IMAGES_ROOT is rejected with 400."""
        resp = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Q", "image_path": "/etc/passwd"},
        )
        assert resp.status_code == 400
        assert "Invalid image path" in resp.json()["detail"]


class TestChatMultipleImages:
    @pytest.fixture
    def images(self, tmp_path, monkeypatch):
        images_root = tmp_path / "images"
        date_dir = images_root / "2026-06-26"
        date_dir.mkdir(parents=True)
        monkeypatch.setattr("web.routers.chat.IMAGES_ROOT", images_root)

        def make(count: int) -> list[str]:
            paths = []
            for i in range(count):
                img = date_dir / f"img-{i}.png"
                img.write_bytes(f"PNG_{i}".encode())
                paths.append(str(img))
            return paths

        return make

    @pytest.fixture
    def built(self, monkeypatch):
        """Records the image paths handed to the stream-json envelope."""
        import web.routers.chat as chat_mod

        calls: list[list] = []
        real = chat_mod._build_image_message

        def spy(img_paths, question):
            calls.append(list(img_paths))
            return real(img_paths, question)

        monkeypatch.setattr("web.routers.chat._build_image_message", spy)
        monkeypatch.setattr(
            "web.routers.chat.subprocess.Popen",
            lambda cmd, **kw: FakePopen(cmd, stdout_lines=[], **kw),
        )
        return calls

    async def test_sends_every_image_in_order(self, authed_client, briefing_setup, images, built):
        paths = images(2)
        resp = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Q", "image_paths": paths},
        )
        assert resp.status_code == 202
        assert [str(p) for p in built[0]] == [str(Path(p).resolve()) for p in paths]

    async def test_accepts_the_maximum(self, authed_client, briefing_setup, images, built):
        from web.routers.chat import MAX_IMAGES_PER_MESSAGE

        resp = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Q", "image_paths": images(MAX_IMAGES_PER_MESSAGE)},
        )
        assert resp.status_code == 202
        assert len(built[0]) == MAX_IMAGES_PER_MESSAGE

    async def test_rejects_one_over_the_maximum(self, authed_client, briefing_setup, images, built):
        from web.routers.chat import MAX_IMAGES_PER_MESSAGE

        resp = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Q", "image_paths": images(MAX_IMAGES_PER_MESSAGE + 1)},
        )
        assert resp.status_code == 422
        assert built == []

    async def test_rejects_traversal_in_a_later_position(self, authed_client, briefing_setup, images, built):
        resp = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Q", "image_paths": [*images(1), "/etc/passwd"]},
        )
        assert resp.status_code == 400
        assert "Invalid image path" in resp.json()["detail"]
        assert built == []

    async def test_empty_list_runs_without_images(self, authed_client, briefing_setup, images, built):
        resp = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Q", "image_paths": []},
        )
        assert resp.status_code == 202
        assert built == []

    async def test_legacy_single_image_path_still_works(self, authed_client, briefing_setup, images, built):
        (path,) = images(1)
        resp = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Q", "image_path": path},
        )
        assert resp.status_code == 202
        assert [str(p) for p in built[0]] == [str(Path(path).resolve())]

    async def test_rejects_both_fields_over_the_maximum(self, authed_client, briefing_setup, images, built):
        from web.routers.chat import MAX_IMAGES_PER_MESSAGE

        *many, extra = images(MAX_IMAGES_PER_MESSAGE + 1)
        resp = await authed_client.post(
            "/api/chat",
            json={"date": "2026-05-30", "question": "Q", "image_paths": many, "image_path": extra},
        )
        assert resp.status_code == 400
        assert built == []


def test_image_message_has_one_block_per_image_then_the_question(tmp_path):
    from web.routers.chat import _build_image_message

    first, second = tmp_path / "a.png", tmp_path / "b.jpg"
    first.write_bytes(b"A")
    second.write_bytes(b"B")
    content = json.loads(_build_image_message([first, second], "Q"))["message"]["content"]

    assert [b["type"] for b in content] == ["image", "image", "text"]
    assert [b["source"]["media_type"] for b in content[:2]] == ["image/png", "image/jpeg"]
    assert [base64.b64decode(b["source"]["data"]) for b in content[:2]] == [b"A", b"B"]
    assert content[2]["text"] == "Q"


# ---------------------------------------------------------------------------
# Obsidian vault RAG — always-on when configured, soft degrade on failure
# ---------------------------------------------------------------------------


async def test_post_chat_injects_vault_context_when_obsidian_configured(
    authed_client, briefing_setup, monkeypatch
):
    from src.config import ObsidianConfig
    from src.local_llm.retriever import RetrievedChunk

    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr(
        "web.routers.chat.config.get_obsidian_config",
        lambda: ObsidianConfig(vault_path="/tmp/vault"),
    )
    captured_kwargs = {}

    def _fake_retrieve(cfg, question, **kw):
        captured_kwargs.update(kw)
        return [
            RetrievedChunk(
                source_path="notes/idea.md",
                start_line=1, end_line=5,
                text="vault text about NVDA", distance=0.1,
            ),
        ]

    monkeypatch.setattr("web.routers.chat.retrieve_obsidian_context", _fake_retrieve)

    await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "NVDA?"}
    )

    cmd, _ = factory.calls[0]
    prompt = cmd[cmd.index("--append-system-prompt") + 1]
    assert "vault text about NVDA" in prompt
    assert "notes/idea.md" in prompt
    assert "obsidian_note_excerpts" in prompt
    assert str(captured_kwargs["vault_path"]) == "/tmp/vault"
    assert captured_kwargs["exclude_dirs"] == ObsidianConfig(vault_path="/tmp/vault").exclude_dirs


async def test_post_chat_continues_when_vault_retrieval_fails(
    authed_client, briefing_setup, monkeypatch
):
    from src.config import ObsidianConfig

    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr(
        "web.routers.chat.config.get_obsidian_config",
        lambda: ObsidianConfig(vault_path="/tmp/vault"),
    )

    def _boom(cfg, question, **kw):
        raise RuntimeError("ollama down")

    monkeypatch.setattr("web.routers.chat.retrieve_obsidian_context", _boom)

    response = await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "Q?"}
    )

    assert response.status_code == 202
    cmd, _ = factory.calls[0]
    assert "--session-id" in cmd  # session still created normally


async def test_post_chat_omits_vault_context_when_retrieval_returns_empty_list(
    authed_client, briefing_setup, monkeypatch
):
    from src.config import ObsidianConfig

    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr(
        "web.routers.chat.config.get_obsidian_config",
        lambda: ObsidianConfig(vault_path="/tmp/vault"),
    )
    monkeypatch.setattr(
        "web.routers.chat.retrieve_obsidian_context", lambda cfg, question, **kw: []
    )

    response = await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "Q?"}
    )

    assert response.status_code == 202
    cmd, _ = factory.calls[0]
    prompt = cmd[cmd.index("--append-system-prompt") + 1]
    assert "obsidian_note_excerpts" not in prompt


async def test_post_chat_skips_vault_retrieval_when_unconfigured(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr("web.routers.chat.config.get_obsidian_config", lambda: None)
    called = []
    monkeypatch.setattr(
        "web.routers.chat.retrieve_obsidian_context",
        lambda *a, **kw: called.append(1) or [],
    )

    response = await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "Q?"}
    )

    assert response.status_code == 202
    assert called == []


async def test_chat_command_carries_the_tool_limits(authed_client, briefing_setup, monkeypatch):
    """#639: the Q&A command restricts tools and loads no MCP server."""
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await _post_and_drain_stream(authed_client, {"date": "2026-05-30", "question": "q"})

    cmd = factory.calls[0][0]
    assert cmd[cmd.index("--tools") + 1] == "WebSearch"
    assert "--strict-mcp-config" in cmd


# ---------------------------------------------------------------------------
# POST /api/chat/notion-import (#655)
# ---------------------------------------------------------------------------

_PAGE_URL = "https://www.notion.so/page-abc123"
_BODY = {"date": "2026-05-30", "question": "半導体のリスクは？", "answer": "地政学リスクです。"}


@pytest.fixture
def fake_append(monkeypatch):
    """Stand in for the Notion write; set ``error`` to make it fail."""

    class _Fake:
        error: Exception | None = None

        def __init__(self):
            self.calls: list[tuple] = []

        def __call__(self, *args):
            self.calls.append(args)
            if self.error:
                raise self.error
            return _PAGE_URL

    fake = _Fake()
    monkeypatch.setattr("web.routers.chat.append_to_briefing_page", fake)
    return fake


@pytest.mark.parametrize(
    ("present", "missing"),
    [
        ((), ("NOTION_API_KEY", "NOTION_DATABASE_ID")),
        (("NOTION_DATABASE_ID",), ("NOTION_API_KEY",)),
    ],
)
async def test_chat_notion_import_400_without_credentials(
    authed_client, isolated_keyring, clear_credential_env, local_briefing_dir, fake_append, present, missing
):
    from src import credentials as cred_mod

    for name in present:
        cred_mod.set_credential(name, "x")

    response = await authed_client.post("/api/chat/notion-import", json=_BODY)

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert all(name in detail for name in missing)
    assert not any(name in detail for name in present)
    assert "saved locally" in detail
    assert (local_briefing_dir / "briefing_2026-05-30.md").exists()
    assert fake_append.calls == []


async def test_chat_notion_import_writes_the_same_block_locally_and_to_notion(
    authed_client, isolated_keyring, clear_credential_env, local_briefing_dir, fake_append
):
    _seed_notion_creds()
    target = local_briefing_dir / "briefing_2026-05-30.md"
    target.write_text("# 既存ブリーフィング\n", encoding="utf-8")

    # ``model`` is what older clients sent; it is ignored.
    response = await authed_client.post("/api/chat/notion-import", json={**_BODY, "model": "opus"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["url"] == _PAGE_URL
    assert payload["local_saved"] is True
    assert payload["local_path"].endswith("briefing_2026-05-30.md")
    assert payload["local_error"] is None

    markdown, date_str, api_key, database_id = fake_append.calls[0]
    assert (date_str, api_key, database_id) == ("2026-05-30", "k-test", "db-test")
    assert markdown.startswith("## 追記: QA チャット (2026-05-30)")
    assert "**Q:** 半導体のリスクは？" in markdown and "地政学リスクです。" in markdown
    local = target.read_text(encoding="utf-8")
    assert local.startswith("# 既存ブリーフィング") and markdown in local


async def test_chat_notion_import_502_when_notion_fails(
    authed_client, isolated_keyring, clear_credential_env, local_briefing_dir, fake_append
):
    from src.notifier.briefing_page import NotionAppendError

    _seed_notion_creds()
    fake_append.error = NotionAppendError("Notion rejected the request (object_not_found).")

    response = await authed_client.post("/api/chat/notion-import", json=_BODY)

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "object_not_found" in detail and "saved locally" in detail


@pytest.mark.parametrize("message", ["disk full", ""])
async def test_chat_notion_import_reports_a_local_failure(
    authed_client, isolated_keyring, clear_credential_env, local_briefing_dir, fake_append, monkeypatch, message
):
    from src.notifier.briefing_page import NotionAppendError

    def broken(*_args):
        raise OSError(message)

    _seed_notion_creds()
    monkeypatch.setattr("web.routers.chat._append_to_local_briefing", broken)

    ok = await authed_client.post("/api/chat/notion-import", json=_BODY)
    assert ok.status_code == 200
    assert ok.json()["local_saved"] is False

    fake_append.error = NotionAppendError("boom.")
    failed = await authed_client.post("/api/chat/notion-import", json=_BODY)
    assert f"local briefing save also failed: {message or 'unknown error'}." in failed.json()["detail"]


@pytest.mark.parametrize("override", [{"date": "../etc"}, {"answer": ""}])
async def test_chat_notion_import_rejects_invalid_input(authed_client, override):
    response = await authed_client.post("/api/chat/notion-import", json={**_BODY, **override})
    assert response.status_code == 422


async def test_chat_notion_import_requires_bearer(async_client):
    response = await async_client.post("/api/chat/notion-import", json=_BODY)
    assert response.status_code == 401


async def test_chat_notion_import_404_when_the_briefing_page_is_missing(
    authed_client, isolated_keyring, clear_credential_env, local_briefing_dir, fake_append
):
    from src.notifier.briefing_page import NotionPageNotFound

    _seed_notion_creds()
    fake_append.error = NotionPageNotFound("There is no briefing page for 2026-05-30 yet.")

    response = await authed_client.post("/api/chat/notion-import", json=_BODY)

    assert response.status_code == 404
    detail = response.json()["detail"]
    assert "no briefing page" in detail and "saved locally" in detail


# ----- Voice conversation mode (#717) -----------------------------------


async def test_post_chat_voice_tells_a_new_session_the_answer_is_read_aloud(
    authed_client, briefing_setup, monkeypatch
):
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "Q?", "voice": True}
    )

    cmd, _ = factory.calls[0]
    assert cmd.count("--append-system-prompt") == 1
    prompt = cmd[cmd.index("--append-system-prompt") + 1]
    assert "== test briefing ==" in prompt
    assert "読み上げ" in prompt


async def test_voice_hint_overrides_earlier_claims_that_speech_is_unavailable():
    """A resumed session may hold earlier turns saying audio cannot be heard or played."""
    from web.routers.chat import VOICE_CONVERSATION_HINT

    assert "誤り" in VOICE_CONVERSATION_HINT
    assert "声の種類" in VOICE_CONVERSATION_HINT


async def test_post_chat_voice_on_resume_sends_the_hint(authed_client, briefing_setup, monkeypatch):
    (briefing_setup / ".sessions" / "2026-05-30").write_text("saved-uuid-xyz")
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "Q?", "voice": True}
    )

    cmd, _ = factory.calls[0]
    assert "--resume" in cmd
    assert cmd.count("--append-system-prompt") == 1
    assert "読み上げ" in cmd[cmd.index("--append-system-prompt") + 1]


async def test_post_chat_voice_and_briefing_search_hints_share_one_prompt(
    authed_client, briefing_setup, monkeypatch
):
    (briefing_setup / ".sessions" / "2026-05-30").write_text("saved-uuid-xyz")
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)
    monkeypatch.setattr(
        "web.routers.chat.retrieve_briefing_context", _retrieval_raising(_ollama_unavailable())
    )

    await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?", "search_history": True, "voice": True},
    )

    cmd, _ = factory.calls[0]
    assert cmd.count("--append-system-prompt") == 1
    prompt = cmd[cmd.index("--append-system-prompt") + 1]
    assert "briefing_YYYY-MM-DD.md" in prompt
    assert "読み上げ" in prompt


async def test_post_chat_without_voice_sends_no_hint_on_resume(
    authed_client, briefing_setup, monkeypatch
):
    (briefing_setup / ".sessions" / "2026-05-30").write_text("saved-uuid-xyz")
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await authed_client.post("/api/chat", json={"date": "2026-05-30", "question": "Q?"})

    cmd, _ = factory.calls[0]
    assert "--append-system-prompt" not in cmd


async def test_post_chat_rejects_a_non_boolean_voice(authed_client, briefing_setup):
    response = await authed_client.post(
        "/api/chat", json={"date": "2026-05-30", "question": "Q?", "voice": "maybe"}
    )
    assert response.status_code == 422
