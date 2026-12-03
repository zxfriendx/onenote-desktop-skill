"""Read and write the OneNote desktop app through its COM API.

Quick start::

    from onenote_desktop import Extractor, Writer, filters

    ex = Extractor(filters=[filters.min_length(20)])
    for page in ex.extract_all(["My Notebook/Work/*"]):
        print(page.path)
        print(page.markdown)

    section = ex.hierarchy.resolve_section("My Notebook/Inbox")
    Writer().create_page(section.id, "# Hello\\n\\n- [ ] from Python")
"""

__version__ = "0.2.0"

from . import filters
from .client import OneNoteClient, OneNoteError, PageSource, connect
from .convert import ConvertedPage, Embedded, convert_page
from .export import Exporter, ExportResult
from .extractor import ExtractedPage, Extractor, PageFilter
from .hierarchy import Hierarchy, Notebook, Page, Section, SectionGroup, parse_hierarchy
from .write import Writer, inline_to_html, markdown_to_oes

__all__ = [
    "__version__",
    "filters",
    "OneNoteClient", "OneNoteError", "PageSource", "connect",
    "ConvertedPage", "Embedded", "convert_page",
    "Exporter", "ExportResult",
    "ExtractedPage", "Extractor", "PageFilter",
    "Hierarchy", "Notebook", "Page", "Section", "SectionGroup", "parse_hierarchy",
    "Writer", "inline_to_html", "markdown_to_oes",
]
