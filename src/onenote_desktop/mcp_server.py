"""MCP server exposing OneNote to any MCP client (Claude Desktop, IDEs, ...).

Run with ``onenote-desktop mcp`` (stdio transport). Needs the optional extra:
``pip install "onenote-desktop-skill[mcp]"``.

COM objects belong to the thread that created them, while MCP servers are
async. All OneNote work therefore runs on one dedicated worker thread that owns
the COM connection.
"""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

from . import __version__
from .backup import BackupStore
from .client import OneNoteClient, OneNoteError
from .convert import convert_page
from .edit import page_version
from .extractor import Extractor
from .query import find_todos, parse_since, recent_pages
from .write import Writer

INSTRUCTIONS = """\
Tools for the user's OneNote desktop notebooks on this PC.
- Find things with onenote_search / onenote_list / onenote_recent before reading or writing.
- Pages and sections are addressed by path ("Notebook/[Group/]Section/Page title") or ID.
- Prefer the smallest change: onenote_check_todo, onenote_edit_paragraph and
  onenote_insert change one thing; onenote_append adds at the end;
  onenote_replace_page rewrites everything (images included).
- Ask the user before replace/delete. Destructive tools return a backup ID that
  onenote_restore can undo.
- To edit a page you read earlier, read it with with_version=true and pass that
  version as expect_version: the edit is refused if the user changed the page meanwhile.
- Content is Markdown: ## headings, - lists, - [ ] to-dos, **bold**, tables, code.
"""


class _ComWorker:
    """Runs callables on a single thread that owns the OneNote COM connection."""

    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="onenote-com",
                                        initializer=self._init)
        self.client: Optional[OneNoteClient] = None

    def _init(self):
        try:
            import comtypes

            comtypes.CoInitialize()
        except Exception:  # pragma: no cover - non-Windows
            pass
        self.client = OneNoteClient()

    async def run(self, fn: Callable[[OneNoteClient], Any]) -> Any:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, lambda: _expected_errors(fn, self.client))


def _expected_errors(fn, client):
    """Turn errors the agent can act on (bad path, ambiguous match, COM failure)
    into ToolErrors, whose message reaches the client; MCP hides other exceptions."""
    try:
        return fn(client)
    except (LookupError, ValueError, OneNoteError) as exc:
        from mcp.server.mcpserver.exceptions import ToolError

        raise ToolError(str(exc)) from exc


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1)


def _tree(h, include_pages: bool, selectors) -> list:
    wanted = {s.id for s in h.find_sections(selectors)} if selectors else None

    def section(s):
        d = {"section": s.name, "path": s.path, "id": s.id, "pages": len(s.pages)}
        if include_pages:
            d["pages"] = [{"title": p.name, "id": p.id, "modified": p.modified,
                           **({"level": p.level} if p.level > 1 else {})}
                          for p in s.iter_pages()]
        return d

    def container(c):
        items = [section(s) for s in c.sections
                 if not s.is_trash and (wanted is None or s.id in wanted)]
        for g in c.groups:
            if g.is_recycle_bin:
                continue
            kids = container(g)
            if kids:
                items.append({"group": g.name, "path": g.path, "id": g.id, "children": kids})
        return items

    out = []
    for nb in h.notebooks:
        kids = container(nb)
        if kids or wanted is None:
            out.append({"notebook": nb.name, "id": nb.id, "children": kids})
    return out


