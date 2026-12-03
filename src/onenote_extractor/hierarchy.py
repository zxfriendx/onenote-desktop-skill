"""Model of the OneNote notebook hierarchy (notebooks, section groups, sections, pages).

Parses the XML returned by ``IApplication::GetHierarchy`` into plain dataclasses.
This module has no Windows/COM dependency, so it can be used and tested anywhere.
"""

from __future__ import annotations

import fnmatch
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Iterable, Iterator, List, Optional, Union

NS = "http://schemas.microsoft.com/office/onenote/2013/onenote"
_N = "{%s}" % NS


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _bool(value: Optional[str]) -> bool:
    return str(value).lower() == "true"


@dataclass
class Page:
    id: str
    name: str
    created: str = ""
    modified: str = ""
    level: int = 1
    in_recycle_bin: bool = False
    section: Optional["Section"] = field(default=None, repr=False, compare=False)

    @property
    def path(self) -> str:
        """Slash-separated location, e.g. ``Notebook/Group/Section/Page``."""
        return f"{self.section.path}/{self.name}" if self.section else self.name


@dataclass
class Section:
    id: str
    name: str
    modified: str = ""
    in_recycle_bin: bool = False
    is_deleted_pages: bool = False
    read_only: bool = False
    pages: List[Page] = field(default_factory=list)
    parent: Optional[Union["Notebook", "SectionGroup"]] = field(
        default=None, repr=False, compare=False
    )

    @property
    def path(self) -> str:
        return f"{self.parent.path}/{self.name}" if self.parent else self.name

    @property
    def is_trash(self) -> bool:
        """True for the recycle bin and the 'Deleted Pages' pseudo-section."""
        return self.in_recycle_bin or self.is_deleted_pages

    def iter_pages(self, include_recycle_bin: bool = False) -> Iterator[Page]:
        for page in self.pages:
            if include_recycle_bin or not page.in_recycle_bin:
                yield page


class _Container:
    """Shared traversal for notebooks and section groups."""

    sections: List[Section]
    groups: List["SectionGroup"]

    def iter_sections(self, include_recycle_bin: bool = False) -> Iterator[Section]:
        for sec in self.sections:
            if include_recycle_bin or not sec.is_trash:
                yield sec
        for grp in self.groups:
            if grp.is_recycle_bin and not include_recycle_bin:
                continue
            yield from grp.iter_sections(include_recycle_bin)

    def iter_pages(self, include_recycle_bin: bool = False) -> Iterator[Page]:
        for sec in self.iter_sections(include_recycle_bin):
            yield from sec.iter_pages(include_recycle_bin)


@dataclass
class SectionGroup(_Container):
    id: str
    name: str
    modified: str = ""
    is_recycle_bin: bool = False
    sections: List[Section] = field(default_factory=list)
    groups: List["SectionGroup"] = field(default_factory=list)
    parent: Optional[Union["Notebook", "SectionGroup"]] = field(
        default=None, repr=False, compare=False
    )

    @property
    def path(self) -> str:
        return f"{self.parent.path}/{self.name}" if self.parent else self.name


@dataclass
class Notebook(_Container):
    id: str
    name: str
    nickname: str = ""
    modified: str = ""
    sections: List[Section] = field(default_factory=list)
    groups: List[SectionGroup] = field(default_factory=list)

    @property
    def path(self) -> str:
        return self.name


