"""Synthetic OneNote XML fixtures (hand-written, not taken from real notebooks)."""

import base64



from onenote_desktop.hierarchy import parse_hierarchy

NS = 'xmlns:one="http://schemas.microsoft.com/office/onenote/2013/onenote"'

HIERARCHY = f"""<?xml version="1.0"?>
<one:Notebooks {NS}>
  <one:Notebook name="Demo" nickname="Demo NB" ID="{{NB1}}" lastModifiedTime="2024-01-01T00:00:00.000Z">
    <one:Section name="Inbox" ID="{{S1}}">
      <one:Page ID="{{P1}}" name="Welcome" dateTime="2024-01-01T00:00:00.000Z" lastModifiedTime="2024-01-02T00:00:00.000Z" pageLevel="1"/>
      <one:Page ID="{{P2}}" name="Welcome" dateTime="2024-01-01T00:00:00.000Z" lastModifiedTime="2024-01-02T00:00:00.000Z" pageLevel="2"/>
    </one:Section>
    <one:SectionGroup name="Projects" ID="{{G1}}">
      <one:Section name="Alpha" ID="{{S2}}">
        <one:Page ID="{{P3}}" name="Plan: v1?" dateTime="2024-01-01T00:00:00.000Z" lastModifiedTime="2024-01-03T00:00:00.000Z"/>
      </one:Section>
      <one:SectionGroup name="Archive" ID="{{G2}}">
        <one:Section name="Old" ID="{{S3}}">
          <one:Page ID="{{P4}}" name="Notes" lastModifiedTime="2023-01-01T00:00:00.000Z"/>
        </one:Section>
      </one:SectionGroup>
    </one:SectionGroup>
    <one:SectionGroup name="OneNote_RecycleBin" ID="{{RB}}" isRecycleBin="true">
      <one:Section name="Deleted Pages" ID="{{S9}}" isInRecycleBin="true" isDeletedPages="true">
        <one:Page ID="{{P9}}" name="Gone" isInRecycleBin="true"/>
      </one:Section>
    </one:SectionGroup>
  </one:Notebook>
  <one:UnfiledNotes ID="{{U1}}"/>
</one:Notebooks>"""