def build_server(worker: Optional[_ComWorker] = None):
    try:
        from mcp.server.mcpserver import MCPServer
        from mcp.types import ToolAnnotations
    except ImportError as exc:  # pragma: no cover
        raise OneNoteError(
            'The MCP server needs the "mcp" package (2.x): '
            'pip install "onenote-desktop-skill[mcp]"') from exc

    worker = worker or _ComWorker()
    server = MCPServer(name="onenote-desktop", version=__version__, instructions=INSTRUCTIONS)
    READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
    ADD = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
    CHANGE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

    def resolve_page(c, ref):
        return c.hierarchy().resolve_page(ref)

    def done(writer: Writer, result: dict) -> str:
        if writer.last_backup:
            result["backup"] = writer.last_backup.id
        return _json(result)

    # -- reading ---------------------------------------------------------------

    @server.tool(annotations=READ)
    async def onenote_list(selector: str = "", include_pages: bool = False) -> str:
        """List notebooks, section groups and sections (and page titles if
        include_pages). selector is an optional glob over "Notebook/Group/Section"
        paths, e.g. "Work" or "*/Projects/*"."""
        sel = [selector] if selector else []
        return _json(await worker.run(lambda c: _tree(c.hierarchy(), include_pages, sel)))

    @server.tool(annotations=READ)
    async def onenote_search(query: str) -> str:
        """Full-text search of all notebooks using OneNote's index. Returns pages
        (title, path, id, modified)."""
        def go(c):
            return [{"title": p.name, "path": p.path, "id": p.id, "modified": p.modified}
                    for p in c.search(query).iter_pages()]
        return _json(await worker.run(go))

    @server.tool(annotations=READ)
    async def onenote_read_page(page: str, plain_text: bool = False,
                                with_version: bool = False) -> str:
        """Read one page as Markdown (or plain text). page is a path
        "Notebook/[Group/]Section/Page title" or a page ID. with_version returns
        JSON including the page's version: pass it as expect_version to a later
        edit so the edit is refused if the page changed in between."""
        def go(c):
            p = resolve_page(c, page)
            xml = c.page_xml(p.id)
            conv = convert_page(xml)
            body = conv.text if plain_text else conv.markdown
            if with_version:
                return _json({"id": p.id, "path": p.path, "version": page_version(xml),
                              "content": body})
            return body
        return await worker.run(go)

    @server.tool(annotations=READ)
    async def onenote_todos(selector: str = "", include_completed: bool = False,
                            since: str = "") -> str:
        """To-do items across notebooks (open ones unless include_completed).
        since (e.g. "14d", "today") limits the scan to recently changed pages,
        which is much faster on big notebooks."""
        def go(c):
            ex = Extractor(c)
            pages = ex.select([selector] if selector else None,
                              since=parse_since(since) if since else None)
            return [t.to_dict() for t in find_todos(
                c, pages, include_completed=include_completed, on_error=lambda p, e: None)]
        return _json(await worker.run(go))

    @server.tool(annotations=READ)
    async def onenote_recent(since: str = "7d", selector: str = "", limit: int = 30) -> str:
        """Pages modified since a time ("12h", "7d", "2w", "today", "2026-11-01"),
        newest first."""
        def go(c):
            pages = recent_pages(c.hierarchy(), parse_since(since),
                                 [selector] if selector else None)[:limit]
            return [{"title": p.name, "path": p.path, "id": p.id, "modified": p.modified}
                    for p in pages]
        return _json(await worker.run(go))

    @server.tool(annotations=READ)
    async def onenote_get_link(page: str, web: bool = False) -> str:
        """A link to a page that opens it in OneNote (onenote:...), or with web=true
        the OneNote-for-the-web URL (cloud notebooks only), e.g. for sharing."""
        def go(c):
            p = resolve_page(c, page)
            return _json({"id": p.id, "path": p.path, "link": c.hyperlink(p.id, web=web)})
        return await worker.run(go)

    @server.tool(annotations=READ)
    async def onenote_list_backups(page: str = "", limit: int = 20) -> str:
        """Automatic backups taken before destructive changes (newest first),
        optionally for one page."""
        def go(c):
            pid = resolve_page(c, page).id if page else None
            return [b.to_dict() for b in BackupStore().list(pid)[:limit]]
        return _json(await worker.run(go))

    # -- adding ----------------------------------------------------------------

    @server.tool(annotations=ADD)
    async def onenote_create_page(section: str, markdown: str, title: str = "") -> str:
        """Create a page in a section ("Notebook/[Group/]Section" or ID) from
        Markdown. Without title, a leading "# Title" line becomes the title."""
        def go(c):
            sec = c.hierarchy().resolve_section(section)
            page_id = Writer(c).create_page(sec.id, markdown, title or None)
            page = c.hierarchy().find_page(page_id)
            return _json({"id": page_id, "path": page.path if page else sec.path})
        return await worker.run(go)

    @server.tool(annotations=ADD)
    async def onenote_append(page: str, markdown: str, expect_version: str = "") -> str:
        """Add Markdown below everything on a page. Existing content is untouched."""
        def go(c):
            p = resolve_page(c, page)
            Writer(c).append(p.id, markdown, expect_version=expect_version or None)
            return _json({"id": p.id, "path": p.path, "appended": True})
        return await worker.run(go)

    @server.tool(annotations=ADD)
    async def onenote_create_section(parent: str, name: str, group: bool = False) -> str:
        """Create a section (or a section group if group=true) in a notebook or
        section group, given by path or ID."""
        def go(c):
            par = c.hierarchy().resolve_container(parent)
            w = Writer(c, backups=False)
            new_id = (w.create_section_group if group else w.create_section)(par.id, name)
            return _json({"id": new_id, "path": f"{par.path}/{name}"})
        return await worker.run(go)

    # -- changing (backed up first) ----------------------------------------------

    @server.tool(annotations=CHANGE)
    async def onenote_insert(page: str, markdown: str, after_heading: str = "",
                             after: str = "", expect_version: str = "") -> str:
        """Insert Markdown at the end of a heading's section (after_heading) or
        right after a paragraph containing the text `after`. Nothing else changes."""
        def go(c):
            p = resolve_page(c, page)
            w = Writer(c)
            anchor = w.insert(p.id, markdown, after_heading=after_heading or None,
                              after=after or None, expect_version=expect_version or None)
            return done(w, {"id": p.id, "path": p.path, "inserted_after": anchor})
        return await worker.run(go)

    @server.tool(annotations=CHANGE)
    async def onenote_check_todo(page: str, match: str, completed: bool = True,
                                 all_matches: bool = False, expect_version: str = "") -> str:
        """Tick (or untick, completed=false) the to-do whose text contains `match`.
        Fails listing candidates if several match, unless all_matches."""
        def go(c):
            p = resolve_page(c, page)
            w = Writer(c)
            hits = w.check(p.id, match, completed, all_matches=all_matches,
                           expect_version=expect_version or None)
            return done(w, {"id": p.id, "path": p.path, "changed": hits,
                            "completed": completed})
        return await worker.run(go)

    @server.tool(annotations=CHANGE)
    async def onenote_edit_paragraph(page: str, match: str, new_text: str = "",
                                     delete: bool = False, all_matches: bool = False,
                                     expect_version: str = "") -> str:
        """Replace the text of the paragraph containing `match` with new_text
        (inline Markdown; bullets and to-do boxes are kept), or delete it."""
        def go(c):
            p = resolve_page(c, page)
            w = Writer(c)
            hits = w.edit_paragraph(p.id, match, None if delete else new_text,
                                    delete=delete, all_matches=all_matches,
                                    expect_version=expect_version or None)
            return done(w, {"id": p.id, "path": p.path,
                            "deleted" if delete else "edited": hits})
        return await worker.run(go)

    @server.tool(annotations=CHANGE)
    async def onenote_replace_page(page: str, markdown: str, title: str = "",
                                   expect_version: str = "") -> str:
        """DESTRUCTIVE: replace a page's whole body (images and ink included) with
        Markdown. Ask the user first. A backup is taken; onenote_restore undoes it."""
        def go(c):
            p = resolve_page(c, page)
            w = Writer(c)
            w.replace(p.id, markdown, title or None, expect_version=expect_version or None)
            return done(w, {"id": p.id, "path": p.path, "replaced": True})
        return await worker.run(go)

    @server.tool(annotations=CHANGE)
    async def onenote_move_page(page: str, to_section: str) -> str:
        """Move a page to another section ("Notebook/[Group/]Section"). The page is
        copied (images included), verified, then the original goes to the recycle
        bin, so the page gets a new ID."""
        def go(c):
            p = resolve_page(c, page)
            dest = c.hierarchy().resolve_section(to_section)
            w = Writer(c)
            new_id = w.move_page(p.id, dest.id)
            return done(w, {"old_id": p.id, "id": new_id, "path": f"{dest.path}/{p.name}"})
        return await worker.run(go)

    @server.tool(annotations=CHANGE)
    async def onenote_rename_page(page: str, title: str) -> str:
        """Change a page's title."""
        def go(c):
            p = resolve_page(c, page)
            Writer(c, backups=False).set_title(p.id, title)
            return _json({"id": p.id, "title": title})
        return await worker.run(go)

    @server.tool(annotations=CHANGE)
    async def onenote_delete_page(page: str) -> str:
        """DESTRUCTIVE: move a page to the notebook's recycle bin. Ask the user
        first. A backup is taken; onenote_restore recreates the page."""
        def go(c):
            p = resolve_page(c, page)
            w = Writer(c)
            w.delete_page(p.id)
            return done(w, {"id": p.id, "path": p.path, "deleted": True})
        return await worker.run(go)

    @server.tool(annotations=CHANGE)
    async def onenote_restore(backup: str = "", page: str = "") -> str:
        """Undo a destructive change: restore a backup by ID, or (with page) the
        page's most recent backup. Recreates the page if it was deleted."""
        def go(c):
            store = BackupStore()
            if backup:
                b = store.get(backup)
            elif page:
                found = store.list(resolve_page(c, page).id)
                if not found:
                    raise OneNoteError(f"No backups for {page!r}")
                b = found[0]
            else:
                raise OneNoteError("pass backup or page")
            w = Writer(c)
            page_id = w.restore(b, store=store)
            return done(w, {"id": page_id, "restored_from": b.id})
        return await worker.run(go)

    return server


def run_stdio() -> None:
    build_server().run("stdio")
