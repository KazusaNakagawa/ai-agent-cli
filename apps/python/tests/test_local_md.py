import os
import stat
from datetime import date

import pytest

from src.generator.briefscript_schema import BriefingDocument
from src.notifier.local_md import (
    save_briefing_document,
    save_briefing_md,
    save_slides,
    write_md_file,
)


class TestSaveBriefingMd:
    def test_writes_file_with_date_in_name(self, tmp_path):
        """Verifies: file is created as briefing_YYYY-MM-DD.md with the given text.
        Why: the consumer (operator browsing output/briefing/) relies on the
        date-stamped filename to find the right briefing.
        """
        path = save_briefing_md(
            "body", tmp_path, retention_days=7, today=date(2026, 5, 19)
        )
        assert path == tmp_path / "briefing_2026-05-19.md"
        assert path.read_text(encoding="utf-8") == "body"

    def test_creates_output_dir_if_missing(self, tmp_path):
        """Verifies: a missing output_dir is created on demand.
        Why: the function must work on a fresh checkout where the directory
        does not yet exist.
        """
        target = tmp_path / "nested" / "briefing"
        save_briefing_md("body", target, retention_days=7, today=date(2026, 5, 19))
        assert (target / "briefing_2026-05-19.md").exists()

    def test_overwrites_existing_same_day(self, tmp_path):
        """Verifies: running twice on the same day overwrites the file.
        Why: re-runs (manual or after a transient failure) must not raise or
        accumulate duplicates.
        """
        save_briefing_md("first", tmp_path, retention_days=7, today=date(2026, 5, 19))
        save_briefing_md("second", tmp_path, retention_days=7, today=date(2026, 5, 19))
        path = tmp_path / "briefing_2026-05-19.md"
        assert path.read_text(encoding="utf-8") == "second"
        assert len(list(tmp_path.glob("briefing_*.md"))) == 1

    def test_retention_keeps_newest_n(self, tmp_path):
        """Verifies: after writing 8 distinct days with retention=7, only the
        newest 7 remain on disk.
        Why: this is the core retention guarantee that prevents the output
        directory from growing unbounded.
        """
        for i in range(8):
            d = date(2026, 5, 12 + i)  # 5/12 .. 5/19
            save_briefing_md(f"day{i}", tmp_path, retention_days=7, today=d)

        remaining = sorted(p.name for p in tmp_path.glob("briefing_*.md"))
        assert remaining == [
            "briefing_2026-05-13.md",
            "briefing_2026-05-14.md",
            "briefing_2026-05-15.md",
            "briefing_2026-05-16.md",
            "briefing_2026-05-17.md",
            "briefing_2026-05-18.md",
            "briefing_2026-05-19.md",
        ]

    def test_does_not_touch_unrelated_files(self, tmp_path):
        """Verifies: files not matching the briefing_YYYY-MM-DD.md pattern are
        left alone even when retention is enforced.
        Why: the output dir may legitimately contain .gitkeep, README, or
        manually-saved notes. Deleting them would be data loss.
        """
        (tmp_path / ".gitkeep").write_text("")
        (tmp_path / "notes.md").write_text("manual notes")
        (tmp_path / "briefing_extra.md").write_text("non-date variant")

        for i in range(8):
            d = date(2026, 5, 12 + i)
            save_briefing_md(f"day{i}", tmp_path, retention_days=7, today=d)

        assert (tmp_path / ".gitkeep").exists()
        assert (tmp_path / "notes.md").exists()
        assert (tmp_path / "briefing_extra.md").exists()

    def test_retention_one_keeps_only_today(self, tmp_path):
        """Verifies: with retention_days=1 only the file just written remains.
        Why: boundary case — guards against an off-by-one where the loop
        keeps zero or two files.
        """
        save_briefing_md("old", tmp_path, retention_days=1, today=date(2026, 5, 18))
        save_briefing_md("new", tmp_path, retention_days=1, today=date(2026, 5, 19))
        remaining = sorted(p.name for p in tmp_path.glob("briefing_*.md"))
        assert remaining == ["briefing_2026-05-19.md"]

    def test_directory_with_matching_name_is_skipped(self, tmp_path):
        """Verifies: a directory whose name happens to match the
        briefing_YYYY-MM-DD.md pattern is not unlinked during pruning.
        Why: unlink() on a directory raises IsADirectoryError. The pruner
        should treat such entries as non-target and leave them alone.
        """
        (tmp_path / "briefing_2026-04-01.md").mkdir()  # directory, not file

        # Write 8 real files; without the is_file guard, the pruner would try
        # to unlink the oldest entry (the directory) and crash.
        for i in range(8):
            d = date(2026, 5, 12 + i)
            save_briefing_md(f"day{i}", tmp_path, retention_days=7, today=d)

        assert (tmp_path / "briefing_2026-04-01.md").is_dir()
        remaining_files = sorted(
            p.name for p in tmp_path.iterdir() if p.is_file()
        )
        assert remaining_files == [
            "briefing_2026-05-13.md",
            "briefing_2026-05-14.md",
            "briefing_2026-05-15.md",
            "briefing_2026-05-16.md",
            "briefing_2026-05-17.md",
            "briefing_2026-05-18.md",
            "briefing_2026-05-19.md",
        ]

    def test_rotation_disabled_keeps_all_files(self, tmp_path):
        """Verifies: rotation_enabled=False keeps all dated files regardless of retention_days."""
        for i in range(10):
            d = date(2026, 5, 10 + i)
            save_briefing_md(f"day{i}", tmp_path, retention_days=7, today=d, rotation_enabled=False)

        remaining = sorted(p.name for p in tmp_path.glob("briefing_*.md"))
        assert len(remaining) == 10

    def test_rotation_enabled_true_still_prunes(self, tmp_path):
        """Verifies: rotation_enabled=True (explicit) behaves identically to the default."""
        for i in range(8):
            d = date(2026, 5, 12 + i)
            save_briefing_md(f"day{i}", tmp_path, retention_days=7, today=d, rotation_enabled=True)

        remaining = sorted(p.name for p in tmp_path.glob("briefing_*.md"))
        assert len(remaining) == 7

    def test_invalid_retention_raises(self, tmp_path):
        """Verifies: retention_days < 1 raises ValueError before any file work.
        Why: zero or negative retention would delete the file we just wrote;
        fail loudly at the boundary.
        """
        with pytest.raises(ValueError, match="retention_days"):
            save_briefing_md("body", tmp_path, retention_days=0, today=date(2026, 5, 19))
        with pytest.raises(ValueError, match="retention_days"):
            save_briefing_md("body", tmp_path, retention_days=-1, today=date(2026, 5, 19))


