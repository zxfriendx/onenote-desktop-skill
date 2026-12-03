"""Live: a write based on a stale read is refused instead of clobbering edits."""

import pytest

from onenote_desktop.client import ConflictError


def version(client, page_id):
    from onenote_desktop.edit import page_version

    return page_version(client.page_xml(page_id))


def test_stale_writes_are_refused(client, writer, section, read_md):
    import time

    page_id = writer.create_page(section[0], "# Shared\n\n- [ ] task\n\noriginal")
    stale = version(client, page_id)
    time.sleep(1.1)  # OneNote timestamps have one-second resolution
    writer.append(page_id, "someone else typed this")  # the page changes meanwhile
    assert version(client, page_id) != stale

    for attempt in (
        lambda: writer.append(page_id, "x", expect_version=stale),
        lambda: writer.replace(page_id, "x", expect_version=stale),
        lambda: writer.check(page_id, "task", expect_version=stale),
        lambda: writer.edit_paragraph(page_id, "original", "x", expect_version=stale),
        lambda: writer.delete_page(page_id, expect_version=stale),
    ):
        with pytest.raises(ConflictError, match="changed after you read it"):
            attempt()
    md = read_md(page_id)
    assert "someone else typed this" in md and "original" in md and "- [ ] task" in md

    writer.check(page_id, "task", expect_version=version(client, page_id))  # fresh: fine
    assert "- [x] task" in read_md(page_id)