PAGE = f"""<?xml version="1.0"?>
<one:Page {NS} ID="{{P1}}" name="Welcome" dateTime="2024-01-01T00:00:00.000Z" lastModifiedTime="2024-01-02T00:00:00.000Z">
  <one:TagDef index="0" type="0" symbol="3" name="To Do"/>
  <one:TagDef index="1" type="1" symbol="13" name="Important"/>
  <one:QuickStyleDef index="0" name="PageTitle"/>
  <one:QuickStyleDef index="1" name="p"/>
  <one:QuickStyleDef index="2" name="h1"/>
  <one:QuickStyleDef index="3" name="h2"/>
  <one:QuickStyleDef index="4" name="code"/>
  <one:Title><one:OE quickStyleIndex="0"><one:T><![CDATA[Welcome <span style='font-weight:bold'>page</span>]]></one:T></one:OE></one:Title>
  <one:Outline>
    <one:Position x="36" y="200"/>
    <one:OEChildren>
      <one:OE quickStyleIndex="1"><one:T><![CDATA[Second outline, lower on the page.]]></one:T></one:OE>
    </one:OEChildren>
  </one:Outline>
  <one:Outline>
    <one:Position x="36" y="80"/>
    <one:OEChildren>
      <one:OE quickStyleIndex="2"><one:T><![CDATA[Overview]]></one:T></one:OE>
      <one:OE quickStyleIndex="1"><one:T><![CDATA[Plain with <span
style='font-weight:bold'>bold </span>and <span style='font-style:italic'>italic</span>, a <a
href="https://example.com/a b">link</a> &amp; <span style='font-family:Consolas'>code()</span>.]]></one:T></one:OE>
      <one:OE quickStyleIndex="1"><one:List><one:Bullet bullet="2"/></one:List><one:T><![CDATA[First bullet]]></one:T>
        <one:OEChildren>
          <one:OE quickStyleIndex="1"><one:List><one:Number numberSequence="0" numberFormat="##." text="1."/></one:List><one:T><![CDATA[Nested number]]></one:T></one:OE>
          <one:OE quickStyleIndex="1"><one:List><one:Number numberSequence="0" numberFormat="##." text="2."/></one:List><one:T><![CDATA[Second number]]></one:T></one:OE>
        </one:OEChildren>
      </one:OE>
      <one:OE quickStyleIndex="1"><one:List><one:Bullet bullet="2"/></one:List><one:T><![CDATA[Second bullet]]></one:T></one:OE>
      <one:OE quickStyleIndex="1"><one:Tag index="0" completed="true"/><one:T><![CDATA[Done task]]></one:T></one:OE>
      <one:OE quickStyleIndex="1"><one:Tag index="0" completed="false"/><one:T><![CDATA[Open task]]></one:T></one:OE>
      <one:OE quickStyleIndex="1"><one:Tag index="1"/><one:T><![CDATA[Flagged line]]></one:T></one:OE>
      <one:OE quickStyleIndex="4"><one:T><![CDATA[x = 1]]></one:T></one:OE>
      <one:OE quickStyleIndex="4"><one:T><![CDATA[print(x)]]></one:T></one:OE>
      <one:OE quickStyleIndex="1">
        <one:Table bordersVisible="true">
          <one:Columns><one:Column index="0"/><one:Column index="1"/></one:Columns>
          <one:Row>
            <one:Cell><one:OEChildren><one:OE><one:T><![CDATA[Name]]></one:T></one:OE></one:OEChildren></one:Cell>
            <one:Cell><one:OEChildren><one:OE><one:T><![CDATA[Value]]></one:T></one:OE></one:OEChildren></one:Cell>
          </one:Row>
          <one:Row>
            <one:Cell><one:OEChildren><one:OE><one:T><![CDATA[a|b]]></one:T></one:OE></one:OEChildren></one:Cell>
            <one:Cell><one:OEChildren><one:OE><one:T><![CDATA[line1]]></one:T></one:OE><one:OE><one:T><![CDATA[line2]]></one:T></one:OE></one:OEChildren></one:Cell>
          </one:Row>
        </one:Table>
      </one:OE>
      <one:OE quickStyleIndex="1">
        <one:Image alt="A diagram" format="png">
          <one:CallbackID callbackID="{{IMG1}}"/>
          <one:OCRData lang="en-US"><one:OCRText><![CDATA[Text in image]]></one:OCRText></one:OCRData>
        </one:Image>
      </one:OE>
      <one:OE quickStyleIndex="1"><one:T><![CDATA[Footer: reviewed]]></one:T></one:OE>
    </one:OEChildren>
  </one:Outline>
</one:Page>"""

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


class FakeClient:
    """In-memory stand-in for OneNoteClient."""

    def __init__(self, pages=None):
        simple = (f'<one:Page {NS} ID="{{ID}}" name="{{NAME}}"><one:Title><one:OE>'
                  f'<one:T><![CDATA[{{NAME}}]]></one:T></one:OE></one:Title><one:Outline>'
                  f'<one:OEChildren><one:OE><one:T><![CDATA[Body of {{NAME}}]]></one:T>'
                  f'</one:OE></one:OEChildren></one:Outline></one:Page>')
        self.h = parse_hierarchy(HIERARCHY)
        self.pages = {}
        for p in self.h.iter_pages(include_recycle_bin=True):
            self.pages[p.id] = simple.replace("{ID}", p.id).replace("{NAME}", p.name)
        self.pages["{P1}"] = PAGE
        if pages:
            self.pages.update(pages)
        self.calls = []

    def hierarchy(self):
        return self.h

    def page_xml(self, page_id, include_binary=False):
        self.calls.append(page_id)
        return self.pages[page_id]

    def binary(self, page_id, callback_id):
        return PNG_BYTES

    def hyperlink(self, page_id, web=False):
        return link_for(page_id)


def link_for(page_id):
    """A fake onenote: link whose page-id GUID is derived from the page ID."""
    import uuid

    guid = uuid.uuid5(uuid.NAMESPACE_URL, page_id)
    return f"onenote:C:/nb/Sec.one#T&section-id={{00000000-0000-0000-0000-000000000000}}&page-id={{{guid}}}&end"


