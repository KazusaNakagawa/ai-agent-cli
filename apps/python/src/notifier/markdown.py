"""Markdown → Notion block conversion utilities."""

import re

from src.constants import (
    NOTION_CHAR_LIMIT,
    NOTION_HEADING_RE,
    NOTION_INDENT_RE,
    NOTION_INLINE_RE,
    NOTION_LABEL_COLON_RE,
    NOTION_LIST_TYPES,
)


def _parse_inline(text: str) -> list[dict]:
    """Convert one line of inline markdown to a list of Notion rich_text objects.

    Supports: **bold**, [label](url); everything else is plain text. Also chunks
    the text so it never exceeds the 2000-character limit.
    """
    rich_texts: list[dict] = []
    pos = 0  # end of the text already emitted
    search_from = 0
    last_paren = text.rfind(")")

    while m := NOTION_INLINE_RE.search(text, search_from):
        end = m.end()
        if m.group(1) is None:
            # A link needs a non-empty rest of the URL and a closing ")". Comparing
            # with last_paren first avoids a scan to the end for each unclosed link.
            close = text.find(")", end) if end < last_paren else -1
            if close <= end:
                search_from = m.start() + 1
                continue
            end = close + 1

        if m.start() > pos:
            rich_texts.extend(_plain_chunks(text[pos:m.start()]))

        if m.group(1) is not None:
            rich_texts.extend(_plain_chunks(m.group(1), bold=True))
        else:
            rich_texts.extend(_link_chunks(m.group(2), text[m.start(3):close]))

        pos = search_from = end

    if pos < len(text):
        rich_texts.extend(_plain_chunks(text[pos:]))

    return rich_texts or [{"type": "text", "text": {"content": ""}}]


def _plain_chunks(text: str, bold: bool = False) -> list[dict]:
    """Return plain-text rich_text chunked every 2000 characters."""
    result = []
    for i in range(0, max(len(text), 1), NOTION_CHAR_LIMIT):
        chunk = text[i:i + NOTION_CHAR_LIMIT]
        item: dict = {"type": "text", "text": {"content": chunk}}
        if bold:
            item["annotations"] = {"bold": True}
        result.append(item)
    return result


def _link_chunks(label: str, url: str) -> list[dict]:
    """Return linked rich_text, chunking when the label exceeds 2000 characters."""
    result = []
    for i in range(0, max(len(label), 1), NOTION_CHAR_LIMIT):
        chunk = label[i:i + NOTION_CHAR_LIMIT]
        result.append({
            "type": "text",
            "text": {"content": chunk, "link": {"url": url}},
            "annotations": {"color": "blue"},
        })
    return result


def _list_block(block_type: str, text: str) -> dict:
    """Shared factory that builds numbered_list_item / bulleted_list_item blocks."""
    return {
        "object": "block",
        "type": block_type,
        block_type: {"rich_text": _parse_inline(text)},
    }


def _line_to_block(line: str) -> dict | None:
    """Convert one line to a Notion block dict. Handles blanks, dividers, headings, lists, paragraphs."""
    stripped = line.rstrip()

    if not stripped:
        return None

    if re.fullmatch(r"-{3,}", stripped):
        return {"object": "block", "type": "divider", "divider": {}}

    m = re.match(r"^(#{1,})\s+(.*)", stripped)
    if m:
        level = len(m.group(1))
        block_type = f"heading_{min(level, 3)}"
        heading_text = re.sub(r"^#+\s*", "", m.group(2))
        heading_text = re.sub(r"^\*{2}|\*{2}$", "", heading_text).strip()
        return {
            "object": "block",
            "type": block_type,
            block_type: {"rich_text": _parse_inline(heading_text)},
        }

    m = re.fullmatch(r"\*\*(.+?)\*\*", stripped)
    if m:
        return {
            "object": "block",
            "type": "heading_3",
            "heading_3": {"rich_text": _parse_inline(m.group(1))},
        }

    m = re.match(r"^[-*]\s+(.*)", stripped)
    if m:
        return _list_block("bulleted_list_item", m.group(1))

    m = re.match(r"^\d+\.\s+(.*)", stripped)
    if m:
        return _list_block("numbered_list_item", m.group(1))

    return _paragraph_block(stripped)


def _paragraph_block(text: str) -> dict:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": _parse_inline(text)},
    }


# Fence info strings mapped to the language names Notion accepts.
_CODE_LANGUAGES = {
    "bash": "bash", "sh": "shell", "shell": "shell", "python": "python", "py": "python",
    "javascript": "javascript", "js": "javascript", "typescript": "typescript",
    "ts": "typescript", "json": "json", "yaml": "yaml", "yml": "yaml", "sql": "sql",
    "html": "html", "css": "css", "markdown": "markdown", "mermaid": "mermaid",
}


def _code_block(info: str, lines: list[str]) -> dict:
    return {
        "object": "block",
        "type": "code",
        "code": {
            "rich_text": _plain_chunks("\n".join(lines)),
            "language": _CODE_LANGUAGES.get(info.strip().lower(), "plain text"),
        },
    }


def _is_table_row(line: str) -> bool:
    stripped = line.rstrip()
    return stripped.startswith("|") and stripped.endswith("|")


