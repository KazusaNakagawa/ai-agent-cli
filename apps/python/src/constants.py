import re

from src import paths

# Claude model
DEFAULT_MODEL = "claude-haiku-4-5-20251001"

# Claude CLI timeouts (seconds)
# One uniform budget for every run_claude() call. WebSearch-heavy prompts have a
# long tail: observed durations range 110-422s, and the previous 480s budget left
# only ~1.15x headroom over the worst case, so an outlier run discarded several
# minutes of billed work (2026-07-26 briefing). 900s covers the tail without
# adding retries, which would re-run the whole prompt from scratch.
TIMEOUT_CLAUDE_DEFAULT = 900
TIMEOUT_BRIEFING_MAIN = TIMEOUT_CLAUDE_DEFAULT
TIMEOUT_BRIEFING_SECTORS = TIMEOUT_CLAUDE_DEFAULT
TIMEOUT_BRIEFING_HOLDINGS = TIMEOUT_CLAUDE_DEFAULT
TIMEOUT_WEEKLY_SUMMARY = TIMEOUT_CLAUDE_DEFAULT

# Claude CLI retry policy (5xx transient errors only)
RETRY_MAX_ATTEMPTS = 3
RETRY_BASE_DELAY = 5.0  # seconds; first retry waits this long
RETRY_BACKOFF_FACTOR = 3.0  # 5s -> 15s -> 45s

# Briefing calls (main analysis + sector sweep) get a tighter retry budget:
# each attempt re-runs the full WebSearch prompt from scratch (~$0.6-$0.9 per
# attempt observed), so the module default of 3 would triple worst-case token
# spend on a string of transient errors.
RETRY_MAX_ATTEMPTS_BRIEFING = 2
# BriefScript holdings (#504): attempts for output that parses but fails the
# Pydantic cross-field checks. The retry prompt carries the validation error.
# Separate from RETRY_MAX_ATTEMPTS_BRIEFING, which covers transient API errors.
BRIEFSCRIPT_VALIDATION_MAX_ATTEMPTS = 2

# Log retention
LOG_RETENTION_DAYS = 7

# Usage log (log/usage/*.jsonl) retention. When False, _purge_old_logs is skipped
# and every daily file is kept indefinitely — the Usage dashboard's "All time"
# range is only meaningful with the full history, and rotating on
# LOG_RETENTION_DAYS silently capped it at ~8 days (#428). Volume is ~0.5-3.5 KB
# per day, i.e. under 1 MB/year, so unbounded retention is cheap. Deliberately
# separate from LOG_RETENTION_DAYS so app-log rotation can change on its own.
USAGE_LOG_ROTATION_ENABLED = False

# Weekly recap lookback window (briefing pages + Notion comment ingestion, #396)
WEEKLY_WINDOW_DAYS = 7
# ISO weekday the recap runs on (1=Mon … 7=Sun). It is the workflow's guard, not
# a caller's job: `workflow run weekly` is safe to invoke any day and acts only
# on this one. Pass --force to run it off-schedule.
WEEKLY_RECAP_WEEKDAY = 5

# Output directory for MD output
OUTPUT_DIR = paths.OUTPUT_DIR
BRIEFING_OUTPUT_DIR = OUTPUT_DIR / "briefing"
# BriefScript IR of each briefing (#513). A subdirectory so the briefing RAG
# index, which reads every allowlisted file under BRIEFING_OUTPUT_DIR, skips it.
BRIEFING_IR_SUBDIR = "ir"
# Salvaged text from claude CLI calls that ultimately failed (see run_claude)
PARTIAL_OUTPUT_DIR = OUTPUT_DIR / "partial"
# Spoken briefing script and optional audio (#517). Outside BRIEFING_OUTPUT_DIR
# so the briefing RAG index does not read the same content twice.
SPEECH_OUTPUT_DIR = OUTPUT_DIR / "speech"
# Marp slide deck of each briefing (#518), outside BRIEFING_OUTPUT_DIR for the
# same reason as the speech script.
SLIDES_OUTPUT_DIR = OUTPUT_DIR / "slides"
# Upper bound for one ``say`` run; a full briefing takes well under a minute.
TIMEOUT_SPEECH_AUDIO = 300
# Portfolio comparison charts (bin/chart.sh and the briefing's chart step)
CHART_OUTPUT_DIR = OUTPUT_DIR / "charts"

# Lookback for the chart attached to the daily briefing. A year is long enough
# for a trend to be visible and short enough that a single day's move still
# reads on the line — the 3mo CLI default is too short for the former.
BRIEFING_CHART_PERIOD = "1y"

# Briefing local MD retention (number of newest dated files to keep)
BRIEFING_MD_RETENTION_DAYS = 7

# Raw inputs (imported bank CSVs, unreferenced chat/journal uploads) are deleted
# this many days after processing (#605, policy in #598). Recovery for a
# statement is re-downloading it from the bank; the ledger keeps every row.
INPUT_RETENTION_DAYS = 3
# When False, _prune_old is skipped and all dated files are kept indefinitely
BRIEFING_MD_ROTATION_ENABLED = False
# When True, skip the pipeline if today's briefing MD already exists (prevents
# duplicate runs from LaunchAgent wake-from-sleep + manual invocation overlap).
# Set to False or pass --force on the CLI to re-run on the same day.
BRIEFING_SKIP_IF_EXISTS: bool = True

# Notion
NOTION_CHAR_LIMIT = 2000
# Matches **bold** or the opening of a link, "[label](https://". The rest of the
# URL is found with str.find: matching it here, or allowing "[" in the label,
# rescans the line from every "[" (CodeQL py/polynomial-redos).
NOTION_INLINE_RE = re.compile(r"\*\*(.+?)\*\*|\[([^\[\]]+)\]\((https?://)")
NOTION_LABEL_COLON_RE = re.compile(r"^([-*]\s+|(\d+)\.\s+)?([^：\n]{1,30}：)(.+)")
NOTION_LIST_TYPES = {"numbered_list_item", "bulleted_list_item"}
NOTION_INDENT_RE = re.compile(r"^( {2,}|\t)([-*]|\d+\.)\s+(.*)")
NOTION_HEADING_RE = re.compile(r"^#{1,}\s")
