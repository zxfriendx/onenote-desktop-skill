"""Page backups, restore, and a dry-run client.

Before a destructive write (replace, delete, targeted edits) the full page XML is
saved, *including* images and ink as base64, to a local backup folder:

    %LOCALAPPDATA%\\onenote-desktop\\backups   (override: ONENOTE_DESKTOP_BACKUP_DIR)

``restore`` writes a backup back onto the page (or a new page if the original is
gone). Backups are never pruned automatically; delete old files when you like.
"""

from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .hierarchy import NS, _N, _local

ET.register_namespace("one", NS)

# Page-level elements that carry content and can be restored.
_CONTENT = ("Outline", "Image", "InkDrawing", "InsertedFile", "MediaFile")
# Attributes OneNote sets itself and rejects or ignores on input.
_READ_ONLY_ATTRS = {
    "objectID", "author", "authorInitials", "authorResolutionID", "lastModifiedBy",
    "lastModifiedByInitials", "lastModifiedByResolutionID", "creationTime",
    "lastModifiedTime", "isCurrentlyViewed", "selected", "callbackID",
}


def default_backup_dir() -> Path:
    env = os.environ.get("ONENOTE_DESKTOP_BACKUP_DIR")
    if env:
        return Path(env)
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".local", "share")
    return Path(base) / "onenote-desktop" / "backups"


@dataclass
class Backup:
    path: Path
    page_id: str
    title: str
    page_path: str
    section_id: str
    reason: str
    created: str

    @property
    def id(self) -> str:
        return self.path.stem

    def to_dict(self) -> dict:
        return {"id": self.id, "file": str(self.path), "page_id": self.page_id,
                "title": self.title, "path": self.page_path, "reason": self.reason,
                "created": self.created}


