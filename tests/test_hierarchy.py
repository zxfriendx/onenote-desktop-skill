from onenote_test_data import HIERARCHY

from onenote_desktop import parse_hierarchy


def test_nested_groups_and_paths():
    h = parse_hierarchy(HIERARCHY)
    paths = [s.path for s in h.iter_sections()]
    assert paths == ["Demo/Inbox", "Demo/Projects/Alpha", "Demo/Projects/Archive/Old"]


def test_recycle_bin_excluded_by_default():
    h = parse_hierarchy(HIERARCHY)
    assert "{P9}" not in [p.id for p in h.iter_pages()]
    assert "{P9}" in [p.id for p in h.iter_pages(include_recycle_bin=True)]


def test_find_sections_globs():
    h = parse_hierarchy(HIERARCHY)
    names = lambda pats: [s.name for s in h.find_sections(pats)]  # noqa: E731
    assert names(["demo"]) == ["Inbox", "Alpha", "Old"]
    assert names(["Demo/Projects"]) == ["Alpha", "Old"]
    assert names(["*/alpha"]) == ["Alpha"]
    assert names(["Demo/Inbox", "*/Old"]) == ["Inbox", "Old"]
    assert names(["Nope"]) == []


def test_page_attributes():
    h = parse_hierarchy(HIERARCHY)
    sub = h.find_page("{P2}")
    assert sub.level == 2
    assert sub.path == "Demo/Inbox/Welcome"
    assert h.notebook("demo nb").name == "Demo"
