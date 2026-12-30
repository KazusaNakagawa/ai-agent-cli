import time
from unittest.mock import MagicMock, patch

import pytest

from src.notifier.notion import append_to_page_by_title, send_to_notion, _block_to_text
from src.notifier.markdown import markdown_to_notion_blocks as _markdown_to_blocks


def _make_notion_mock(title_prop="Name", page_url="https://notion.so/page-1"):
    """notion.Client のモックを返す共通ファクトリ。"""
    mock = MagicMock()
    mock.databases.retrieve.return_value = {
        "properties": {title_prop: {"type": "title"}}
    }
    mock.pages.create.return_value = {"id": "page-id", "url": page_url}
    return mock


@pytest.fixture
def mock_notion():
    with patch("src.notifier.notion.Client") as MockClient:
        notion = _make_notion_mock()
        MockClient.return_value = notion
        yield notion


class TestSendToNotionMissingCredentials:
    def test_empty_api_key_returns_empty(self):
        result = send_to_notion("text", api_key="", database_id="db-id")
        assert result == ""

    def test_empty_database_id_returns_empty(self):
        result = send_to_notion("text", api_key="key", database_id="")
        assert result == ""


class TestSendToNotionPrebuiltBlocks:
    def test_blocks_replace_the_markdown_conversion(self, mock_notion):
        blocks = [{"object": "block", "type": "divider", "divider": {}}]
        send_to_notion("# ignored", api_key="key", database_id="db-id", blocks=blocks)

        _, kwargs = mock_notion.pages.create.call_args
        assert kwargs["children"] == blocks

    def test_more_than_100_blocks_are_appended_in_batches(self, mock_notion):
        blocks = [{"object": "block", "type": "divider", "divider": {}}] * 250
        send_to_notion("x", api_key="key", database_id="db-id", blocks=blocks)

        assert len(mock_notion.pages.create.call_args.kwargs["children"]) == 100
        appended = [c.kwargs["children"] for c in mock_notion.blocks.children.append.call_args_list]
        assert [len(batch) for batch in appended] == [100, 50]

    def test_strict_append_failure_archives_the_partial_page(self, mock_notion):
        mock_notion.blocks.children.append.side_effect = [None, Exception("rejected")]
        blocks = [{"object": "block", "type": "divider", "divider": {}}] * 250

        url = send_to_notion("x", api_key="key", database_id="db-id", blocks=blocks, strict=True)

        assert url == ""
        mock_notion.pages.update.assert_called_once_with("page-id", archived=True)

    def test_strict_success_returns_the_url(self, mock_notion):
        blocks = [{"object": "block", "type": "divider", "divider": {}}] * 250

        url = send_to_notion("x", api_key="key", database_id="db-id", blocks=blocks, strict=True)

        assert url == "https://notion.so/page-1"
        mock_notion.pages.update.assert_not_called()

    def test_non_strict_append_failure_keeps_the_partial_page(self, mock_notion):
        mock_notion.blocks.children.append.side_effect = Exception("rejected")
        blocks = [{"object": "block", "type": "divider", "divider": {}}] * 150

        url = send_to_notion("x", api_key="key", database_id="db-id", blocks=blocks)

        assert url == "https://notion.so/page-1"
        mock_notion.pages.update.assert_not_called()

    def test_without_blocks_the_text_is_converted(self, mock_notion):
        send_to_notion("## 見出し", api_key="key", database_id="db-id")

        _, kwargs = mock_notion.pages.create.call_args
        assert kwargs["children"] == _markdown_to_blocks("## 見出し")


class TestSendToNotionTags:
    def test_no_tags_omits_tags_property(self, mock_notion):
        send_to_notion("hello", api_key="key", database_id="db-id", tags=None)

        _, kwargs = mock_notion.pages.create.call_args
        assert "Tags" not in kwargs["properties"]

    def test_single_tag_sets_multi_select(self, mock_notion):
        send_to_notion("hello", api_key="key", database_id="db-id", tags=["agent"])

        _, kwargs = mock_notion.pages.create.call_args
        assert kwargs["properties"]["Tags"] == {
            "multi_select": [{"name": "agent"}]
        }

    def test_multiple_tags_all_included(self, mock_notion):
        send_to_notion("hello", api_key="key", database_id="db-id", tags=["agent", "xss"])

        _, kwargs = mock_notion.pages.create.call_args
        assert kwargs["properties"]["Tags"] == {
            "multi_select": [{"name": "agent"}, {"name": "xss"}]
        }

    def test_returns_page_url(self, mock_notion):
        url = send_to_notion("hello", api_key="key", database_id="db-id", tags=["agent"])
        assert url == "https://notion.so/page-1"


