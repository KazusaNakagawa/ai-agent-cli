"""Persist one JSON record per workflow run (#455).

Layout: ``output/workflow/runs/{workflow_id}/{run_id}.json``, one entry per file
like ``src/journal_store.py``. ``RunRecord.results`` is left out — it can hold a
whole briefing body, and these files are meant to be kept indefinitely. The one
exception is a run ``awaiting_approval``: ``resume`` can only continue it if the
earlier steps' results survive the process, so they are written for as long as
the run is parked (#456) and dropped when it finishes.

Writing is best-effort: a record that cannot be written is logged and dropped,
never allowed to turn a successful run into a failed one. A parked run is the
exception — losing its record would lose the run, so that write is ``strict``.
"""
from __future__ import annotations

import dataclasses
import json
import re

from src import paths
from src.logger import get_logger
from src.private_files import write_private_text
from src.workflow.approval import ApprovalError
from src.workflow.model import RunRecord, StepRecord

logger = get_logger(__name__)

RUNS_DIR = paths.OUTPUT_DIR / "workflow" / "runs"

# Matches ``runner._new_run_id``. Checked before a run id touches the filesystem.
RUN_ID_RE = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")


def record_to_dict(record: RunRecord) -> dict:
    """Serializable form of ``record``; ``results`` only while awaiting approval."""
    data = dataclasses.asdict(record)
    if record.status != "awaiting_approval":
        data.pop("results")
    return data


def _check_results_serializable(record: RunRecord) -> None:
    """Raise ``ApprovalError`` naming the first step whose result is not JSON."""
    for step_id, value in record.results.items():
        try:
            json.dumps(value)
        except (TypeError, ValueError) as exc:
            raise ApprovalError(
                f"cannot pause {record.workflow_id!r} for approval: the result of step "
                f"{step_id!r} is not JSON-serializable ({exc}); steps before an approval "
                "step must return plain JSON values"
            ) from exc


def _write(record: RunRecord) -> None:
    path = RUNS_DIR / record.workflow_id / f"{record.run_id}.json"
    # default=str: inputs are caller-supplied and need not be JSON types.
    text = json.dumps(record_to_dict(record), ensure_ascii=False, indent=2, default=str)
    write_private_text(path, text + "\n")


def save_run(record: RunRecord, *, strict: bool = False) -> None:
    """Write ``record`` to its run file.

    Best-effort by default: any failure is logged as a warning. With ``strict``
    the failure propagates instead, and a result that cannot be serialized is an
    ``ApprovalError``.
    """
    if strict:
        _check_results_serializable(record)
        _write(record)
        return
    try:
        _write(record)
    except Exception as exc:  # noqa: BLE001 — best-effort by design
        logger.warning(
            "run record not written: %s (run_id=%s): %s", record.workflow_id, record.run_id, exc
        )


def load_run(run_id: str) -> RunRecord:
    """Load a persisted run by id.

    Raises ``ValueError`` for a malformed id and ``FileNotFoundError`` when no
    record exists.
    """
    if not RUN_ID_RE.fullmatch(run_id):
        raise ValueError(f"invalid run id {run_id!r}")
    matches = sorted(RUNS_DIR.glob(f"*/{run_id}.json"))
    if not matches:
        raise FileNotFoundError(run_id)
    data = json.loads(matches[0].read_text(encoding="utf-8"))
    steps = [StepRecord(**step) for step in data.pop("steps", [])]
    return RunRecord(steps=steps, **data)
