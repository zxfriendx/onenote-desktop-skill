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
from .backup import BackupStore, DryRunClient
from .edit import page_version
from .query import find_todos, parse_onenote_time, parse_since, recent_pages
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
        rewrite_links=not args.keep_links,
    )
    print(f"Exporting to {Path(args.output).resolve()}")
    res = exporter.export(args.selectors, include_recycle_bin=args.include_recycle_bin,
                          prune=args.prune, since=_since(args.since))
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
    if args.format == "json":
        _emit({"id": page.id, "path": page.path, "title": conv.title,
               "modified": page.modified, "version": page_version(xml),
               "markdown": conv.markdown})
        return 0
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


# --------------------------------------------------------------------------- todos / recent


def _since(value: Optional[str]):
    if not value:
        return None
    try:
        return parse_since(value)
    except ValueError as exc:
        raise OneNoteError(str(exc)) from None


def cmd_todos(args) -> int:
    client = OneNoteClient()
    extractor = Extractor(client)
    pages = extractor.select(args.selectors, since=_since(args.since))
    errors = []
    todos = list(find_todos(client, pages, include_completed=args.all,
                            on_error=lambda p, e: errors.append((p.path, str(e)))))
    if args.json:
        print(json.dumps([t.to_dict() for t in todos], indent=2, ensure_ascii=False))
    else:
        current = None
        for t in todos:
            if t.page_path != current:
                current = t.page_path
                print(f"\n{current}")
            print(f"  [{'x' if t.completed else ' '}] {t.text}")
        print(f"\n{len(todos)} to-do(s) on {len({t.page_id for t in todos})} page(s), "
              f"{len(pages)} page(s) scanned")
    for path, err in errors:
        print(f"skipped {path}: {err}", file=sys.stderr)
    return 0


def cmd_recent(args) -> int:
    since = _since(args.since)
    pages = recent_pages(OneNoteClient().hierarchy(), since, args.selectors)[: args.limit]
    if args.json:
        print(json.dumps([{"id": p.id, "title": p.name, "path": p.path,
                           "modified": p.modified, "created": p.created} for p in pages],
                         indent=2, ensure_ascii=False))
    else:
        for p in pages:
            local = parse_onenote_time(p.modified).astimezone().strftime("%Y-%m-%d %H:%M")
            print(f"{local}  {p.path}")
        print(f"\n{len(pages)} page(s) modified since {since.astimezone():%Y-%m-%d %H:%M}")
    return 0


# --------------------------------------------------------------------------- write


def _resolve(fn, ref):
    try:
        return fn(ref)
    except LookupError as exc:
        raise OneNoteError(str(exc)) from None


def _page(client, ref: str):
    return _resolve(client.hierarchy().resolve_page, ref)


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


class _WriteContext:
    """Client + Writer for a write command, honouring --dry-run and --no-backup."""

    def __init__(self, args):
        self.args = args
        self.real = OneNoteClient()
        self.dry = DryRunClient(self.real) if getattr(args, "dry_run", False) else None
        backups = False if (self.dry or getattr(args, "no_backup", False)) else True
        self.writer = Writer(self.dry or self.real, getattr(args, "heading_offset", 1),
                             backups=backups)

    @property
    def client(self):
        return self.dry or self.real

    def finish(self, result: dict) -> int:
        if self.dry:
            result = {"dry_run": True, **{k: v for k, v in result.items() if k in ("path", "id")},
                      "actions": self.dry.actions}
        elif self.writer.last_backup:
            result["backup"] = self.writer.last_backup.id
        _emit(result)
        return 0


def cmd_create_page(args) -> int:
    ctx = _WriteContext(args)
    section = _resolve(ctx.real.hierarchy().resolve_section, args.section)
    md, base = _read_markdown(args)
    page_id = ctx.writer.create_page(section.id, md, args.title, base)
    page = None if ctx.dry else ctx.real.hierarchy().find_page(page_id)
    return ctx.finish({"id": page_id, "path": page.path if page else section.path})


