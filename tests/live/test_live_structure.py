"""Live: moving pages, subpages, renaming/deleting sections, sync."""

from test_live_write import tiny_png

from onenote_desktop.backup import BackupStore
from onenote_desktop.write import Writer


def sections(client):
    return {s.id: s for s in client.hierarchy().iter_sections(include_recycle_bin=True)}


def test_move_page_keeps_content_and_image(client, notebook, section, read_md, tmp_path):
    w = Writer(client, backups=BackupStore(tmp_path / "b"))
    tiny_png(tmp_path / "dot.png")
    page_id = w.create_page(section[0], "# Mover\n\n- [ ] task\n\n![dot](dot.png)",
                            base_dir=str(tmp_path))
    before = read_md(page_id)
    dest = w.create_section(notebook[0], section[1].split("/")[-1] + "-dest")
    new_id = w.move_page(page_id, dest)
    secs = sections(client)
    assert [p.id for p in secs[dest].pages] == [new_id]
    assert page_id not in [p.id for p in secs[section[0]].pages]
    assert read_md(new_id) == before
    assert "<one:Image" in client.page_xml(new_id)


def test_subpage_and_rename_section(client, writer, section):
    parent = writer.create_page(section[0], "# Parent")
    child = writer.create_page(section[0], "# Child")
    writer.set_page_level(child, 2)
    levels = {p.name: p.level for p in sections(client)[section[0]].pages}
    assert levels == {"Parent": 1, "Child": 2}
    writer.set_page_level(child, 1)
    assert {p.level for p in sections(client)[section[0]].pages} == {1}
    writer.rename(section[0], "Renamed section")
    assert sections(client)[section[0]].name == "Renamed section"
    client.sync(section[0])  # must not raise for a local notebook


def test_delete_section_backs_up_pages(client, notebook, tmp_path):
    w = Writer(client, backups=BackupStore(tmp_path / "b"))
    sec = w.create_section(notebook[0], "doomed-section")
    w.create_page(sec, "# a")
    w.create_page(sec, "# b")
    backups = w.delete_section(sec)
    assert sorted(b.title for b in backups) == ["a", "b"]
    assert sec not in {s.id for s in client.hierarchy().iter_sections()}
