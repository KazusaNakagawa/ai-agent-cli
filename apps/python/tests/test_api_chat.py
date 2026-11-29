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

from src import chat_job_store, credentials, paths, state as state_mod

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


async def test_post_chat_search_history_ollama_unavailable_returns_503(
    authed_client, briefing_setup, monkeypatch
):
    from src.local_llm.clients import OllamaUnavailable

    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    def _raise(cfg, question, **kw):
        raise OllamaUnavailable("Cannot reach Ollama. Run 'ollama serve' to start it.")

    monkeypatch.setattr("web.routers.chat.retrieve_briefing_context", _raise)

    response = await authed_client.post(
        "/api/chat",
        json={"date": "2026-05-30", "question": "Q?", "search_history": True},
    )

    assert response.status_code == 503
    assert factory.calls == []  # no subprocess spawned — request rejected up front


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
# POST /api/chat/notion-import — delegates to /notion-import skill via claude CLI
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


@pytest.fixture(autouse=True)
def notion_skill(tmp_path, monkeypatch):
    """A stand-in user skill and state dir, so no test reads or writes the real ones."""
    config_dir = tmp_path / "claude-config"
    skill = config_dir / "skills" / "notion-import" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: notion-import\nallowed-tools: Bash\n---\n\nSKILL-BODY-MARKER\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config_dir))
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path / "state-dir")
    return skill


def _stream_json_result(text: str) -> str:
    """Build a minimal --output-format stream-json stdout containing a result
    record with the given final text."""
    import json as _json
    return _json.dumps({"type": "result", "subtype": "success", "result": text}) + "\n"


def _stream_json_appended(text: str, *, is_error: bool = False, tool: str = "notion-update-page") -> str:
    """A run that called a Notion tool and then printed ``text``."""
    import json as _json
    name = f"mcp__claude_ai_Notion__{tool}"
    records = [
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": name, "input": {}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": is_error}]}},
    ]
    return "".join(_json.dumps(r) + "\n" for r in records) + _stream_json_result(text)


def _fake_run_factory(stdout: str = "", stderr: str = "", returncode: int = 0):
    """Return a fake subprocess.run that records the call and returns a
    CompletedProcess-shaped object. The first positional arg (cmd list) is
    captured into `.calls` so tests can assert on flags / model selection."""
    calls: list[dict] = []

    class _Result:
        def __init__(self):
            self.stdout = stdout
            self.stderr = stderr
            self.returncode = returncode

    def factory(cmd, **kwargs):
        calls.append({"cmd": cmd, "kwargs": kwargs})
        return _Result()

    factory.calls = calls  # type: ignore[attr-defined]
    return factory


async def test_chat_notion_import_400_when_both_credentials_missing(
    authed_client, isolated_keyring, clear_credential_env, local_briefing_dir
):
    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "NOTION_API_KEY" in detail
    assert "NOTION_DATABASE_ID" in detail


async def test_chat_notion_import_400_when_api_key_missing(
    authed_client, isolated_keyring, clear_credential_env, local_briefing_dir
):
    from src import credentials as cred_mod
    cred_mod.set_credential("NOTION_DATABASE_ID", "db-test")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "NOTION_API_KEY" in detail
    assert "NOTION_DATABASE_ID" not in detail


