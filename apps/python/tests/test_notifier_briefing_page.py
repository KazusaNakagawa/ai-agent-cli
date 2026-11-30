"""Appending chat answers to the dated briefing page (#655)."""
import pytest

from src.notifier import briefing_page
from src.notifier.briefing_page import NotionAppendError, append_to_briefing_page

TITLE = "マーケットブリーフィング — 2026-05-30"


def _page(page_id, title=TITLE, database_id="db-1", **extra):
    return {
        "id": page_id,
        "url": f"https://www.notion.so/{page_id}",
        "parent": {"database_id": database_id},
        "properties": {"Name": {"type": "title", "title": [{"plain_text": title, "text": {"content": title}}]}},
        **extra,
    }


class _FakeNotion:
    def __init__(self):
        self.found: list[dict] = []
        self.appended: list[tuple[str, list[dict]]] = []
        self.created: list[dict] = []
        self.search_error: Exception | None = None
        self.reject_tags = False
        self.dead_pages: set[str] = set()
        outer = self

        class _Children:
            def append(self, block_id, children):
                if block_id in outer.dead_pages:
                    raise RuntimeError("archived")
                outer.appended.append((block_id, children))

        class _Blocks:
            children = _Children()

        class _Pages:
            def create(self, parent, properties, children=None):
                if outer.reject_tags and "Tags" in properties:
                    raise RuntimeError("Tags is not a property")
                page = _page(f"new-{len(outer.created) + 1}")
                outer.created.append({"parent": parent, "properties": properties})
                return page

        class _Databases:
            def retrieve(self, database_id):
                return {"properties": {"Name": {"type": "title"}}}

        self.blocks, self.pages, self.databases = _Blocks(), _Pages(), _Databases()

    def search(self, **kwargs):
        if self.search_error:
            raise self.search_error
        return {"results": self.found, "has_more": False}


@pytest.fixture
def notion(monkeypatch):
    fake = _FakeNotion()
    monkeypatch.setattr(briefing_page, "Client", lambda auth: fake)
    briefing_page._page_ids.clear()
    return fake


def _append(markdown="## 追記: x\n\nbody\n", database_id="db-1"):
    return append_to_briefing_page(markdown, "2026-05-30", "key", database_id)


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
    assert notion.created == []


def test_creates_the_page_once_and_reuses_it_before_search_indexes_it(notion):
    first = _append()
    second = _append()

    assert first == second == "https://www.notion.so/new-1"
    assert len(notion.created) == 1
    assert notion.created[0]["properties"]["Tags"] == {"multi_select": [{"name": "agent"}]}
    # A new page starts with the heading, later entries with a divider.
    assert notion.appended == [] or notion.appended[-1][1][0]["type"] == "divider"


def test_creates_the_page_in_a_database_without_a_tags_property(notion):
    notion.reject_tags = True

    assert _append() == "https://www.notion.so/new-1"
    assert "Tags" not in notion.created[0]["properties"]


def test_forgets_a_remembered_page_that_can_no_longer_be_written(notion):
    _append()
    notion.dead_pages.add("new-1")

    assert _append() == "https://www.notion.so/new-2"


def test_a_failed_search_does_not_create_a_duplicate_page(notion):
    notion.search_error = RuntimeError("network down")

    with pytest.raises(NotionAppendError):
        _append()
    assert notion.created == []


def test_a_failed_write_is_an_error(notion):
    notion.found = [_page("target")]
    notion.dead_pages.add("target")

    with pytest.raises(NotionAppendError):
        _append()
