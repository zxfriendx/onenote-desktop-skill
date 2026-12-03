"""Live: core write operations round-trip through the real OneNote."""

import base64
import struct
import zlib

import pytest

RICH = r"""# Round trip

Intro with **bold**, *italic*, ~~gone~~, `code()` and a [link](https://example.com/?a=1&b=2).

## Section A

- First bullet
  - nested bullet
    1. deep number
- Second **bold** bullet

1. one
2. two

- [ ] open task
- [x] done task

```
def f(x):
    return x < 2
```

| Name | Value |
| --- | --- |
| a \| b | 2 |
"""


def tiny_png(path):
    """Write a valid 2x2 PNG (no external files needed)."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * 2 for _ in range(2))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.write_bytes(png)
    return path


def test_create_page_roundtrip(writer, section, read_md):
    page_id = writer.create_page(section[0], RICH)
    assert read_md(page_id) == RICH


def test_append_keeps_existing_content(writer, client, section, read_md):
    page_id = writer.create_page(section[0], "# P\n\nfirst")
    before = client.page_xml(page_id)
    writer.append(page_id, "## Later\n\n- added")
    assert read_md(page_id) == "# P\n\nfirst\n\n## Later\n\n- added\n"
    import re
    old_ids = set(re.findall(r'objectID="([^"]+)"', before))
    new_ids = set(re.findall(r'objectID="([^"]+)"', client.page_xml(page_id)))
    assert old_ids <= new_ids  # nothing existing was recreated


def test_replace_and_rename(writer, section, read_md):
    page_id = writer.create_page(section[0], "# Old\n\nold body")
    writer.replace(page_id, "# New\n\n- [ ] only this")
    assert read_md(page_id) == "# New\n\n- [ ] only this\n"
    writer.set_title(page_id, "Renamed")
    assert read_md(page_id).startswith("# Renamed\n")


def test_image_is_embedded(writer, client, section, tmp_path):
    tiny_png(tmp_path / "dot.png")
    page_id = writer.create_page(section[0], "# Img\n\n![a dot](dot.png)", base_dir=str(tmp_path))
    xml = client.page_xml(page_id)
    assert "<one:Image" in xml and 'alt="a dot"' in xml


def test_delete_page_goes_to_recycle_bin(writer, client, section):
    page_id = writer.create_page(section[0], "# Doomed")
    writer.delete_page(page_id)
    h = client.hierarchy()
    assert page_id not in {p.id for p in h.iter_pages()}
