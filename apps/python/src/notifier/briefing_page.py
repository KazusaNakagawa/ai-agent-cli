"""Append a chat answer to the dated market briefing page in Notion (#655)."""
import threading

from notion_client import Client

from src.logger import get_logger
from src.notifier.markdown import markdown_to_notion_blocks
from src.notifier.notion import _append_blocks, _create_page, _extract_page_title, _paginate

logger = get_logger(__name__)

_TAGS = ["agent"]
_DIVIDER = {"object": "block", "type": "divider", "divider": {}}

# Notion's search index lags behind writes, so remember the pages already used:
# without this, two saves in a row would create the day's page twice. The lock
# keeps concurrent saves from doing the same.
_page_ids: dict[tuple[str, str], tuple[str, str]] = {}
_lock = threading.Lock()


class NotionAppendError(Exception):
    """The answer did not reach Notion; the message is safe to show the user."""


def _find_page(notion: Client, database_id: str, title: str) -> tuple[str, str] | None:
    """Return ``(page_id, url)`` of the live page titled ``title``, or None.

    Search errors propagate: treating them as "not found" would create a
    duplicate page.
    """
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
            return page["id"], page.get("url", "")
    return None


def _append_to_existing(notion: Client, page: tuple[str, str], blocks: list[dict]) -> str:
    page_id, url = page
    if not _append_blocks(notion, page_id, [_DIVIDER, *blocks]):
        raise NotionAppendError("Notion did not accept the content. Check the server logs.")
    return url


def append_to_briefing_page(markdown: str, date_str: str, api_key: str, database_id: str) -> str:
    """Append ``markdown`` to the briefing page for ``date_str``, creating it if missing.

    Returns the page URL. Raises ``NotionAppendError`` when nothing, or only
    part of the content, was written.
    """
    title = f"マーケットブリーフィング — {date_str}"
    key = (database_id, title)
    blocks = markdown_to_notion_blocks(markdown)
    notion = Client(auth=api_key)

    with _lock:
        remembered = _page_ids.get(key)
        if remembered:
            try:
                return _append_to_existing(notion, remembered, blocks)
            except NotionAppendError:
                # Deleted or archived since: look it up again.
                del _page_ids[key]

        try:
            found = _find_page(notion, database_id, title)
        except Exception as exc:
            logger.exception("Notion search failed (database_id=%s)", database_id)
            code = getattr(exc, "code", None)
            reason = f" ({getattr(code, 'value', code)})" if code else ""
            raise NotionAppendError(
                f"Could not search Notion{reason}. Check the integration key."
            ) from exc

        if found:
            url = _append_to_existing(notion, found, blocks)
            _page_ids[key] = found
            return url

        # A database without a Tags property rejects the tag, so retry bare.
        page = _create_page(notion, database_id, title, blocks, _TAGS, strict=True) or _create_page(
            notion, database_id, title, blocks, strict=True
        )
        if not page:
            raise NotionAppendError(
                "Could not create the briefing page. Check NOTION_DATABASE_ID and that "
                "the integration is connected to that database."
            )
        url = page.get("url", "")
        _page_ids[key] = (page["id"], url)
        return url
