import json

from onenote_test_data import FakeClient

from onenote_desktop import Exporter, Extractor, filters


def test_export_tree_and_incremental(tmp_path, fake_client):
    ex = Extractor(fake_client)
    res = Exporter(ex, tmp_path, images=True).export()
    files = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    assert "Demo/Inbox/Welcome.md" in files
    assert any(f.startswith("Demo/Inbox/Welcome (") for f in files)  # same-title subpage
    assert "Demo/Projects/Alpha/Plan_ v1_.md" in files
    assert "Demo/Projects/Archive/Old/Notes.md" in files
    assert "Demo/Inbox/Welcome.assets/image-1.png" in files
    assert len(res.written) == 4 and not res.failed

    text = (tmp_path / "Demo/Inbox/Welcome.md").read_text(encoding="utf-8")
    assert text.startswith('---\ntitle: "Welcome page"\nonenote_id: "{P1}"')
    assert "![A diagram](Welcome.assets/image-1.png)" in text

    # Second run: nothing changed, nothing re-fetched.
    fake_client.calls.clear()
    res2 = Exporter(Extractor(fake_client), tmp_path, images=True).export()
    assert fake_client.calls == [] and len(res2.unchanged) == 4


def test_rename_removes_old_file(tmp_path):
    client = FakeClient()
    Exporter(Extractor(client), tmp_path).export(["*/Alpha"])
    page = client.h.find_page("{P3}")
    page.name, page.modified = "Renamed", "2024-02-01T00:00:00.000Z"
    Exporter(Extractor(client), tmp_path).export(["*/Alpha"])
    assert not (tmp_path / "Demo/Projects/Alpha/Plan_ v1_.md").exists()
    assert (tmp_path / "Demo/Projects/Alpha/Renamed.md").exists()


def test_filters_and_prune(tmp_path, fake_client):
    ex = Extractor(fake_client, filters=[
        filters.strip_trailing_lines(r"^Second outline", r"^Footer:"),
        filters.skip_titles(r"^Notes$"),
    ])
    res = Exporter(ex, tmp_path).export()
    assert "Demo/Projects/Archive/Old/Notes.md" in res.skipped
    body = (tmp_path / "Demo/Inbox/Welcome.md").read_text(encoding="utf-8")
    assert body.rstrip().endswith("*[image: A diagram]*")

    res = Exporter(Extractor(fake_client), tmp_path).export(["Demo/Inbox"], prune=True)
    assert "Demo/Projects/Alpha/Plan_ v1_.md" in res.removed
    assert not (tmp_path / "Demo/Projects/Alpha/Plan_ v1_.md").exists()


def test_json_format(tmp_path, fake_client):
    Exporter(Extractor(fake_client), tmp_path, fmt="json").export(["*/Alpha"])
    data = json.loads((tmp_path / "Demo/Projects/Alpha/Plan_ v1_.json").read_text(encoding="utf-8"))
    assert data["id"] == "{P3}" and data["section_path"] == "Demo/Projects/Alpha"
    assert len(data["content_hash"]) == 64


def test_links_between_exported_pages_become_relative(tmp_path):
    from onenote_test_data import NS, link_for

    client = FakeClient()
    client.pages["{P3}"] = (
        f'<one:Page {NS} ID="{{P3}}" name="Plan"><one:Outline><one:OEChildren>'
        f'<one:OE><one:T><![CDATA[see <a href="{link_for("{P4}")}">old notes</a> and '
        f'<a href="{link_for("{ELSEWHERE}")}">elsewhere</a>]]></one:T></one:OE>'
        f'</one:OEChildren></one:Outline></one:Page>')
    Exporter(Extractor(client), tmp_path).export(["Demo/Projects"])
    md = (tmp_path / "Demo/Projects/Alpha/Plan_ v1_.md").read_text(encoding="utf-8")
    assert "[old notes](../Archive/Old/Notes.md)" in md
    assert "[elsewhere](onenote:" in md  # not exported: link kept

    out2 = tmp_path / "keep"
    Exporter(Extractor(client), out2, rewrite_links=False).export(["Demo/Projects"])
    assert "[old notes](onenote:" in (out2 / "Demo/Projects/Alpha/Plan_ v1_.md").read_text(encoding="utf-8")