async def test_chat_notion_import_success_invokes_skill_and_extracts_url(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    page_url = "https://www.notion.so/created-page-abc123"
    factory = _fake_run_factory(
        stdout=_stream_json_appended(
            f"追記しました。\nNotion: {page_url}\n保存: output/chat-2026-05-30_2026-05-30.md"
        ),
        returncode=0,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={
            "date": "2026-05-30",
            "question": "半導体セクターの新着リスクは？",
            "answer": "TSMC の地政学リスクと NVDA 在庫…",
            "model": "opus",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["url"] == page_url
    assert "追記しました" in payload["summary"]
    # The local mirror is reported per-target so the operator can see both
    # destinations from a single response.
    assert payload["local_saved"] is True
    assert payload["local_path"].endswith("briefing_2026-05-30.md")
    assert payload["local_error"] is None

    # The CLI invocation carries the Q&A, the model and the skill's text.
    cmd = factory.calls[0]["cmd"]
    prompt = cmd[cmd.index("-p") + 1]
    assert "chat-2026-05-30" in prompt
    assert "半導体セクターの新着リスクは？" in prompt
    assert "TSMC" in prompt
    # The Q&A text is untrusted (answers can quote web pages), so the run must
    # not bypass permissions: built-in tools are cut down to what the skill
    # needs and only its three Notion MCP tools are pre-approved.
    assert "bypassPermissions" not in cmd
    assert cmd[cmd.index("--permission-mode") + 1] == "acceptEdits"
    assert set(cmd[cmd.index("--tools") + 1].split(",")) == {"Write", "Read"}
    # #641: no settings, so no allow rule can widen the run; the skill is passed as text.
    assert cmd[cmd.index("--setting-sources") + 1] == ""
    system = cmd[cmd.index("--append-system-prompt") + 1]
    assert "SKILL-BODY-MARKER" in system and "allowed-tools" not in system
    assert set(cmd[cmd.index("--allowedTools") + 1].split(",")) == {
        "mcp__claude_ai_Notion__notion-search",
        "mcp__claude_ai_Notion__notion-create-pages",
        "mcp__claude_ai_Notion__notion-update-page",
    }
    assert "stream-json" in cmd
    assert cmd[cmd.index("--model") + 1] == "opus"
    assert "--add-dir" not in cmd
    # Runs in a throwaway directory outside the app, removed afterwards.
    cwd = Path(factory.calls[0]["kwargs"]["cwd"])
    assert cwd.parent == paths.STATE_DIR
    assert not cwd.exists()
    # Account connectors connect asynchronously; without waiting, the Notion
    # tools are not there on the first turn.
    assert factory.calls[0]["kwargs"]["env"]["MCP_CONNECTION_NONBLOCKING"] == "0"
    # Notion credentials must reach the subprocess env so a non-MCP fallback
    # path (e.g. notion-client reading env directly) can still authenticate.
    env = factory.calls[0]["kwargs"]["env"]
    assert env.get("NOTION_API_KEY") == "k-test"
    assert env.get("NOTION_DATABASE_ID") == "db-test"


async def test_chat_notion_import_appends_to_local_briefing(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    """On success, the Q&A is appended to briefing_<date>.md in addition to Notion."""
    _seed_notion_creds()
    existing = local_briefing_dir / "briefing_2026-05-30.md"
    existing.write_text("# 既存ブリーフィング\n", encoding="utf-8")
    factory = _fake_run_factory(
        stdout=_stream_json_appended("done https://www.notion.so/abc"),
        returncode=0,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "半導体リスクは？", "answer": "TSMC の地政学…"},
    )

    assert response.status_code == 200
    text = existing.read_text(encoding="utf-8")
    assert "# 既存ブリーフィング" in text  # original content preserved
    assert "## 追記: QA チャット (2026-05-30)" in text
    assert "半導体リスクは？" in text
    assert "TSMC の地政学…" in text


async def test_chat_notion_import_creates_local_briefing_when_missing(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    """When no briefing file exists for the date, it is created with the Q&A."""
    _seed_notion_creds()
    factory = _fake_run_factory(
        stdout=_stream_json_appended("done https://www.notion.so/abc"),
        returncode=0,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )

    assert response.status_code == 200
    created = local_briefing_dir / "briefing_2026-05-30.md"
    assert created.exists()
    assert "Q?" in created.read_text(encoding="utf-8")


async def test_chat_notion_import_appends_locally_twice_for_two_saves(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    """Two saves for the same date append two blocks in call order rather than
    overwriting each other."""
    _seed_notion_creds()
    factory = _fake_run_factory(
        stdout=_stream_json_appended("done https://www.notion.so/abc"),
        returncode=0,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    for q, a in (("最初の質問", "最初の回答"), ("次の質問", "次の回答")):
        response = await authed_client.post(
            "/api/chat/notion-import",
            json={"date": "2026-05-30", "question": q, "answer": a},
        )
        assert response.status_code == 200

    text = (local_briefing_dir / "briefing_2026-05-30.md").read_text(encoding="utf-8")
    assert text.count("## 追記: QA チャット (2026-05-30)") == 2
    assert text.index("最初の質問") < text.index("次の質問")


async def test_chat_notion_import_reports_local_failure_in_response(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir, caplog
):
    """A local-write OSError must not fail the successful Notion save, but it
    must be surfaced to the client instead of only being logged."""
    import logging

    _seed_notion_creds()
    factory = _fake_run_factory(
        stdout=_stream_json_appended("done https://www.notion.so/abc"),
        returncode=0,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    def _boom(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr("web.routers.chat._append_to_local_briefing", _boom)

    with caplog.at_level(logging.WARNING):
        response = await authed_client.post(
            "/api/chat/notion-import",
            json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["url"] == "https://www.notion.so/abc"
    assert payload["local_saved"] is False
    assert "disk full" in payload["local_error"]
    assert not (local_briefing_dir / "briefing_2026-05-30.md").exists()
    assert "failed to append Q&A to local briefing" in caplog.text


async def test_chat_notion_import_appends_locally_when_cli_exits_nonzero(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    """The local mirror is written even when the Notion skill run fails, so a
    Q&A is never lost just because the CLI blew up."""
    _seed_notion_creds()
    factory = _fake_run_factory(stdout="", stderr="boom", returncode=1)
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "落ちたときの質問", "answer": "落ちたときの回答"},
    )

    assert response.status_code == 502
    text = (local_briefing_dir / "briefing_2026-05-30.md").read_text(encoding="utf-8")
    assert "落ちたときの質問" in text
    assert "落ちたときの回答" in text
    # The error detail tells the operator the answer survived locally.
    assert "briefing_2026-05-30.md" in response.json()["detail"]


async def test_chat_notion_import_reports_local_failure_in_error_detail(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    """When both destinations fail, the HTTP detail must say the local mirror
    failed too — the operator would otherwise assume the Q&A is safe on disk."""
    _seed_notion_creds()
    factory = _fake_run_factory(stdout="", stderr="boom", returncode=1)
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    def _boom(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr("web.routers.chat._append_to_local_briefing", _boom)

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "両方失敗の質問", "answer": "両方失敗の回答"},
    )

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "The local briefing save also failed: disk full" in detail
    assert "saved locally" not in detail
    assert not (local_briefing_dir / "briefing_2026-05-30.md").exists()


async def test_chat_notion_import_error_detail_falls_back_when_oserror_has_no_message(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    """An OSError that stringifies to "" must not leave a bare "failed: ." tail."""
    _seed_notion_creds()
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: None)

    def _boom(*_a, **_kw):
        raise OSError()

    monkeypatch.setattr("web.routers.chat._append_to_local_briefing", _boom)

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "無言エラー質問", "answer": "無言エラー回答"},
    )

    assert response.status_code == 502
    assert "The local briefing save also failed: unknown error" in response.json()["detail"]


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


async def test_chat_notion_import_appends_locally_when_no_notion_page(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    """404 (no briefing page in Notion) still leaves the Q&A on disk."""
    _seed_notion_creds()
    factory = _fake_run_factory(
        stdout=_stream_json_result("対象ページが見つかりませんでした"),
        returncode=0,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "ページ無し質問", "answer": "ページ無し回答"},
    )

    assert response.status_code == 404
    text = (local_briefing_dir / "briefing_2026-05-30.md").read_text(encoding="utf-8")
    assert "ページ無し質問" in text
    assert "briefing_2026-05-30.md" in response.json()["detail"]


async def test_chat_notion_import_appends_locally_on_subprocess_timeout(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    import subprocess as sp

    _seed_notion_creds()

    def raise_timeout(*a, **kw):
        raise sp.TimeoutExpired(cmd=a[0] if a else [], timeout=120)

    monkeypatch.setattr("web.routers.chat.subprocess.run", raise_timeout)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "タイムアウト質問", "answer": "タイムアウト回答"},
    )

    assert response.status_code == 502
    text = (local_briefing_dir / "briefing_2026-05-30.md").read_text(encoding="utf-8")
    assert "タイムアウト質問" in text


async def test_chat_notion_import_appends_locally_when_credentials_missing(
    authed_client, isolated_keyring, clear_credential_env, local_briefing_dir
):
    """Local markdown is the operator-owned artifact: it is written even when
    Notion is not configured at all."""
    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "未設定質問", "answer": "未設定回答"},
    )

    assert response.status_code == 400
    text = (local_briefing_dir / "briefing_2026-05-30.md").read_text(encoding="utf-8")
    assert "未設定質問" in text
    assert "未設定回答" in text


async def test_chat_notion_import_appends_locally_when_claude_binary_missing(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: None)

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "CLI 無し質問", "answer": "CLI 無し回答"},
    )

    assert response.status_code == 502
    text = (local_briefing_dir / "briefing_2026-05-30.md").read_text(encoding="utf-8")
    assert "CLI 無し質問" in text


async def test_chat_notion_import_defaults_to_sonnet_model(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    factory = _fake_run_factory(
        stdout=_stream_json_result("done https://www.notion.so/abc"),
        returncode=0,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )

    cmd = factory.calls[0]["cmd"]
    assert cmd[cmd.index("--model") + 1] == "sonnet"


async def test_chat_notion_import_rejects_unknown_model(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")
    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!", "model": "gpt-4"},
    )
    assert response.status_code == 422


async def test_chat_notion_import_404_when_skill_reports_no_briefing_page(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    # Skill ran cleanly (rc=0) but the result text contains no Notion URL —
    # SKILL.md mandates this when the page isn't found.
    factory = _fake_run_factory(
        stdout=_stream_json_result(
            "対象ページが見つかりませんでした: マーケットブリーフィング — 2026-05-30"
        ),
        returncode=0,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )
    assert response.status_code == 404
    # Skill's own report is echoed verbatim so the operator sees why.
    assert "2026-05-30" in response.json()["detail"]
    assert "対象ページが見つかりません" in response.json()["detail"]


async def test_chat_notion_import_502_when_cli_exits_nonzero(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    factory = _fake_run_factory(
        stdout="",
        stderr="claude: authentication failed",
        returncode=1,
    )
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )
    assert response.status_code == 502
    assert "rc=1" in response.json()["detail"]


async def test_chat_notion_import_502_when_claude_binary_missing(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: None)

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )
    assert response.status_code == 502
    assert "claude CLI not found" in response.json()["detail"]


async def test_chat_notion_import_502_on_subprocess_timeout(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    import subprocess as sp
    _seed_notion_creds()

    def raise_timeout(*a, **kw):
        raise sp.TimeoutExpired(cmd=a[0] if a else [], timeout=120)

    monkeypatch.setattr("web.routers.chat.subprocess.run", raise_timeout)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )
    assert response.status_code == 502
    assert "did not finish" in response.json()["detail"]


async def test_chat_notion_import_rejects_invalid_date(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")
    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "../foo", "question": "Q?", "answer": "A!"},
    )
    assert response.status_code == 422


async def test_chat_notion_import_rejects_empty_answer(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir
):
    _seed_notion_creds()
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")
    response = await authed_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": ""},
    )
    assert response.status_code == 422


