from onenote_desktop.importer import collect_files, import_files, parse_front_matter


def test_parse_front_matter():
    meta, body = parse_front_matter('---\ntitle: "A: \\"q\\""\nonenote_id: "{X}"\nlevel: 2\n'
                                    "tag: 'it''s'\n---\n\n# A\nbody")
    assert meta == {"title": 'A: "q"', "onenote_id": "{X}", "level": "2", "tag": "it's"}
    assert body == "# A\nbody"
    assert parse_front_matter("no fm") == ({}, "no fm")
    assert parse_front_matter("---\nunclosed: 1\n") == ({}, "---\nunclosed: 1\n")


class _Writer:
    def __init__(self):
        self.calls = []

    def create_page(self, section_id, md, title, base_dir="."):
        self.calls.append(("create", title, md))
        return "{NEW}"

    def replace(self, page_id, md, title, base_dir="."):
        self.calls.append(("replace", page_id, title, md))


def test_import_titles_update_and_failures(tmp_path):
    (tmp_path / "a.md").write_text('---\ntitle: "Alpha"\nonenote_id: "{OLD}"\n---\n\n# Alpha\n\nbody a',
                                   encoding="utf-8")
    (tmp_path / "b.md").write_text("# Heading B\n\nbody b", encoding="utf-8")
    (tmp_path / "c.md").write_text("just text", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "d.md").write_bytes(b"\xff\xfe bad utf8")
    w = _Writer()
    files = collect_files([str(tmp_path)])
    assert [f.name for f in files] == ["a.md", "b.md", "c.md"]
    res = import_files(w, files, "{S}", update=True, existing_ids={"{OLD}"})
    assert w.calls == [("replace", "{OLD}", "Alpha", "body a"),
                       ("create", "Heading B", "body b"),
                       ("create", "c", "just text")]
    assert [f.action for f in res.files] == ["updated", "created", "created"]
    # without --update (or if the page is gone) it creates
    w2 = _Writer()
    import_files(w2, files[:1], "{S}", update=True, existing_ids=set())
    assert w2.calls[0][0] == "create"
    bad = import_files(_Writer(), collect_files([str(tmp_path)], recursive=True)[-1:], "{S}")
    assert bad.files[0].action == "failed"
