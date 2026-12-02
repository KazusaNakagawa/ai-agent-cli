"""Generated reports and journal data are created owner-only (#670)."""
import os
import stat
from datetime import date
from unittest.mock import patch

import pytest

from src import journal_store, self_agent_handler
from src.evaluator import report as eval_report
from src.evaluator import storage as eval_storage
from src.generator import wordset
from src.generator.wordset import WordSet
from src.notifier import speech
from src import xss_handler


@pytest.fixture(autouse=True)
def umask_022():
    previous = os.umask(0o022)
    yield
    os.umask(previous)


@pytest.fixture
def journal_dir(tmp_path):
    with patch.object(journal_store, "JOURNAL_DIR", tmp_path / "output" / "journal"):
        yield tmp_path / "output" / "journal"


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def _assert_private(path, *dirs):
    assert _mode(path) == 0o600
    for directory in dirs:
        assert _mode(directory) == 0o700


def test_speech_script(tmp_path):
    out = tmp_path / "output" / "speech"
    path = speech.save_speech_script("hello", out, date(2026, 1, 2))
    _assert_private(path, out)


def test_xss_fallback(tmp_path):
    out = tmp_path / "output" / "xss"
    with patch.object(xss_handler, "OUTPUT_DIR", out):
        path = xss_handler._write_md_fallback("body", "r.md")
    _assert_private(path, out)


def test_self_agent_report(tmp_path):
    out = tmp_path / "output" / "self_agent"
    path = self_agent_handler._write_report("body", out)
    _assert_private(path, out)


def test_self_agent_profile_diff_creates_private_file(tmp_path):
    profile = tmp_path / "config" / "self_agent_profile.md"
    self_agent_handler._apply_profile_diff("- rule", profile)
    _assert_private(profile, profile.parent)


def test_self_agent_profile_diff_appends(tmp_path):
    profile = tmp_path / "self_agent_profile.md"
    self_agent_handler._apply_profile_diff("- one", profile)
    self_agent_handler._apply_profile_diff("- two", profile)
    text = profile.read_text(encoding="utf-8")
    assert text.index("- one") < text.index("- two")
    assert _mode(profile) == 0o600


def test_self_agent_empty_diff_creates_nothing(tmp_path):
    profile = tmp_path / "p.md"
    self_agent_handler._apply_profile_diff("  ", profile)
    assert not profile.exists()


def test_wordset(tmp_path):
    out = tmp_path / "output" / "wordsets"
    path = wordset.write_output(WordSet(words=[]), out)
    _assert_private(path, out)


def test_eval_save_json(tmp_path):
    path = tmp_path / "output" / "eval" / "claims" / "d.json"
    eval_storage.save_json(path, {"a": 1})
    _assert_private(path, path.parent)


def test_eval_report_latest_and_dated(tmp_path):
    eval_dir = tmp_path / "output" / "eval"
    latest = eval_dir / "report.html"
    dated = eval_dir / "reports" / "report_2026-01-02.html"
    (eval_dir / "claims").mkdir(parents=True)
    (eval_dir / "scores").mkdir()
    with (
        patch.object(eval_storage, "CLAIMS_DIR", eval_dir / "claims"),
        patch.object(eval_storage, "SCORES_DIR", eval_dir / "scores"),
        patch.object(eval_storage, "REPORT_PATH", latest),
        patch.object(eval_storage, "dated_report_path", return_value=dated),
        patch.object(eval_report, "_build_html", return_value="<html/>"),
    ):
        eval_report.build_report()
    _assert_private(latest, latest.parent)
    _assert_private(dated, dated.parent)


def test_journal_new_entry_is_private(journal_dir):
    entry_id = journal_store.append_entry("text")
    _assert_private(journal_dir / f"{entry_id}.md", journal_dir)


def test_journal_collisions_stay_distinct_and_private(journal_dir):
    frozen = journal_store.datetime(2026, 1, 2, 3, 4, 5)
    with patch.object(journal_store, "datetime") as fake:
        fake.now.return_value = frozen
        ids = {journal_store.append_entry("text", date="2026-01-02") for _ in range(3)}
    assert len(ids) == 3
    for entry_id in ids:
        assert _mode(journal_dir / f"{entry_id}.md") == 0o600


def test_journal_append_keeps_private(journal_dir):
    entry_id = journal_store.append_entry("text")
    assert journal_store.append_to_entry(entry_id, "more")
    assert _mode(journal_dir / f"{entry_id}.md") == 0o600


def test_journal_sidecar_is_private(journal_dir):
    entry_id = journal_store.append_entry("text")
    journal_store.save_item(entry_id, "label")
    _assert_private(journal_dir / f"{entry_id}.json", journal_dir)


def test_journal_trash_directory_is_private(journal_dir):
    entry_id = journal_store.append_entry("text")
    journal_store.save_item(entry_id, "label")
    assert journal_store.soft_delete(entry_id)
    trash = journal_dir / "deleted"
    assert _mode(trash) == 0o700
    assert _mode(trash / f"{entry_id}.md") == 0o600
    assert _mode(trash / f"{entry_id}.json") == 0o600
