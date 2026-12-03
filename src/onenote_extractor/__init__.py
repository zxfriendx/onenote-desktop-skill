"""Extract notes from the OneNote desktop app through its COM API.

Quick start::

    from onenote_extractor import Extractor, filters

    ex = Extractor(filters=[filters.min_length(20)])
    for page in ex.extract_all(["My Notebook/Work/*"]):
        print(page.path)
        print(page.markdown)
"""

__version__ = "0.1.0"

from . import filters
from .client import OneNoteClient, OneNoteError, PageSource, connect
from .convert import ConvertedPage, Embedded, convert_page
from .export import Exporter, ExportResult
from .extractor import ExtractedPage, Extractor, PageFilter
from .hierarchy import Hierarchy, Notebook, Page, Section, SectionGroup, parse_hierarchy

__all__ = [
    "__version__",
    "filters",
    "OneNoteClient", "OneNoteError", "PageSource", "connect",
    "ConvertedPage", "Embedded", "convert_page",
    "Exporter", "ExportResult",
    "ExtractedPage", "Extractor", "PageFilter",
    "Hierarchy", "Notebook", "Page", "Section", "SectionGroup", "parse_hierarchy",
]
