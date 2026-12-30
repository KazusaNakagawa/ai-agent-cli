"""Tests for scripts/build_guide_index.py and the checked-in guide search index.

The guide is static HTML with no build step, so its search index is committed.
``test_checked_in_index_is_current`` is what keeps it from going stale.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_guide_index as bgi  # noqa: E402


def page(body: str, page_id: str = "demo") -> str:
    return (
        f'<html data-page="{page_id}"><head><title>head title</title></head>'
        f'<body><p>outside</p><main id="content">{body}</main><p>after</p></body></html>'
    )


def test_splits_the_body_at_headings():
    parsed = bgi.parse_page(page(
        "<h1>Title</h1><p>intro</p>"
        '<h2 id="one">One</h2><p>first</p>'
        '<h3 id="two">Two</h3><p>second</p>'
    ))
    assert parsed == {"id": "demo", "sections": [
        {"id": "", "title": "Title", "text": "intro"},
        {"id": "one", "title": "One", "text": "first"},
        {"id": "two", "title": "Two", "text": "second"},
    ]}


def test_inline_tags_do_not_split_words_but_block_tags_do():
    parsed = bgi.parse_page(page(
        "<h1>T</h1><p>set <code>BRAVE</code>_API_KEY</p><table><tr><td>a</td><td>b</td></tr></table>"
    ))
    assert parsed["sections"][0]["text"] == "set BRAVE_API_KEY a b"


def test_decodes_entities_and_ignores_scripts():
    parsed = bgi.parse_page(page("<h1>Q&amp;A</h1><p>1 &lt; 2</p><script>var x;</script>"))
    assert parsed["sections"] == [{"id": "", "title": "Q&A", "text": "1 < 2"}]


def test_page_without_text_still_has_its_title_section():
    assert bgi.parse_page(page("<h1>T</h1>"))["sections"] == [{"id": "", "title": "T", "text": ""}]


@pytest.mark.parametrize("html, message", [
    (page("<h1>T</h1><h2>No id</h2>"), "No id"),
    ("<html><body><main id='content'></main></body></html>", "data-page"),
    ('<html data-page="x"><body></body></html>', "content"),
])
def test_rejects_pages_that_cannot_be_linked_to(html, message):
    with pytest.raises(ValueError, match=message):
        bgi.parse_page(html)


def test_check_mode_reports_a_stale_index(tmp_path, capsys):
    (tmp_path / "guide").mkdir()
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(page("<h1>T</h1><p>old</p>"), encoding="utf-8")

    assert bgi.main(["--docs", str(tmp_path), "--check"]) == 1  # missing
    assert bgi.main(["--docs", str(tmp_path)]) == 0
    assert bgi.main(["--docs", str(tmp_path), "--check"]) == 0

    (tmp_path / "index.html").write_text(page("<h1>T</h1><p>new</p>"), encoding="utf-8")
    assert bgi.main(["--docs", str(tmp_path), "--check"]) == 1
    assert "scripts/build_guide_index.py" in capsys.readouterr().err


def test_checked_in_index_is_current():
    index = REPO_ROOT / "docs" / "assets" / "search-index.js"
    assert index.read_text(encoding="utf-8") == bgi.render_index(REPO_ROOT / "docs"), (
        "guide search index is stale — run: python3 scripts/build_guide_index.py"
    )


def test_index_covers_every_page_in_the_sidebar():
    guide_js = (REPO_ROOT / "docs" / "assets" / "guide.js").read_text(encoding="utf-8")
    nav_ids = re.findall(r'\{ id: "([^"]+)", href:', guide_js)
    assert nav_ids
    assert sorted(nav_ids) == sorted(p["id"] for p in bgi.build_index(REPO_ROOT / "docs"))
