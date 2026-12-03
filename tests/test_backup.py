import xml.etree.ElementTree as ET

from onenote_desktop.backup import BackupStore, DryRunClient, restore_xml

NSD = 'xmlns:one="http://schemas.microsoft.com/office/onenote/2013/onenote"'
BACKED_UP = (
    f'<one:Page {NSD} ID="OLD" name="T">'
    f'<one:TagDef index="0" type="0" symbol="3" name="To Do"/>'
    f'<one:QuickStyleDef index="0" name="PageTitle"/>'
    f'<one:PageSettings/>'
    f'<one:Title><one:OE objectID="oldT" author="Someone" quickStyleIndex="0"><one:T><![CDATA[T]]></one:T></one:OE></one:Title>'
    f'<one:Outline objectID="o1" lastModifiedTime="x"><one:OEChildren><one:OE objectID="e1" creationTime="y">'
    f'<one:T><![CDATA[body]]></one:T></one:OE></one:OEChildren></one:Outline>'
    f'<one:Image objectID="i1"><one:CallbackID callbackID="cb"/><one:Data>AAAA</one:Data>'
    f'<one:OCRData><one:OCRText><![CDATA[x]]></one:OCRText></one:OCRData></one:Image>'
    f'</one:Page>'
)


def test_restore_xml_strips_read_only_and_targets_new_page():
    target = ET.fromstring(f'<one:Page {NSD} ID="NEW"><one:Title><one:OE objectID="newT"/></one:Title></one:Page>')
    out = restore_xml(BACKED_UP, target)
    assert 'ID="NEW"' in out
    assert 'objectID="newT"' in out  # title updated in place
    for gone in ('objectID="o1"', 'objectID="e1"', "author=", "lastModifiedTime", "creationTime",
                 "CallbackID", "OCRData", "PageSettings"):
        assert gone not in out
    assert "<one:Data>AAAA</one:Data>" in out and "TagDef" in out


class _Client:
    def page_xml(self, page_id, include_binary=False):
        assert include_binary
        return BACKED_UP

    def hierarchy(self):
        raise RuntimeError("offline")


def test_store_save_list_get(tmp_path):
    store = BackupStore(tmp_path)
    b1 = store.save(_Client(), "OLD", "replace")
    b2 = store.save(_Client(), "OLD", "delete")
    assert [b.reason for b in store.list("OLD")] == ["delete", "replace"]
    assert store.list("OTHER") == []
    assert store.get(b1.id).reason == "replace"
    assert store.get(str(b2.path)).reason == "delete"
    assert store.xml(b1) == BACKED_UP


def test_rapid_backups_never_collide(tmp_path, monkeypatch):
    import onenote_desktop.backup as mod
    from datetime import datetime, timezone

    frozen = datetime(2026, 1, 1, tzinfo=timezone.utc)

    class _DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen

    monkeypatch.setattr(mod, "datetime", _DT)
    store = BackupStore(tmp_path)
    for reason in ("a", "b", "c"):
        store.save(_Client(), "OLD", reason)
    assert [b.reason for b in store.list()] == ["c", "b", "a"]


def test_dry_run_client_records_writes():
    dry = DryRunClient(_Client())
    new = dry.create_new_page("S")
    dry.update_page_content(f'<one:Page {NSD} ID="{new}"><one:Outline/></one:Page>')
    dry.delete_hierarchy("P")
    assert [a["action"] for a in dry.actions] == ["create_page", "update_page", "delete"]
    assert dry.page_xml(new).startswith("<one:Page")  # fake pages are readable


def test_ole_date_and_conflict_mapping():
    from onenote_desktop.client import ConflictError, _com_error, ole_date

    assert ole_date(None) == 0.0
    assert ole_date("1899-12-31T00:00:00.000Z") == 1.0
    assert abs(ole_date("2026-12-03T12:00:00.000Z") - 46359.5) < 1e-9

    class E(Exception):
        hresult = -2147213296  # 0x80042010

    assert isinstance(_com_error("UpdatePageContent", E()), ConflictError)
