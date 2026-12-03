"""Import Markdown files as OneNote pages (the inverse of ``export``)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from .write import Writer, _split_title

_FM_LINE = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")


def parse_front_matter(text: str) -> Tuple[Dict[str, str], str]:
    """Split simple YAML front matter (``key: value`` lines, values optionally
    JSON/YAML-quoted) from the body. Unknown syntax is left in the body."""
    if not text.startswith("---"):
        return {}, text
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return {}, text
    meta: Dict[str, str] = {}
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() in ("---", "..."):
            return meta, "\n".join(lines[i + 1:]).lstrip("\n")
        m = _FM_LINE.match(line)
        if not m:
            continue
        key, raw = m.group(1), m.group(2).strip()
        if raw.startswith('"'):
            try:
                meta[key] = json.loads(raw)
                continue
            except ValueError:
                pass
        if len(raw) >= 2 and raw[0] == raw[-1] == "'":
            raw = raw[1:-1].replace("''", "'")
        meta[key] = raw
    return {}, text  # no closing fence: not front matter


@dataclass
class ImportedFile:
    file: str
    action: str  # created | updated | skipped | failed
    page_id: str = ""
    title: str = ""
    error: str = ""

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v}


@dataclass
class ImportResult:
    files: List[ImportedFile] = field(default_factory=list)

    def count(self, action: str) -> int:
        return sum(1 for f in self.files if f.action == action)


def collect_files(paths: Iterable[str], recursive: bool = False) -> List[Path]:
    out: List[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            pattern = "**/*.md" if recursive else "*.md"
            out.extend(sorted(f for f in p.glob(pattern) if f.is_file()))
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(raw)
    return out


def import_files(
    writer: Writer,
    files: Iterable[Path],
    section_id: str,
    *,
    update: bool = False,
    existing_ids: Optional[set] = None,
    progress: Optional[Callable[[ImportedFile], None]] = None,
) -> ImportResult:
    """Create one page per Markdown file in ``section_id``. With ``update``, a
    file whose front matter ``onenote_id`` names an existing page replaces that
    page instead (it is backed up first)."""
    result = ImportResult()
    for path in files:
        try:
            text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
            meta, body = parse_front_matter(text)
            heading, rest = _split_title(body)
            title = meta.get("title") or heading or path.stem
            if heading is not None and heading.strip() == title.strip():
                body = rest  # don't repeat the title as a heading
            target = meta.get("onenote_id")
            base = str(path.parent)
            if update and target and (existing_ids is None or target in existing_ids):
                writer.replace(target, body, title, base_dir=base)
                item = ImportedFile(str(path), "updated", target, title)
            else:
                page_id = writer.create_page(section_id, body, title, base_dir=base)
                item = ImportedFile(str(path), "created", page_id, title)
        except Exception as exc:  # keep going; report per file
            item = ImportedFile(str(path), "failed", error=str(exc))
        result.files.append(item)
        if progress:
            progress(item)
    return result
