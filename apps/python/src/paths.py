"""Single source of truth for where the app reads and writes files.

Writable data (config, output, log, input, session state) hangs off one data
home so an ``npx brief-lens`` install can keep user data outside the package:

- ``BRIEF_LENS_HOME`` set → everything lives under that directory.
- unset → the historical clone layout: data under ``apps/python/`` and session
  state under ``~/.ai-agent/``. Clone users and CI see no change.
- ``BRIEF_LENS_LOG_DIR`` set → logs go there instead of ``<data home>/log``.

Read-only assets shipped with the code (``prompts/``, ``bin/``, ``*.example``)
always resolve relative to the source tree.

Values are resolved once at import time, like the module-level constants they
replace; the launcher sets the env var before starting any process.
"""
import os
from collections.abc import Mapping
from pathlib import Path

HOME_ENV = "BRIEF_LENS_HOME"
LOG_DIR_ENV = "BRIEF_LENS_LOG_DIR"

# apps/python/ — the source tree root, used for read-only assets and as the
# default data home.
APP_ROOT = Path(__file__).resolve().parents[1]


def _env_home(env: Mapping[str, str]) -> Path | None:
    raw = env.get(HOME_ENV, "").strip()
    if not raw:
        return None
    return Path(raw).expanduser().resolve()


def resolve_data_home(env: Mapping[str, str] = os.environ) -> Path:
    """Return the root for config/output/log/input."""
    return _env_home(env) or APP_ROOT


def resolve_state_dir(env: Mapping[str, str] = os.environ) -> Path:
    """Return the directory for session state (token, state.json, ingest cursors)."""
    return _env_home(env) or Path.home() / ".ai-agent"


def resolve_log_dir(env: Mapping[str, str] = os.environ) -> Path:
    """Return the log directory: ``BRIEF_LENS_LOG_DIR`` if set, else ``<data home>/log``.

    The override exists so the test suite can keep its logs out of the real
    log directory without relocating the rest of the data home (#676).
    """
    raw = env.get(LOG_DIR_ENV, "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return resolve_data_home(env) / "log"


DATA_HOME = resolve_data_home()


def dotenv_paths() -> list[Path]:
    """Return the .env files the app loads (see ``config.dotenv_files``).

    Clone layout: the repo-root .env, i.e. the directory holding ``apps/``.
    Relocated data home: only ``$BRIEF_LENS_HOME/.env``.
    """
    if DATA_HOME != APP_ROOT:
        return [DATA_HOME / ".env"]
    return [APP_ROOT.parents[1] / ".env"]


CONFIG_DIR = DATA_HOME / "config"
OUTPUT_DIR = DATA_HOME / "output"
LOG_DIR = resolve_log_dir()
INPUT_DIR = DATA_HOME / "input"

STATE_DIR = resolve_state_dir()
TOKEN_FILE = STATE_DIR / "session-token"

PROMPTS_DIR = APP_ROOT / "prompts"
BIN_DIR = APP_ROOT / "bin"
EXAMPLE_CONFIG_DIR = APP_ROOT / "config"