def cmd_append(args) -> int:
    ctx = _WriteContext(args)
    page = _page(ctx.real, args.page)
    md, base = _read_markdown(args)
    ctx.writer.append(page.id, md, base, expect_version=args.expect_version)
    return ctx.finish({"id": page.id, "path": page.path, "appended": True})


def cmd_replace(args) -> int:
    ctx = _WriteContext(args)
    page = _page(ctx.real, args.page)
    md, base = _read_markdown(args)
    ctx.writer.replace(page.id, md, args.title, base,
                       expect_version=args.expect_version)
    return ctx.finish({"id": page.id, "path": page.path, "replaced": True})


def cmd_rename_page(args) -> int:
    ctx = _WriteContext(args)
    page = _page(ctx.real, args.page)
    ctx.writer.set_title(page.id, args.title, expect_version=args.expect_version)
    return ctx.finish({"id": page.id, "title": args.title})


def cmd_delete_page(args) -> int:
    ctx = _WriteContext(args)
    page = _page(ctx.real, args.page)
    ctx.writer.delete_page(page.id, permanent=args.permanent,
                           expect_version=args.expect_version)
    return ctx.finish({"id": page.id, "path": page.path, "deleted": True,
                       "recycle_bin": not args.permanent})


def cmd_create_section(args) -> int:
    ctx = _WriteContext(args)
    parent = _resolve(ctx.real.hierarchy().resolve_container, args.parent)
    make = ctx.writer.create_section_group if args.group else ctx.writer.create_section
    new_id = make(parent.id, args.name)
    return ctx.finish({"id": new_id, "path": f"{parent.path}/{args.name}"})


def _edit_error(fn):
    try:
        return fn()
    except LookupError as exc:  # EditError: no / ambiguous match
        raise OneNoteError(str(exc)) from None


def cmd_check(args) -> int:
    ctx = _WriteContext(args)
    page = _page(ctx.real, args.page)
    hits = _edit_error(lambda: ctx.writer.check(
        page.id, args.match, completed=not args.uncheck, regex=args.regex,
        all_matches=args.all, expect_version=args.expect_version))
    return ctx.finish({"id": page.id, "path": page.path,
                       "checked" if not args.uncheck else "unchecked": hits})


def cmd_edit(args) -> int:
    ctx = _WriteContext(args)
    page = _page(ctx.real, args.page)
    if not args.delete and args.text is None:
        raise OneNoteError("pass --text NEW or --delete")
    hits = _edit_error(lambda: ctx.writer.edit_paragraph(
        page.id, args.match, args.text, delete=args.delete, regex=args.regex,
        all_matches=args.all, expect_version=args.expect_version))
    return ctx.finish({"id": page.id, "path": page.path,
                       "deleted" if args.delete else "edited": hits})


def cmd_insert(args) -> int:
    ctx = _WriteContext(args)
    page = _page(ctx.real, args.page)
    md, base = _read_markdown(args)
    anchor = _edit_error(lambda: ctx.writer.insert(
        page.id, md, after_heading=args.after_heading, after=args.after,
        regex=args.regex, base_dir=base, expect_version=args.expect_version))
    return ctx.finish({"id": page.id, "path": page.path, "inserted_after": anchor})


def cmd_import(args) -> int:
    from .importer import collect_files, import_files

    ctx = _WriteContext(args)
    h = ctx.real.hierarchy()
    section = _resolve(h.resolve_section, args.to)
    try:
        files = collect_files(args.paths, recursive=args.recursive)
    except FileNotFoundError as exc:
        raise OneNoteError(f"No such file or folder: {exc}") from None
    if not files:
        raise OneNoteError("no .md files found")
    existing = {p.id for p in h.iter_pages()}

    def progress(item):
        if not ctx.dry:
            print(f"  {item.action:<8} {item.file}" + (f": {item.error}" if item.error else ""),
                  file=sys.stderr)

    res = import_files(ctx.writer, files, section.id, update=args.update,
                       existing_ids=existing, progress=progress)
    summary = {"section": section.path, "created": res.count("created"),
               "updated": res.count("updated"), "failed": res.count("failed"),
               "files": [f.to_dict() for f in res.files]}
    ctx.finish(summary)
    return 1 if res.count("failed") else 0


