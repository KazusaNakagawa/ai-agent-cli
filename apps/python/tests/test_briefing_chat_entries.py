"""A chat entry saved into the day's briefing file must neither count as the
briefing nor be lost when the batch writes that file (#659)."""
from datetime import date
from unittest.mock import patch

import pytest

from src.generator.briefing import SECTORS_FAILED_NOTICE
from src.handler import briefing_guard
from src.notifier.local_md import save_briefing_md, split_chat_entries
from src.recovery_handler import recover_sectors
from web.routers.chat import _append_to_local_briefing

TODAY = date.today().strftime("%Y-%m-%d")
BRIEFING = "### 本日のまとめ\n本文\n\n---\n\n### セクター\n本文"


@pytest.fixture
def briefing_dir(tmp_path):
    with (
        patch("src.handler.BRIEFING_OUTPUT_DIR", tmp_path),
        patch("src.handler.BRIEFING_SKIP_IF_EXISTS", True),
        patch("web.routers.chat.BRIEFING_DIR", tmp_path),
    ):
        yield tmp_path


def _chat(question="質問", answer="回答"):
    return _append_to_local_briefing(TODAY, question, answer)


def _save(directory, text):
    return save_briefing_md(text, directory, retention_days=7).read_text(encoding="utf-8")


class TestChatThenGuardThenSave:
    def test_chat_only_file_does_not_skip_and_the_entry_survives(self, briefing_dir):
        _chat()

        assert briefing_guard(None) is None
        saved = _save(briefing_dir, BRIEFING)

        assert saved.startswith(BRIEFING)
        assert saved.count("## 追記: QA チャット") == 1
        assert "**Q:** 質問" in saved
        assert briefing_guard(None) is not None

    def test_every_entry_survives_repeated_saves_without_duplication(self, briefing_dir):
        _chat("一つ目", "回答\n\n---\n\n区切りを含む回答")
        _chat("二つ目")

        _save(briefing_dir, BRIEFING)
        saved = _save(briefing_dir, BRIEFING)

        assert saved.count("## 追記: QA チャット") == 2
        assert saved.index("一つ目") < saved.index("区切りを含む回答") < saved.index("二つ目")
        assert split_chat_entries(saved)[0] == BRIEFING

    def test_successful_briefing_with_entries_is_skipped(self, briefing_dir):
        _save(briefing_dir, BRIEFING)
        _chat(answer=f"通知の文言は「{SECTORS_FAILED_NOTICE}」です")

        assert briefing_guard(None) is not None

    def test_degraded_briefing_with_entries_is_retried(self, briefing_dir):
        _save(briefing_dir, f"### まとめ\n本文\n\n{SECTORS_FAILED_NOTICE}\nerror")
        _chat()

        assert briefing_guard(None) is None

    def test_empty_file_does_not_skip(self, briefing_dir):
        (briefing_dir / f"briefing_{TODAY}.md").write_text("", encoding="utf-8")

        assert briefing_guard(None) is None


class TestSplitChatEntries:
    def test_text_without_entries_is_all_briefing(self):
        assert split_chat_entries(BRIEFING) == (BRIEFING, "")

    def test_heading_quoted_inside_a_line_is_not_an_entry(self):
        text = "### まとめ\n見出し「## 追記: QA チャット (2026-05-30)」の話"

        assert split_chat_entries(text) == (text, "")


class TestSectorRecovery:
    def _recover(self, directory):
        with (
            patch("src.recovery_handler.BRIEFING_OUTPUT_DIR", directory),
            patch("src.recovery_handler.is_system_awake", return_value=True),
            patch("src.recovery_handler.CONFIG"),
            patch("src.recovery_handler.fetch_fx_context", return_value=("", None)),
            patch("src.recovery_handler.fetch_stock_moves", return_value=""),
            patch("src.recovery_handler.generate_sectors", return_value="復旧した本文" * 60),
            patch("src.recovery_handler._is_configured", return_value=False),
        ):
            return recover_sectors()

    def test_recovery_keeps_entries(self, briefing_dir):
        _save(briefing_dir, f"### まとめ\n本文\n\n{SECTORS_FAILED_NOTICE}\nerror")
        _chat()

        self._recover(briefing_dir)
        saved = (briefing_dir / f"briefing_{TODAY}.md").read_text(encoding="utf-8")

        assert SECTORS_FAILED_NOTICE not in saved
        assert "復旧した本文" in saved
        assert saved.count("## 追記: QA チャット") == 1

    def test_notice_only_in_a_chat_entry_does_not_trigger_recovery(self, briefing_dir):
        _chat(answer=SECTORS_FAILED_NOTICE)

        result = self._recover(briefing_dir)

        assert result["body"] == "skipped (sectors already present)"
