import xml.etree.ElementTree as ET

import pytest

from onenote_desktop.edit import EditError, PageEditor, parse_oes
from onenote_desktop.write import Writer

NS = "http://schemas.microsoft.com/office/onenote/2013/onenote"
N = "{%s}" % NS
PAGE = f"""<one:Page xmlns:one="{NS}" ID="P" lastModifiedTime="2026-01-01T00:00:00.000Z">
<one:TagDef index="3" type="0" symbol="3" name="To Do"/>
<one:QuickStyleDef index="0" name="p"/><one:QuickStyleDef index="1" name="h1"/>
<one:Outline objectID="O1"><one:OEChildren>
  <one:OE objectID="a" quickStyleIndex="1"><one:T><![CDATA[Plan]]></one:T></one:OE>
  <one:OE objectID="b"><one:Tag index="3" completed="false"/><one:T><![CDATA[write <span style='font-weight:bold'>tests</span>]]></one:T></one:OE>
  <one:OE objectID="c"><one:Tag index="3" completed="false"/><one:T><![CDATA[write tests later]]></one:T></one:OE>
  <one:OE objectID="d" quickStyleIndex="1"><one:T><![CDATA[Notes]]></one:T></one:OE>
  <one:OE objectID="e"><one:T><![CDATA[note text]]></one:T></one:OE>
</one:OEChildren></one:Outline>
<one:Outline objectID="O2"><one:OEChildren><one:OE objectID="f"><one:T><![CDATA[other outline]]></one:T></one:OE></one:OEChildren></one:Outline>
</one:Page>"""


def test_paragraph_inspection_and_find():
    ed = PageEditor(PAGE)
    paras = ed.paragraphs()
    assert [p.text for p in paras][:3] == ["Plan", "write tests", "write tests later"]
    assert paras[0].heading_level == 1 and paras[1].todo is False
    # exact match wins over partial matches
    assert [p.oe.get("objectID") for p in ed.find("write tests", todo=True)] == ["b"]
    with pytest.raises(EditError, match="2 to-dos"):
        ed.find("write", todo=True)
    assert len(ed.find("write", todo=True, all_matches=True)) == 2
    assert ed.find("^note ", regex=True)[0].oe.get("objectID") == "e"
    with pytest.raises(EditError, match="No heading"):
        ed.find("note text", heading=True)


def test_only_touched_outlines_are_sent_with_definitions():
    ed = PageEditor(PAGE)
    ed.set_todo(ed.find("write tests", todo=True)[0], True)
    xml = ed.update_xml()
    root = ET.fromstring(xml)
    assert [o.get("objectID") for o in root.findall(N + "Outline")] == ["O1"]
    tags = [e.tag.split("}")[1] for e in root]
    assert tags.index("TagDef") < tags.index("QuickStyleDef") < tags.index("Outline")
    assert 'objectID="b"' in xml and 'completed="true"' in xml


def test_insert_after_heading_goes_to_end_of_section():
    ed = PageEditor(PAGE)
    ed.insert_after(ed.find("Plan", heading=True)[0],
                    parse_oes(f'<one:OE><one:T><![CDATA[NEW]]></one:T></one:OE>'),
                    whole_section=True)
    order = [p.text for p in ed.paragraphs()]
    assert order.index("NEW") == order.index("Notes") - 1


class _Client:
    def __init__(self):
        self.sent = []

    def page_xml(self, page_id, include_binary=False):
        return PAGE

    def update_page_content(self, xml, expected_modified=None):
        self.sent.append(xml)

    def hierarchy(self):
        raise RuntimeError("offline")


def test_writer_insert_extends_styles_without_index_clashes():
    c = _Client()
    Writer(c, backups=False).insert("P", "### Sub\n\n- [ ] task", after_heading="Notes")
    root = ET.fromstring(c.sent[0])
    qs = {q.get("name"): q.get("index") for q in root.findall(N + "QuickStyleDef")}
    assert qs["p"] == "0" and qs["h1"] == "1" and qs["h2"] == "2"  # new style appended
    assert [t.get("index") for t in root.findall(N + "TagDef")] == ["3"]  # existing to-do reused
    assert '<one:Tag index="3" completed="false"' in c.sent[0]


def test_writer_edit_keeps_tag_and_list():
    c = _Client()
    Writer(c, backups=False).edit_paragraph("P", "later", "write **docs**")
    oe = [o for o in ET.fromstring(c.sent[0]).iter(N + "OE") if o.get("objectID") == "c"][0]
    assert [x.tag.split("}")[1] for x in oe] == ["Tag", "T"]
    assert "font-weight:bold" in oe.find(N + "T").text
