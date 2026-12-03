"""Write to OneNote: Markdown -> OneNote page XML, and page/section operations.

The Markdown dialect is the one :mod:`onenote_desktop.convert` produces, so a page
can be read, edited as Markdown and written back:

* ``#``..``######`` headings (mapped to OneNote Heading 1-6, honouring
  ``heading_offset`` so that ``##`` -> Heading 1 by default, like the reader)
* paragraphs (lines are joined; a trailing double space or ``\\`` is a line break)
* ``-``/``*``/``+`` bullets and ``1.`` numbered lists, nested by indentation
* ``- [ ]`` / ``- [x]`` task items -> OneNote "To Do" tags
* fenced code blocks (``````` or ``~~~``) -> Consolas paragraphs
* pipe tables
* ``> quotes`` (rendered in italics)
* ``![alt](local/file.png)`` on its own line -> embedded image
* inline ``**bold**``, ``*italic*``, ``~~strike~~``, `` `code` ``, ``[links](url)``

Writes never modify existing objects on a page except where documented:
``append`` adds a new outline below existing content; ``replace`` deletes the
page's outlines and then adds new content.
"""

from __future__ import annotations

import base64
import html
import os
import re
import xml.etree.ElementTree as ET
from urllib.parse import unquote
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Union

from .backup import Backup, BackupStore, restore_xml
from .client import CFT_FOLDER, CFT_SECTION, ConflictError, OneNoteClient
from .edit import PageEditor, page_version, parse_oes, split_defs
from .hierarchy import NS, _N, _local

NSD = f'xmlns:one="{NS}"'
CODE_FONT = "Consolas"

# OneNote's built-in heading looks (applied when a page doesn't define the style).
_HEADING_LOOK = {
    "h1": ('Calibri Light', "16.0", "#1E4E79", False),
    "h2": ('Calibri Light', "14.0", "#2E75B5", False),
    "h3": ('Calibri Light', "12.0", "#1F3763", False),
    "h4": ('Calibri Light', "12.0", "#2F5496", True),
    "h5": ("Calibri", "11.0", "#2E75B5", False),
    "h6": ("Calibri", "11.0", "#2E75B5", True),
}


def _attr(value: str) -> str:
    return html.escape(value, quote=True)


def _cdata(text: str) -> str:
    return "<![CDATA[" + text.replace("]]>", "]]&gt;") + "]]>"


# --------------------------------------------------------------------------- inline


_ESCAPABLE = r"\\`*_{}\[\]()#+\-.!|~<>"


def inline_to_html(md: str) -> str:
    """Convert inline Markdown to the HTML subset OneNote stores in ``<one:T>``."""
    slots: List[str] = []

    def stash(s: str) -> str:
        slots.append(s)
        return f"\x00{len(slots) - 1}\x00"

    # code spans first: their content is literal
    md = re.sub(
        r"(`+)(.+?)\1",
        lambda m: stash(f"<span style='font-family:{CODE_FONT}'>"
                        f"{html.escape(m.group(2).strip(), quote=False)}</span>"),
        md,
    )
    # backslash escapes
    md = re.sub(rf"\\([{_ESCAPABLE}])", lambda m: stash(html.escape(m.group(1), quote=False)), md)
    # links (label is processed for formatting later, href is stashed)
    md = re.sub(
        r"\[([^\]]+)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)",
        lambda m: stash(f'<a href="{_attr(m.group(2))}">') + m.group(1) + stash("</a>"),
        md,
    )
    md = re.sub(r"<(https?://[^>\s]+)>",
                lambda m: stash(f'<a href="{_attr(m.group(1))}">{html.escape(m.group(1))}</a>'), md)
    md = html.escape(md, quote=False)
    md = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"<span style='font-weight:bold'>\2</span>", md)
    md = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?!\*)", r"<span style='font-style:italic'>\1</span>", md)
    md = re.sub(r"(?<!\w)_(?=\S)(.+?)(?<=\S)_(?!\w)", r"<span style='font-style:italic'>\1</span>", md)
    md = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<span style='text-decoration:line-through'>\1</span>", md)
    while "\x00" in md:
        md = re.sub(r"\x00(\d+)\x00", lambda m: slots[int(m.group(1))], md)
    return md


# --------------------------------------------------------------------------- styles


