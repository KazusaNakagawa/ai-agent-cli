"""One run of a workflow at a time, across processes (#464).

``flock`` rather than a lock file that is created and deleted: the OS drops the
lock when the process dies, so a killed run cannot leave a stale one behind.
The files stay on disk; only the lock on them matters.
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

try:
    import fcntl
except ImportError:  # no flock on this platform: runs are not serialized
    fcntl = None

from src import paths
from src.private_files import PRIVATE_FILE_MODE, ensure_private_dir

LOCK_DIR = paths.OUTPUT_DIR / "workflow" / "locks"


@contextmanager
def run_lock(workflow_id: str) -> Iterator[bool]:
    """Yield True while holding the workflow's lock, False if another run has it."""
    if fcntl is None:
        yield True
        return
    ensure_private_dir(LOCK_DIR)
    fd = os.open(LOCK_DIR / f"{workflow_id}.lock", os.O_WRONLY | os.O_CREAT, PRIVATE_FILE_MODE)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)  # closing the descriptor releases the lock