class TestSendToNotionExtraProperties:
    def test_extra_properties_merged(self, mock_notion):
        send_to_notion(
            "hello",
            api_key="key",
            database_id="db-id",
            extra_properties={"CharCount": {"number": 5}},
        )
        _, kwargs = mock_notion.pages.create.call_args
        assert kwargs["properties"]["CharCount"] == {"number": 5}

    def test_extra_properties_and_tags_both_set(self, mock_notion):
        send_to_notion(
            "hello",
            api_key="key",
            database_id="db-id",
            tags=["agent"],
            extra_properties={"HighCount": {"number": 3}},
        )
        _, kwargs = mock_notion.pages.create.call_args
        props = kwargs["properties"]
        assert props["Tags"] == {"multi_select": [{"name": "agent"}]}
        assert props["HighCount"] == {"number": 3}

    def test_none_extra_properties_no_effect(self, mock_notion):
        send_to_notion("hello", api_key="key", database_id="db-id", extra_properties=None)
        _, kwargs = mock_notion.pages.create.call_args
        assert "CharCount" not in kwargs["properties"]


class TestMarkdownToBlocksNesting:
    def test_indented_bullet_becomes_child_of_numbered(self):
        md = "1. 項目A\n  - サブ項目"
        blocks = _markdown_to_blocks(md)
        assert len(blocks) == 1
        assert blocks[0]["type"] == "numbered_list_item"
        children = blocks[0]["numbered_list_item"].get("children", [])
        assert len(children) == 1
        assert children[0]["type"] == "bulleted_list_item"

    def test_indented_tab_bullet_becomes_child(self):
        md = "1. 項目A\n\t- サブ項目"
        blocks = _markdown_to_blocks(md)
        assert len(blocks) == 1
        children = blocks[0]["numbered_list_item"].get("children", [])
        assert len(children) == 1

    def test_multiple_children(self):
        md = "1. 項目\n  - 子1\n  - 子2"
        blocks = _markdown_to_blocks(md)
        assert len(blocks) == 1
        children = blocks[0]["numbered_list_item"].get("children", [])
        assert len(children) == 2

    def test_non_indented_bullet_is_sibling(self):
        md = "1. 項目\n- 別項目"
        blocks = _markdown_to_blocks(md)
        assert len(blocks) == 2
        assert blocks[1]["type"] == "bulleted_list_item"


class TestHeadingBlocks:
    def test_bold_markers_stripped_from_heading(self):
        """見出しの ** が除去されること。"""
        blocks = _markdown_to_blocks("### **テーマ3**")
        assert blocks[0]["type"] == "heading_3"
        text = blocks[0]["heading_3"]["rich_text"][0]["text"]["content"]
        assert "**" not in text
        assert "テーマ3" in text

    def test_heading_with_colon_not_split(self):
        """見出し行は _split_label_colon の対象外であること。"""
        blocks = _markdown_to_blocks("### テーマ3：詳細")
        assert len(blocks) == 1
        assert blocks[0]["type"] == "heading_3"

    def test_trailing_asterisks_stripped(self):
        """末尾だけ ** が残るパターンも除去されること。"""
        blocks = _markdown_to_blocks("### テーマ3**")
        assert blocks[0]["type"] == "heading_3"
        text = blocks[0]["heading_3"]["rich_text"][0]["text"]["content"]
        assert "**" not in text


