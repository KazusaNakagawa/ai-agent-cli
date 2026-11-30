"""Append a chat answer to the dated market briefing page in Notion (#655).

Pages are never created here: the daily batch always creates its own, so a page
made from chat would leave two with the same title.
"""
from notion_client import Client

from src.logger import get_logger
from src.notifier.markdown import markdown_to_notion_blocks
from src.notifier.notion import _extract_page_title, _paginate

logger = get_logger(__name__)

# The Notion API accepts at most 100 blocks per request.
_BATCH = 100
_DIVIDER = {"object": "block", "type": "divider", "divider": {}}


class NotionAppendError(Exception):
    """The answer did not reach Notion; the message is safe to show the user."""


class NotionPageNotFound(NotionAppendError):
    """There is no briefing page for the date."""


def _reason(exc: Exception) -> str:
    code = getattr(exc, "code", None)
    return f" ({getattr(code, 'value', code)})" if code else ""


def _find_page(notion: Client, database_id: str, title: str) -> dict | None:
    """Return the live page titled ``title`` in the database, or None."""
    results = _paginate(notion.search, {
        "query": title,
        "filter": {"value": "page", "property": "object"},
        "page_size": 100,
    })
    wanted = database_id.replace("-", "")
    for page in results:
        parent_id = (page.get("parent", {}).get("database_id") or "").replace("-", "")
        if page.get("archived") or page.get("in_trash") or parent_id != wanted:
            continue
        if _extract_page_title(page) == title:
            return page
    return None


def append_to_briefing_page(markdown: str, date_str: str, api_key: str, database_id: str) -> str:
    """Append ``markdown`` to the briefing page for ``date_str`` and return its URL.

    Raises ``NotionPageNotFound`` when there is no such page, and
    ``NotionAppendError`` when Notion fails. Nothing is retried: a request that
    failed may have been applied, and sending it again would duplicate content.
    """
    title = f"マーケットブリーフィング — {date_str}"
    notion = Client(auth=api_key)
    try:
        page = _find_page(notion, database_id, title)
    except Exception as exc:
        logger.exception("Notion search failed (database_id=%s)", database_id)
        raise NotionAppendError(
            f"Could not search Notion{_reason(exc)}. Check the integration key."
        ) from exc
    if page is None:
        raise NotionPageNotFound(
            f"There is no briefing page for {date_str} yet. Run the briefing, and check that "
            "the integration is connected to the database."
        )

    blocks = [_DIVIDER, *markdown_to_notion_blocks(markdown)]
    for start in range(0, len(blocks), _BATCH):
        try:
            notion.blocks.children.append(block_id=page["id"], children=blocks[start:start + _BATCH])
        except Exception as exc:
            logger.exception("failed to append Notion blocks (page_id=%s, index=%d)", page["id"], start)
            outcome = (
                "Only part of the answer was added; check the page before trying again."
                if start
                else "Notion did not accept the content."
            )
            raise NotionAppendError(f"{outcome}{_reason(exc)}") from exc
    return page.get("url", "")
