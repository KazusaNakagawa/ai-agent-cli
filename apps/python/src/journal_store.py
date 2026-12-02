"""Journal store — one Markdown file per entry.

Each journal entry is a standalone Markdown file under ``JOURNAL_DIR`` named
``YYYY-MM-DD_HHMMSS.md`` (the file stem is the entry id). A single day can
therefore hold many independent entries, and an entry can be removed by
deleting its file.

Backward compatibility: legacy day-based files named ``YYYY-MM-DD.md`` (one
file per day from the previous append-only model) are still listed and
readable. Their entry id is the bare date. No one-shot migration is required —
old files are picked up on read, new entries use the per-entry naming.

``JOURNAL_DIR`` lives under ``output/`` which is gitignored, so personal
notes are never committed (matches the briefing output convention).
"""
import os
import re
import threading
from datetime import datetime
from pathlib import Path

from src import paths
from src.private_files import (
    PRIVATE_FILE_MODE,
    append_private_text,
    ensure_private_dir,
    write_private_text,
)
from src.logger import get_logger

logger = get_logger(__name__)

JOURNAL_DIR = paths.OUTPUT_DIR / "journal"

# Serializes sidecar read-modify-write so concurrent save_item/save_notion_meta
# calls for the same entry can't clobber each other's update.
_SIDECAR_LOCK = threading.Lock()

# Entry id: a date, optionally followed by "_<suffix>" (time and/or collision
# counter). Legacy day files (bare "YYYY-MM-DD") match with no suffix.
_ENTRY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:_[0-9A-Za-z-]+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def today() -> str:
    """Return today's date as YYYY-MM-DD (local time)."""
    return datetime.now().strftime("%Y-%m-%d")


def _validate_date(value: str) -> None:
    """Raise ValueError unless value is a real calendar date (YYYY-MM-DD)."""
    if not _DATE_RE.match(value):
        raise ValueError(f"Invalid journal date: {value!r}")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Invalid journal date: {value!r}") from exc


def date_of(entry_id: str) -> str:
    """Return the date (YYYY-MM-DD) embedded in an entry id."""
    m = _ENTRY_RE.match(entry_id)
    if not m:
        raise ValueError(f"Invalid journal entry id: {entry_id!r}")
    return m.group(1)


def _path_for(entry_id: str) -> Path:
    """Return the file path for an entry id, validating its format first."""
    if not _ENTRY_RE.match(entry_id):
        raise ValueError(f"Invalid journal entry id: {entry_id!r}")
    return JOURNAL_DIR / f"{entry_id}.md"


def _item_path(entry_id: str) -> Path:
    return JOURNAL_DIR / f"{entry_id}.json"


def _read_sidecar(path: Path) -> dict:
    import json

    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        logger.warning("failed to read journal sidecar at %s; treating as empty", path, exc_info=True)
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("failed to decode journal sidecar JSON at %s; treating as empty", path, exc_info=True)
        return {}


def _merge_sidecar(entry_id: str, updates: dict) -> None:
    """Merge ``updates`` into the entry's JSON sidecar, preserving other keys.

    ``item`` (short label) and ``notion_page_id`` (Notion sync) share this same
    file, so a write from one must not clobber a value written by the other.
    The read-modify-write is serialized by ``_SIDECAR_LOCK`` so concurrent
    updates (e.g. an item label saved while a background Notion sync writes
    the page id) can't race each other.
    """
    import json

    path = _item_path(entry_id)
    with _SIDECAR_LOCK:
        data = _read_sidecar(path)
        data.update(updates)
        write_private_text(path, json.dumps(data, ensure_ascii=False))


MAX_ITEM_LENGTH = 20  # shared limit for sidebar titles / item labels

_LEADING_MARKUP_RE = re.compile(r"^[\s#*_>-]+")
# Trailing markup is stripped with a scan, not `[\s#*_>:]+$`: re.sub retries
# that pattern from every start position, which is quadratic on a long run of
# those characters followed by anything else.
_TRAILING_MARKUP_CHARS = frozenset("#*_>:")
_LABEL_ONLY_LINES = {"you", "ai"}  # matches USER_LABEL/AI_LABEL in journalQa.ts


