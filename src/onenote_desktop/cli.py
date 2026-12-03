"""Command-line interface: ``onenote-desktop`` (or ``python -m onenote_desktop``)."""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from . import __version__
from .client import OneNoteClient, OneNoteError
from .convert import convert_page
from .export import FORMATS, Exporter
from .extractor import Extractor, PageFilter
from .hierarchy import Hierarchy
from .write import Writer


def _load_filter(spec: str) -> PageFilter:
    """Load ``module:function`` or ``path/to/file.py:function``."""
    target, sep, attr = spec.rpartition(":")
    if not sep or not target or not attr:
        raise SystemExit(f"--filter expects MODULE:FUNCTION or FILE.py:FUNCTION, got {spec!r}")
    if target.endswith(".py"):
        path = Path(target).resolve()
        mod_spec = importlib.util.spec_from_file_location(path.stem, path)
        if mod_spec is None or mod_spec.loader is None:
            raise SystemExit(f"Cannot load filter file {path}")
        module = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(module)
    else:
        module = importlib.import_module(target)
    fn = getattr(module, attr, None)
    if not callable(fn):
        raise SystemExit(f"{spec}: {attr!r} is not a callable")
    return fn


# --------------------------------------------------------------------------- scan


def _print_tree(h: Hierarchy, show_pages: bool, include_bin: bool, selectors: List[str]) -> None:
    wanted = {s.id for s in h.find_sections(selectors, include_bin)} if selectors else None

    def section(sec, indent):
        if wanted is not None and sec.id not in wanted:
            return
        if sec.is_trash and not include_bin:
            return
        pages = list(sec.iter_pages(include_bin))
        print(f"{indent}[S] {sec.name} ({len(pages)} pages)")
        if show_pages:
            for p in pages:
                print(f"{indent}    {'  ' * (p.level - 1)}- {p.name}")

    def container(c, indent):
        for sec in c.sections:
            section(sec, indent)
        for grp in c.groups:
            if grp.is_recycle_bin and not include_bin:
                continue
            if wanted is not None and not any(s.id in wanted for s in grp.iter_sections(include_bin)):
                continue
            print(f"{indent}[G] {grp.name}")
            container(grp, indent + "    ")

    for nb in h.notebooks:
        if wanted is not None and not any(s.id in wanted for s in nb.iter_sections(include_bin)):
            continue
        print(f"[N] {nb.name}")
        container(nb, "    ")
    if h.unfiled and wanted is None:
        print("[Unfiled]")
        for sec in h.unfiled:
            section(sec, "    ")


def _tree_json(h: Hierarchy, include_bin: bool) -> list:
    def section(s):
        return {"type": "section", "id": s.id, "name": s.name, "path": s.path,
                "pages": [{"id": p.id, "name": p.name, "level": p.level,
                           "created": p.created, "modified": p.modified}
                          for p in s.iter_pages(include_bin)]}

    def container(c):
        items = [section(s) for s in c.sections if include_bin or not s.is_trash]
        for g in c.groups:
            if include_bin or not g.is_recycle_bin:
                items.append({"type": "group", "id": g.id, "name": g.name, "path": g.path,
                              "children": container(g)})
        return items

    return [{"type": "notebook", "id": nb.id, "name": nb.name, "children": container(nb)}
            for nb in h.notebooks]


def cmd_scan(args) -> int:
    h = OneNoteClient().hierarchy()
    if args.json:
        print(json.dumps(_tree_json(h, args.include_recycle_bin), indent=2, ensure_ascii=False))
    else:
        _print_tree(h, args.pages, args.include_recycle_bin, args.selectors)
    return 0


# --------------------------------------------------------------------------- export


def cmd_export(args) -> int:
    filters = [_load_filter(spec) for spec in args.filter]
    extractor = Extractor(
        filters=filters,
        include_ocr=args.ocr,
        heading_offset=args.heading_offset,
    )

    def progress(status: str, path: str) -> None:
        if status != "unchanged" or args.verbose:
            print(f"  {status:<9} {path}")

    exporter = Exporter(
        extractor, args.output, fmt=args.format, images=args.images,
        front_matter=not args.no_front_matter, force=args.force, progress=progress,
    )
    print(f"Exporting to {Path(args.output).resolve()}")
    res = exporter.export(args.selectors, include_recycle_bin=args.include_recycle_bin,
                          prune=args.prune)
    print(f"\n{len(res.written)} written, {len(res.unchanged)} unchanged, "
          f"{len(res.skipped)} skipped, {len(res.removed)} removed, {len(res.failed)} failed")
    if res.missing_embeds:
        pages = len({p for p, _ in res.missing_embeds})
        print(f"note: {len(res.missing_embeds)} image(s)/file(s) on {pages} page(s) were not "
              "available from OneNote (often cloud content not yet downloaded; open the "
              "page in OneNote and re-run with --force). Placeholders were written.")
        if args.verbose:
            for path, what in res.missing_embeds:
                print(f"  missing {what} in {path}")
    for path, err in res.failed:
        print(f"  FAILED {path}: {err}", file=sys.stderr)
    return 1 if res.failed else 0


