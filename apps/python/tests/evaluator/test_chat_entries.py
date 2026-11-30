"""Q&A entries the chat saves into a briefing file are not evaluated (#661)."""
from unittest.mock import patch

import pytest

from src.evaluator import extract, score, storage

_ENTRY = "## 追記: QA チャット (2026-06-17)\n\n**Q:** chat-question\n\nchat-answer\n"
_CHAT_ONLY = f"\n\n---\n\n{_ENTRY}"


@pytest.fixture
def bdir(tmp_path, monkeypatch):
    directory = tmp_path / "briefing"
    directory.mkdir()
    monkeypatch.setattr(storage, "BRIEFING_OUTPUT_DIR", directory)
    monkeypatch.setattr(storage, "CLAIMS_DIR", tmp_path / "claims")
    return directory


def _write(directory, day, text):
    (directory / f"briefing_{day}.md").write_text(text, encoding="utf-8")


def test_chat_only_and_empty_files_are_not_listed(bdir):
    _write(bdir, "2026-06-15", "本文")
    _write(bdir, "2026-06-16", _CHAT_ONLY)
    _write(bdir, "2026-06-17", f"本文{_CHAT_ONLY}")
    _write(bdir, "2026-06-18", "")

    assert storage.list_briefing_dates() == ["2026-06-15", "2026-06-17"]


def test_extract_prompt_has_the_briefing_without_chat_entries(bdir):
    _write(bdir, "2026-06-17", f"briefing-body{_CHAT_ONLY}")

    with patch("src.evaluator.extract.run_claude", return_value="[]") as claude:
        extract.extract_one("2026-06-17")

    prompt = claude.call_args.args[0]
    assert "briefing-body" in prompt
    assert "chat-answer" not in prompt


def test_explicit_chat_only_date_calls_nothing_and_caches_nothing(bdir):
    """Cached claims are never re-extracted, so an early run must not leave any."""
    _write(bdir, "2026-06-17", _CHAT_ONLY)

    with patch("src.evaluator.extract.run_claude") as claude:
        extract.extract("2026-06-17")

    claude.assert_not_called()
    assert not (storage.CLAIMS_DIR / "2026-06-17.json").exists()


@pytest.mark.parametrize(
    "replies",
    [
        ['[{"verdict": "hit"}]'],  # batch call
        ["broken", '[{"verdict": "hit"}]'],  # per-claim fallback
    ],
)
def test_judge_prompts_have_no_chat_entries(bdir, replies):
    _write(bdir, "2026-06-18", f"followup-body{_CHAT_ONLY}")
    claim = {"id": "2026-06-17-01", "horizon_days": 5}

    with patch("src.evaluator.score.run_claude", side_effect=replies) as claude:
        score.score_claim(claim, storage.list_briefing_dates())

    assert claude.call_count == len(replies)
    for call in claude.call_args_list:
        assert "followup-body" in call.args[0]
        assert "chat-answer" not in call.args[0]
