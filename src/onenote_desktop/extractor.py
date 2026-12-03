"""High-level extraction: select pages, convert them, run filters."""

from __future__ import annotations

import hashlib
from datetime import datetime
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator, List, Optional, Sequence

from .client import PageSource, default_client
from .convert import ConvertedPage, EmbedHandler, Embedded, LinkResolver, convert_page
from .hierarchy import Hierarchy, Page
from .query import modified_since


@dataclass
class ExtractedPage:
    """A converted page plus where it lives. Filters may modify ``markdown``,
    ``text`` and ``meta`` in place, or return a replacement."""

    id: str
    title: str
    section_path: str  # e.g. "Notebook/Group/Section"
    markdown: str
    text: str
    created: str = ""
    modified: str = ""
    level: int = 1  # 1 = top-level page, 2+ = subpage
    embeds: List[Embedded] = field(default_factory=list)
    meta: dict = field(default_factory=dict)  # free-form, for your own filters

    @property
    def path(self) -> str:
        return f"{self.section_path}/{self.title}"

    @property
    def content_hash(self) -> str:
        """SHA-256 of title + Markdown; handy for change detection downstream."""
        raw = f"{self.title}\n{self.markdown}".encode("utf-8", errors="replace")
        return hashlib.sha256(raw).hexdigest()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "section_path": self.section_path,
            "created": self.created,
            "modified": self.modified,
            "level": self.level,
            "content_hash": self.content_hash,
            "markdown": self.markdown,
            "text": self.text,
            "meta": self.meta,
        }

    @classmethod
    def from_converted(cls, page: Page, conv: ConvertedPage) -> "ExtractedPage":
        return cls(
            id=page.id,
            title=conv.title or page.name.replace("\xa0", " "),
            section_path=page.section.path if page.section else "",
            markdown=conv.markdown,
            text=conv.text,
            created=page.created or conv.created,
            modified=page.modified or conv.modified,
            level=page.level,
            embeds=conv.embeds,
        )


# A filter receives a page and returns it (possibly modified), a replacement, or
# None to drop the page entirely.
PageFilter = Callable[[ExtractedPage], Optional[ExtractedPage]]


class Extractor:
    """Pull pages out of OneNote as :class:`ExtractedPage` objects.

    >>> ex = Extractor(filters=[filters.skip_titles(r"^Untitled")])
    >>> for page in ex.extract_all(["My Notebook/Work/*"]):
    ...     print(page.path, len(page.markdown))
    """

    def __init__(
        self,
        client: Optional[PageSource] = None,
        *,
        filters: Sequence[PageFilter] = (),
        include_ocr: bool = False,
        heading_offset: int = 1,
        include_title: bool = True,
    ):
        self.client = default_client(client)
        self.filters = list(filters)
        self.include_ocr = include_ocr
        self.heading_offset = heading_offset
        self.include_title = include_title
        self._hierarchy: Optional[Hierarchy] = None

    @property
    def hierarchy(self) -> Hierarchy:
        if self._hierarchy is None:
            self._hierarchy = self.client.hierarchy()
        return self._hierarchy

    def refresh(self) -> None:
        self._hierarchy = None

    def select(
        self, selectors: Optional[Iterable[str]] = None, include_recycle_bin: bool = False,
        since: Optional[datetime] = None,
    ) -> List[Page]:
        """Pages in sections matching the glob ``selectors`` (all pages if None),
        optionally only those modified at or after ``since``."""
        selectors = list(selectors or [])
        if not selectors:
            pages = list(self.hierarchy.iter_pages(include_recycle_bin))
        else:
            pages = []
            for sec in self.hierarchy.find_sections(selectors, include_recycle_bin):
                pages.extend(sec.iter_pages(include_recycle_bin))
        if since is not None:
            pages = [p for p in pages if modified_since(p, since)]
        return pages

    def extract(
        self, page: Page, embed_handler: Optional[EmbedHandler] = None,
        link_resolver: Optional[LinkResolver] = None,
    ) -> Optional[ExtractedPage]:
        """Convert one page and run filters. Returns None if a filter dropped it."""
        conv = convert_page(
            self.client.page_xml(page.id),
            embed_handler=embed_handler,
            include_ocr=self.include_ocr,
            include_title=self.include_title,
            heading_offset=self.heading_offset,
            link_resolver=link_resolver,
        )
        result: Optional[ExtractedPage] = ExtractedPage.from_converted(page, conv)
        for flt in self.filters:
            if result is None:
                break
            result = flt(result)
        return result

    def extract_all(
        self,
        selectors: Optional[Iterable[str]] = None,
        *,
        include_recycle_bin: bool = False,
        on_error: Optional[Callable[[Page, Exception], None]] = None,
    ) -> Iterator[ExtractedPage]:
        """Yield converted pages. Errors on individual pages (e.g. password-protected
        sections) go to ``on_error`` if given, otherwise they are raised."""
        for page in self.select(selectors, include_recycle_bin):
            try:
                result = self.extract(page)
            except Exception as exc:
                if on_error is None:
                    raise
                on_error(page, exc)
                continue
            if result is not None:
                yield result