def _section_or_group(h, ref):
    try:
        return h.resolve_section(ref)
    except LookupError:
        return _resolve(h.resolve_container, ref)


def cmd_move_page(args) -> int:
    ctx = _WriteContext(args)
    h = ctx.real.hierarchy()
    page = _page(ctx.real, args.page)
    dest = _resolve(h.resolve_section, args.to)
    new_id = ctx.writer.move_page(page.id, dest.id)
    return ctx.finish({"old_id": page.id, "id": new_id, "path": f"{dest.path}/{page.name}"})


def cmd_page_level(args) -> int:
    ctx = _WriteContext(args)
    page = _page(ctx.real, args.page)
    ctx.writer.set_page_level(page.id, args.level)
    return ctx.finish({"id": page.id, "path": page.path, "level": args.level})


def cmd_rename_section(args) -> int:
    ctx = _WriteContext(args)
    target = _section_or_group(ctx.real.hierarchy(), args.section)
    if not hasattr(target, "pages") and not hasattr(target, "sections"):
        raise OneNoteError("only sections and section groups can be renamed")
    ctx.writer.rename(target.id, args.name)
    return ctx.finish({"id": target.id, "old_path": target.path, "name": args.name})


def cmd_delete_section(args) -> int:
    ctx = _WriteContext(args)
    section = _resolve(ctx.real.hierarchy().resolve_section, args.section)
    backups = ctx.writer.delete_section(section.id, permanent=args.permanent)
    result = {"id": section.id, "path": section.path, "deleted": True,
              "pages": len(section.pages), "recycle_bin": not args.permanent}
    if not ctx.dry:
        result["backups"] = [b.id for b in backups]
    return ctx.finish(result)


def cmd_sync(args) -> int:
    client = OneNoteClient()
    h = client.hierarchy()
    targets = ([_section_or_group(h, args.ref)] if args.ref else h.notebooks)
    for t in targets:
        client.sync(t.id)
    _emit({"synced": [t.path for t in targets]})
    return 0


def cmd_backups(args) -> int:
    store = BackupStore()
    page_id = _page(OneNoteClient(), args.page).id if args.page else None
    items = store.list(page_id)[: args.limit]
    if args.json:
        print(json.dumps([b.to_dict() for b in items], indent=2, ensure_ascii=False))
    else:
        for b in items:
            print(f"{b.id}\n    {b.reason:<15} {b.page_path}")
        print(f"\n{len(items)} backup(s) in {store.dir}")
    return 0


def cmd_restore(args) -> int:
    ctx = _WriteContext(args)
    store = BackupStore()
    if args.latest:
        page_id = _page(ctx.real, args.backup).id
        found = store.list(page_id)
        if not found:
            raise OneNoteError(f"No backups for {args.backup!r}")
        backup = found[0]
    else:
        backup = _resolve(store.get, args.backup)
    section = _resolve(ctx.real.hierarchy().resolve_section, args.to).id if args.to else None
    page_id = ctx.writer.restore(backup, to_section=section, store=store)
    return ctx.finish({"id": page_id, "restored_from": backup.id})


def cmd_doctor(args) -> int:
    from .doctor import format_checks, run_checks

    checks = run_checks(connect=not args.offline)
    if args.json:
        print(json.dumps([c.to_dict() for c in checks], indent=2, ensure_ascii=False))
    else:
        print(format_checks(checks))
    return 1 if any(c.ok is False and c.name != "CLI on PATH" for c in checks) else 0


def cmd_link(args) -> int:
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
    link = client.hyperlink(target.id, web=args.web)
    if args.json:
        _emit({"id": target.id, "link": link})
    else:
        print(link)
    return 0


