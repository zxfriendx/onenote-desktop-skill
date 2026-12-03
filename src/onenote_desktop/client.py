"""Thin wrapper over the OneNote desktop COM API (``OneNote.Application``), for
both reading and writing.

OneNote's COM server only exposes a vtable interface (``IApplication``); late-bound
``IDispatch`` clients such as ``win32com.client.Dispatch`` fail against it. We
therefore load the OneNote type library through ``comtypes`` and call
``QueryInterface(IApplication)`` to get early-bound access.

Requirements: Windows, the classic OneNote desktop app (Microsoft 365 / 2016+),
and ``comtypes``. The Microsoft Store "OneNote for Windows 10" app has no COM API.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Protocol

from .hierarchy import Hierarchy, parse_hierarchy

# OneNote 2013+ type library (still current in Microsoft 365).
TYPELIB = ("{0EA692EE-BB50-4E3C-AEF0-356D91732725}", 1, 1)
PROG_ID = "OneNote.Application"

# HierarchyScope
HS_SELF, HS_CHILDREN, HS_NOTEBOOKS, HS_SECTIONS, HS_PAGES = 0, 1, 2, 3, 4
# XMLSchema: xs2013 is the schema this package parses.
XS_2013 = 2
# PageInfo
PI_BASIC, PI_BINARY_DATA = 0, 1
# CreateFileType (OpenHierarchy)
CFT_NONE, CFT_NOTEBOOK, CFT_FOLDER, CFT_SECTION = 0, 1, 2, 3


class OneNoteError(RuntimeError):
    """Raised when OneNote cannot be reached or a COM call fails."""


class ConflictError(OneNoteError):
    """The page changed in OneNote after it was read, so the write was refused."""


HR_PAGE_CHANGED = 0x80042010  # dateExpectedLastModified didn't match


def ole_date(iso: Optional[str]) -> float:
    """OneNote's ``lastModifiedTime`` (ISO, UTC) as the OLE DATE its write methods
    expect for optimistic concurrency; 0.0 means "don't check"."""
    if not iso:
        return 0.0
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return (dt - datetime(1899, 12, 30)) / timedelta(days=1)


class PageSource(Protocol):
    """What the extractor needs from a backend. Implemented by :class:`OneNoteClient`;
    tests and alternative backends can supply their own."""

    def hierarchy(self) -> Hierarchy: ...

    def page_xml(self, page_id: str) -> str: ...

    def binary(self, page_id: str, callback_id: str) -> bytes: ...


def _com_error(action: str, exc: Exception) -> OneNoteError:
    hresult = getattr(exc, "hresult", None)
    if isinstance(hresult, int) and hresult & 0xFFFFFFFF == HR_PAGE_CHANGED:
        return ConflictError(
            f"{action} refused: the page was changed in OneNote after it was read. "
            "Read it again and retry.")
    code = f" (HRESULT 0x{hresult & 0xFFFFFFFF:08X})" if isinstance(hresult, int) else ""
    return OneNoteError(f"{action} failed{code}: {exc}")


class OneNoteClient:
    """Live connection to the OneNote desktop application."""

    def __init__(self, app: Any = None):
        self._app = app

    @property
    def app(self) -> Any:
        if self._app is None:
            self._app = self._connect()
        return self._app

    @staticmethod
    def _connect() -> Any:
        try:
            import comtypes.client  # noqa: WPS433 (Windows-only, imported lazily)
        except ImportError as exc:  # pragma: no cover - platform specific
            raise OneNoteError(
                "comtypes is not installed or this is not Windows; "
                "the OneNote COM API is only available on Windows."
            ) from exc
        try:
            mod = comtypes.client.GetModule(TYPELIB)
        except Exception as exc:  # pragma: no cover - platform specific
            raise OneNoteError(
                "Could not load the OneNote type library. Is the OneNote desktop "
                "app installed? (The Store/Windows 10 app has no COM API.)"
            ) from exc
        try:
            raw = comtypes.client.CreateObject(PROG_ID)
            return raw.QueryInterface(mod.IApplication)
        except Exception as exc:  # pragma: no cover - platform specific
            raise _com_error("Connecting to OneNote", exc) from exc

    # -- raw XML -----------------------------------------------------------------

    def hierarchy_xml(self, start_id: str = "", scope: int = HS_PAGES) -> str:
        try:
            return self.app.GetHierarchy(
                bstrStartNodeID=start_id, hsScope=scope, xsSchema=XS_2013
            )
        except Exception as exc:
            raise _com_error("GetHierarchy", exc) from exc

    def page_xml(self, page_id: str, include_binary: bool = False) -> str:
        info = PI_BINARY_DATA if include_binary else PI_BASIC
        try:
            return self.app.GetPageContent(
                bstrPageID=page_id, pageInfoToExport=info, xsSchema=XS_2013
            )
        except Exception as exc:
            raise _com_error(f"GetPageContent({page_id})", exc) from exc

    def search_xml(self, query: str, start_id: str = "") -> str:
        try:
            return self.app.FindPages(
                bstrStartNodeID=start_id,
                bstrSearchString=query,
                fIncludeUnindexedPages=False,
                fDisplay=False,
                xsSchema=XS_2013,
            )
        except Exception as exc:
            raise _com_error("FindPages", exc) from exc

    # -- parsed ------------------------------------------------------------------

    def hierarchy(self, start_id: str = "") -> Hierarchy:
        return parse_hierarchy(self.hierarchy_xml(start_id, HS_PAGES))

    def search(self, query: str, start_id: str = "") -> Hierarchy:
        """Full-text search using OneNote's own index. Returns the matching pages
        as a (pruned) hierarchy."""
        return parse_hierarchy(self.search_xml(query, start_id))

    def binary(self, page_id: str, callback_id: str) -> bytes:
        """Fetch an embedded object (image, file) referenced by a ``CallbackID``."""
        try:
            b64 = self.app.GetBinaryPageContent(
                bstrPageID=page_id, bstrCallbackID=callback_id
            )
        except Exception as exc:
            raise _com_error("GetBinaryPageContent", exc) from exc
        return base64.b64decode(b64)

    def hyperlink(self, object_id: str, web: bool = False) -> str:
        """``onenote:`` link to a notebook/section/page (or, with ``web``, the
        OneNote-for-the-web URL; only for notebooks stored in OneDrive/SharePoint)."""
        method = self.app.GetWebHyperlinkToObject if web else self.app.GetHyperlinkToObject
        try:
            return method(bstrHierarchyID=object_id, bstrPageContentObjectID="")
        except Exception as exc:
            raise _com_error("GetWebHyperlinkToObject" if web else "GetHyperlinkToObject",
                             exc) from exc

    def navigate_to(self, object_id: str, new_window: bool = False) -> None:
        """Open a notebook, section or page in the OneNote UI."""
        self.app.NavigateTo(
            bstrHierarchyObjectID=object_id, bstrObjectID="", fNewWindow=new_window
        )

    # -- writing -----------------------------------------------------------------
    # dateExpectedLastModified is passed as 0.0 ("don't check"): comtypes can't
    # marshal the type library's datetime default.

    def update_page_content(self, xml: str, expected_modified: Optional[str] = None) -> None:
        """Apply a page-changes XML document (``UpdatePageContent``).

        Elements carrying an ``objectID`` update that object (replacing its
        children); elements without one are added to the page. With
        ``expected_modified`` (the page's ``lastModifiedTime`` when it was read),
        OneNote refuses the write if the page changed since: :class:`ConflictError`."""
        try:
            self.app.UpdatePageContent(xml, ole_date(expected_modified), XS_2013, False)
        except Exception as exc:
            raise _com_error("UpdatePageContent", exc) from exc

    def delete_page_content(self, page_id: str, object_id: str,
                            expected_modified: Optional[str] = None) -> None:
        """Delete one object (outline, image, paragraph...) from a page."""
        try:
            self.app.DeletePageContent(page_id, object_id, ole_date(expected_modified), False)
        except Exception as exc:
            raise _com_error("DeletePageContent", exc) from exc

    def create_new_page(self, section_id: str) -> str:
        """Create an empty page at the end of a section and return its ID."""
        try:
            return self.app.CreateNewPage(bstrSectionID=section_id, npsNewPageStyle=0)
        except Exception as exc:
            raise _com_error("CreateNewPage", exc) from exc

    def open_hierarchy(self, path: str, relative_to_id: str = "", create: int = CFT_NONE) -> str:
        """Open (and optionally create) a notebook, section group or section.

        ``path`` is a folder path for notebooks, ``Name.one`` for a section, or a
        folder name for a section group (relative to ``relative_to_id``).
        ``create`` is one of the ``CFT_*`` constants."""
        try:
            return self.app.OpenHierarchy(
                bstrPath=path, bstrRelativeToObjectID=relative_to_id, cftIfNotExist=create
            )
        except Exception as exc:
            raise _com_error(f"OpenHierarchy({path})", exc) from exc

    def delete_hierarchy(self, object_id: str, permanent: bool = False,
                         expected_modified: Optional[str] = None) -> None:
        """Delete a page, section or section group. Without ``permanent`` it goes
        to the notebook's recycle bin."""
        try:
            self.app.DeleteHierarchy(object_id, ole_date(expected_modified), permanent)
        except Exception as exc:
            raise _com_error("DeleteHierarchy", exc) from exc

    def update_hierarchy(self, xml: str) -> None:
        """Apply hierarchy XML changes (names, page levels). Note: moving pages
        between sections this way crashes OneNote; use Writer.move_page."""
        try:
            self.app.UpdateHierarchy(xml, XS_2013)
        except Exception as exc:
            raise _com_error("UpdateHierarchy", exc) from exc

    def sync(self, object_id: str) -> None:
        """Ask OneNote to sync a notebook/section/page with its cloud copy now."""
        try:
            self.app.SyncHierarchy(object_id)
        except Exception as exc:
            raise _com_error("SyncHierarchy", exc) from exc

    def close_notebook(self, notebook_id: str) -> None:
        """Close a notebook in OneNote (files on disk are left untouched)."""
        try:
            self.app.CloseNotebook(notebook_id, False)
        except Exception as exc:
            raise _com_error("CloseNotebook", exc) from exc


def connect() -> OneNoteClient:
    """Create a client and connect immediately (raises :class:`OneNoteError`)."""
    client = OneNoteClient()
    _ = client.app
    return client


def default_client(client: Optional[PageSource] = None) -> PageSource:
    return client if client is not None else OneNoteClient()