def _strip_trailing_markup(text: str) -> str:
    end = len(text)
    while end and (text[end - 1].isspace() or text[end - 1] in _TRAILING_MARKUP_CHARS):
        end -= 1
    return text[:end]


def derive_title(content: str) -> str:
    """Derive a short (<=MAX_ITEM_LENGTH char) sidebar title from an entry's raw content.

    Used as a fallback when no explicit item label is supplied (or it's blank),
    so a new entry never ends up with an empty item — the first non-empty,
    non-label line is picked and stripped of markdown markup (headers, bold
    labels like ``**You:**``, list bullets) before truncating.
    """
    for line in content.splitlines():
        text = _strip_trailing_markup(_LEADING_MARKUP_RE.sub("", line)).strip()
        if text and text.lower() not in _LABEL_ONLY_LINES:
            return text[:MAX_ITEM_LENGTH].rstrip()
    return ""


def save_item(entry_id: str, item: str) -> None:
    """Persist a short item label (≤MAX_ITEM_LENGTH chars) alongside the entry markdown."""
    if not _ENTRY_RE.match(entry_id):
        raise ValueError(f"Invalid journal entry id: {entry_id!r}")
    _merge_sidecar(entry_id, {"item": item[:MAX_ITEM_LENGTH]})


def get_item(entry_id: str) -> str:
    """Return the stored item label for an active entry, or empty string if absent."""
    if not _ENTRY_RE.match(entry_id):
        return ""
    return _read_sidecar(_item_path(entry_id)).get("item", "")


def save_notion_meta(entry_id: str, page_id: str, url: str = "") -> None:
    """Persist the Notion page id (and page url, for UI display) for this entry."""
    if not _ENTRY_RE.match(entry_id):
        raise ValueError(f"Invalid journal entry id: {entry_id!r}")
    updates = {"notion_page_id": page_id}
    if url:
        updates["notion_url"] = url
    _merge_sidecar(entry_id, updates)


def get_notion_meta(entry_id: str) -> str:
    """Return the entry's synced Notion page id, or empty string if not yet synced."""
    if not _ENTRY_RE.match(entry_id):
        return ""
    return _read_sidecar(_item_path(entry_id)).get("notion_page_id", "")


def get_notion_url(entry_id: str) -> str:
    """Return the entry's synced Notion page URL, or empty string if not yet synced."""
    if not _ENTRY_RE.match(entry_id):
        return ""
    return _read_sidecar(_item_path(entry_id)).get("notion_url", "")


def get_trashed_item(entry_id: str) -> str:
    """Return the stored item label for a soft-deleted entry, or empty string."""
    import json

    if not _ENTRY_RE.match(entry_id):
        return ""
    p = _deleted_dir() / f"{entry_id}.json"
    if not p.exists():
        return ""
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("item", "")
    except Exception:
        return ""