def cmd_mcp(args) -> int:
    from .mcp_server import run_stdio

    run_stdio()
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
    p.add_argument("--since", metavar="WHEN",
                   help="only pages modified since WHEN (7d, 12h, today, 2026-11-01)")
    p.add_argument("--keep-links", action="store_true",
                   help="leave onenote: links as they are (default: links to exported "
                        "pages become relative file links)")
    p.add_argument("--prune", action="store_true",
                   help="delete exported files for pages no longer in the selection")
    p.add_argument("--include-recycle-bin", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true", help="also list unchanged pages")
    p.set_defaults(func=cmd_export)

    page_help = 'page ID, or "Notebook/[Group/]Section/Page title"'
    p = sub.add_parser("page", help="Print one page as Markdown, text or raw XML")
    p.add_argument("page", help=page_help)
    p.add_argument("-f", "--format", choices=("md", "txt", "xml", "json"), default="md",
                   help="json adds id, path and the page version for --expect-version")
    p.add_argument("--ocr", action="store_true")
    p.add_argument("--heading-offset", type=int, default=1)
    p.set_defaults(func=cmd_page)

    p = sub.add_parser("search", help="Search pages with OneNote's index")
    p.add_argument("query")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("todos", help="List open to-dos across notebooks")
    p.add_argument("selectors", nargs="*", help=sel_help)
    p.add_argument("--all", action="store_true", help="include completed to-dos")
    p.add_argument("--since", metavar="WHEN",
                   help="only scan pages modified since WHEN (faster): 7d, today...")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_todos)

    p = sub.add_parser("recent", help="List recently modified pages, newest first")
    p.add_argument("selectors", nargs="*", help=sel_help)
    p.add_argument("--since", metavar="WHEN", default="7d",
                   help="7d (default), 12h, 2w, today, yesterday, or a date")
    p.add_argument("-n", "--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_recent)

    # -- writing ---------------------------------------------------------------

    def write_flags(p, backup=True, version=False):
        p.add_argument("--dry-run", action="store_true",
                       help="show what would change (JSON) without writing anything")
        if version:
            p.add_argument("--expect-version", metavar="V",
                           help="refuse the write if the page changed since you read "
                                "version V (from `page -f json`)")
        if backup:
            p.add_argument("--no-backup", action="store_true",
                           help="skip the automatic backup of the page before changing it")

    def content_args(p, version=False):
        write_flags(p, version=version)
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
    content_args(p, version=True)
    p.set_defaults(func=cmd_append)

    p = sub.add_parser("replace", help="Replace a page's body (and title) with Markdown")
    p.add_argument("page", help=page_help)
    p.add_argument("-t", "--title")
    content_args(p, version=True)
    p.set_defaults(func=cmd_replace)

    p = sub.add_parser("rename-page", help="Change a page's title")
    p.add_argument("page", help=page_help)
    p.add_argument("title")
    write_flags(p, backup=False, version=True)
    p.set_defaults(func=cmd_rename_page)

    p = sub.add_parser("delete-page", help="Delete a page (to the recycle bin)")
    p.add_argument("page", help=page_help)
    p.add_argument("--permanent", action="store_true", help="skip the recycle bin")
    write_flags(p, version=True)
    p.set_defaults(func=cmd_delete_page)

    p = sub.add_parser("create-section", help="Create a section (or --group) in a notebook/group")
    p.add_argument("parent", help='notebook or section group, by ID or path')
    p.add_argument("name")
    p.add_argument("--group", action="store_true", help="create a section group instead")
    write_flags(p, backup=False)
    p.set_defaults(func=cmd_create_section)

    match_help = "text to find (case-insensitive substring; regex with --regex)"

    p = sub.add_parser("check", help="Tick (or --uncheck) a to-do by its text")
    p.add_argument("page", help=page_help)
    p.add_argument("match", help=match_help)
    p.add_argument("--uncheck", action="store_true")
    p.add_argument("--regex", action="store_true")
    p.add_argument("--all", action="store_true", help="change every match, not just one")
    write_flags(p, version=True)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("edit", help="Change (or --delete) one paragraph, leaving the rest")
    p.add_argument("page", help=page_help)
    p.add_argument("match", help=match_help)
    p.add_argument("--text", help="new text (inline Markdown); bullets/to-do tags are kept")
    p.add_argument("--delete", action="store_true", help="delete the paragraph instead")
    p.add_argument("--regex", action="store_true")
    p.add_argument("--all", action="store_true")
    write_flags(p, version=True)
    p.set_defaults(func=cmd_edit)

    p = sub.add_parser("insert", help="Insert Markdown under a heading or after a paragraph")
    p.add_argument("page", help=page_help)
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--after-heading", metavar="HEADING",
                       help="insert at the end of this heading's section")
    where.add_argument("--after", metavar="MATCH", help="insert right after this paragraph")
    p.add_argument("--regex", action="store_true")
    content_args(p, version=True)
    p.set_defaults(func=cmd_insert)

    p = sub.add_parser("import", help="Create pages from Markdown files (inverse of export)")
    p.add_argument("paths", nargs="+", help=".md files and/or folders")
    p.add_argument("--to", required=True, metavar="SECTION", help="target section (path or ID)")
    p.add_argument("-r", "--recursive", action="store_true", help="include subfolders")
    p.add_argument("--update", action="store_true",
                   help="replace pages whose front matter onenote_id still exists "
                        "(backed up first) instead of creating new ones")
    p.add_argument("--heading-offset", type=int, default=1)
    write_flags(p)
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("move-page", help="Move a page to another section (gets a new ID)")
    p.add_argument("page", help=page_help)
    p.add_argument("--to", required=True, metavar="SECTION")
    write_flags(p, backup=False)
    p.set_defaults(func=cmd_move_page)

    p = sub.add_parser("page-level", help="Make a page a subpage (2, 3) or top-level (1)")
    p.add_argument("page", help=page_help)
    p.add_argument("level", type=int, choices=(1, 2, 3))
    write_flags(p, backup=False)
    p.set_defaults(func=cmd_page_level)

    p = sub.add_parser("rename-section", help="Rename a section or section group")
    p.add_argument("section", help="section or group, by path or ID")
    p.add_argument("name")
    write_flags(p, backup=False)
    p.set_defaults(func=cmd_rename_section)

    p = sub.add_parser("delete-section", help="Delete a section (pages backed up first)")
    p.add_argument("section", help="section path or ID")
    p.add_argument("--permanent", action="store_true", help="skip the recycle bin")
    write_flags(p)
    p.set_defaults(func=cmd_delete_section)

    p = sub.add_parser("sync", help="Ask OneNote to sync now (all notebooks, or one)")
    p.add_argument("ref", nargs="?", help="notebook, group or section (default: all notebooks)")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("backups", help="List automatic page backups (newest first)")
    p.add_argument("page", nargs="?", help="only backups of this page")
    p.add_argument("-n", "--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_backups)

    p = sub.add_parser("restore", help="Restore a page from a backup")
    p.add_argument("backup", help="backup ID or file (or a page, with --latest)")
    p.add_argument("--latest", action="store_true",
                   help="BACKUP is a page: restore its most recent backup")
    p.add_argument("--to", metavar="SECTION",
                   help="restore as a new page in this section instead of in place")
    write_flags(p, backup=False)
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("doctor", help="Check that everything needed is installed and working")
    p.add_argument("--json", action="store_true")
    p.add_argument("--offline", action="store_true", help="don't connect to OneNote")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("link", help="Print a link to a page, section or notebook")
    p.add_argument("ref", help="ID or path")
    p.add_argument("--web", action="store_true",
                   help="OneNote for the web URL (OneDrive/SharePoint notebooks only)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_link)

    p = sub.add_parser("mcp", help="Run as an MCP server on stdio (needs the [mcp] extra)")
    p.set_defaults(func=cmd_mcp)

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
