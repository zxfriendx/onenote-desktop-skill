"""Live: export a section, import it into another, and compare."""

from test_live_write import RICH, tiny_png

from onenote_desktop import Exporter, Extractor
from onenote_desktop.importer import collect_files, import_files
from onenote_desktop.write import Writer


def test_export_then_import_roundtrip(client, notebook, section, writer, read_md, tmp_path):
    tiny_png(tmp_path / "dot.png")
    writer.create_page(section[0], RICH)
    writer.create_page(section[0], "# With image\n\ntext\n\n![a dot](dot.png)", base_dir=str(tmp_path))

    out = tmp_path / "export"
    Exporter(Extractor(client), out, images=True).export([section[1]])
    files = collect_files([str(out)], recursive=True)
    assert len(files) == 2

    target = writer.create_section(notebook[0], section[1].split("/")[-1] + "-imported")
    res = import_files(Writer(client, backups=False), files, target)
    assert res.count("created") == 2, [f.to_dict() for f in res.files]

    h = client.hierarchy()
    src = {p.name: read_md(p.id) for p in h.find_page_section(section[0]).pages} \
        if hasattr(h, "find_page_section") else {
            p.name: read_md(p.id) for s in h.iter_sections() if s.id == section[0] for p in s.pages}
    dst = {p.name: read_md(p.id) for s in h.iter_sections() if s.id == target for p in s.pages}
    assert dst == src
    assert "<one:Image" in client.page_xml(next(
        p.id for s in h.iter_sections() if s.id == target for p in s.pages if p.name == "With image"))