class _Styles:
    """Allocates QuickStyleDef / TagDef indexes for one update document.

    OneNote resolves ``quickStyleIndex`` / ``Tag index`` against the definitions
    in the *same* XML document it is given (matching them to the page's styles by
    name), so every style used in an update must be declared in it. When the page
    already defines a style, its definition is copied so the page's look is kept.
    """

    def __init__(self, page: Optional[ET.Element] = None, extend: bool = False):
        """
        :param extend: the update will resend the page's own definitions unchanged
            (needed when existing objects are resent, as in targeted edits). Existing
            styles then keep their indexes, and new ones get indexes after them.
        """
        self.existing_qs: Dict[str, ET.Element] = {}
        self.existing_todo: Optional[ET.Element] = None
        self.extend = extend
        used_qs, used_tags = [-1], [-1]
        if page is not None:
            for q in page.findall(_N + "QuickStyleDef"):
                self.existing_qs.setdefault(q.get("name", ""), q)
                used_qs.append(int(q.get("index", "0")))
            for t in page.findall(_N + "TagDef"):
                if t.get("symbol") == "3" and self.existing_todo is None:
                    self.existing_todo = t
                used_tags.append(int(t.get("index", "0")))
        self.qs: Dict[str, str] = {}
        self.defs_qs: List[str] = []
        self.todo_index: Optional[str] = None
        self.defs_tags: List[str] = []
        self._next_qs, self._next_tag = max(used_qs) + 1, max(used_tags) + 1
        if extend:
            self.qs = {name: el.get("index", "") for name, el in self.existing_qs.items()}
            if self.existing_todo is not None:
                self.todo_index = self.existing_todo.get("index")

    @staticmethod
    def _copy(el: ET.Element, index: str) -> str:
        attrs = {k: v for k, v in el.attrib.items()}
        attrs["index"] = index
        body = " ".join(f'{k}="{_attr(v)}"' for k, v in attrs.items())
        return f"<one:{_local(el.tag)} {body}/>"

    def quick_style(self, name: str) -> str:
        if name not in self.qs:
            if self.extend:
                idx = str(self._next_qs)
                self._next_qs += 1
            else:
                idx = str(len(self.qs))
            self.qs[name] = idx
            if name in self.existing_qs:
                self.defs_qs.append(self._copy(self.existing_qs[name], idx))
            else:
                font, size, color, italic = _HEADING_LOOK.get(
                    name, ("Calibri", "11.0", "automatic", False))
                italic_attr = ' italic="true"' if italic else ""
                self.defs_qs.append(
                    f'<one:QuickStyleDef index="{idx}" name="{name}" fontColor="{color}" '
                    f'highlightColor="automatic" font="{font}" fontSize="{size}"'
                    f'{italic_attr} spaceBefore="0.0" spaceAfter="0.0"/>'
                )
        return self.qs[name]

    def todo(self) -> str:
        if self.todo_index is None:
            idx = str(self._next_tag) if self.extend else "0"
            self.todo_index = idx
            if self.existing_todo is not None:
                self.defs_tags.append(self._copy(self.existing_todo, idx))
            else:
                self.defs_tags.append(
                    f'<one:TagDef index="{idx}" type="0" symbol="3" fontColor="automatic" '
                    'highlightColor="none" name="To Do"/>'
                )
        return self.todo_index

    def defs_xml(self) -> str:
        # Schema order: TagDef elements must precede QuickStyleDef elements.
        return "".join(self.defs_tags) + "".join(self.defs_qs)


# --------------------------------------------------------------------------- blocks


@dataclass
class _Item:
    indent: int
    ordered: bool
    task: Optional[bool]  # None = not a task, else completed?
    text: str
    children: List["_Item"] = field(default_factory=list)


