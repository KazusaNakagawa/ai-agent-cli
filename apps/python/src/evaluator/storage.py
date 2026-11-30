from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from src.constants import BRIEFING_OUTPUT_DIR, OUTPUT_DIR
from src.notifier.local_md import split_chat_entries

EVAL_DIR = OUTPUT_DIR / "eval"
CLAIMS_DIR = EVAL_DIR / "claims"
SCORES_DIR = EVAL_DIR / "scores"
REPORT_DIR = EVAL_DIR / "reports"
REPORT_PATH = EVAL_DIR / "report.html"  # latest report (always overwritten)


def dated_report_path(date_str: str) -> Path:
    return REPORT_DIR / f"report_{date_str}.html"

_BRIEFING_RE = re.compile(r"^briefing_(\d{4}-\d{2}-\d{2})\.md$")


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def briefing_path(date_str: str) -> Path:
    return BRIEFING_OUTPUT_DIR / f"briefing_{date_str}.md"


def read_briefing(date_str: str) -> str:
    """The day's briefing without the chat entries saved into the same file (#661)."""
    return split_chat_entries(briefing_path(date_str).read_text(encoding="utf-8"))[0]


def list_briefing_dates() -> list[str]:
    """Dates whose file holds a briefing; a chat-only file is not one."""
    if not BRIEFING_OUTPUT_DIR.exists():
        return []
    dates: list[str] = []
    for p in BRIEFING_OUTPUT_DIR.iterdir():
        m = _BRIEFING_RE.match(p.name)
        if not m:
            continue
        d = m.group(1)
        try:
            date.fromisoformat(d)  # exclude well-formed but calendar-invalid dates
        except ValueError:
            continue
        if not read_briefing(d).strip():
            continue
        dates.append(d)
    return sorted(dates)
