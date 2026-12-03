"""Export pages to a folder tree of Markdown / text / JSON files, incrementally."""

from __future__ import annotations

import base64
import json
import os
import posixpath
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

from .convert import Embedded
from .extractor import ExtractedPage, Extractor
from .hierarchy import Page
from .query import modified_since

_PAGE_GUID = re.compile(r"page-id=\{?([0-9a-fA-F-]{36})\}?")
MANIFEST_NAME = ".onenote-desktop.json"
FORMATS = ("md", "txt", "json")

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}
_MAGIC = [
    (b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif"),
    (b"BM", "bmp"), (b"RIFF", "webp"), (b"\x01\x00\x00\x00", "emf"),
    (b"II*\x00", "tif"), (b"MM\x00*", "tif"),
]


def safe_name(name: str, max_len: int = 100) -> str:
    """Make ``name`` usable as a file/folder name on Windows, macOS and Linux."""
    name = _ILLEGAL.sub("_", name).strip().rstrip(". ")
    name = re.sub(r"\s+", " ", name)[:max_len].rstrip(". ")
    if not name:
        name = "Untitled"
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    return name


def _sniff_ext(data: bytes, fallback: str = "bin") -> str:
    for magic, ext in _MAGIC:
        if data.startswith(magic):
            return ext
    return fallback


def _yaml_str(value) -> str:
    return json.dumps(value, ensure_ascii=False)  # JSON strings are valid YAML


@dataclass
class ExportResult:
    written: List[str] = field(default_factory=list)
    unchanged: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)  # dropped by filters
    removed: List[str] = field(default_factory=list)
    failed: List[Tuple[str, str]] = field(default_factory=list)  # (page path, error)
    # Images/files OneNote couldn't supply, usually because the binary was never
    # downloaded from the cloud. The page is still written, with a placeholder.
    missing_embeds: List[Tuple[str, str]] = field(default_factory=list)  # (file, what)


