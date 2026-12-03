"""Live: targeted edits change only what they match."""

import re

import pytest

from test_live_write import tiny_png

from onenote_desktop.edit import EditError

PAGE = """# Edits

## Plan

intro line

- [ ] write tests
- [ ] ship it

![dot](dot.png)

## Notes

old wording here
"""


@pytest.fixture
def page(writer, section, tmp_path):
    tiny_png(tmp_path / "dot.png")
    return writer.create_page(section[0], PAGE, base_dir=str(tmp_path))


def ids(xml):
    return set(re.findall(r'objectID="([^"]+)"', xml))


def test_check_and_uncheck(writer, client, page, read_md):
    before = ids(client.page_xml(page))
    assert writer.check(page, "write tests") == ["write tests"]
    md = read_md(page)
    assert "- [x] write tests\n- [ ] ship it" in md
    assert before <= ids(client.page_xml(page))  # nothing recreated
    assert "<one:Image" in client.page_xml(page)
    writer.check(page, "write", completed=False)
    assert "- [ ] write tests" in read_md(page)


def test_edit_and_delete_paragraph(writer, page, read_md):
    writer.edit_paragraph(page, "old wording", "new **wording**")
    assert "new **wording**" in read_md(page) and "old wording" not in read_md(page)
    writer.edit_paragraph(page, "ship it", "ship it on Friday")  # keeps the to-do tag
    assert "- [ ] ship it on Friday" in read_md(page)
    writer.edit_paragraph(page, "intro line", delete=True)
    assert "intro line" not in read_md(page)


def test_insert_under_heading_and_after(writer, page, read_md, client):
    writer.insert(page, "- [ ] new task", after_heading="Plan")
    md = read_md(page)
    # goes at the end of the Plan section, i.e. before "## Notes"
    assert md.index("- [ ] new task") < md.index("## Notes")
    assert md.index("- [ ] new task") > md.index("ship it")
    writer.insert(page, "### Sub\n\ninserted after", after="old wording")
    assert read_md(page).rstrip().endswith("old wording here\n\n### Sub\n\ninserted after")
    assert "<one:Image" in client.page_xml(page)


def test_ambiguous_and_missing_matches(writer, page):
    with pytest.raises(EditError, match="2 to-dos match"):
        writer.check(page, "t")  # both tasks contain "t"
    with pytest.raises(EditError, match="No to-do"):
        writer.check(page, "intro line")
    assert len(writer.check(page, "t", all_matches=True)) == 2
