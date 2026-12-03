"""Live: backups before destructive writes, and restore."""

from test_live_write import tiny_png

from onenote_desktop.backup import BackupStore, DryRunClient
from onenote_desktop.write import Writer


def test_replace_then_restore_brings_back_text_and_image(client, section, read_md, tmp_path):
    store = BackupStore(tmp_path / "backups")
    w = Writer(client, backups=store)
    tiny_png(tmp_path / "dot.png")
    original_md = "# Keep me\n\nImportant **text**.\n\n- [ ] a task\n\n![a dot](dot.png)"
    page_id = w.create_page(section[0], original_md, base_dir=str(tmp_path))
    before = read_md(page_id)

    w.replace(page_id, "# Oops\n\nall gone")
    assert w.last_backup is not None and w.last_backup.reason == "replace"
    assert "Important" not in read_md(page_id)

    restored = w.restore(w.last_backup.id)
    assert restored == page_id
    assert read_md(page_id) == before
    assert "<one:Image" in client.page_xml(page_id)
    reasons = [b.reason for b in store.list(page_id)]
    assert reasons == ["before restore", "replace"]  # newest first


def test_restore_deleted_page_recreates_it(client, section, read_md, tmp_path):
    store = BackupStore(tmp_path / "backups")
    w = Writer(client, backups=store)
    page_id = w.create_page(section[0], "# Deleted\n\nstill here")
    w.delete_page(page_id)
    new_id = w.restore(w.last_backup)
    assert new_id != page_id
    assert read_md(new_id) == "# Deleted\n\nstill here\n"


def test_dry_run_changes_nothing(client, section, read_md, tmp_path):
    page_id = Writer(client, backups=False).create_page(section[0], "# Same\n\nbody")
    dry = DryRunClient(client)
    w = Writer(dry, backups=False)
    w.replace(page_id, "# Changed")
    w.append(page_id, "more")
    w.delete_page(page_id)
    assert read_md(page_id) == "# Same\n\nbody\n"
    kinds = [a["action"] for a in dry.actions]
    assert kinds[:2] == ["delete_object", "update_page"] and kinds[-1] == "delete"