class Exporter:
    """Write pages to ``out_dir`` as ``Notebook/Group/Section/Page.<ext>``.

    A manifest (``.onenote-desktop.json``) records each page's last-modified
    time, so re-running only re-exports pages that changed in OneNote. Renamed or
    moved pages have their old file removed.
    """

    def __init__(
        self,
        extractor: Extractor,
        out_dir: os.PathLike,
        *,
        fmt: str = "md",
        images: bool = False,
        front_matter: bool = True,
        force: bool = False,
        progress: Optional[Callable[[str, str], None]] = None,
        rewrite_links: bool = True,
    ):
        if fmt not in FORMATS:
            raise ValueError(f"format must be one of {FORMATS}")
        self.extractor = extractor
        self.out = Path(out_dir)
        self.fmt = fmt
        self.images = images
        self.front_matter = front_matter
        self.force = force
        self.progress = progress or (lambda status, path: None)
        self.rewrite_links = rewrite_links
        self._paths: Dict[str, str] = {}  # page ID -> exported file (relative)
        self._pages: List[Page] = []
        self._guid_to_page: Optional[Dict[str, str]] = None
        self.manifest_path = self.out / MANIFEST_NAME
        self.manifest: Dict[str, dict] = self._load_manifest()

    # -- manifest --------------------------------------------------------------

    def _load_manifest(self) -> Dict[str, dict]:
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if data.get("format") == self.fmt:
                return data.get("pages", {})
        except (OSError, ValueError):
            pass
        return {}

    def _save_manifest(self) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"version": 1, "format": self.fmt, "pages": self.manifest},
                       indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, self.manifest_path)

    # -- paths -----------------------------------------------------------------

    def _rel_path(self, page: Page, used: Dict[str, str]) -> str:
        parts = [safe_name(p) for p in (page.section.path.split("/") if page.section else [])]
        stem = safe_name(page.name)
        rel = "/".join(parts + [f"{stem}.{self.fmt}"])
        if used.get(rel.lower(), page.id) != page.id:  # two pages with the same title
            rel = "/".join(parts + [f"{stem} ({page.id[-8:].strip('{}')}).{self.fmt}"])
        used[rel.lower()] = page.id
        return rel

    def _remove(self, rel: str) -> None:
        target = (self.out / rel).resolve()
        if self.out.resolve() in target.parents and target.exists():
            target.unlink()
        assets = target.with_suffix(".assets")
        if assets.is_dir() and self.out.resolve() in assets.parents:
            for f in assets.iterdir():
                f.unlink()
            assets.rmdir()

    # -- embedded objects ------------------------------------------------------

    def _embed_handler(self, page_file: Path, result: ExportResult):
        assets_dir = page_file.with_suffix(".assets")
        client = self.extractor.client
        used: set = set()
        rel_page = page_file.relative_to(self.out).as_posix()

        def handler(emb: Embedded) -> Optional[str]:
            if not self.images:
                return None
            try:
                if emb.data_b64:
                    data = base64.b64decode(emb.data_b64)
                elif emb.callback_id:
                    data = client.binary(emb.page_id, emb.callback_id)
                else:
                    raise ValueError("no binary reference")
            except Exception:
                result.missing_embeds.append((rel_page, f"{emb.kind} {emb.index}"))
                return None
            if emb.kind == "image":
                ext = emb.format or _sniff_ext(data, "png")
                name = f"image-{emb.index}.{ext}"
            else:
                name = safe_name(emb.name or f"file-{emb.index}")
            while name.lower() in used:
                name = f"{emb.index}-{name}"
            used.add(name.lower())
            assets_dir.mkdir(parents=True, exist_ok=True)
            (assets_dir / name).write_bytes(data)
            return quote(f"{assets_dir.name}/{name}")

        return handler

    # -- links between pages ---------------------------------------------------

    def _link_map(self) -> Dict[str, str]:
        """onenote: link page GUID -> page ID, built on first use (one
        GetHyperlinkToObject call per selected page)."""
        if self._guid_to_page is None:
            self._guid_to_page = {}
            hyperlink = getattr(self.extractor.client, "hyperlink", None)
            if hyperlink is not None:
                for page in self._pages:
                    try:
                        m = _PAGE_GUID.search(hyperlink(page.id))
                    except Exception:
                        continue
                    if m:
                        self._guid_to_page[m.group(1).lower()] = page.id
        return self._guid_to_page

    def _link_resolver(self, current_rel: str):
        if not self.rewrite_links:
            return None

        def resolve(href: str) -> Optional[str]:
            if not href.lower().startswith("onenote:"):
                return None
            m = _PAGE_GUID.search(href)
            if not m:
                return None
            target = self._paths.get(self._link_map().get(m.group(1).lower(), ""))
            if not target:
                return None  # page outside this export: keep the onenote: link
            rel = posixpath.relpath(target, posixpath.dirname(current_rel) or ".")
            return quote(rel)

        return resolve

    # -- rendering -------------------------------------------------------------

    def _render(self, page: ExtractedPage) -> str:
        if self.fmt == "json":
            return json.dumps(page.to_dict(), indent=2, ensure_ascii=False) + "\n"
        if self.fmt == "txt":
            return f"{page.title}\n\n{page.text}\n"
        body = page.markdown
        if not self.front_matter:
            return body
        fm = [
            "---",
            f"title: {_yaml_str(page.title)}",
            f"onenote_id: {_yaml_str(page.id)}",
            f"section: {_yaml_str(page.section_path)}",
            f"created: {_yaml_str(page.created)}",
            f"modified: {_yaml_str(page.modified)}",
        ]
        if page.level > 1:
            fm.append(f"level: {page.level}")
        fm.append("---")
        return "\n".join(fm) + "\n\n" + body

    # -- main ------------------------------------------------------------------

    def export(
        self,
        selectors: Optional[Iterable[str]] = None,
        *,
        include_recycle_bin: bool = False,
        prune: bool = False,
        since: Optional[datetime] = None,
    ) -> ExportResult:
        """Export the selected pages. With ``prune``, files for pages that are no
        longer in the selection (deleted, or moved out of it) are removed. With
        ``since``, only pages modified since then are (re)exported; pruning still
        considers the whole selection."""
        result = ExportResult()
        all_pages = self.extractor.select(selectors, include_recycle_bin)
        seen = {p.id for p in all_pages}
        used: Dict[str, str] = {}
        for page in all_pages:  # reserve paths so file names stay stable
            self._paths[page.id] = self._rel_path(page, used)
        self._pages = all_pages
        self._guid_to_page = None
        pages = all_pages if since is None else [p for p in all_pages if modified_since(p, since)]

        for page in pages:
            rel = self._rel_path(page, used)
            entry = self.manifest.get(page.id)
            target = self.out / rel

            if not self.force and entry and entry.get("modified") == page.modified:
                if entry.get("skipped"):
                    result.skipped.append(rel)
                    self.progress("skipped", rel)
                    continue
                if entry.get("file") == rel and target.exists():
                    result.unchanged.append(rel)
                    self.progress("unchanged", rel)
                    continue

            try:
                extracted = self.extractor.extract(page, self._embed_handler(target, result),
                                                   self._link_resolver(rel))
            except Exception as exc:  # e.g. locked/password-protected section
                result.failed.append((page.path, str(exc)))
                self.progress("failed", page.path)
                continue

            if entry and entry.get("file") and entry["file"] != rel:
                self._remove(entry["file"])  # renamed or moved

            if extracted is None:  # dropped by a filter
                if entry and entry.get("file"):
                    self._remove(entry["file"])
                self.manifest[page.id] = {"file": None, "skipped": True,
                                          "modified": page.modified}
                result.skipped.append(rel)
                self.progress("skipped", rel)
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "w", encoding="utf-8", newline="\n") as fh:  # LF on every OS
                fh.write(self._render(extracted))
            self.manifest[page.id] = {
                "file": rel,
                "title": extracted.title,
                "modified": page.modified,
                "hash": extracted.content_hash,
            }
            result.written.append(rel)
            self.progress("written", rel)

        if prune:
            for page_id in [pid for pid in self.manifest if pid not in seen]:
                rel = self.manifest.pop(page_id).get("file")
                if rel:
                    self._remove(rel)
                    result.removed.append(rel)
                    self.progress("removed", rel)

        self._save_manifest()
        return result