@dataclass
class Hierarchy:
    notebooks: List[Notebook] = field(default_factory=list)
    unfiled: List[Section] = field(default_factory=list)

    def iter_sections(self, include_recycle_bin: bool = False) -> Iterator[Section]:
        for nb in self.notebooks:
            yield from nb.iter_sections(include_recycle_bin)
        for sec in self.unfiled:
            if include_recycle_bin or not sec.is_trash:
                yield sec

    def iter_pages(self, include_recycle_bin: bool = False) -> Iterator[Page]:
        for sec in self.iter_sections(include_recycle_bin):
            yield from sec.iter_pages(include_recycle_bin)

    def notebook(self, name: str) -> Optional[Notebook]:
        """Look up a notebook by name or nickname (case-insensitive)."""
        key = name.casefold()
        for nb in self.notebooks:
            if nb.name.casefold() == key or nb.nickname.casefold() == key:
                return nb
        return None

    def find_sections(
        self, patterns: Iterable[str], include_recycle_bin: bool = False
    ) -> List[Section]:
        """Return sections whose path matches any of the glob ``patterns``.

        Matching is case-insensitive. A pattern naming a notebook or section group
        selects everything beneath it, so ``"Work"`` and ``"Work/*"`` both select all
        sections of the notebook *Work*, and ``"*/Projects/*"`` selects every section
        inside a group called *Projects* in any notebook.
        """
        pats = [p.strip("/").casefold() for p in patterns]
        out: List[Section] = []
        for sec in self.iter_sections(include_recycle_bin):
            path = sec.path.casefold()
            if any(
                fnmatch.fnmatchcase(path, p) or fnmatch.fnmatchcase(path, p + "/*")
                for p in pats
            ):
                out.append(sec)
        return out

    def find_page(self, page_id: str) -> Optional[Page]:
        for page in self.iter_pages(include_recycle_bin=True):
            if page.id == page_id:
                return page
        return None


# --------------------------------------------------------------------------- parsing


def _parse_page(el: ET.Element, section: Section) -> Page:
    try:
        level = int(el.get("pageLevel", "1"))
    except ValueError:
        level = 1
    return Page(
        id=el.get("ID", ""),
        name=el.get("name", ""),
        created=el.get("dateTime", ""),
        modified=el.get("lastModifiedTime", ""),
        level=level,
        in_recycle_bin=_bool(el.get("isInRecycleBin")),
        section=section,
    )


def _parse_section(el: ET.Element, parent) -> Section:
    sec = Section(
        id=el.get("ID", ""),
        name=el.get("name", ""),
        modified=el.get("lastModifiedTime", ""),
        in_recycle_bin=_bool(el.get("isInRecycleBin")),
        is_deleted_pages=_bool(el.get("isDeletedPages")),
        read_only=_bool(el.get("readOnly")),
        parent=parent,
    )
    sec.pages = [_parse_page(p, sec) for p in el.findall(_N + "Page")]
    return sec


def _fill_container(el: ET.Element, container: Union[Notebook, SectionGroup]) -> None:
    for child in el:
        tag = _local(child.tag)
        if tag == "Section":
            container.sections.append(_parse_section(child, container))
        elif tag == "SectionGroup":
            grp = SectionGroup(
                id=child.get("ID", ""),
                name=child.get("name", ""),
                modified=child.get("lastModifiedTime", ""),
                is_recycle_bin=_bool(child.get("isRecycleBin")),
                parent=container,
            )
            _fill_container(child, grp)
            container.groups.append(grp)


def parse_hierarchy(xml: Union[str, ET.Element]) -> Hierarchy:
    """Parse ``GetHierarchy`` XML into a :class:`Hierarchy`.

    Accepts the output of any scope; sections nested in section groups are handled
    to any depth.
    """
    root = ET.fromstring(xml) if isinstance(xml, str) else xml
    result = Hierarchy()
    tag = _local(root.tag)

    if tag == "Notebook":  # GetHierarchy called with a notebook as the start node
        notebook_els = [root]
    else:
        notebook_els = root.findall(_N + "Notebook")

    for nb_el in notebook_els:
        nb = Notebook(
            id=nb_el.get("ID", ""),
            name=nb_el.get("name", ""),
            nickname=nb_el.get("nickname", ""),
            modified=nb_el.get("lastModifiedTime", ""),
        )
        _fill_container(nb_el, nb)
        result.notebooks.append(nb)

    for unfiled in root.findall(_N + "UnfiledNotes"):
        for sec_el in unfiled.findall(_N + "Section"):
            result.unfiled.append(_parse_section(sec_el, None))

    return result