async def test_chat_notion_import_requires_bearer(async_client):
    response = await async_client.post(
        "/api/chat/notion-import",
        json={"date": "2026-05-30", "question": "Q?", "answer": "A!"},
    )
    assert response.status_code == 401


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


# --- notion-import working directory (#485) ---


def test_skill_workdir_defaults_to_repo_root(monkeypatch):
    from src import paths
    from web.routers.chat import REPO_ROOT, _skill_workdir

    monkeypatch.setattr(paths, "DATA_HOME", paths.APP_ROOT)
    assert _skill_workdir() == REPO_ROOT


def test_skill_workdir_follows_data_home(monkeypatch, tmp_path):
    """The skill writes ``output/<slug>_<date>.md`` relative to its cwd, so a
    relocated data home must be the cwd or the file lands in the package."""
    from src import paths
    from web.routers.chat import _skill_workdir

    monkeypatch.setattr(paths, "DATA_HOME", tmp_path)
    assert _skill_workdir() == tmp_path


async def test_chat_command_carries_the_tool_limits(authed_client, briefing_setup, monkeypatch):
    """#639: the Q&A command restricts tools and loads no MCP server."""
    factory = _make_popen()
    monkeypatch.setattr("web.routers.chat.subprocess.Popen", factory)

    await _post_and_drain_stream(authed_client, {"date": "2026-05-30", "question": "q"})

    cmd = factory.calls[0][0]
    assert cmd[cmd.index("--tools") + 1] == "WebSearch"
    assert "--strict-mcp-config" in cmd


