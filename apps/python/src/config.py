"""Module that loads briefing.json and xss_intel.json.

The briefing config schema is defined once as Pydantic v2 models and shared by
both ``/api/config`` and ``load_config()``. Inheritance structure:

- ``BriefingFileConfig`` — the part writable in ``briefing.json`` (publishable).
  Re-exported from ``web.schemas`` as ``BriefingConfigSchema`` for the
  ``/api/config`` input/output schema.
- ``BriefingConfig`` — extends ``BriefingFileConfig`` with the 4 credential
  fields injected from env. Runtime consumers (handler / generator / notifier)
  receive this one.

Input validation (non-empty ``tickers`` / ``watch_sectors``, etc.) is
consolidated in Pydantic. ``load_config()`` wraps ``pydantic.ValidationError``
in ``ValueError`` to keep the public contract.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src import paths
from src.credentials import get_credential
from src.logger import get_logger

logger = get_logger(__name__)

def dotenv_files() -> list[Path]:
    """Return the .env files to load, in order.

    Clone layout: the repo-root .env (two levels above apps/python/). With a
    relocated data home (``BRIEF_LENS_HOME``) only the data-home .env is used —
    load_dotenv never overrides a variable that is already set, so also
    loading the repo file first would silently shadow the data-home values.
    """
    return paths.dotenv_paths()


# Since credentials.get_credential() prefers values already in the keychain,
# .env acts as the fallback when a key is not registered in the keychain.
for _env_file in dotenv_files():
    load_dotenv(_env_file)

CONFIG_PATH = Path(os.getenv("BRIEFING_CONFIG_PATH", str(paths.CONFIG_DIR / "briefing.json")))
XSS_INTEL_CONFIG_PATH = paths.CONFIG_DIR / "xss_intel.json"


class Conflict(BaseModel):
    name: str
    affected_sectors: list[str]
    related_tickers: list[str] = Field(default_factory=list)
    notes: str | None = None
    # English search query for the local-LLM path pre-fetch (#153). Searching by
    # Japanese topic name tends to hit standing index pages, so prefer this when set.
    query_en: str | None = None


class GeopoliticalConfig(BaseModel):
    conflicts: list[Conflict] = Field(default_factory=list)


class PortfolioConfig(BaseModel):
    tickers: list[str] = Field(min_length=1)
    themes: list[str]


class FxPair(BaseModel):
    """One currency pair tracked alongside the holdings."""

    model_config = ConfigDict(extra="forbid")

    # yfinance symbol for the pair, e.g. "JPY=X" (USD/JPY) or "EURJPY=X".
    symbol: str
    # Display label used in the prompt, e.g. "USD/JPY". The USD/JPY pair is
    # identified by this label carrying both "USD" and "JPY".
    label: str
    # Optional reference band the owner judges the rate against.
    band_low: float | None = None
    band_high: float | None = None


class FxConfig(BaseModel):
    """FX tracking settings. Absent/empty ``pairs`` disables the feature.

    A portfolio held mostly in one foreign currency experiences a different
    return than the one its holdings quote, so the briefing needs the rate both
    to frame standing risk and to convert each move.
    """

    model_config = ConfigDict(extra="forbid")

    pairs: list[FxPair] = Field(default_factory=list)
    # Share of the portfolio denominated in USD (0-1). Only used to render the
    # what-if table; omit to leave the portfolio's size out of the prompt.
    usd_asset_share: float | None = Field(default=None, ge=0, le=1)
    # USD/JPY levels to show portfolio-level impact for, e.g. [150, 140, 130].
    scenario_rates: list[float] = Field(default_factory=list)


class WatchSector(BaseModel):
    sector: str
    tickers: list[str] = Field(min_length=1)
    notes: str | None = None


class WatchEvent(BaseModel):
    name: str
    trigger: str
    affected_sectors: list[str]
    related_tickers: list[str] = Field(default_factory=list)
    notes: str | None = None


class ObsidianConfig(BaseModel):
    """Optional Obsidian vault integration settings (journal sync + chat RAG)."""

    model_config = ConfigDict(extra="forbid")

    vault_path: str
    journal_subdir: str = "journal"
    exclude_dirs: list[str] = Field(
        default_factory=lambda: [".obsidian", ".trash", "templates"]
    )


class JournalChatConfig(BaseModel):
    """Journal chat settings (#414).

    ``trusted_write_dirs`` lists directories the Journal brainstorm chat is
    allowed to write to without an interactive permission prompt (the ``claude``
    CLI denies writes outside its default scope outright in headless ``-p``
    mode — there is no prompt to approve later). Empty by default so existing
    installs see unchanged (no elevated write access) behavior.
    """

    model_config = ConfigDict(extra="forbid")

    trusted_write_dirs: list[str] = Field(default_factory=list)


class SpeechConfig(BaseModel):
    """Spoken briefing settings (#517).

    The script text is always written; ``audio`` additionally turns it into an
    ``.m4a`` with macOS ``say``. Off by default, so installs without a TTS
    engine see no new subprocess.
    """

    model_config = ConfigDict(extra="forbid")

    audio: bool = False
    # A ``say -v`` voice name (e.g. "Kyoko"); None = the system voice.
    voice: str | None = None
    # Upper bound on the script length; trimmed by whole sentences. None = full.
    max_chars: int | None = Field(default=None, ge=1)


class SlidesConfig(BaseModel):
    """Marp slide deck settings (#518)."""

    model_config = ConfigDict(extra="forbid")

    # Claims per slide; a story is cut there, geopolitics / sectors continue.
    max_claims: int = Field(default=3, ge=1)


class BriefingFileConfig(BaseModel):
    """The part expressed in ``briefing.json``. Contains no credentials.

    Shaped so it can be used directly and safely as ``/api/config`` input/output.
    ``extra="forbid"`` rejects briefing.json typos (e.g. ``watch_evens``) at load
    time instead of silently dropping them."""

    model_config = ConfigDict(extra="forbid")

    # Model ID passed to the claude CLI (optional). DEFAULT_MODEL if unset.
    # Precedence: CLAUDE_MODEL env > this config value > DEFAULT_MODEL (see claude_runner.get_model).
    model: str | None = None
    # Passed as --fallback-model: the CLI switches to it when ``model`` is
    # unavailable or overloaded. Comma-separated to try several in order.
    # Precedence: CLAUDE_FALLBACK_MODEL env > this config value > none.
    fallback_model: str | None = None
    portfolio: PortfolioConfig
    # Optional FX tracking. Default (no pairs) leaves the briefing USD-only.
    fx: FxConfig = Field(default_factory=FxConfig)
    geopolitical: GeopoliticalConfig = Field(default_factory=GeopoliticalConfig)
    watch_sectors: list[WatchSector] = Field(min_length=1)
    watch_events: list[WatchEvent] = Field(default_factory=list)
    # Optional Obsidian vault integration. None = feature disabled.
    obsidian: ObsidianConfig | None = None
    journal_chat: JournalChatConfig = Field(default_factory=JournalChatConfig)
    speech: SpeechConfig = Field(default_factory=SpeechConfig)
    slides: SlidesConfig = Field(default_factory=SlidesConfig)


class BriefingConfig(BriefingFileConfig):
    """For runtime use: the file part + credentials via env.

    The inheritance order matters: because it extends ``BriefingFileConfig``
    (the file shape), narrowing to the ``BriefingFileConfig`` view when passing
    to the API ensures secrets do not leak."""

    discord_token: str = ""
    discord_channel_id: str = ""
    notion_api_key: str = ""
    notion_database_id: str = ""


def load_config() -> BriefingConfig:
    """Build and return a BriefingConfig from briefing.json and env vars.

    Pydantic's ``ValidationError`` is wrapped in ``ValueError`` for backward
    compatibility — existing callers (the CLI startup path that calls load_config
    directly, tests/test_config.py) expect ``ValueError``. The error message
    extracts only the first violation into an "at <loc>: <msg>" form (Pydantic's
    default full stringification is hard to read as a startup log)."""
    raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    try:
        return BriefingConfig(
            **raw,
            discord_token=get_credential("DISCORD_TOKEN") or "",
            discord_channel_id=get_credential("CHANNEL_ID") or "",
            notion_api_key=get_credential("NOTION_API_KEY") or "",
            notion_database_id=get_credential("NOTION_DATABASE_ID") or "",
        )
    except ValidationError as e:
        first = e.errors()[0]
        loc = ".".join(str(x) for x in first["loc"])
        raise ValueError(
            f"briefing.json validation failed at {loc}: {first['msg']}"
        ) from e


def get_journal_notion_credentials() -> tuple[str, str]:
    """Return (api_key, database_id) for Journal <-> Notion sync.

    Unlike CONFIG, this reads credentials directly and does not require
    briefing.json to exist — Journal sync is independent of the briefing batch.
    """
    return (
        get_credential("NOTION_API_KEY") or "",
        get_credential("NOTION_DATABASE_ID_JOURNAL") or "",
    )


def get_obsidian_config() -> ObsidianConfig | None:
    """Return the ``obsidian`` section of briefing.json, or None when disabled.

    Best-effort by design: a missing briefing.json, a validation error, or an
    absent ``obsidian`` section all mean "feature off" — callers (journal sync,
    chat RAG, CLI) must not fail because of Obsidian configuration. A missing
    file is expected (briefing.json is optional, see CLAUDE.md), so only
    unexpected errors (e.g. a validation error in an existing file) are logged.
    """
    try:
        return load_config().obsidian
    except FileNotFoundError:
        return None
    except Exception:
        logger.warning("get_obsidian_config: briefing.json could not be loaded", exc_info=True)
        return None


def get_fx_scenario_rates() -> list[float]:
    """Return ``fx.scenario_rates`` from briefing.json, or an empty list.

    Best-effort like ``get_obsidian_config()``: the portfolio snapshot runs
    without briefing.json, so callers fall back to their own defaults rather
    than failing. Sharing this section is what keeps the briefing's FX
    scenarios and the snapshot's from drifting apart.
    """
    try:
        return list(load_config().fx.scenario_rates)
    except FileNotFoundError:
        return []
    except Exception:
        logger.warning("get_fx_scenario_rates: briefing.json could not be loaded", exc_info=True)
        return []


def get_journal_chat_trusted_write_dirs() -> list[str]:
    """Return Journal chat's trusted write directories, ``~`` expanded.

    Best-effort like ``get_obsidian_config()``: a missing briefing.json or a
    validation error both mean "nothing trusted yet" (empty list), which
    matches the claude CLI's existing default-deny behavior for writes
    outside its scope — callers must not fail because of this optional config.
    """
    try:
        dirs = load_config().journal_chat.trusted_write_dirs
    except FileNotFoundError:
        return []
    except (ValueError, json.JSONDecodeError):
        # ValueError covers load_config()'s wrapped ValidationError;
        # JSONDecodeError (a ValueError subclass) covers malformed JSON.
        logger.warning(
            "get_journal_chat_trusted_write_dirs: briefing.json could not be loaded",
            exc_info=True,
        )
        return []
    return [str(Path(d).expanduser()) for d in dirs]


_CONFIG_CACHE: BriefingConfig | None = None

_CREDENTIAL_FIELDS = {
    "discord_token": "DISCORD_TOKEN",
    "discord_channel_id": "CHANNEL_ID",
    "notion_api_key": "NOTION_API_KEY",
    "notion_database_id": "NOTION_DATABASE_ID",
}


def refresh_credentials() -> None:
    """Re-read credentials into an already loaded ``CONFIG``.

    In place, because modules such as ``src.handler`` hold on to the object.
    """
    if _CONFIG_CACHE is None:
        return
    for attr, name in _CREDENTIAL_FIELDS.items():
        setattr(_CONFIG_CACHE, attr, get_credential(name) or "")


def __getattr__(name: str) -> BriefingConfig:
    """Lazy-evaluate ``CONFIG`` on first attribute access (PEP 562).

    Importing ``src.config`` no longer reads ``briefing.json`` at module-load
    time. The FastAPI web server can boot before that file exists — which is
    the whole point of ``/api/config`` (the operator manages the file via the
    API). Batch jobs that actually dereference ``CONFIG.portfolio`` etc. still
    hit ``FileNotFoundError`` at first access if the file is missing, which is
    the correct behavior for them — the briefing can't run without it.
    """
    if name == "CONFIG":
        global _CONFIG_CACHE
        if _CONFIG_CACHE is None:
            _CONFIG_CACHE = load_config()
        return _CONFIG_CACHE
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# XSS configs stay as dataclasses intentionally — they have no /api/config
# counterpart so the Pydantic schema-sharing argument doesn't apply.
@dataclass
class XssTargetsConfig:
    frameworks: list[str] = field(default_factory=list)
    libraries: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)


@dataclass
class XssIntelConfig:
    targets: XssTargetsConfig = field(default_factory=XssTargetsConfig)
    discord_token: str = ""
    discord_channel_id: str = ""
    notion_api_key: str = ""
    notion_database_id: str = ""


def load_xss_config() -> XssIntelConfig:
    """Build and return an XssIntelConfig from xss_intel.json and env vars."""
    raw = json.loads(XSS_INTEL_CONFIG_PATH.read_text(encoding="utf-8"))
    targets = XssTargetsConfig(**raw["targets"])

    return XssIntelConfig(
        targets=targets,
        discord_token=get_credential("DISCORD_TOKEN") or "",
        discord_channel_id=get_credential("CHANNEL_ID") or "",
        notion_api_key=get_credential("NOTION_API_KEY") or "",
        notion_database_id=get_credential("NOTION_DATABASE_ID") or "",
    )


_XSS_CONFIG: XssIntelConfig | None = None


def get_xss_config() -> XssIntelConfig:
    """Return XssIntelConfig as a singleton (loaded only on first access)."""
    global _XSS_CONFIG
    if _XSS_CONFIG is None:
        _XSS_CONFIG = load_xss_config()
    return _XSS_CONFIG