class TestLabelColonSplit:
    def test_colon_stripped_from_label(self):
        """ラベル部分から末尾の「：」が除去されること。"""
        md = "- **米中技術競争の進展：**強い動き"
        blocks = _markdown_to_blocks(md)
        # ラベルブロックの rich_text に「：」が含まれないこと
        label_block = blocks[0]
        texts = [rt["text"]["content"] for rt in label_block[label_block["type"]]["rich_text"]]
        assert "：" not in "".join(texts)

    def test_fullwidth_colon_stripped(self):
        md = "**AI競争：**内容あり"
        blocks = _markdown_to_blocks(md)
        label_block = blocks[0]
        texts = [rt["text"]["content"] for rt in label_block[label_block["type"]]["rich_text"]]
        assert "：" not in "".join(texts)

    def test_colon_outside_bold_leaves_no_stray_asterisks(self):
        """A colon after the closing ** must not leave "**" glued to the label."""
        md = "- **金利（悪化）**：インフレ指標の上振れが続いた。"
        blocks = _markdown_to_blocks(md)
        label_block = blocks[0]
        texts = [rt["text"]["content"] for rt in label_block[label_block["type"]]["rich_text"]]
        assert "".join(texts) == "金利（悪化）"
        body_block = blocks[1]
        body = "".join(rt["text"]["content"] for rt in body_block[body_block["type"]]["rich_text"])
        assert body == "インフレ指標の上振れが続いた。"

    def test_colon_inside_link_label_not_split(self):
        """リンクラベル内の「：」は分割対象外であること（リンクが分断されないこと）。"""
        md = "- [ブレント原油$90突破：米イラン衝突激化（Bloomberg、7/19）](https://example.com/a)"
        blocks = _markdown_to_blocks(md)
        assert len(blocks) == 1
        block = blocks[0]
        assert block["type"] == "bulleted_list_item"
        rich_text = block["bulleted_list_item"]["rich_text"]
        # The whole label must stay linked to the URL, not be torn into a
        # heading fragment ("[ブレント原油$90突破") plus a stray paragraph.
        assert len(rich_text) == 1
        assert rich_text[0]["text"]["link"]["url"] == "https://example.com/a"
        assert rich_text[0]["text"]["content"] == "ブレント原油$90突破：米イラン衝突激化（Bloomberg、7/19）"


class TestBlockToTextTableRow:
    def test_table_row_renders_pipe_format(self):
        block = {
            "type": "table_row",
            "table_row": {"cells": [
                [{"text": {"content": "週初"}}],
                [{"text": {"content": "週末"}}],
            ]},
        }
        assert _block_to_text(block) == "| 週初 | 週末 |"


def _page(page_id: str, title: str, url: str = "https://notion.so/p"):
    return {
        "id": page_id,
        "url": url,
        "parent": {"database_id": "db-id"},
        "properties": {"Name": {"type": "title", "title": [
            {"text": {"content": title}}
        ]}},
    }


class TestAppendToPageByTitle:
    def test_appends_blocks_to_the_matching_page(self, mock_notion):
        with patch(
            "src.notifier.notion._search_tagged_pages",
            return_value=[_page("p-2", "別のページ"), _page("p-1", "マーケットブリーフィング — 2026-07-31")],
        ):
            url = append_to_page_by_title(
                "## セクター動向\n\n本文",
                api_key="k",
                database_id="db-id",
                title="マーケットブリーフィング — 2026-07-31",
            )

        assert url == "https://notion.so/p"
        args, kwargs = mock_notion.blocks.children.append.call_args
        assert kwargs["block_id"] == "p-1"
        assert kwargs["children"] == _markdown_to_blocks("## セクター動向\n\n本文")

    def test_no_matching_page_appends_nothing_and_returns_empty(self):
        with patch("src.notifier.notion.Client") as MockClient:
            notion = _make_notion_mock()
            MockClient.return_value = notion
            with patch("src.notifier.notion._search_tagged_pages", return_value=[_page("p-2", "別")]):
                url = append_to_page_by_title(
                    "本文", api_key="k", database_id="db-id", title="無い題名",
                )

        assert url == ""
        notion.blocks.children.append.assert_not_called()

    def test_missing_credentials_returns_empty(self):
        assert append_to_page_by_title("本文", api_key="", database_id="db", title="t") == ""


def test_fenced_code_becomes_one_code_block():
    """#655: chat answers carry code; its lines must not turn into headings or lists."""
    from src.notifier.markdown import markdown_to_notion_blocks

    blocks = markdown_to_notion_blocks("before\n\n```python\n# comment\n- x = 1\n```\nafter")

    assert [b["type"] for b in blocks] == ["paragraph", "code", "paragraph"]
    assert blocks[1]["code"]["language"] == "python"
    assert blocks[1]["code"]["rich_text"][0]["text"]["content"] == "# comment\n- x = 1"


