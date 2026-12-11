"""Tests for src.cleanup, run against a throwaway git repository."""
import os
import subprocess
from datetime import date, datetime

import pytest

from src import cleanup

TODAY = date(2026, 12, 11)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text("__pycache__/\n.DS_Store\noutput/\n.next/\ntest-results\n.venv/\n.superpowers/\n")
    monkeypatch.setattr(cleanup, "busy_processes", lambda: [])
    return root


def _write(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _clean(root, apply=True):
    return cleanup.run(root, apply=apply, today=TODAY)


def test_dry_run_deletes_nothing(repo, capsys):
    target = _write(repo / "apps/web/.next/cache.bin")
    assert _clean(repo, apply=False) == 0
    assert target.exists()
    assert "would delete [web-build] apps/web/.next" in capsys.readouterr().out


def test_apply_removes_caches_and_build_output(repo):
    _write(repo / "a/__pycache__/m.pyc")
    _write(repo / "a/.DS_Store")
    _write(repo / "apps/web/.next/cache.bin")
    _clean(repo)
    assert not (repo / "a/__pycache__").exists()
    assert not (repo / "a/.DS_Store").exists()
    assert not (repo / "apps/web/.next").exists()


def test_virtualenv_is_left_alone(repo):
    kept = _write(repo / ".venv/lib/__pycache__/m.pyc")
    _clean(repo)
    assert kept.exists()


@pytest.mark.parametrize("name, kept", [
    ("charts/price-comparison-20261110.png", False),
    ("charts/price-comparison-20261111.png", True),  # boundary: exactly 30 days old
    ("charts/my-own-chart-20250101.png", True),
    ("charts/price-comparison-20269999.png", True),
    ("partial/label_20261203-080000.md", False),
    ("partial/label_20261203-080000-123456.md", False),
    ("partial/label_20261204-080000.md", True),  # boundary: exactly 7 days old
    ("partial/notes.md", True),
    ("briefing/briefing_2026-05-01.md", True),
    ("journal/2026-05-01.md", True),
])
def test_output_retention(repo, name, kept):
    path = _write(repo / "apps/python/output" / name)
    _clean(repo)
    assert path.exists() is kept


def test_only_old_sdd_diffs_are_removed(repo):
    old = _write(repo / ".superpowers/sdd/review-a..b.diff")
    os.utime(old, (0, 0))
    recent = _write(repo / ".superpowers/sdd/review-c..d.diff")
    stamp = datetime(2026, 12, 1).timestamp()
    os.utime(recent, (stamp, stamp))
    notes = _write(repo / ".superpowers/sdd/progress.md")
    os.utime(notes, (0, 0))
    _clean(repo)
    assert recent.exists()
    assert not old.exists()
    assert notes.exists()


@pytest.mark.parametrize("busy", [["node next dev"], None])
def test_web_output_is_skipped_when_in_use_or_unknown(repo, monkeypatch, busy):
    monkeypatch.setattr(cleanup, "busy_processes", lambda: busy)
    build = _write(repo / "apps/web/.next/cache.bin")
    cache = _write(repo / "a/__pycache__/m.pyc")
    _clean(repo)
    assert build.exists()
    assert not cache.exists()


def test_path_that_is_not_ignored_is_kept(repo, capsys):
    (repo / ".gitignore").write_text("")
    kept = _write(repo / "apps/web/.next/cache.bin")
    _clean(repo)
    assert kept.exists()
    assert "does not ignore" in capsys.readouterr().out


def test_directory_holding_a_tracked_file_is_kept(repo, capsys):
    kept = _write(repo / "apps/web/test-results/golden.txt")
    subprocess.run(["git", "-C", str(repo), "add", "-f", str(kept)], check=True)
    _clean(repo)
    assert kept.exists()
    assert "does not ignore" in capsys.readouterr().out


def test_cache_that_ignores_itself_is_removed(repo):
    """pytest and ruff write an inner .gitignore instead of relying on the repo's."""
    _write(repo / ".pytest_cache/.gitignore", "*\n")
    _write(repo / ".pytest_cache/v/data")
    _clean(repo)
    assert not (repo / ".pytest_cache").exists()


@pytest.mark.parametrize("command, busy", [
    ("next-server (v15.1.0)", True),
    ("node /x/node_modules/.bin/next dev -p 3000", True),
    ("/usr/local/bin/node /x/.next/standalone/server.js", True),
    ("node /x/node_modules/.bin/playwright test", True),
    ("/bin/zsh -c echo next dev", False),
    ("python -m src.cleanup", False),
])
def test_busy_process_matching(command, busy):
    assert bool(cleanup._BUSY_RE.match(command)) is busy


def test_symlink_is_not_followed(repo, tmp_path):
    outside = _write(tmp_path / "outside/price-comparison-20250101.png")
    link = repo / "apps/python/output/charts"
    link.parent.mkdir(parents=True)
    link.symlink_to(outside.parent)
    _clean(repo)
    assert outside.exists()
    assert link.is_symlink()


def test_delete_failure_is_reported(repo, monkeypatch):
    _write(repo / "a/__pycache__/m.pyc")

    def fail(path):
        raise OSError("busy")

    monkeypatch.setattr(cleanup.shutil, "rmtree", fail)
    assert _clean(repo) == 1