class TestWriteMdFile:
    def test_creates_directory_and_writes_file(self, tmp_path):
        """Verifies: write_md_file creates missing directories and writes content."""
        output_dir = tmp_path / "nonexistent" / "nested"
        path = write_md_file(output_dir, "report.md", "# Content")

        assert path == output_dir / "report.md"
        assert output_dir.is_dir()
        assert path.read_text(encoding="utf-8") == "# Content"

    def test_does_not_invoke_rotation(self, tmp_path, monkeypatch):
        """Verifies: write_md_file never calls _prune_old."""
        called = False

        def fake_prune(*args, **kwargs):
            nonlocal called
            called = True

        monkeypatch.setattr("src.notifier.local_md._prune_old", fake_prune)
        write_md_file(tmp_path, "out.md", "text")

        assert called is False


class TestSaveBriefingDocument:
    @staticmethod
    def _doc(day: date):
        from src.generator.briefscript_schema import BriefingDocument, MarkdownSection

        return BriefingDocument(date=day, sections=[MarkdownSection(text="### 本文\n")])

    def test_writes_json_named_by_document_date(self, tmp_path):
        """Verifies: the IR lands as briefing_<doc date>.json and re-validates."""
        from src.generator.briefscript_schema import BriefingDocument

        path = save_briefing_document(self._doc(date(2026, 10, 24)), tmp_path, retention_days=7)
        assert path == tmp_path / "briefing_2026-10-24.json"
        again = BriefingDocument.model_validate_json(path.read_text(encoding="utf-8"))
        assert again.sections[0].text == "### 本文\n"

    def test_rotation_prunes_json_only(self, tmp_path):
        """Verifies: JSON rotation keeps the newest N and leaves MD files to their own rotation."""
        (tmp_path / "briefing_2026-10-01.md").write_text("md")
        for d in (20, 21, 22):
            save_briefing_document(self._doc(date(2026, 10, d)), tmp_path, retention_days=2)
        assert sorted(p.name for p in tmp_path.glob("*.json")) == [
            "briefing_2026-10-21.json", "briefing_2026-10-22.json",
        ]
        assert (tmp_path / "briefing_2026-10-01.md").exists()

    def test_rotation_disabled_keeps_everything(self, tmp_path):
        for d in (20, 21, 22):
            save_briefing_document(
                self._doc(date(2026, 10, d)), tmp_path, retention_days=1, rotation_enabled=False,
            )
        assert len(list(tmp_path.glob("*.json"))) == 3

    def test_invalid_retention_rejected(self, tmp_path):
        with pytest.raises(ValueError):
            save_briefing_document(self._doc(date(2026, 10, 24)), tmp_path, retention_days=0)


class TestReportPermissions:
    """Every writer in local_md leaves owner-only files and directories (#668)."""

    @pytest.fixture(autouse=True)
    def _default_umask(self):
        previous = os.umask(0o022)
        yield
        os.umask(previous)

    @staticmethod
    def _mode(path):
        return stat.S_IMODE(path.stat().st_mode)

    @pytest.mark.parametrize(
        "write",
        [
            lambda out: write_md_file(out, "weekly.md", "body"),
            lambda out: save_slides("deck", out, date(2026, 5, 19)),
            lambda out: save_briefing_document(
                BriefingDocument(date=date(2026, 5, 19)), out, retention_days=7
            ),
        ],
        ids=["write_md_file", "save_slides", "save_briefing_document"],
    )
    def test_file_and_every_created_directory_are_owner_only(self, tmp_path, write):
        """Verifies: the file is 0600 and each directory the call creates is 0700.
        Why: reports hold personal data; the umask must not decide who reads them.
        """
        parent = tmp_path / "output"
        path = write(parent / "reports")

        assert self._mode(path) == 0o600
        assert self._mode(path.parent) == 0o700
        assert self._mode(parent) == 0o700

    def test_tightens_an_existing_loose_report(self, tmp_path):
        """Verifies: overwriting a 0644 report leaves it 0600.
        Why: files written before this fix must not stay readable after a rerun.
        """
        path = tmp_path / "weekly.md"
        path.write_text("old", encoding="utf-8")
        path.chmod(0o644)

        write_md_file(tmp_path, "weekly.md", "new")

        assert self._mode(path) == 0o600