class BackupStore:
    def __init__(self, directory: Optional[os.PathLike] = None):
        self.dir = Path(directory) if directory else default_backup_dir()

    def save(self, client, page_id: str, reason: str) -> Backup:
        """Back up a page (with binary data). Returns the :class:`Backup`."""
        xml = client.page_xml(page_id, include_binary=True)
        root = ET.fromstring(xml)
        title = root.get("name", "")
        page_path, section_id = title, ""
        try:
            page = client.hierarchy().find_page(page_id)
            if page is not None:
                page_path = page.path
                section_id = page.section.id if page.section else ""
        except Exception:
            pass
        now = datetime.now(timezone.utc)
        slug = re.sub(r"[^\w\-]+", "_", title)[:40].strip("_") or "page"
        short = re.sub(r"\W", "", page_id)[-8:]
        self.dir.mkdir(parents=True, exist_ok=True)
        # The clock is coarse on Windows: a sequence suffix keeps names unique and
        # in creation order when several backups land on the same timestamp.
        stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        taken = {p.name.split("_", 1)[0] for p in self.dir.glob(f"{stamp}-*.json")}
        seq = 0
        while f"{stamp}-{seq:02d}" in taken:
            seq += 1
        path = self.dir / f"{stamp}-{seq:02d}_{slug}_{short}.json"
        payload = {
            "version": 1, "page_id": page_id, "title": title, "path": page_path,
            "section_id": section_id, "reason": reason,
            "created": now.isoformat(timespec="seconds"), "xml": xml,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return self._load_meta(path, payload)

    @staticmethod
    def _load_meta(path: Path, data: Optional[Dict[str, Any]] = None) -> Backup:
        data = data or json.loads(path.read_text(encoding="utf-8"))
        return Backup(path, data["page_id"], data.get("title", ""), data.get("path", ""),
                      data.get("section_id", ""), data.get("reason", ""), data.get("created", ""))

    def list(self, page_id: Optional[str] = None) -> List[Backup]:
        """Backups, newest first, optionally only for one page."""
        if not self.dir.is_dir():
            return []
        out = []
        for f in sorted(self.dir.glob("*.json"), reverse=True):
            try:
                b = self._load_meta(f)
            except (OSError, ValueError, KeyError):
                continue
            if page_id is None or b.page_id == page_id:
                out.append(b)
        return out

    def get(self, ref: str) -> Backup:
        """A backup by file path or ID (file name without .json)."""
        p = Path(ref)
        if p.suffix == ".json" and p.is_file():
            return self._load_meta(p)
        candidate = self.dir / f"{ref}.json"
        if candidate.is_file():
            return self._load_meta(candidate)
        raise LookupError(f"No backup {ref!r} in {self.dir}")

    @staticmethod
    def xml(backup: Backup) -> str:
        return json.loads(backup.path.read_text(encoding="utf-8"))["xml"]


def _clean(el: ET.Element) -> None:
    """Strip read-only attributes and data OneNote would regenerate."""
    for attr in list(el.attrib):
        if attr in _READ_ONLY_ATTRS:
            del el.attrib[attr]
    for child in list(el):
        tag = _local(child.tag)
        if tag in ("CallbackID", "OCRData"):
            el.remove(child)
        else:
            _clean(child)


def restore_xml(backup_xml: str, target_page: ET.Element) -> str:
    """Build an UpdatePageContent document that writes the backed-up title and
    content onto ``target_page`` (whose current content must already be removed)."""
    src = ET.fromstring(backup_xml)
    out = ET.Element(f"{_N}Page", {"ID": target_page.get("ID", "")})
    for el in src:
        tag = _local(el.tag)
        if tag in ("TagDef", "QuickStyleDef"):
            out.append(el)
    title = src.find(_N + "Title")
    target_title_oe = target_page.find(f"{_N}Title/{_N}OE")
    if title is not None:
        _clean(title)
        oe = title.find(_N + "OE")
        if oe is not None and target_title_oe is not None and target_title_oe.get("objectID"):
            oe.set("objectID", target_title_oe.get("objectID"))
        out.append(title)
    for el in src:
        if _local(el.tag) in _CONTENT:
            _clean(el)
            out.append(el)
    return ET.tostring(out, encoding="unicode")


class DryRunClient:
    """Wraps a client: reads pass through, writes are recorded instead of applied."""

    def __init__(self, client):
        self._client = client
        self.actions: List[Dict[str, Any]] = []
        self._fake = 0

    def __getattr__(self, name):  # reads: hierarchy, page_xml, binary, search...
        return getattr(self._client, name)

    def _fake_id(self, kind: str) -> str:
        self._fake += 1
        return f"{{dry-run-{kind}-{self._fake}}}"

    def update_page_content(self, xml: str, expected_modified: Optional[str] = None) -> None:
        root = ET.fromstring(xml)
        added = [_local(e.tag) for e in root if _local(e.tag) not in ("TagDef", "QuickStyleDef")]
        self.actions.append({"action": "update_page", "page_id": root.get("ID"),
                             "elements": added, "bytes": len(xml)})

    def delete_page_content(self, page_id: str, object_id: str,
                            expected_modified: Optional[str] = None) -> None:
        self.actions.append({"action": "delete_object", "page_id": page_id,
                             "object_id": object_id})

    def create_new_page(self, section_id: str) -> str:
        new_id = self._fake_id("page")
        self.actions.append({"action": "create_page", "section_id": section_id, "id": new_id})
        return new_id

    def page_xml(self, page_id: str, include_binary: bool = False) -> str:
        if page_id.startswith("{dry-run-"):
            return f'<one:Page xmlns:one="{NS}" ID="{page_id}"/>'
        return self._client.page_xml(page_id, include_binary)

    def open_hierarchy(self, path: str, relative_to_id: str = "", create: int = 0) -> str:
        new_id = self._fake_id("hierarchy")
        self.actions.append({"action": "open_or_create", "path": path,
                             "parent_id": relative_to_id, "id": new_id})
        return new_id

    def delete_hierarchy(self, object_id: str, permanent: bool = False,
                         expected_modified: Optional[str] = None) -> None:
        self.actions.append({"action": "delete", "id": object_id, "permanent": permanent})

    def update_hierarchy(self, xml: str) -> None:
        self.actions.append({"action": "update_hierarchy", "bytes": len(xml)})

    def close_notebook(self, notebook_id: str) -> None:
        self.actions.append({"action": "close_notebook", "id": notebook_id})

    def sync(self, object_id: str) -> None:
        self.actions.append({"action": "sync", "id": object_id})
