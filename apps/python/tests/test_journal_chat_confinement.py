"""#639 review: Journal chat's file tools must stay out of the app and secrets.

``acceptEdits`` auto-approves writes in the working directory, so the turn runs
in an empty directory of its own, and a trusted directory overlapping the app
tree or the state directory is ignored.
"""
import stat
from pathlib import Path

import pytest

from src import chat_job_store, journal_store, paths
from web.routers import chat

pytestmark = pytest.mark.usefixtures("isolated_state")


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    d = tmp_path / "state"
    d.mkdir()
    monkeypatch.setattr(paths, "STATE_DIR", d)
    return d


def test_workdir_is_private_empty_and_outside_the_app(state_dir):
    workdir = chat._journal_workdir()
    assert workdir.parent == state_dir
    assert stat.S_IMODE(workdir.stat().st_mode) == 0o700
    assert not workdir.is_relative_to(paths.APP_ROOT)


def test_workdir_is_emptied_so_a_turn_cannot_plant_settings(state_dir):
    workdir = chat._journal_workdir()
    (workdir / ".claude").mkdir()
    (workdir / ".claude" / "settings.json").write_text("{}")
    (workdir / "CLAUDE.md").write_text("planted")

    assert list(chat._journal_workdir().iterdir()) == []


@pytest.mark.parametrize(
    "unsafe",
    [
        paths.APP_ROOT,
        paths.APP_ROOT / "config",
        paths.APP_ROOT.parents[1],  # the checkout
        paths.APP_ROOT.parents[2],  # contains the checkout
        Path.home(),
        Path.home() / ".claude",
        Path("relative/dir"),
    ],
)
def test_trusted_dirs_overlapping_the_app_or_secrets_are_ignored(state_dir, unsafe):
    assert chat._safe_trusted_dirs([str(unsafe)]) == []


def test_unrelated_trusted_dir_is_kept_and_a_symlink_into_the_app_is_not(state_dir, tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    link = tmp_path / "link"
    link.symlink_to(paths.APP_ROOT)
    assert chat._safe_trusted_dirs([str(notes), str(link), str(state_dir)]) == [str(notes)]


class _Done:
    def __init__(self):
        self.stdout, self.returncode = iter([]), 0
        self.stderr = type("E", (), {"read": lambda self, n: b""})()

    def wait(self):
        return 0

    def poll(self):
        return 0


async def test_journal_turn_runs_in_the_workdir_without_project_settings(
    authed_client, state_dir, tmp_path, monkeypatch
):
    chat_job_store._reset_for_tests()
    journal = tmp_path / "journal"
    journal.mkdir()
    (journal / "2026-06-24.md").write_text("# Journal 2026-06-24\n\nnote", encoding="utf-8")
    monkeypatch.setattr(journal_store, "JOURNAL_DIR", journal)
    notes = tmp_path / "notes"
    notes.mkdir()
    monkeypatch.setattr(
        "web.routers.chat.config.get_journal_chat_trusted_write_dirs",
        lambda: [str(notes), str(paths.APP_ROOT)],
    )
    calls = []

    def popen(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return _Done()

    monkeypatch.setattr("web.routers.chat.subprocess.Popen", popen)

    response = await authed_client.post("/api/journal/chat", json={"question": "q"})
    assert response.status_code == 202

    cmd, kwargs = calls[0]
    assert Path(kwargs["cwd"]) == state_dir / "journal-chat"
    assert [cmd[i + 1] for i, a in enumerate(cmd) if a == "--add-dir"] == [str(notes)]
    assert cmd[cmd.index("--setting-sources") + 1] == "user"
