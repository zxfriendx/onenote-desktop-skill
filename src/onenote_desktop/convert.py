"""Convert OneNote page XML (2013 schema, from ``GetPageContent``) to Markdown / text.

Pure Python, no COM dependency. The main entry point is :func:`convert_page`.

What is handled:

* Page title, headings (``h1``-``h6`` quick styles), paragraphs, block quotes
* Bulleted and numbered lists, nested to any depth; OneNote "To Do" tags become
  GitHub-style task items (``- [ ]`` / ``- [x]``)
* Inline formatting carried as HTML inside ``<one:T>``: bold, italic,
  strikethrough, links, line breaks; monospace fonts (Consolas, Courier...) become
  inline code, and whole paragraphs in a monospace font become fenced code blocks
* Tables (first row is used as the header row)
* Images and attached files, via an optional callback that decides how to link them,
  plus optional OCR text OneNote has already recognised in images

Outlines (the floating text containers on a page) are emitted top-to-bottom, then
left-to-right, by their position on the page.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable, Dict, List, Optional, Tuple, Union

from .hierarchy import _N, _local

MONOSPACE_FONTS = (
    "consolas", "courier", "cascadia", "lucida console", "menlo", "monaco",
    "source code", "fira code", "fira mono", "jetbrains mono", "roboto mono",
)
TODO_SYMBOLS = {"3"}  # OneNote's checkbox tag symbol
_WS = re.compile(r"\s+")


# --------------------------------------------------------------------------- data


@dataclass
class Embedded:
    """An image or attached file found on a page."""

    kind: str  # "image" | "file"
    index: int  # 1-based, per kind, in page order
    page_id: str
    callback_id: Optional[str] = None  # pass to OneNoteClient.binary()
    data_b64: Optional[str] = None  # present when XML was fetched with binary data
    format: str = ""  # e.g. "png" (images only, when OneNote reports it)
    name: str = ""  # preferred file name (attachments)
    alt: str = ""
    ocr_text: str = ""


# Returns the link target to use for an embedded object, or None to emit a
# placeholder instead.
EmbedHandler = Callable[[Embedded], Optional[str]]
# Maps a hyperlink target to a replacement, or None to keep it.
LinkResolver = Callable[[str], Optional[str]]


@dataclass
class ConvertedPage:
    page_id: str
    title: str
    markdown: str
    text: str
    created: str = ""
    modified: str = ""
    embeds: List[Embedded] = field(default_factory=list)


@dataclass
class _Run:
    text: str
    bold: bool = False
    italic: bool = False
    strike: bool = False
    code: bool = False
    href: Optional[str] = None

    def fmt(self) -> Tuple[bool, bool, bool, bool]:
        return (self.bold, self.italic, self.strike, self.code)


@dataclass
class _Block:
    kind: str  # p | h | li | code | quote | table | embed
    md: str
    plain: str
    indent: str = ""
    ordered: bool = False


# --------------------------------------------------------------------------- inline


def _style_flags(style: Optional[str]) -> Dict[str, bool]:
    flags: Dict[str, bool] = {}
    if not style:
        return flags
    for decl in _WS.sub(" ", style).split(";"):
        if ":" not in decl:
            continue
        key, _, val = decl.partition(":")
        key, val = key.strip().lower(), val.strip().lower().strip("'\"")
        if key == "font-weight":
            flags["bold"] = val == "bold" or (val.isdigit() and int(val) >= 600)
        elif key == "font-style":
            flags["italic"] = val in ("italic", "oblique")
        elif key == "text-decoration":
            if "line-through" in val:
                flags["strike"] = True
        elif key == "font-family":
            fam = val.replace('"', "").replace("'", "")
            flags["code"] = any(m in fam for m in MONOSPACE_FONTS)
    return flags


class _InlineParser(HTMLParser):
    _VOID = {"br", "img", "hr", "wbr"}

    def __init__(self, base: Dict[str, object]):
        super().__init__(convert_charrefs=True)
        self.stack: List[Dict[str, object]] = [base]
        self.runs: List[_Run] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        cur = dict(self.stack[-1])
        if tag == "br":
            self.runs.append(_Run("\n", **{k: v for k, v in cur.items()}))
            return
        if tag in ("b", "strong"):
            cur["bold"] = True
        elif tag in ("i", "em"):
            cur["italic"] = True
        elif tag in ("s", "strike", "del"):
            cur["strike"] = True
        elif tag == "code":
            cur["code"] = True
        elif tag == "a" and attrs.get("href"):
            cur["href"] = attrs["href"]
        cur.update(_style_flags(attrs.get("style")))
        if tag not in self._VOID:
            self.stack.append(cur)

    def handle_endtag(self, tag):
        if tag not in self._VOID and len(self.stack) > 1:
            self.stack.pop()

    def handle_data(self, data):
        # Newlines inside OneNote's CDATA are wrapping artifacts, not breaks.
        data = data.replace("\r", "").replace("\n", " ")
        if data:
            self.runs.append(_Run(data, **{k: v for k, v in self.stack[-1].items()}))


def _parse_inline(html_text: str, style: Optional[str] = None) -> List[_Run]:
    parser = _InlineParser(dict(_style_flags(style)))
    parser.feed(html_text or "")
    parser.close()
    return parser.runs


def _code(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        return text
    tick = "``" if "`" in stripped else "`"
    pad = " " if stripped.startswith("`") or stripped.endswith("`") else ""
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()):]
    return f"{lead}{tick}{pad}{stripped}{pad}{tick}{trail}"


def _escape_link_text(text: str) -> str:
    return text.replace("[", r"\[").replace("]", r"\]")


_MARKERS = (("bold", "**"), ("italic", "*"), ("strike", "~~"))  # outer -> inner
_HTMLISH = re.compile(r"<(?=[A-Za-z/!?])")


def _escape_text(text: str) -> str:
    """Escape literal text that Markdown would otherwise read as raw HTML."""
    return _HTMLISH.sub(r"\\<", text)


def _emit(runs: List[_Run], hard_break: str) -> str:
    """Render runs, opening/closing emphasis markers only where formatting changes,
    so ``**a** **b**`` comes out as ``**a b**`` and markers never touch."""
    out: List[str] = []
    stack: List[str] = []  # currently open marker names, outer first
    pending_ws = ""  # trailing whitespace held back until we know what follows

    def close_to(keep: List[str]) -> None:
        # Close markers from the innermost until the stack is a prefix of `keep`.
        while stack and (len(stack) > len(keep) or stack != keep[: len(stack)]):
            out.append(dict(_MARKERS)[stack.pop()])

    def wanted(r: _Run) -> List[str]:
        return [name for name, _ in _MARKERS if getattr(r, name)]

    for r in runs:
        if r.text == "\n":
            close_to([])
            out.append(hard_break)
            pending_ws = ""
            continue
        if not r.text.strip():
            pending_ws += r.text
            continue
        lead = r.text[: len(r.text) - len(r.text.lstrip())]
        core = r.text.strip()
        trail = r.text[len(r.text.rstrip()):]
        want = wanted(r)
        close_to(want)
        out.append(pending_ws + lead)
        for name in want[len(stack):]:
            out.append(dict(_MARKERS)[name])
            stack.append(name)
        out.append(_code(core) if r.code else _escape_text(core))
        pending_ws = trail
    close_to([])
    out.append(pending_ws)
    return "".join(out)


def _render_runs(runs: List[_Run], hard_break: str = "  \n") -> Tuple[str, str]:
    """Return (markdown, plain) for a list of runs."""
    runs = [_Run(r.text.replace("\xa0", " "), *r.fmt(), href=r.href) for r in runs]
    plain = "".join(r.text for r in runs)

    out: List[str] = []
    i = 0
    while i < len(runs):
        r = runs[i]
        j = i
        while j < len(runs) and runs[j].href == r.href and runs[j].text != "\n":
            j += 1
        if r.href and j > i:  # a link: render its label on its own
            inner = _emit(runs[i:j], hard_break)
            stripped = inner.strip()
            lead = inner[: len(inner) - len(inner.lstrip())]
            trail = inner[len(inner.rstrip()):]
            label = _escape_link_text(stripped) if stripped else r.href
            href = r.href.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
            out.append(f"{lead}[{label}]({href}){trail}")
            i = j
        else:
            j = i + 1
            while j < len(runs) and not runs[j].href:
                j += 1
            out.append(_emit(runs[i:j], hard_break))
            i = j
    return "".join(out).strip(" "), plain.strip()


# --------------------------------------------------------------------------- blocks


def _indent_lines(text: str, indent: str, first: str = "") -> str:
    """Prefix the first line with ``indent + first`` and continuation lines with
    ``indent`` plus padding equal to ``first``."""
    lines = text.split("\n")
    pad = indent + " " * len(first)
    return "\n".join(
        [indent + first + lines[0]] + [(pad + ln if ln.strip() else "") for ln in lines[1:]]
    )


class _Converter:
    def __init__(
        self,
        root: ET.Element,
        embed_handler: Optional[EmbedHandler],
        include_ocr: bool,
        heading_offset: int,
        link_resolver: Optional[LinkResolver] = None,
    ):
        self.root = root
        self.page_id = root.get("ID", "")
        self.embed_handler = embed_handler
        self.link_resolver = link_resolver
        self.include_ocr = include_ocr
        self.heading_offset = heading_offset
        self.styles = {
            q.get("index"): (q.get("name") or "p")
            for q in root.findall(_N + "QuickStyleDef")
        }
        self.tagdefs = {
            t.get("index"): t for t in root.findall(_N + "TagDef")
        }
        self.embeds: List[Embedded] = []
        self._counts = {"image": 0, "file": 0}

    def _links(self, runs: List[_Run]) -> List[_Run]:
        if self.link_resolver is not None:
            for r in runs:
                if r.href:
                    r.href = self.link_resolver(r.href) or r.href
        return runs

    # -- page ------------------------------------------------------------------

    def title(self) -> Tuple[str, str]:
        title_el = self.root.find(_N + "Title")
        if title_el is not None:
            runs: List[_Run] = []
            for t in title_el.iter(_N + "T"):
                runs.extend(_parse_inline(t.text or "", t.get("style")))
            md, plain = _render_runs(self._links(runs), hard_break=" ")
            if plain:
                return md, plain
        name = self.root.get("name", "").replace("\xa0", " ").strip()
        return _escape_text(name), name

    def body_blocks(self) -> List[_Block]:
        items = []
        for order, el in enumerate(self.root):
            tag = _local(el.tag)
            if tag in ("Outline", "Image", "InsertedFile", "MediaFile"):
                pos = el.find(_N + "Position")
                y = float(pos.get("y", 0)) if pos is not None else 0.0
                x = float(pos.get("x", 0)) if pos is not None else 0.0
                items.append((y, x, order, el))
        items.sort(key=lambda it: (it[0], it[1], it[2]))

        blocks: List[_Block] = []
        for _, _, _, el in items:
            tag = _local(el.tag)
            if tag == "Outline":
                for children in el.findall(_N + "OEChildren"):
                    blocks.extend(self._children(children, ""))
            elif tag == "Image":
                blocks.extend(self._image(el, ""))
            else:
                blocks.append(self._file(el, ""))
        return blocks

    # -- structure -------------------------------------------------------------

    def _children(self, oechildren: ET.Element, indent: str) -> List[_Block]:
        blocks: List[_Block] = []
        for oe in oechildren.findall(_N + "OE"):
            blocks.extend(self._oe(oe, indent))
        return blocks

    def _todo_prefix(self, oe: ET.Element) -> Optional[str]:
        for tag in oe.findall(_N + "Tag"):
            tdef = self.tagdefs.get(tag.get("index"))
            if tdef is None:
                continue
            if tdef.get("symbol") in TODO_SYMBOLS or (tdef.get("name") or "").lower() == "to do":
                return "[x] " if tag.get("completed") == "true" else "[ ] "
        return None

    def _other_tags(self, oe: ET.Element) -> str:
        names = []
        for tag in oe.findall(_N + "Tag"):
            tdef = self.tagdefs.get(tag.get("index"))
            if tdef is None or tdef.get("symbol") in TODO_SYMBOLS:
                continue
            name = tdef.get("name") or ""
            if name and name.lower() != "to do":
                names.append(name)
        return "".join(f"[{n}] " for n in names)

    def _oe(self, oe: ET.Element, indent: str) -> List[_Block]:
        style = self.styles.get(oe.get("quickStyleIndex"), "p")
        runs: List[_Run] = []
        extra: List[ET.Element] = []
        nested: List[ET.Element] = []
        for child in oe:
            tag = _local(child.tag)
            if tag == "T":
                runs.extend(_parse_inline(child.text or "", child.get("style") or oe.get("style")))
            elif tag in ("Table", "Image", "InsertedFile", "MediaFile"):
                extra.append(child)
            elif tag == "OEChildren":
                nested.append(child)

        md, plain = _render_runs(self._links(runs))
        tags = self._other_tags(oe)
        if tags and plain:
            md, plain = tags + md, tags + plain
        todo = self._todo_prefix(oe)
        list_el = oe.find(_N + "List")

        blocks: List[_Block] = []
        child_indent = indent
        if list_el is not None or todo is not None:
            number = list_el.find(_N + "Number") if list_el is not None else None
            marker = "-"
            if number is not None:
                text = (number.get("text") or "1.").strip()
                marker = text if re.fullmatch(r"\w{1,4}[.)]", text) else "1."
                if not marker[0].isdigit():
                    marker = "1."  # Markdown only knows numeric ordered lists
            first = f"{marker} " + (todo or "")
            blocks.append(_Block(
                "li", _indent_lines(md, indent, first), (todo or "") + plain, indent,
                ordered=number is not None,
            ))
            child_indent = indent + " " * (len(marker) + 1)
        elif plain:
            heading = re.fullmatch(r"h([1-6])", style)
            all_code = runs and all(r.code or not r.text.strip() for r in runs)
            if heading:
                level = min(6, int(heading.group(1)) + self.heading_offset)
                one_line = md.replace("  \n", " ")
                blocks.append(_Block("h", indent + "#" * level + " " + one_line, plain, indent))
            elif style == "code" or all_code:
                raw = "".join(r.text for r in runs).replace("\xa0", " ").rstrip()
                blocks.append(_Block("code", raw, raw, indent))  # keep indentation
            elif style in ("blockquote", "quote"):
                blocks.append(_Block("quote", _indent_lines(md, indent, "> ").replace(
                    "\n" + indent + "  ", "\n" + indent + "> "), plain, indent))
            else:
                blocks.append(_Block("p", _indent_lines(md, indent), plain, indent))

        for el in extra:
            tag = _local(el.tag)
            if tag == "Table":
                blocks.append(self._table(el, child_indent))
            elif tag == "Image":
                blocks.extend(self._image(el, child_indent))
            else:
                blocks.append(self._file(el, child_indent))
        for children in nested:
            blocks.extend(self._children(children, child_indent))
        return blocks

    # -- tables ----------------------------------------------------------------

    def _table(self, table: ET.Element, indent: str) -> _Block:
        rows: List[List[Tuple[str, str]]] = []
        for row in table.findall(_N + "Row"):
            cells = []
            for cell in row.findall(_N + "Cell"):
                parts_md, parts_plain = [], []
                for children in cell.findall(_N + "OEChildren"):
                    for b in self._children(children, ""):
                        if b.kind == "li":
                            parts_md.append("• " + b.plain)
                        else:
                            parts_md.append(b.md.strip().replace("  \n", "<br>").replace("\n", "<br>"))
                        parts_plain.append(b.plain)
                cell_md = "<br>".join(p for p in parts_md if p).replace("|", r"\|")
                cells.append((cell_md, " / ".join(p for p in parts_plain if p)))
            rows.append(cells)
        if not rows:
            return _Block("table", "", "", indent)
        width = max(len(r) for r in rows) or 1
        rows = [r + [("", "")] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(c[0] for c in rows[0]) + " |",
                 "|" + "|".join([" --- "] * width) + "|"]
        lines += ["| " + " | ".join(c[0] for c in r) + " |" for r in rows[1:]]
        plain = "\n".join("\t".join(c[1] for c in r) for r in rows)
        return _Block("table", "\n".join(indent + ln for ln in lines), plain, indent)

    # -- embedded objects ------------------------------------------------------

    def _register(self, emb: Embedded) -> Optional[str]:
        self.embeds.append(emb)
        if self.embed_handler is None:
            return None
        return self.embed_handler(emb)

    def _image(self, el: ET.Element, indent: str) -> List[_Block]:
        self._counts["image"] += 1
        cb = el.find(_N + "CallbackID")
        data = el.find(_N + "Data")
        ocr_el = el.find(f"{_N}OCRData/{_N}OCRText")
        alt = _WS.sub(" ", el.get("alt") or "").strip()
        ocr = (ocr_el.text or "").strip() if ocr_el is not None else ""
        emb = Embedded(
            kind="image",
            index=self._counts["image"],
            page_id=self.page_id,
            callback_id=cb.get("callbackID") if cb is not None else None,
            data_b64=(data.text or "").strip() if data is not None else None,
            format=(el.get("format") or "").lower(),
            alt=alt,
            ocr_text=ocr,
        )
        link = self._register(emb)
        label = _escape_link_text(alt)
        md = f"![{label}]({link})" if link else f"*[image{': ' + label if label else ''}]*"
        plain = f"[image{': ' + alt if alt else ''}]"
        blocks = [_Block("embed", indent + md, plain, indent)]
        if self.include_ocr and ocr:
            quoted = "\n".join(indent + "> " + ln if ln.strip() else indent + ">"
                               for ln in ocr.splitlines())
            blocks.append(_Block("quote", quoted, ocr, indent))
        return blocks

    def _file(self, el: ET.Element, indent: str) -> _Block:
        self._counts["file"] += 1
        cb = el.find(_N + "CallbackID")
        name = el.get("preferredName") or el.get("pathSource", "").replace("\\", "/").rsplit("/", 1)[-1]
        emb = Embedded(
            kind="file",
            index=self._counts["file"],
            page_id=self.page_id,
            callback_id=cb.get("callbackID") if cb is not None else None,
            name=name,
        )
        link = self._register(emb)
        label = _escape_link_text(name or "attachment")
        md = f"[{label}]({link})" if link else f"*[attachment: {label}]*"
        return _Block("embed", indent + md, f"[attachment: {name}]", indent)


def _join(blocks: List[_Block]) -> Tuple[str, str]:
    # Merge consecutive code paragraphs (same indent) into one fenced block.
    merged: List[_Block] = []
    for b in blocks:
        if b.kind == "code" and merged and merged[-1].kind == "code" and merged[-1].indent == b.indent:
            merged[-1].plain += "\n" + b.plain
        else:
            merged.append(_Block(b.kind, b.md, b.plain, b.indent, b.ordered))
    for b in merged:
        if b.kind == "code":
            fence = "````" if "```" in b.plain else "```"
            body = "\n".join(b.indent + ln for ln in b.plain.split("\n"))
            b.md = f"{b.indent}{fence}\n{body}\n{b.indent}{fence}"

    md_parts: List[str] = []
    prev: Optional[_Block] = None
    for b in merged:
        if not b.md.strip():
            continue
        if prev is not None:
            # Consecutive list items stay tight, unless the list type changes at
            # the same level (bullets -> numbers), which must start a new list.
            tight = prev.kind == "li" and b.kind == "li" and not (
                prev.indent == b.indent and prev.ordered != b.ordered)
            md_parts.append("\n" if tight else "\n\n")
        md_parts.append(b.md)
        prev = b
    plain = "\n".join(b.plain for b in merged if b.plain)
    return "".join(md_parts), plain


# --------------------------------------------------------------------------- API


def convert_page(
    xml: Union[str, ET.Element],
    *,
    embed_handler: Optional[EmbedHandler] = None,
    include_ocr: bool = False,
    include_title: bool = True,
    heading_offset: int = 1,
    link_resolver: Optional[LinkResolver] = None,
) -> ConvertedPage:
    """Convert ``GetPageContent`` XML to Markdown and plain text.

    :param embed_handler: called for every image/attachment; return a link target
        (e.g. a relative file path) or ``None`` for a placeholder.
    :param include_ocr: append text OneNote recognised in images as a block quote.
    :param include_title: start the Markdown with ``# <page title>``.
    :param heading_offset: added to OneNote heading levels, so with the default of
        1 the page title is ``#`` and OneNote's *Heading 1* becomes ``##``.
    :param link_resolver: called with every hyperlink target; return a
        replacement (e.g. a relative path to an exported page) or ``None`` to keep it.
    """
    root = ET.fromstring(xml) if isinstance(xml, str) else xml
    conv = _Converter(root, embed_handler, include_ocr, heading_offset, link_resolver)
    title_md, title_plain = conv.title()
    body_md, body_plain = _join(conv.body_blocks())

    md = body_md
    if include_title and title_md:
        md = f"# {title_md}\n\n{body_md}" if body_md else f"# {title_md}"
    return ConvertedPage(
        page_id=conv.page_id,
        title=title_plain,
        markdown=md.rstrip() + "\n",
        text=body_plain,
        created=root.get("dateTime", ""),
        modified=root.get("lastModifiedTime", ""),
        embeds=conv.embeds,
    )
