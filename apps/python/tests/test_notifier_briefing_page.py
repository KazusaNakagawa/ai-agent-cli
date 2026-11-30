"""Appending chat answers to the dated briefing page (#655)."""
import pytest

from src.notifier import briefing_page
from src.notifier.briefing_page import NotionAppendError, NotionPageNotFound, append_to_briefing_page

TITLE = "マーケットブリーフィング — 2026-05-30"


def _page(page_id, title=TITLE, database_id="db-1", **extra):
    return {
        "id": page_id,
        "url": f"https://www.notion.so/{page_id}",
        "parent": {"database_id": database_id},
        "properties": {"Name": {"type": "title", "title": [{"text": {"content": title}}]}},
        **extra,
    }


class _FakeNotion:
    """Has no ``pages.create``: the chat must never create a page."""

    def __init__(self):
        self.found: list[dict] = [_page("target")]
        self.appended: list[tuple[str, list[dict]]] = []
        self.search_error: Exception | None = None
        # 1-based number of the append call that raises.
        self.fail_on_call: int | None = None
        self.calls = 0
        outer = self

        class _Children:
            def append(self, block_id, children):
                outer.calls += 1
                if outer.calls == outer.fail_on_call:
                    raise RuntimeError("rate limited")
                outer.appended.append((block_id, children))

        class _Blocks:
            children = _Children()

        self.blocks = _Blocks()

    def search(self, **kwargs):
        if self.search_error:
            raise self.search_error
        return {"results": self.found, "has_more": False}


@pytest.fixture
def notion(monkeypatch):
    fake = _FakeNotion()
    monkeypatch.setattr(briefing_page, "Client", lambda auth: fake)
    return fake


def _append(markdown="## 追記: x\n\nbody\n"):
    return append_to_briefing_page(markdown, "2026-05-30", "key", "db-1")


def _long_markdown():
    return "\n".join(f"line {i}" for i in range(250))


def test_appends_to_the_existing_dated_page_after_a_divider(notion):
    notion.found = [
        _page("other-db", database_id="db-2"),
        _page("other-title", title=TITLE + " (copy)"),
        _page("trashed", in_trash=True),
        _page("target"),
    ]

    assert _append() == "https://www.notion.so/target"
    page_id, blocks = notion.appended[0]
    assert page_id == "target"
    assert [b["type"] for b in blocks][:2] == ["divider", "heading_2"]


def test_does_not_create_a_page_when_the_briefing_has_none_yet(notion):
    notion.found = []

    with pytest.raises(NotionPageNotFound, match="2026-05-30"):
        _append()
    assert notion.calls == 0


def test_a_failed_search_is_an_error_not_a_missing_page(notion):
    notion.search_error = RuntimeError("network down")

    with pytest.raises(NotionAppendError) as caught:
        _append()
    assert not isinstance(caught.value, NotionPageNotFound)


def test_stops_at_the_first_failed_batch_and_says_part_was_written(notion):
    notion.fail_on_call = 2

    with pytest.raises(NotionAppendError, match="Only part"):
        _append(_long_markdown())
    # Nothing is sent again, and nothing after the failure.
    assert notion.calls == 2
    assert len(notion.appended) == 1


def test_a_failure_on_the_first_batch_writes_nothing_and_is_not_retried(notion):
    notion.fail_on_call = 1

    with pytest.raises(NotionAppendError, match="did not accept"):
        _append(_long_markdown())
    assert notion.calls == 1
