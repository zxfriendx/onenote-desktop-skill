import re
import xml.etree.ElementTree as ET

import pytest

from onenote_desktop import convert_page, inline_to_html, markdown_to_oes
from onenote_desktop.hierarchy import parse_hierarchy
from onenote_desktop.write import Writer

NSD = 'xmlns:one="http://schemas.microsoft.com/office/onenote/2013/onenote"'


def roundtrip(md: str) -> str:
    """Markdown -> OneNote XML -> Markdown, without OneNote."""
    defs, oes = markdown_to_oes(md)
    xml = (f'<one:Page {NSD} ID="p" name="t">{defs}<one:Outline><one:OEChildren>{oes}'
           f'</one:OEChildren></one:Outline></one:Page>')
    ET.fromstring(xml)  # well-formed
    return convert_page(xml, include_title=False).markdown


def test_inline_to_html():
    assert inline_to_html("**b** *i* ~~s~~ `x<y`") == (
        "<span style='font-weight:bold'>b</span> <span style='font-style:italic'>i</span> "
        "<span style='text-decoration:line-through'>s</span> "
        "<span style='font-family:Consolas'>x&lt;y</span>")
    assert inline_to_html("[a *b*](https://e.com/?q=1&r=2) & <tag>") == (
        '<a href="https://e.com/?q=1&amp;r=2">a <span style=\'font-style:italic\'>b</span></a>'
        " &amp; &lt;tag&gt;")
    assert inline_to_html(r"not \*italic\* snake_case_name") == "not *italic* snake_case_name"


ROUNDTRIP_MD = """## Heading

Paragraph with **bold**, *italic*, ~~strike~~, `code` and [a link](https://example.com).

- one
  - nested
    1. deep
- two

1. first
2. second

- [ ] open
- [x] done

```
def f():
    return 1
```

| A | B |
| --- | --- |
| 1 | x\\|y |
"""


def test_markdown_roundtrip():
    assert roundtrip(ROUNDTRIP_MD) == ROUNDTRIP_MD


def test_hard_breaks_become_paragraphs_and_lines_join():
    assert roundtrip("a\nb  \nc") == "a b\n\nc\n"


def test_styles_are_declared_in_every_update():
    page = ET.fromstring(
        f'<one:Page {NSD} ID="p"><one:TagDef index="4" type="0" symbol="3" name="To Do" '
        f'fontColor="automatic" highlightColor="none"/>'
        f'<one:QuickStyleDef index="7" name="h1" font="Custom" fontSize="18.0"/></one:Page>')
    from onenote_desktop.write import _Styles
    defs, oes = markdown_to_oes("## H\n\n- [ ] t", _Styles(page))
    # existing definitions are copied (keeping the page's look) with fresh indexes
    assert '<one:TagDef index="0"' in defs and 'name="To Do"' in defs
    assert re.search(r'<one:QuickStyleDef index="0" name="h1" font="Custom"', defs)
    assert defs.index("TagDef") < defs.index("QuickStyleDef")  # schema order
    assert 'quickStyleIndex="0"' in oes and '<one:Tag index="0" completed="false"/>' in oes


class FakeWriteClient:
    def __init__(self):
        self.updates, self.deleted = [], []
        self.page = (f'<one:Page {NSD} ID="P"><one:QuickStyleDef index="0" name="PageTitle"/>'
                     f'<one:Title><one:OE objectID="T1"><one:T><![CDATA[Old]]></one:T></one:OE></one:Title>'
                     f'<one:Outline objectID="O1"><one:Position x="40" y="100"/><one:Size width="300" height="50"/>'
                     f'<one:OEChildren><one:OE><one:T><![CDATA[x]]></one:T></one:OE></one:OEChildren></one:Outline>'
                     f'</one:Page>')

    def page_xml(self, page_id, include_binary=False):
        return self.page

    def update_page_content(self, xml, expected_modified=None):
        ET.fromstring(xml)
        self.updates.append(xml)

    def delete_page_content(self, page_id, object_id, expected_modified=None):
        self.deleted.append(object_id)

    def create_new_page(self, section_id):
        return "P"


def test_writer_append_positions_below_existing_content():
    c = FakeWriteClient()
    Writer(c).append("P", "new text")
    (xml,) = c.updates
    assert 'objectID="O1"' not in xml  # existing outline untouched
    assert '<one:Position x="40.0" y="164.0" z="0"/>' in xml


def test_writer_replace_and_create():
    c = FakeWriteClient()
    Writer(c).replace("P", "# New title\n\nbody")
    assert c.deleted == ["O1"]
    assert '<one:OE objectID="T1"><one:T><![CDATA[New title]]>' in c.updates[0]

    c = FakeWriteClient()
    assert Writer(c).create_page("S", "---\ntitle: x\n---\n# T\n\ntext") == "P"
    assert "CDATA[T]" in c.updates[0] and "CDATA[text]" in c.updates[0]
    assert "title: x" not in c.updates[0]


def test_resolve_by_path():
    from onenote_test_data import HIERARCHY

    h = parse_hierarchy(HIERARCHY)
    assert h.resolve_section("demo/projects/alpha").id == "{S2}"
    assert h.resolve_page("Demo/Projects/Alpha/Plan: v1?").id == "{P3}"
    assert h.resolve_container("Demo/Projects").id == "{G1}"
    with pytest.raises(LookupError, match="2 pages"):
        h.resolve_page("Demo/Inbox/Welcome")
    with pytest.raises(LookupError):
        h.resolve_section("Nope")