_LIST_RE = re.compile(r"^(\s*)([-*+]|\d{1,9}[.)])\s+(?:\[([ xX])\]\s+)?(.*)$")
_TASK_RE = re.compile(r"^(\s*)\[([ xX])\]\s+(.*)$")
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(```+|~~~+)")
_HR_RE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_IMAGE_RE = re.compile(r"^\s*!\[([^\]]*)\]\(\s*<?([^)>]+?)>?\s*\)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")


def _split_row(line: str) -> List[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [c.strip().replace("\\|", "|") for c in cells]


class MarkdownToOneNote:
    """Turn Markdown into a sequence of ``<one:OE>`` elements (as XML text)."""

    def __init__(self, styles: _Styles, heading_offset: int = 1, base_dir: str = "."):
        self.styles = styles
        self.heading_offset = heading_offset
        self.base_dir = base_dir

    # -- element builders ------------------------------------------------------

    def _t(self, md_text: str) -> str:
        """One ``<one:T>`` for a single line of inline Markdown."""
        joined = inline_to_html(" ".join(md_text.split("\n")).strip())
        return f"<one:T>{_cdata(joined)}</one:T>"

    def _paragraphs(self, md_text: str, style: Optional[str] = None) -> str:
        # OneNote drops <br> inside a run, so hard breaks become separate paragraphs.
        return "".join(self._oe(self._t(part), style)
                       for part in re.split(r"(?:  +|\\)\n", md_text) if part.strip())

    def _oe(self, inner: str, style: Optional[str] = None) -> str:
        attr = f' quickStyleIndex="{self.styles.quick_style(style)}"' if style else ""
        return f"<one:OE{attr}>{inner}</one:OE>"

    def _code_line(self, line: str) -> str:
        text = html.escape(line, quote=False).replace(" ", "&nbsp;") if line else ""
        span = f"<span style='font-family:{CODE_FONT}'>{text}</span>" if text else ""
        return f"<one:OE><one:T>{_cdata(span)}</one:T></one:OE>"

    def _items(self, items: List[_Item]) -> str:
        out = []
        number = 0
        for it in items:
            inner = ""
            number = number + 1 if it.ordered and it.task is None else 0
            if it.task is not None:
                idx = self.styles.todo()
                inner += f'<one:Tag index="{idx}" completed="{"true" if it.task else "false"}"/>'
            elif it.ordered:
                inner += ('<one:List><one:Number numberSequence="0" numberFormat="##." '
                          f'text="{number}."/></one:List>')
            else:
                inner += '<one:List><one:Bullet bullet="2"/></one:List>'
            inner += self._t(it.text)
            if it.children:
                inner += f"<one:OEChildren>{self._items(it.children)}</one:OEChildren>"
            out.append(f"<one:OE>{inner}</one:OE>")
        return "".join(out)

    def _table(self, rows: List[List[str]]) -> str:
        width = max(len(r) for r in rows)
        cols = "".join(f'<one:Column index="{i}" width="120"/>' for i in range(width))
        body = []
        for r_i, row in enumerate(rows):
            cells = []
            for c in row + [""] * (width - len(row)):
                cells.append(f"<one:Cell><one:OEChildren><one:OE>{self._t(c)}</one:OE>"
                             f"</one:OEChildren></one:Cell>")
            body.append("<one:Row>" + "".join(cells) + "</one:Row>")
        return (f'<one:OE><one:Table bordersVisible="true" hasHeaderRow="true">'
                f'<one:Columns>{cols}</one:Columns>'
                + "".join(body) + "</one:Table></one:OE>")

    def _image(self, alt: str, src: str) -> Optional[str]:
        path = src if os.path.isabs(src) else os.path.join(self.base_dir, src)
        if not os.path.isfile(path):
            decoded = unquote(path)  # exports URL-encode spaces etc.
            if not os.path.isfile(decoded):
                return None
            path = decoded
        with open(path, "rb") as fh:
            data = base64.b64encode(fh.read()).decode("ascii")
        ext = os.path.splitext(path)[1].lstrip(".").lower()
        fmt = {"jpg": "jpg", "jpeg": "jpg", "png": "png", "gif": "gif", "bmp": "bmp",
               "emf": "emf", "tif": "tiff", "tiff": "tiff"}.get(ext)
        fmt_attr = f' format="{fmt}"' if fmt else ""
        alt_attr = f' alt="{_attr(alt)}"' if alt else ""
        return f"<one:OE><one:Image{fmt_attr}{alt_attr}><one:Data>{data}</one:Data></one:Image></one:OE>"

    # -- parser ----------------------------------------------------------------

    def convert(self, md: str) -> str:
        lines = md.replace("\r\n", "\n").replace("\t", "    ").split("\n")
        out: List[str] = []
        i, n = 0, len(lines)
        while i < n:
            line = lines[i]
            if not line.strip() or _HR_RE.match(line):
                i += 1
                continue

            fence = _FENCE_RE.match(line)
            if fence:
                marker = fence.group(1)
                i += 1
                while i < n and not lines[i].strip().startswith(marker):
                    out.append(self._code_line(lines[i].rstrip()))
                    i += 1
                i += 1
                continue

            heading = _HEADING_RE.match(line)
            if heading:
                level = max(1, min(6, len(heading.group(1)) - self.heading_offset))
                out.append(self._oe(self._t(heading.group(2)), f"h{level}"))
                i += 1
                continue

            image = _IMAGE_RE.match(line)
            if image:
                xml = self._image(image.group(1), image.group(2))
                out.append(xml or self._oe(self._t(f"[{image.group(1) or 'image'}]({image.group(2)})")))
                i += 1
                continue

            if line.lstrip().startswith("|") and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
                rows = [_split_row(line)]
                i += 2
                while i < n and lines[i].strip().startswith("|"):
                    rows.append(_split_row(lines[i]))
                    i += 1
                out.append(self._table(rows))
                continue

            if _LIST_RE.match(line):
                items, i = self._parse_list(lines, i)
                out.append(self._items(items))
                continue

            if line.lstrip().startswith(">"):
                quote = []
                while i < n and lines[i].lstrip().startswith(">"):
                    quote.append(re.sub(r"^\s*>\s?", "", lines[i]))
                    i += 1
                for para in "\n".join(quote).split("\n\n"):
                    for part in re.split(r"(?:  +|\\)?\n", para):
                        if part.strip():
                            out.append(self._oe(self._t(f"*{part.strip()}*")))
                continue

            para = [line]
            i += 1
            while i < n and lines[i].strip() and not (
                _HEADING_RE.match(lines[i]) or _FENCE_RE.match(lines[i]) or _LIST_RE.match(lines[i])
                or lines[i].lstrip().startswith((">", "|")) or _HR_RE.match(lines[i])
            ):
                para.append(lines[i])
                i += 1
            out.append(self._paragraphs("\n".join(para)))
        return "".join(out)

    def _parse_list(self, lines: List[str], i: int) -> Tuple[List[_Item], int]:
        roots: List[_Item] = []
        stack: List[_Item] = []
        n = len(lines)
        while i < n:
            line = lines[i]
            m = _LIST_RE.match(line)
            if not m:
                # continuation of the previous item (indented text), else end
                if line.strip() and stack and (len(line) - len(line.lstrip())) > stack[-1].indent:
                    stack[-1].text += "\n" + line.strip()
                    i += 1
                    continue
                if not line.strip() and i + 1 < n and _LIST_RE.match(lines[i + 1]):
                    i += 1  # blank line inside a loose list
                    continue
                break
            indent = len(m.group(1))
            task = None if m.group(3) is None else m.group(3).lower() == "x"
            item = _Item(indent, m.group(2)[0].isdigit(), task, m.group(4))
            while stack and stack[-1].indent >= indent:
                stack.pop()
            (stack[-1].children if stack else roots).append(item)
            stack.append(item)
            i += 1
        return roots, i


def markdown_to_oes(md: str, styles: Optional[_Styles] = None, heading_offset: int = 1,
                    base_dir: str = ".") -> Tuple[str, str]:
    """Return ``(defs_xml, oes_xml)`` for ``md``. Mainly for tests and custom writers."""
    styles = styles or _Styles()
    oes = MarkdownToOneNote(styles, heading_offset, base_dir).convert(md)
    return styles.defs_xml(), oes


# --------------------------------------------------------------------------- writer


def _split_title(md: str) -> Tuple[Optional[str], str]:
    """If ``md`` starts with a ``# Title`` line, split it off."""
    stripped = md.lstrip("\ufeff\n ")
    m = re.match(r"#\s+(.+?)\s*#*\s*(?:\n|$)", stripped)
    if m:
        return m.group(1), stripped[m.end():]
    return None, md


def _strip_front_matter(md: str) -> str:
    if md.startswith("---\n"):
        end = md.find("\n---", 4)
        if end != -1:
            return md[end + 4:].lstrip("\n")
    return md


class Writer:
    """Create and edit OneNote content from Markdown.

    >>> w = Writer()
    >>> page_id = w.create_page(section_id, "# Meeting notes\\n\\n- [ ] follow up")
    >>> w.append(page_id, "## Later\\nMore text")
    """

    def __init__(self, client: Optional[OneNoteClient] = None, heading_offset: int = 1,
                 backups: Union[BackupStore, bool, None] = True):
        """
        :param backups: a :class:`BackupStore`, ``True`` for the default store, or
            ``False`` to disable the automatic backup taken before destructive writes.
        """
        self.client = client or OneNoteClient()
        self.heading_offset = heading_offset
        if backups is True:
            backups = BackupStore()
        self.backups: Optional[BackupStore] = backups or None
        self.last_backup: Optional[Backup] = None

    def _backup(self, page_id: str, reason: str) -> Optional[Backup]:
        self.last_backup = self.backups.save(self.client, page_id, reason) if self.backups else None
        return self.last_backup

    def _clear_body(self, page_id: str, expected: Optional[str] = None) -> Optional[str]:
        """Delete the page's content objects. ``expected`` (concurrency check) is
        used for the first deletion only; returns it if nothing was deleted."""
        for el in list(self._page(page_id)):
            if _local(el.tag) in ("Outline", "Image", "InsertedFile", "MediaFile", "InkDrawing") \
                    and el.get("objectID"):
                self.client.delete_page_content(page_id, el.get("objectID"),
                                                expected_modified=expected)
                expected = None
        return expected

    @staticmethod
    def _expected(page: ET.Element, expect_version: Optional[str]) -> Optional[str]:
        """Concurrency checks before a write. If the caller passes the
        ``expect_version`` they read earlier (:func:`page_version`) and the page has
        changed since, raise :class:`ConflictError`. Returns the page-level time
        from this read, which OneNote itself checks on the write."""
        if expect_version and page_version(page) != expect_version:
            raise ConflictError(
                "The page was changed after you read it (version "
                f"{expect_version} -> {page_version(page)}). Read it again and retry.")
        return page.get("lastModifiedTime") or None

    def _page(self, page_id: str) -> ET.Element:
        return ET.fromstring(self.client.page_xml(page_id))

    def _outline_xml(self, md: str, styles: _Styles, base_dir: str, position: str = "") -> str:
        oes = MarkdownToOneNote(styles, self.heading_offset, base_dir).convert(md)
        if not oes:
            return ""
        return f"<one:Outline>{position}<one:OEChildren>{oes}</one:OEChildren></one:Outline>"

    def _title_xml(self, page: ET.Element, title: str) -> str:
        oe = page.find(f"{_N}Title/{_N}OE")
        oid = f' objectID="{oe.get("objectID")}"' if oe is not None and oe.get("objectID") else ""
        return f"<one:Title><one:OE{oid}><one:T>{_cdata(inline_to_html(title))}</one:T></one:OE></one:Title>"

    def _send(self, page_id: str, defs: str, title: str, outline: str,
              expected: Optional[str] = None) -> None:
        if not (defs or title or outline):
            return
        self.client.update_page_content(
            f'<one:Page {NSD} ID="{_attr(page_id)}">{defs}{title}{outline}</one:Page>',
            expected_modified=expected,
        )

    # -- pages -----------------------------------------------------------------

    def create_page(self, section_id: str, markdown: str = "", title: Optional[str] = None,
                    base_dir: str = ".") -> str:
        """Create a page at the end of a section. If ``title`` is None, a leading
        ``# Heading`` line in the Markdown becomes the title. Returns the page ID."""
        markdown = _strip_front_matter(markdown)
        if title is None:
            title, markdown = _split_title(markdown)
        page_id = self.client.create_new_page(section_id)
        page = self._page(page_id)
        styles = _Styles(page)
        outline = self._outline_xml(markdown, styles, base_dir)
        title_xml = self._title_xml(page, title) if title else ""
        self._send(page_id, styles.defs_xml(), title_xml, outline)
        return page_id

    def append(self, page_id: str, markdown: str, base_dir: str = ".",
               expect_version: Optional[str] = None) -> None:
        """Add Markdown content below everything already on the page. Existing
        content is not modified.

        ``expect_version`` (here and on the other editing methods): the page's
        :func:`~onenote_desktop.edit.page_version` from when you read it. If the page
        changed since, the write is refused with
        :class:`~onenote_desktop.client.ConflictError` instead of overwriting the change."""
        page = self._page(page_id)
        expected = self._expected(page, expect_version)
        bottom, left = 0.0, 36.0
        found = False
        for el in page:
            if _local(el.tag) not in ("Outline", "Image", "InsertedFile", "MediaFile", "InkDrawing"):
                continue
            pos, size = el.find(_N + "Position"), el.find(_N + "Size")
            if pos is None:
                continue
            y = float(pos.get("y", 0)) + (float(size.get("height", 0)) if size is not None else 0)
            if y >= bottom:
                bottom = y
                if _local(el.tag) == "Outline":
                    left = float(pos.get("x", left))
            found = True
        position = f'<one:Position x="{left}" y="{bottom + 14.0 if found else 86.0}" z="0"/>'
        styles = _Styles(page)
        outline = self._outline_xml(_strip_front_matter(markdown), styles, base_dir, position)
        self._send(page_id, styles.defs_xml(), "", outline, expected)

    def replace(self, page_id: str, markdown: str, title: Optional[str] = None,
                base_dir: str = ".", expect_version: Optional[str] = None) -> None:
        """Replace the page body (all outlines, images and files on it) with
        ``markdown``. A leading ``# Heading`` / ``title`` also replaces the title."""
        markdown = _strip_front_matter(markdown)
        if title is None:
            title, markdown = _split_title(markdown)
        expected = self._expected(self._page(page_id), expect_version)
        self._backup(page_id, "replace")
        expected = self._clear_body(page_id, expected)
        page = self._page(page_id)
        styles = _Styles(page)
        outline = self._outline_xml(markdown, styles, base_dir)
        title_xml = self._title_xml(page, title) if title else ""
        self._send(page_id, styles.defs_xml(), title_xml, outline, expected)

    # -- targeted edits --------------------------------------------------------

    def _editor(self, page_id: str) -> PageEditor:
        return PageEditor(self.client.page_xml(page_id, include_binary=True))

    def _commit(self, page_id: str, editor: PageEditor, reason: str, defs: str = "",
                expect_version: Optional[str] = None) -> None:
        if not editor.changed:
            return
        expected = self._expected(editor.root, expect_version)
        self._backup(page_id, reason)
        parts = split_defs(defs)
        self.client.update_page_content(editor.update_xml(parts["tags"], parts["qs"]),
                                        expected_modified=expected)

    def check(self, page_id: str, match: str, completed: bool = True, *,
              regex: bool = False, all_matches: bool = False,
              expect_version: Optional[str] = None) -> List[str]:
        """Tick (or untick) the to-do(s) whose text matches. Returns their text."""
        ed = self._editor(page_id)
        hits = ed.find(match, regex=regex, todo=True, all_matches=all_matches)
        for p in hits:
            ed.set_todo(p, completed)
        self._commit(page_id, ed, "check" if completed else "uncheck",
                     expect_version=expect_version)
        return [p.text for p in hits]

    def edit_paragraph(self, page_id: str, match: str, new_text: Optional[str] = None, *,
                       delete: bool = False, regex: bool = False,
                       all_matches: bool = False,
                       expect_version: Optional[str] = None) -> List[str]:
        """Replace the text of the matching paragraph(s) with inline Markdown
        ``new_text`` (keeping bullets, to-do tags and style), or delete them."""
        if not delete and new_text is None:
            raise ValueError("pass new_text or delete=True")
        ed = self._editor(page_id)
        hits = ed.find(match, regex=regex, all_matches=all_matches)
        for p in hits:
            if delete:
                ed.delete(p)
            else:
                ed.set_text(p, inline_to_html(" ".join(new_text.split("\n")).strip()))
        self._commit(page_id, ed, "delete paragraph" if delete else "edit",
                     expect_version=expect_version)
        return [p.text for p in hits]

    def insert(self, page_id: str, markdown: str, *, after_heading: Optional[str] = None,
               after: Optional[str] = None, regex: bool = False, base_dir: str = ".",
               expect_version: Optional[str] = None) -> str:
        """Insert Markdown under a heading (at the end of its section) or right
        after a matching paragraph. Returns the anchor's text."""
        if bool(after_heading) == bool(after):
            raise ValueError("pass exactly one of after_heading / after")
        ed = self._editor(page_id)
        anchor = ed.find(after_heading or after, regex=regex, heading=bool(after_heading))[0]
        styles = _Styles(ed.root, extend=True)
        oes = MarkdownToOneNote(styles, self.heading_offset, base_dir).convert(
            _strip_front_matter(markdown))
        if not oes:
            return anchor.text
        ed.insert_after(anchor, parse_oes(oes), whole_section=bool(after_heading))
        self._commit(page_id, ed, "insert", styles.defs_xml(), expect_version)
        return anchor.text

    def set_title(self, page_id: str, title: str, expect_version: Optional[str] = None) -> None:
        page = self._page(page_id)
        self._send(page_id, "", self._title_xml(page, title), "",
                   self._expected(page, expect_version))

    def delete_page(self, page_id: str, permanent: bool = False,
                    expect_version: Optional[str] = None) -> None:
        """Delete a page (to the notebook recycle bin unless ``permanent``)."""
        expected = self._expected(self._page(page_id), expect_version)
        self._backup(page_id, "delete")
        self.client.delete_hierarchy(page_id, permanent, expected_modified=expected)

    def restore(self, backup: Union[str, Backup], to_section: Optional[str] = None,
                store: Optional[BackupStore] = None) -> str:
        """Put a backed-up page back. If the original page still exists (and
        ``to_section`` isn't given) its current content is backed up and replaced;
        otherwise a new page is created in ``to_section`` or the original section.
        ``store`` is where to read the backup from (default: this writer's store).
        Returns the restored page's ID."""
        store = store or self.backups or BackupStore()
        b = backup if isinstance(backup, Backup) else store.get(backup)
        xml = store.xml(b)
        existing = None if to_section else self.client.hierarchy().find_page(b.page_id)
        if existing is not None and not existing.in_recycle_bin:
            page_id = b.page_id
            expected = self._expected(self._page(page_id), None)
            self._backup(page_id, "before restore")
            self._clear_body(page_id, expected)
        else:
            section = to_section or b.section_id
            if not section:
                raise ValueError("original section unknown; pass to_section")
            page_id = self.client.create_new_page(section)
        self.client.update_page_content(restore_xml(xml, self._page(page_id)))
        return page_id

    # -- hierarchy -------------------------------------------------------------

    def _update_hierarchy_attr(self, object_id: str, scope: int, change) -> None:
        root = ET.fromstring(self.client.hierarchy_xml(object_id, scope))
        change(root)
        self.client.update_hierarchy(ET.tostring(root, encoding="unicode"))

    def set_page_level(self, page_id: str, level: int) -> None:
        """Make a page a subpage (level 2 or 3) or a top-level page (1). OneNote
        only nests under the page directly above it."""
        if level not in (1, 2, 3):
            raise ValueError("page level must be 1, 2 or 3")
        page = self.client.hierarchy().find_page(page_id)
        if page is None or page.section is None:
            raise LookupError(f"No page {page_id!r}")

        def change(root):
            for el in root.iter(_N + "Page"):
                if el.get("ID") == page_id:
                    el.set("pageLevel", str(level))

        self._update_hierarchy_attr(page.section.id, 4, change)

    def rename(self, object_id: str, name: str) -> None:
        """Rename a section or section group."""
        self._update_hierarchy_attr(object_id, 0, lambda root: root.set("name", name))

    def delete_section(self, section_id: str, permanent: bool = False) -> List[Backup]:
        """Delete a section (to the recycle bin unless ``permanent``). Every page
        is backed up first; returns the backups."""
        section = next((s for s in self.client.hierarchy().iter_sections(True)
                        if s.id == section_id), None)
        if section is None:
            raise LookupError(f"No section {section_id!r}")
        backups = [b for b in (self._backup(p.id, "delete section") for p in section.pages) if b]
        self.client.delete_hierarchy(section_id, permanent)
        return backups

    def move_page(self, page_id: str, to_section: str) -> str:
        """Move a page to another section. OneNote has no safe move API, so the
        page is copied (content, images and ink, via a backup) into the target
        section, the copy is checked, and only then the original goes to the
        recycle bin. Returns the new page ID."""
        store = self.backups or BackupStore()
        backup = store.save(self.client, page_id, "move")
        self.last_backup = backup
        new_id = self.client.create_new_page(to_section)
        self.client.update_page_content(restore_xml(store.xml(backup), self._page(new_id)))
        copied = self._page(new_id)
        original = ET.fromstring(store.xml(backup))
        def count(root):
            return sum(1 for el in root.iter() if _local(el.tag) in ("OE", "Image", "InkDrawing"))
        if count(copied) < count(original):
            raise RuntimeError(f"copy of {page_id} looks incomplete; original kept (new page "
                               f"{new_id} left for inspection)")
        self.client.delete_hierarchy(page_id, False)
        return new_id

    def create_section(self, parent_id: str, name: str) -> str:
        """Create (or open, if it exists) a section in a notebook or section group."""
        return self.client.open_hierarchy(f"{name}.one", parent_id, CFT_SECTION)

    def create_section_group(self, parent_id: str, name: str) -> str:
        return self.client.open_hierarchy(name, parent_id, CFT_FOLDER)
