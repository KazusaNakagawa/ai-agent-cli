import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Tests load tests/config/briefing.json, never the real config. The env var must
# be set before src.config is imported, so it lives at the top of conftest.
os.environ.setdefault("BRIEFING_CONFIG_PATH", str(Path(__file__).parent / "config" / "briefing.json"))

# Never read the developer's real investment_policy.json: the "no policy file"
# regression tests would otherwise see it. Points at a path that never exists;
# tests that need a policy set the env var to their own tmp file. Forced, not
# setdefault, so a developer's own setting cannot leak in.
os.environ["INVESTMENT_POLICY_PATH"] = str(Path(__file__).parent / "config" / "investment_policy.absent.json")

# Never touch the real OS Keychain from tests: on macOS a read prompts for the
# login password and blocks the run (#548). The fail backend raises instead of
# prompting, so a test that writes a credential without ``isolated_keyring``
# errors out rather than silently reading back None.
# Both lines are needed: the env var reaches child processes (and any keyring
# initialized later in this one); set_keyring() covers this process even if
# keyring was already initialized before conftest ran. Forced rather than
# setdefault so a developer's own PYTHON_KEYRING_BACKEND cannot override it.
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.fail.Keyring"

# Never reach the developer's Ollama or the real chroma index: the briefing
# pipeline's indexing step would embed every real briefing into
# apps/python/.chroma_db. Port 9 refuses at once and the step logs and goes on.
# Forced, not setdefault, so a developer's own settings cannot override it.
os.environ["OLLAMA_HOST"] = "http://127.0.0.1:9"
os.environ["LOCAL_LLM_CHROMA_PATH"] = tempfile.mkdtemp(prefix="pytest-chroma-")
atexit.register(shutil.rmtree, os.environ["LOCAL_LLM_CHROMA_PATH"], ignore_errors=True)

# Never write to the real log directory: tests log fake 529s and failed runs,
# which would make the real app.log misleading (#676). Set before any src module
# creates a logger; forced so a developer's own setting cannot override it.
os.environ["BRIEF_LENS_LOG_DIR"] = tempfile.mkdtemp(prefix="pytest-log-")
atexit.register(shutil.rmtree, os.environ["BRIEF_LENS_LOG_DIR"], ignore_errors=True)

import keyring
from keyring.backends import fail as _fail_keyring

keyring.set_keyring(_fail_keyring.Keyring())

import pytest
from httpx import ASGITransport, AsyncClient

from src import claude_rates, claude_runner, credentials, journal_store, state as state_mod, weekly_recap_state
from src.workflow import lock as workflow_lock
from src.workflow import record as workflow_record
from web import auth
from web.app import app

TEST_TOKEN = "test-token-123"

# Sample notion-import skill self-fire output (#409): the short completion
# report the skill returns instead of the real briefing when it hijacks a
# batch run. Shared across test_generator_briefing.py and test_handlers.py so
# both stay aligned to the same hijack scenario.
HIJACKED_SKILL_COMPLETION_REPORT = (
    "本日分のページを新規作成し追記しました。\n\n"
    "- ローカル: `output/my-world-briefing_2026-07-21.md`\n"
    "- Notion: https://www.notion.so/3a36396b8c4e8172abcce57f9b706ce4"
)


@pytest.fixture(autouse=True)
def reset_unpriced_warnings():
    """Clear the once-per-process unpriced-model warning cache between tests.

    Otherwise the first test to aggregate an unknown model silences the
    warning for every later test, making warning assertions order-dependent
    across this suite and scripts/tests/.
    """
    claude_rates.reset_unpriced_warnings()


@pytest.fixture(autouse=True)
def isolated_partial_output(monkeypatch, tmp_path):
    """Keep salvaged text from simulated claude failures out of the real output/partial."""
    monkeypatch.setattr(claude_runner, "PARTIAL_OUTPUT_DIR", tmp_path / "partial")