# --------------------------------------------------------------------------- page


def cmd_page(args) -> int:
    client = OneNoteClient()
    page = _page(client, args.page)
    xml = client.page_xml(page.id)
    if args.format == "xml":
        print(xml)
        return 0
    conv = convert_page(xml, include_ocr=args.ocr, heading_offset=args.heading_offset)
    print(conv.markdown if args.format == "md" else conv.text)
    return 0


# --------------------------------------------------------------------------- search


def cmd_search(args) -> int:
    h = OneNoteClient().search(args.query)
    pages = list(h.iter_pages())
    if args.json:
        print(json.dumps([{"id": p.id, "title": p.name, "path": p.path,
                           "modified": p.modified} for p in pages],
                         indent=2, ensure_ascii=False))
    else:
        for p in pages:
            print(f"{p.path}\n    {p.id}")
        print(f"\n{len(pages)} page(s)")
    return 0


# --------------------------------------------------------------------------- write


def _page(client: OneNoteClient, ref: str):
    try:
        return client.hierarchy().resolve_page(ref)
    except LookupError as exc:
        raise OneNoteError(str(exc)) from None


def _read_markdown(args) -> Tuple[str, str]:
    """Markdown from --text, --file (or '-' / nothing = stdin). Returns (md, base_dir)."""
    if getattr(args, "text", None) is not None:
        return args.text, os.getcwd()
    path = getattr(args, "file", None)
    if path and path != "-":
        with open(path, encoding="utf-8-sig") as fh:
            return fh.read(), os.path.dirname(os.path.abspath(path))
    if sys.stdin is None or sys.stdin.isatty():
        raise OneNoteError("no content: pass --text, --file, or pipe Markdown on stdin")
    try:
        sys.stdin.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    return sys.stdin.read(), os.getcwd()


