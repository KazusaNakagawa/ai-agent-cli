"""Persist one JSON record per workflow run (#455).

Layout: ``output/workflow/runs/{workflow_id}/{run_id}.json``, one entry per file
like ``src/journal_store.py``. ``RunRecord.results`` is left out — it can hold a
whole briefing body, and these files are meant to be kept indefinitely.

Writing is best-effort: a record that cannot be written is logged and dropped,
never allowed to turn a successful run into a failed one.
"""
from __future__ import annotations

import dataclasses
import json

from src import paths
from src.logger import get_logger
from src.private_files import write_private_text
from src.workflow.model import RunRecord

logger = get_logger(__name__)

RUNS_DIR = paths.OUTPUT_DIR / "workflow" / "runs"


def record_to_dict(record: RunRecord) -> dict:
    """Serializable form of ``record``, without the in-memory ``results``."""
    data = dataclasses.asdict(record)
    data.pop("results")
    return data


def save_run(record: RunRecord) -> None:
    """Write ``record`` to its run file; log a warning and return on any failure."""
    try:
        path = RUNS_DIR / record.workflow_id / f"{record.run_id}.json"
        # default=str: inputs are caller-supplied and need not be JSON types.
        text = json.dumps(record_to_dict(record), ensure_ascii=False, indent=2, default=str)
        write_private_text(path, text + "\n")
    except Exception as exc:  # noqa: BLE001 — best-effort by design
        logger.warning(
            "run record not written: %s (run_id=%s): %s", record.workflow_id, record.run_id, exc
        )