def _is_table_separator(line: str) -> bool:
    stripped = line.rstrip()
    return bool(re.fullmatch(r"[\|\s\-:]+", stripped) and "|" in stripped)


def _table_rows_to_block(rows: list[str]) -> dict:
    """Convert consecutive Markdown table rows into a Notion table block."""
    data_rows = [r for r in rows if not _is_table_separator(r)]
    has_header = len(rows) >= 2 and _is_table_separator(rows[1])

    def parse_cells(row: str) -> list[list[dict]]:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        return [_parse_inline(c) for c in cells]

    table_width = max((len(parse_cells(r)) for r in data_rows), default=1)

    children = []
    for row in data_rows:
        cells = parse_cells(row)
        while len(cells) < table_width:
            cells.append([{"type": "text", "text": {"content": ""}}])
        children.append({
            "type": "table_row",
            "table_row": {"cells": cells},
        })

    return {
        "object": "block",
        "type": "table",
        "table": {
            "table_width": table_width,
            "has_column_header": has_header,
            "has_row_header": False,
            "children": children,
        },
    }


def _split_label_colon(line: str) -> list[str]:
    """Split a "label：content" line into two lines. Return unchanged if it does not match.

    Example: "- **AI・クラウド：**強い。..." → ["**AI・クラウド：**", "強い。..."]
    - Strip the list prefix (- / *); a numbered prefix ("1. ") stays on the label.
    - Strip existing ** markers before re-adding them (prevents double **).
    """
    m = NOTION_LABEL_COLON_RE.match(line.rstrip())
    if not m:
        return [line]
    label_part = m.group(3)
    if label_part.count("[") != label_part.count("]"):
        # The colon sits inside an unclosed Markdown link label
        # (e.g. "- [heading:body](url)"); splitting here would tear the link in two.
        return [line]
    # Drop the colon before the ** markers: the colon may sit inside the bold
    # ("**label\uFF1A**") or after it ("**label**\uFF1A"), and both must strip cleanly.
    label = label_part.rstrip("\uFF1A:").strip("* ")
    if not label:
        return [line]
    if m.group(2):
        # A numbered item keeps its number: it carries the order ("two ways: 1. ... 2. ...").
        label = f"{m.group(2)}. {label}"
    # Drop a leading "**" run (and the space after it) and a trailing one.
    # String methods, not a regex: "\s*\*+$" backtracks polynomially on a long
    # run of "*" (CodeQL py/polynomial-redos).
    content = m.group(4).strip()
    if content.startswith("*"):
        content = content.lstrip("*").lstrip()
    if content.endswith("*"):
        content = content.rstrip("*").rstrip()
    return [f"**{label}**", content]


# A fence is 3+ backticks or tildes. Markdown that itself holds ``` fences is
# wrapped in a longer one (````markdown ... ````), so the length matters.
_FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})([^`]*)$")


def _closes_fence(line: str, marker: str) -> bool:
    """True when ``line`` closes a fence opened with ``marker``: same character, at least as long."""
    stripped = line.strip()
    return len(stripped) >= len(marker) and stripped == marker[0] * len(stripped)


def markdown_to_notion_blocks(markdown: str) -> list[dict]:
    """Convert a Markdown string into a list of Notion block dicts.

    - Fenced code blocks become Notion code blocks, kept verbatim.
    - Markdown tables become Notion table blocks.
    - Indented list items (2 spaces/tab + - or 1.) are appended to the children
      of the preceding list block.
    - "label：content" lines are split into separate label/content blocks
      (excluding table and indented lines).
    """
    markdown = re.sub(r"\*{4,}", "**", markdown)
    blocks: list[dict] = []
    raw_lines = markdown.splitlines()
    i = 0
    while i < len(raw_lines):
        line = raw_lines[i]

        fence = _FENCE_OPEN_RE.match(line)
        if fence:
            marker = fence.group(1)
            i += 1
            code_lines = []
            while i < len(raw_lines) and not _closes_fence(raw_lines[i], marker):
                code_lines.append(raw_lines[i])
                i += 1
            blocks.append(_code_block(fence.group(2), code_lines))
            i += 1
            continue

        if _is_table_row(line) or _is_table_separator(line):
            table_lines = []
            while i < len(raw_lines) and (_is_table_row(raw_lines[i]) or _is_table_separator(raw_lines[i])):
                table_lines.append(raw_lines[i])
                i += 1
            blocks.append(_table_rows_to_block(table_lines))
            continue

        m = NOTION_INDENT_RE.match(line)
        if m:
            marker, text = m.group(2), m.group(3)
            block_type = "numbered_list_item" if marker[0].isdigit() else "bulleted_list_item"
            child = _list_block(block_type, text)
            if blocks and blocks[-1].get("type") in NOTION_LIST_TYPES:
                ptype = blocks[-1]["type"]
                blocks[-1][ptype].setdefault("children", []).append(child)
            else:
                blocks.append(child)
            i += 1
            continue

        is_heading = NOTION_HEADING_RE.match(line)
        expanded_lines = [line] if is_heading else _split_label_colon(line)
        for expanded in expanded_lines:
            block = _line_to_block(expanded)
            if block is not None:
                blocks.append(block)
        i += 1
    return blocks