def _create_exclusive(path: Path, body: str) -> None:
    """Create ``path`` owner-only; raise ``FileExistsError`` if it already exists."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
    path.chmod(PRIVATE_FILE_MODE)  # the umask may have removed owner bits
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(body)


def append_entry(content: str, date: str | None = None) -> str:
    """Create a new entry file for the given date and return its entry id.

    Each call writes a distinct file named ``{date}_{HHMMSS}.md``; if that name
    is already taken (two entries within the same second), a ``-N`` counter is
    appended so no entry overwrites another.
    """
    text = content.strip()
    if not text:
        raise ValueError("Journal entry content must not be empty")

    date = date or today()
    _validate_date(date)
    ensure_private_dir(JOURNAL_DIR)

    now = datetime.now()
    base = f"{date}_{now.strftime('%H%M%S')}"
    timestamp = now.strftime("%H:%M:%S")
    body = f"# Journal {date}\n\n## {timestamp}\n\n{text}\n"

    # Exclusive create ("x") guarantees a fresh file; on collision bump the
    # counter and retry so concurrent appends within the same second don't
    # clobber each other.
    entry_id = base
    n = 1
    while True:
        try:
            _create_exclusive(JOURNAL_DIR / f"{entry_id}.md", body)
            return entry_id
        except FileExistsError:
            # Zero-pad so reverse-lexicographic listing keeps creation order
            # even past 9 entries in the same second (-000010 sorts after -000009).
            entry_id = f"{base}-{n:06d}"
            n += 1


def append_to_entry(entry_id: str, content: str) -> bool:
    """Append additional content to an existing entry file.

    Returns True if the entry was found and updated, False if it does not exist.
    Used when a brainstorm session continues: subsequent turns are appended to
    the same file rather than creating a new one.
    """
    text = content.strip()
    if not text:
        return False
    if not _ENTRY_RE.match(entry_id):
        return False
    path = JOURNAL_DIR / f"{entry_id}.md"
    if not path.exists() or not path.is_file():
        return False
    append_private_text(path, f"\n\n---\n\n{text}\n")
    return True


def _list_entry_files(directory: Path) -> list[tuple[str, Path]]:
    """Return (entry_id, path) for entry files in a directory, newest first.

    Entry ids start with the date and embed the time, so a reverse
    lexicographic sort yields newest-first ordering.
    """
    if not directory.exists():
        return []
    files = [
        (path.stem, path)
        for path in directory.glob("*.md")
        if path.is_file() and _ENTRY_RE.match(path.stem)
    ]
    files.sort(key=lambda f: f[0], reverse=True)
    return files


def list_files() -> list[tuple[str, Path]]:
    """Return (entry_id, path) for available entries, newest first."""
    return _list_entry_files(JOURNAL_DIR)


def list_trashed() -> list[tuple[str, Path]]:
    """Return (entry_id, path) for soft-deleted entries, newest first."""
    return _list_entry_files(_deleted_dir())


def read_entry(entry_id: str) -> str | None:
    """Return the Markdown body for an entry id, or None if it does not exist."""
    if not _ENTRY_RE.match(entry_id):
        return None
    path = JOURNAL_DIR / f"{entry_id}.md"
    if not path.exists() or not path.is_file():
        return None
    return path.read_text(encoding="utf-8")


def read_trashed_entry(entry_id: str) -> str | None:
    """Return the Markdown body for a soft-deleted entry, or None if absent.

    Mirrors ``read_entry`` but reads from the trash directory so the UI can
    preview an entry's content before deciding whether to restore or purge it.
    """
    if not _ENTRY_RE.match(entry_id):
        return None
    path = _deleted_dir() / f"{entry_id}.md"
    if not path.exists() or not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        # Restore/purge can move or delete the file between the check above and
        # the read; treat that race as a normal not-found rather than a 500.
        return None


def _deleted_dir() -> Path:
    """Return the trash directory for soft-deleted entries."""
    return JOURNAL_DIR / "deleted"


def soft_delete(entry_id: str) -> bool:
    """Move an active entry into the trash directory.

    Returns True if the entry was found and moved, False if it does not exist.
    Because ``list_files`` only globs the top-level directory, a moved entry is
    automatically excluded from listings without any per-query filtering.
    """
    if not _ENTRY_RE.match(entry_id):
        return False
    src = JOURNAL_DIR / f"{entry_id}.md"
    if not src.exists() or not src.is_file():
        return False
    trash = _deleted_dir()
    ensure_private_dir(trash)
    src.replace(trash / f"{entry_id}.md")
    item_src = _item_path(entry_id)
    if item_src.exists():
        item_src.replace(trash / f"{entry_id}.json")
    return True


def restore(entry_id: str) -> bool:
    """Move a soft-deleted entry back into the active directory.

    Returns True if a trashed entry was found and restored, False otherwise.
    Restoring over an existing active entry is refused (returns False).
    """
    if not _ENTRY_RE.match(entry_id):
        return False
    src = _deleted_dir() / f"{entry_id}.md"
    if not src.exists() or not src.is_file():
        return False
    dst = JOURNAL_DIR / f"{entry_id}.md"
    if dst.exists():
        return False
    src.replace(dst)
    item_src = _deleted_dir() / f"{entry_id}.json"
    if item_src.exists():
        item_src.replace(_item_path(entry_id))
    return True


def purge(entry_id: str) -> bool:
    """Permanently delete a soft-deleted entry from the trash directory.

    Returns True if a trashed entry was found and removed, False otherwise.
    """
    if not _ENTRY_RE.match(entry_id):
        return False
    path = _deleted_dir() / f"{entry_id}.md"
    if not path.exists() or not path.is_file():
        return False
    path.unlink()
    item = _deleted_dir() / f"{entry_id}.json"
    if item.exists():
        item.unlink()
    return True