@pytest.fixture
def journal_dir(tmp_path, monkeypatch):
    """Point the journal store at a tmp dir."""
    d = tmp_path / "journal"
    monkeypatch.setattr(journal_store, "JOURNAL_DIR", d)
    return d


@pytest.fixture
def fixed_token(monkeypatch, tmp_path):
    """Pin auth.TOKEN_FILE to a tmp path with a known token."""
    token_file = tmp_path / "token"
    token_file.write_text(TEST_TOKEN)
    monkeypatch.setattr(auth, "TOKEN_FILE", token_file)
    monkeypatch.setattr(auth, "_token_cache", None, raising=False)


@pytest.fixture(autouse=True)
def isolated_keyring(monkeypatch):
    """Swap the keyring backend for an in-memory dict so tests never touch the real Keychain.

    Autouse together with ``clear_credential_env``: any test reaching a real
    integration (Journal Notion sync, Briefing notifier, Discord, ...) with the
    developer's own credentials would write to the real service (#546).
    Isolating the credential inputs covers every caller, however it imports.
    """
    store: dict[tuple[str, str], str] = {}

    class _Fake:
        def get_password(self, service, name):
            return store.get((service, name))

        def set_password(self, service, name, value):
            store[(service, name)] = value

        def delete_password(self, service, name):
            store.pop((service, name), None)

    monkeypatch.setattr(credentials, "_backend", _Fake())


@pytest.fixture(autouse=True)
def clear_credential_env(monkeypatch):
    """Strip inherited env values for allow-listed credentials so .env fallback can't leak in.

    ``src.config`` runs ``load_dotenv()`` at import, so the real ``.env`` is in
    ``os.environ`` before any test runs. Autouse for the reason given in
    ``isolated_keyring``; tests opt back in with ``monkeypatch.setenv``.
    """
    for name in credentials.ALLOWED_KEYS:
        monkeypatch.delenv(name, raising=False)
    # Tests rely on the env fallback; a developer's own strict mode must not leak in.
    monkeypatch.delenv(credentials.STRICT_ENV, raising=False)


@pytest.fixture
def isolated_state(monkeypatch, tmp_path):
    """Pin ``state.STATE_FILE`` to a tmp path so tests are independent of the
    host's ``~/.ai-agent/state.json``."""
    monkeypatch.setattr(state_mod, "STATE_FILE", tmp_path / "state.json")


@pytest.fixture(autouse=True)
def isolated_weekly_recap_state(monkeypatch, tmp_path):
    """Pin ``weekly_recap_state.STATE_FILE`` to a tmp path for every test.

    Autouse rather than opt-in: recording the delivered week is a side effect of
    ``weekly_handler.step_deliver_notion``, so any test that reaches the Notion
    delivery would otherwise overwrite the operator's real
    ``~/.ai-agent/weekly_recap.json`` and suppress their next real recap.
    """
    monkeypatch.setattr(weekly_recap_state, "STATE_FILE", tmp_path / "weekly_recap.json")


@pytest.fixture(autouse=True)
def isolated_workflow_runs(monkeypatch, tmp_path):
    """Keep run records out of the real output/ directory."""
    monkeypatch.setattr(workflow_record, "RUNS_DIR", tmp_path / "runs")


@pytest.fixture(autouse=True)
def isolated_workflow_locks(monkeypatch, tmp_path):
    """Keep run locks out of the real output/, where a live run may hold one."""
    monkeypatch.setattr(workflow_lock, "LOCK_DIR", tmp_path / "locks")


@pytest.fixture
async def async_client(fixed_token):
    """Bare httpx AsyncClient with no Authorization header. Use for 401 / unauth tests."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def authed_client(fixed_token):
    """httpx AsyncClient pre-loaded with the test Bearer token."""
    transport = ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
        yield client


@pytest.fixture
async def authed_client_no_raise(fixed_token):
    """Like authed_client but lets the app's unhandled exceptions bubble up as 5xx responses
    instead of being re-raised through the ASGI transport. Use for tests that simulate
    crash-paths inside route handlers."""
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}
    async with AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
        yield client
