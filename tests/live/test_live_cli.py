"""Live: the CLI end to end (JSON output, dry run, backups, restore)."""

import json

from onenote_desktop.cli import main


def run(capsys, *argv):
    assert main(list(argv)) == 0
    out = capsys.readouterr().out.strip()
    try:
        return json.loads(out.splitlines()[-1]) if out.startswith("{") else out
    except ValueError:
        return out


def test_cli_write_backup_restore(capsys, section, read_md):
    sec_path = section[1]
    created = run(capsys, "create-page", sec_path, "--text", "# CLI page\n\noriginal text")
    page = f"{sec_path}/CLI page"
    assert created["path"] == page

    dry = run(capsys, "replace", page, "--text", "new", "--dry-run")
    assert dry["dry_run"] and dry["actions"]
    assert "original text" in read_md(created["id"])  # untouched

    res = run(capsys, "replace", page, "--text", "# CLI page\n\nnew text")
    assert res["backup"]
    assert "new text" in read_md(created["id"])

    listing = run(capsys, "backups", page, "--json")
    assert res["backup"] in listing

    run(capsys, "restore", page, "--latest")
    assert "original text" in read_md(created["id"])
