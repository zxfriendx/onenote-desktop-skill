"""Targeted, in-place page edits: tick to-dos, change or delete one paragraph,
insert Markdown under a heading.

OneNote replaces *all* children of an outline when an update names that outline,
so an edit fetches the page (with binary data), changes the matched paragraph in
memory, and resends only the outline(s) it touched, unchanged objects included.
Objects keep their IDs, and images and ink elsewhere on the page are preserved.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Dict, List, Optional

from .convert import TODO_SYMBOLS, _parse_inline, _render_runs
from .hierarchy import NS, _N, _local

ET.register_namespace("one", NS)


@dataclass
class Paragraph:
    """One ``<one:OE>`` on a page."""

    oe: ET.Element
    parent: ET.Element  # the OEChildren it lives in
    outline: ET.Element
    text: str  # plain text
    style: str  # quick style name, e.g. "p", "h1"
    todo: Optional[bool]  # None = not a to-do, else completed?

    @property
    def heading_level(self) -> Optional[int]:
        m = re.fullmatch(r"h([1-6])", self.style)
        return int(m.group(1)) if m else None

    def describe(self) -> str:
        box = "" if self.todo is None else ("[x] " if self.todo else "[ ] ")
        return box + (self.text if len(self.text) <= 80 else self.text[:77] + "...")


class EditError(LookupError):
    pass


class PageEditor:
    def __init__(self, page_xml: str):
        self.root = ET.fromstring(page_xml)
        self.page_id = self.root.get("ID", "")
        self.modified = self.root.get("lastModifiedTime", "")
        self.styles_by_index = {q.get("index"): q.get("name", "p")
                                for q in self.root.findall(_N + "QuickStyleDef")}
        self.todo_tags = {t.get("index") for t in self.root.findall(_N + "TagDef")
                          if t.get("symbol") in TODO_SYMBOLS
                          or (t.get("name") or "").lower() == "to do"}
        self._touched: List[ET.Element] = []

    # -- inspection ------------------------------------------------------------

    def paragraphs(self) -> List[Paragraph]:
        out: List[Paragraph] = []

        def walk(children: ET.Element, outline: ET.Element):
            for oe in children.findall(_N + "OE"):
                runs = []
                for t in oe.findall(_N + "T"):
                    runs.extend(_parse_inline(t.text or "", t.get("style")))
                _, plain = _render_runs(runs)
                todo = None
                for tag in oe.findall(_N + "Tag"):
                    if tag.get("index") in self.todo_tags:
                        todo = tag.get("completed") == "true"
                style = self.styles_by_index.get(oe.get("quickStyleIndex"), "p")
                out.append(Paragraph(oe, children, outline, plain, style, todo))
                for sub in oe.findall(_N + "OEChildren"):
                    walk(sub, outline)

        for outline in self.root.findall(_N + "Outline"):
            for children in outline.findall(_N + "OEChildren"):
                walk(children, outline)
        return out

    def find(self, match: str, *, regex: bool = False, todo: bool = False,
             heading: bool = False, all_matches: bool = False) -> List[Paragraph]:
        """Paragraphs whose text contains ``match`` (case-insensitive) or matches
        the ``regex``. A single exact match wins over several partial ones.
        Raises :class:`EditError` if nothing matches, or several do and
        ``all_matches`` is False."""
        cands = self.paragraphs()
        if todo:
            cands = [p for p in cands if p.todo is not None]
        if heading:
            cands = [p for p in cands if p.heading_level]
        if regex:
            rx = re.compile(match, re.IGNORECASE)
            hits = [p for p in cands if rx.search(p.text)]
        else:
            key = match.casefold().strip()
            hits = [p for p in cands if key in p.text.casefold()]
            exact = [p for p in hits if p.text.casefold().strip() == key]
            if len(hits) > 1 and len(exact) == 1 and not all_matches:
                hits = exact
        kind = "to-do" if todo else "heading" if heading else "paragraph"
        if not hits:
            raise EditError(f"No {kind} matching {match!r}")
        if len(hits) > 1 and not all_matches:
            listing = "\n".join(f"  - {p.describe()}" for p in hits[:10])
            raise EditError(f"{len(hits)} {kind}s match {match!r}; be more specific "
                            f"(or use --all):\n{listing}")
        return hits

    # -- mutations -------------------------------------------------------------

    def _touch(self, outline: ET.Element) -> None:
        if all(o is not outline for o in self._touched):
            self._touched.append(outline)

    def set_todo(self, para: Paragraph, completed: bool) -> None:
        for tag in para.oe.findall(_N + "Tag"):
            if tag.get("index") in self.todo_tags:
                tag.set("completed", "true" if completed else "false")
                for attr in ("completionDate",):
                    tag.attrib.pop(attr, None)
        self._touch(para.outline)

    def set_text(self, para: Paragraph, html: str) -> None:
        """Replace the paragraph's text runs, keeping its list/tag/style."""
        ts = para.oe.findall(_N + "T")
        insert_at = list(para.oe).index(ts[0]) if ts else len(
            [c for c in para.oe if _local(c.tag) in ("List", "Tag")])
        for t in ts:
            para.oe.remove(t)
        new_t = ET.Element(_N + "T")
        new_t.text = html
        para.oe.insert(insert_at, new_t)
        self._touch(para.outline)

    def delete(self, para: Paragraph) -> None:
        if len(para.parent.findall(_N + "OE")) == 1 and para.parent is not None:
            # the outline would become empty: leave an empty paragraph instead
            self.set_text(para, "")
            for el in [c for c in para.oe if _local(c.tag) in ("List", "Tag", "OEChildren")]:
                para.oe.remove(el)
            return
        para.parent.remove(para.oe)
        self._touch(para.outline)

    def insert_after(self, para: Paragraph, new_oes: List[ET.Element],
                     whole_section: bool = False) -> None:
        """Insert paragraphs after ``para``. With ``whole_section`` (for headings),
        insert after the last paragraph before the next heading of the same or a
        higher level."""
        siblings = para.parent.findall(_N + "OE")
        pos = siblings.index(para.oe)
        if whole_section and para.heading_level:
            for later in siblings[pos + 1:]:
                level = re.fullmatch(r"h([1-6])", self.styles_by_index.get(
                    later.get("quickStyleIndex"), "p"))
                if level and int(level.group(1)) <= para.heading_level:
                    break
                pos = siblings.index(later)
        children = list(para.parent)
        at = children.index(siblings[pos]) + 1
        for i, oe in enumerate(new_oes):
            para.parent.insert(at + i, oe)
        self._touch(para.outline)

    # -- output ----------------------------------------------------------------

    @property
    def changed(self) -> bool:
        return bool(self._touched)

    def update_xml(self, extra_tagdefs: str = "", extra_qsdefs: str = "") -> str:
        """UpdatePageContent document: the page's own style/tag definitions (plus
        any new ones) and every touched outline in full."""
        page = ET.Element(_N + "Page", {"ID": self.page_id})
        for kind, extra in (("TagDef", extra_tagdefs), ("QuickStyleDef", extra_qsdefs)):
            for el in self.root.findall(_N + kind):
                page.append(el)
            if extra:
                wrapper = ET.fromstring(f'<one:x xmlns:one="{NS}">{extra}</one:x>')
                page.extend(list(wrapper))
        for outline in self._touched:
            page.append(outline)
        return ET.tostring(page, encoding="unicode")


def page_version(page: "ET.Element | str") -> str:
    """A fingerprint of a page's content state: every object's ID and
    last-modified time, plus the page's own. Adding, editing or deleting anything
    changes it. (OneNote's page-level lastModifiedTime alone is not enough: it
    doesn't change when content is written through the API.)"""
    import hashlib

    root = ET.fromstring(page) if isinstance(page, str) else page
    parts = [root.get("lastModifiedTime", "")]
    for el in root.iter():
        oid = el.get("objectID")
        if oid:
            parts.append(f"{oid}@{el.get('lastModifiedTime', '')}")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def parse_oes(oes_xml: str) -> List[ET.Element]:
    wrapper = ET.fromstring(f'<one:OEChildren xmlns:one="{NS}">{oes_xml}</one:OEChildren>')
    return list(wrapper)


def split_defs(defs_xml: str) -> Dict[str, str]:
    """Split ``_Styles.defs_xml()`` output into TagDef and QuickStyleDef parts."""
    tags = "".join(re.findall(r"<one:TagDef [^>]*/>", defs_xml))
    qs = "".join(re.findall(r"<one:QuickStyleDef [^>]*/>", defs_xml))
    return {"tags": tags, "qs": qs}
