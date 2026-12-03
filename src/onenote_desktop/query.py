"""Questions across notebooks: open to-dos, recently changed pages."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, Iterator, List, Optional

from .client import PageSource
from .edit import PageEditor
from .hierarchy import Hierarchy, Page

_REL = re.compile(r"^\s*(\d+)\s*([mhdw])\s*$", re.IGNORECASE)


def parse_since(value: str, now: Optional[datetime] = None) -> datetime:
    """``"30m"``, ``"12h"``, ``"7d"``, ``"2w"``, ``"today"``, ``"yesterday"`` or an
    ISO date/time (``2026-11-01``, ``2026-11-01T09:00``; local time unless it has
    an offset). Returns an aware UTC datetime."""
    now = now or datetime.now(timezone.utc)
    v = value.strip().lower()
    m = _REL.match(v)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        delta = {"m": timedelta(minutes=n), "h": timedelta(hours=n),
                 "d": timedelta(days=n), "w": timedelta(weeks=n)}[unit]
        return now - delta
    if v in ("today", "yesterday"):
        local = now.astimezone()
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        if v == "yesterday":
            start -= timedelta(days=1)
        return start.astimezone(timezone.utc)
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"can't understand --since {value!r}; use e.g. 7d, 12h, "
                         "today, or 2026-11-01") from None
    if dt.tzinfo is None:
        dt = dt.astimezone()  # interpret as local time
    return dt.astimezone(timezone.utc)


def parse_onenote_time(value: str) -> Optional[datetime]:
    """OneNote timestamps look like ``2026-12-03T12:55:25.000Z``."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def modified_since(page: Page, since: datetime) -> bool:
    dt = parse_onenote_time(page.modified)
    return dt is not None and dt >= since


def recent_pages(hierarchy: Hierarchy, since: datetime,
                 selectors: Optional[Iterable[str]] = None) -> List[Page]:
    """Pages modified at or after ``since``, newest first."""
    selectors = list(selectors or [])
    if selectors:
        pages = [p for s in hierarchy.find_sections(selectors) for p in s.iter_pages()]
    else:
        pages = list(hierarchy.iter_pages())
    hits = [p for p in pages if modified_since(p, since)]
    return sorted(hits, key=lambda p: p.modified, reverse=True)


@dataclass
class Todo:
    text: str
    completed: bool
    page_id: str
    page_title: str
    page_path: str
    page_modified: str

    def to_dict(self) -> dict:
        return {"text": self.text, "completed": self.completed, "page_id": self.page_id,
                "page": self.page_path, "page_modified": self.page_modified}


def find_todos(
    client: PageSource,
    pages: Iterable[Page],
    *,
    include_completed: bool = False,
    on_error: Optional[Callable[[Page, Exception], None]] = None,
) -> Iterator[Todo]:
    """Yield the to-do items on ``pages`` (unchecked only, unless
    ``include_completed``)."""
    for page in pages:
        try:
            editor = PageEditor(client.page_xml(page.id))
        except Exception as exc:
            if on_error is None:
                raise
            on_error(page, exc)
            continue
        for para in editor.paragraphs():
            if para.todo is None or (para.todo and not include_completed):
                continue
            if not para.text.strip():
                continue
            yield Todo(para.text, bool(para.todo), page.id, page.name, page.path, page.modified)