async def test_chat_notion_import_moves_only_markdown_output_out(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir, tmp_path
):
    _seed_notion_creds()
    dest = tmp_path / "dest"
    monkeypatch.setattr("web.routers.chat._skill_workdir", lambda: dest)
    outside = tmp_path / "secret.md"
    outside.write_text("secret", encoding="utf-8")

    def run(cmd, **kwargs):
        out = Path(kwargs["cwd"]) / "output"
        out.mkdir()
        (out / "chat-2026-05-30_2026-05-30.md").write_text("saved", encoding="utf-8")
        (out / "evil.py").write_text("x", encoding="utf-8")
        (out / "link.md").symlink_to(outside)
        (Path(kwargs["cwd"]) / "stray.md").write_text("x", encoding="utf-8")
        return _fake_run_factory(stdout=_stream_json_appended("https://www.notion.so/p1"))(cmd, **kwargs)

    monkeypatch.setattr("web.routers.chat.subprocess.run", run)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import", json={"date": "2026-05-30", "question": "q", "answer": "a"}
    )

    assert response.status_code == 200
    assert [p.name for p in (dest / "output").iterdir()] == ["chat-2026-05-30_2026-05-30.md"]
    assert list(paths.STATE_DIR.iterdir()) == []


async def test_chat_notion_import_502_when_the_skill_is_not_installed(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir, notion_skill
):
    _seed_notion_creds()
    notion_skill.unlink()
    factory = _fake_run_factory()
    monkeypatch.setattr("web.routers.chat.subprocess.run", factory)
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import", json={"date": "2026-05-30", "question": "q", "answer": "a"}
    )

    assert response.status_code == 502
    assert "notion-import" in response.json()["detail"]
    assert "saved locally" in response.json()["detail"]
    assert factory.calls == []


@pytest.mark.parametrize(
    "stdout",
    [
        # Stopped without writing, but linked a near-miss page (what happened).
        _stream_json_result("追記していません。候補: https://www.notion.so/near-miss"),
        _stream_json_appended("失敗: https://www.notion.so/p1", is_error=True),
        _stream_json_appended("作成のみ: https://www.notion.so/p1", tool="notion-create-pages"),
        _stream_json_appended("検索のみ: https://www.notion.so/p1", tool="notion-search"),
    ],
)
async def test_chat_notion_import_is_not_success_without_a_page_update(
    authed_client, isolated_keyring, clear_credential_env, monkeypatch, local_briefing_dir, stdout
):
    _seed_notion_creds()
    monkeypatch.setattr("web.routers.chat.subprocess.run", _fake_run_factory(stdout=stdout))
    monkeypatch.setattr("web.routers.chat.shutil.which", lambda _: "/fake/bin/claude")

    response = await authed_client.post(
        "/api/chat/notion-import", json={"date": "2026-05-30", "question": "q", "answer": "a"}
    )

    assert response.status_code == 404
    assert "saved locally" in response.json()["detail"]