def test_unknown_or_unclosed_fence_still_converts():
    from src.notifier.markdown import markdown_to_notion_blocks

    blocks = markdown_to_notion_blocks("```nosuchlang\na")

    assert blocks[0]["code"]["language"] == "plain text"
    assert blocks[0]["code"]["rich_text"][0]["text"]["content"] == "a"


def _texts(block):
    return "".join(rt["text"]["content"] for rt in block[block["type"]]["rich_text"])


@pytest.mark.parametrize(
    "line",
    ["1. **ファイルに保存する：** 書き込みを許可してもらえれば保存します。",
     "1. **ファイルに保存する**： 書き込みを許可してもらえれば保存します。"],
)
def test_numbered_label_keeps_its_number_without_stray_asterisks(line):
    """A numbered "**label：** content" line must not leave "**" in the label."""
    blocks = _markdown_to_blocks(line)

    assert _texts(blocks[0]) == "1. ファイルに保存する"
    assert _texts(blocks[1]) == "書き込みを許可してもらえれば保存します。"
    assert "*" not in _texts(blocks[0]) + _texts(blocks[1])


def test_numbered_item_without_label_stays_a_list_item():
    blocks = _markdown_to_blocks("12. ただの項目")

    assert [b["type"] for b in blocks] == ["numbered_list_item"]
    assert _texts(blocks[0]) == "ただの項目"


@pytest.mark.parametrize("fence", ["````", "`````", "~~~", "~~~~"])
def test_longer_or_tilde_fence_keeps_inner_markdown_verbatim(fence):
    """A fence of 4+ backticks (or tildes) wraps Markdown that itself holds ``` fences."""
    md = f"before\n{fence}markdown\n# 見出し\n```\ncode\n```\n- [ ] todo\n{fence}\nafter"

    blocks = _markdown_to_blocks(md)

    assert [b["type"] for b in blocks] == ["paragraph", "code", "paragraph"]
    assert blocks[1]["code"]["rich_text"][0]["text"]["content"] == "# 見出し\n```\ncode\n```\n- [ ] todo"


def test_shorter_fence_does_not_close_a_longer_one():
    blocks = _markdown_to_blocks("````\na\n```\nb\n````")

    assert [b["type"] for b in blocks] == ["code"]
    assert blocks[0]["code"]["rich_text"][0]["text"]["content"] == "a\n```\nb"


def test_label_content_with_a_long_asterisk_run_converts_quickly():
    """No polynomial backtracking on a run of "*" after the label (CodeQL)."""
    import time

    start = time.monotonic()
    blocks = _markdown_to_blocks("- **ラベル：** " + "*" * 50_000 + " x" + " " * 50_000)
    assert time.monotonic() - start < 1.0
    assert _texts(blocks[0]) == "ラベル"


@pytest.mark.parametrize(
    "line",
    ["[\\" * 40_000, "[a](http://" * 20_000, "[" * 80_000],
    ids=["unclosed-labels", "unclosed-urls", "brackets"],
)
def test_unclosed_links_convert_in_linear_time(line):
    """CodeQL py/polynomial-redos: these took many seconds when the regex rescanned the line."""
    start = time.perf_counter()
    blocks = _markdown_to_blocks(line)

    assert time.perf_counter() - start < 2
    assert _texts(blocks[0]) == line


@pytest.mark.parametrize(
    "line, expected",
    [
        ("a [b](https://e.com/?x[]=1) c", [("a ", None), ("b", "https://e.com/?x[]=1"), (" c", None)]),
        ("[a](http://) x", [("[a](http://) x", None)]),
        ("[**a**](http://x", [("[", None), ("a", None), ("](http://x", None)]),
        ("[x [b](https://e.com)", [("[x ", None), ("b", "https://e.com")]),
    ],
    ids=["brackets-in-url", "empty-url", "bold-in-unclosed-link", "stray-bracket"],
)
def test_inline_link_edges(line, expected):
    rich_text = _markdown_to_blocks(line)[0]["paragraph"]["rich_text"]

    assert [(rt["text"]["content"], rt["text"].get("link", {}).get("url")) for rt in rich_text] == expected