def _emit(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def cmd_create_page(args) -> int:
    client = OneNoteClient()
    try:
        section = client.hierarchy().resolve_section(args.section)
    except LookupError as exc:
        raise OneNoteError(str(exc)) from None
    md, base = _read_markdown(args)
    page_id = Writer(client, args.heading_offset).create_page(section.id, md, args.title, base)
    page = client.hierarchy().find_page(page_id)
    _emit({"id": page_id, "path": page.path if page else section.path})
    return 0


def cmd_append(args) -> int:
    client = OneNoteClient()
    page = _page(client, args.page)
    md, base = _read_markdown(args)
    Writer(client, args.heading_offset).append(page.id, md, base)
    _emit({"id": page.id, "path": page.path, "appended": True})
    return 0


def cmd_replace(args) -> int:
    client = OneNoteClient()
    page = _page(client, args.page)
    md, base = _read_markdown(args)
    Writer(client, args.heading_offset).replace(page.id, md, args.title, base)
    _emit({"id": page.id, "replaced": True})
    return 0


def cmd_rename_page(args) -> int:
    client = OneNoteClient()
    page = _page(client, args.page)
    Writer(client).set_title(page.id, args.title)
    _emit({"id": page.id, "title": args.title})
    return 0


def cmd_delete_page(args) -> int:
    client = OneNoteClient()
    page = _page(client, args.page)
    Writer(client).delete_page(page.id, permanent=args.permanent)
    _emit({"id": page.id, "path": page.path, "deleted": True,
           "recycle_bin": not args.permanent})
    return 0


def cmd_create_section(args) -> int:
    client = OneNoteClient()
    try:
        parent = client.hierarchy().resolve_container(args.parent)
    except LookupError as exc:
        raise OneNoteError(str(exc)) from None
    writer = Writer(client)
    make = writer.create_section_group if args.group else writer.create_section
    new_id = make(parent.id, args.name)
    _emit({"id": new_id, "path": f"{parent.path}/{args.name}"})
    return 0


def cmd_open(args) -> int:
    client = OneNoteClient()
    h = client.hierarchy()
    target = None
    for resolve in (h.resolve_page, h.resolve_section, h.resolve_container):
        try:
            target = resolve(args.ref)
            break
        except LookupError:
            continue
    if target is None:
        raise OneNoteError(f"Nothing called {args.ref!r}")
    client.navigate_to(target.id)
    _emit({"id": target.id, "opened": True})
    return 0


# --------------------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="onenote-desktop",
        description="Read and write the OneNote desktop app via its COM API.",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    sel_help = ('Glob patterns over "Notebook/Group/Section" paths, case-insensitive '
                '(e.g. "Work", "Work/Projects/*", "*/Journal"). Default: everything.')

    p = sub.add_parser("scan", help="Show notebooks, section groups and sections")
    p.add_argument("selectors", nargs="*", help=sel_help)
    p.add_argument("-p", "--pages", action="store_true", help="also list pages")
    p.add_argument("--json", action="store_true", help="print the tree as JSON")
    p.add_argument("--include-recycle-bin", action="store_true")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("export", help="Export pages to files")
    p.add_argument("selectors", nargs="*", help=sel_help)
    p.add_argument("-o", "--output", required=True, help="output directory")
    p.add_argument("-f", "--format", choices=FORMATS, default="md")
    p.add_argument("--images", action="store_true",
                   help="save images and attachments next to each page")
    p.add_argument("--ocr", action="store_true",
                   help="include text OneNote recognised in images")
    p.add_argument("--no-front-matter", action="store_true",
                   help="omit the YAML header in Markdown files")
    p.add_argument("--heading-offset", type=int, default=1,
                   help="added to OneNote heading levels (default 1: Heading 1 -> ##)")
    p.add_argument("--filter", action="append", default=[], metavar="MODULE:FUNC",
                   help="page filter to apply; repeatable (see README)")
    p.add_argument("--force", action="store_true", help="re-export unchanged pages")
    p.add_argument("--prune", action="store_true",
                   help="delete exported files for pages no longer in the selection")
    p.add_argument("--include-recycle-bin", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true", help="also list unchanged pages")
    p.set_defaults(func=cmd_export)

    page_help = 'page ID, or "Notebook/[Group/]Section/Page title"'
    p = sub.add_parser("page", help="Print one page as Markdown, text or raw XML")
    p.add_argument("page", help=page_help)
    p.add_argument("-f", "--format", choices=("md", "txt", "xml"), default="md")
    p.add_argument("--ocr", action="store_true")
    p.add_argument("--heading-offset", type=int, default=1)
    p.set_defaults(func=cmd_page)

    p = sub.add_parser("search", help="Search pages with OneNote's index")
    p.add_argument("query")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_search)

    # -- writing ---------------------------------------------------------------

    def content_args(p):
        g = p.add_mutually_exclusive_group()
        g.add_argument("--text", help="Markdown content")
        g.add_argument("--file", help="Markdown file ('-' or omitted: read stdin)")
        p.add_argument("--heading-offset", type=int, default=1,
                       help="'#' levels above OneNote headings (default 1: ## -> Heading 1)")

    p = sub.add_parser("create-page", help="Create a page from Markdown (prints JSON)")
    p.add_argument("section", help='section ID or "Notebook/[Group/]Section" path')
    p.add_argument("-t", "--title", help="page title (default: leading '# Title' line)")
    content_args(p)
    p.set_defaults(func=cmd_create_page)

    p = sub.add_parser("append", help="Append Markdown below a page's existing content")
    p.add_argument("page", help=page_help)
    content_args(p)
    p.set_defaults(func=cmd_append)

    p = sub.add_parser("replace", help="Replace a page's body (and title) with Markdown")
    p.add_argument("page", help=page_help)
    p.add_argument("-t", "--title")
    content_args(p)
    p.set_defaults(func=cmd_replace)

    p = sub.add_parser("rename-page", help="Change a page's title")
    p.add_argument("page", help=page_help)
    p.add_argument("title")
    p.set_defaults(func=cmd_rename_page)

    p = sub.add_parser("delete-page", help="Delete a page (to the recycle bin)")
    p.add_argument("page", help=page_help)
    p.add_argument("--permanent", action="store_true", help="skip the recycle bin")
    p.set_defaults(func=cmd_delete_page)

    p = sub.add_parser("create-section", help="Create a section (or --group) in a notebook/group")
    p.add_argument("parent", help='notebook or section group, by ID or path')
    p.add_argument("name")
    p.add_argument("--group", action="store_true", help="create a section group instead")
    p.set_defaults(func=cmd_create_section)

    p = sub.add_parser("open", help="Show a page, section or notebook in the OneNote window")
    p.add_argument("ref", help="ID or path")
    p.set_defaults(func=cmd_open)
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except OneNoteError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
