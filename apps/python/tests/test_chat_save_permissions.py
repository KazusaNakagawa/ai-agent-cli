"""A briefing file created by a chat save is owner-only (#662)."""
import os
import stat
from unittest.mock import patch

import pytest

from web.routers.chat import _append_to_local_briefing

DAY = "2026-05-30"


@pytest.fixture(autouse=True)
def umask_022():
    previous = os.umask(0o022)
    yield
    os.umask(previous)


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def _save(directory, answer="a"):
    with patch("web.routers.chat.BRIEFING_DIR", directory):
        return _append_to_local_briefing(DAY, "q", answer)


def test_new_file_and_every_created_directory_are_private(tmp_path):
    path = _save(tmp_path / "output" / "briefing")

    assert _mode(path) == 0o600
    assert _mode(path.parent) == 0o700
    assert _mode(path.parent.parent) == 0o700


def test_second_save_appends_and_stays_private(tmp_path):
    _save(tmp_path / "briefing", "first")
    path = _save(tmp_path / "briefing", "second")

    text = path.read_text(encoding="utf-8")
    assert text.index("first") < text.index("second")
    assert _mode(path) == 0o600


def test_existing_modes_are_left_alone(tmp_path):
    """Loose paths are reported at startup, never changed silently."""
    directory = tmp_path / "briefing"
    directory.mkdir(mode=0o755)
    existing = directory / f"briefing_{DAY}.md"
    existing.write_text("body", encoding="utf-8")
    existing.chmod(0o644)

    path = _save(directory)

    assert path.read_text(encoding="utf-8").startswith("body")
    assert _mode(path) == 0o644
    assert _mode(directory) == 0o755


def test_unwritable_target_raises_oserror(tmp_path):
    blocker = tmp_path / "briefing"
    blocker.write_text("not a directory", encoding="utf-8")

    with pytest.raises(OSError):
        _save(blocker)
