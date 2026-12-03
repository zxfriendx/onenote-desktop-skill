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


def test_cli_targeted_edits(capsys, section, read_md):
    sec_path = section[1]
    made = run(capsys, "create-page", sec_path, "--text",
               "# Todo\n\n## Today\n\n- [ ] email Sam\n- [ ] buy milk\n\n## Later\n\nsomeday")
    page = f"{sec_path}/Todo"
    res = run(capsys, "check", page, "milk")
    assert res["checked"] == ["buy milk"] and res["backup"]
    run(capsys, "edit", page, "email Sam", "--text", "email Sam about **Q3**")
    run(capsys, "insert", page, "--after-heading", "Today", "--text", "- [ ] call mom")
    run(capsys, "edit", page, "someday", "--delete")
    md = read_md(made["id"])
    assert "- [ ] email Sam about **Q3**\n- [x] buy milk\n- [ ] call mom" in md
    assert "someday" not in md
    assert main(["check", page, "nothing like this"]) == 2  # clean error, exit 2


def test_cli_todos_and_recent(capsys, section):
    sec_path = section[1]
    run(capsys, "create-page", sec_path, "--text", "# Tasks\n\n- [ ] open one\n- [x] done one")
    todos = json.loads(run(capsys, "todos", sec_path, "--json"))
    assert [t["text"] for t in todos] == ["open one"]
    todos = json.loads(run(capsys, "todos", sec_path, "--all", "--json"))
    assert {t["text"] for t in todos} == {"open one", "done one"}
    recent = json.loads(run(capsys, "recent", sec_path, "--since", "1h", "--json"))
    assert [p["title"] for p in recent] == ["Tasks"]


def test_cli_structure_commands(capsys, section, notebook):
    sec_path = section[1]
    run(capsys, "create-page", sec_path, "--text", "# Top")
    run(capsys, "create-page", sec_path, "--text", "# Sub")
    run(capsys, "page-level", f"{sec_path}/Sub", "2")
    dest = run(capsys, "create-section", "LiveTestNotebook", sec_path.split("/")[-1] + "-moved")
    moved = run(capsys, "move-page", f"{sec_path}/Top", "--to", dest["path"])
    assert moved["path"] == dest["path"] + "/Top" and moved["backup"]
    renamed = run(capsys, "rename-section", dest["path"], "Moved here")
    assert renamed["name"] == "Moved here"
    run(capsys, "sync", "LiveTestNotebook/Moved here")
    dry = run(capsys, "delete-section", "LiveTestNotebook/Moved here", "--dry-run")
    assert dry["dry_run"] and dry["actions"][-1]["action"] == "delete"
    gone = run(capsys, "delete-section", "LiveTestNotebook/Moved here")
    assert gone["pages"] == 1 and len(gone["backups"]) == 1


def test_cli_expect_version(capsys, section, read_md):
    import time

    sec_path = section[1]
    run(capsys, "create-page", sec_path, "--text", "# Versioned\n\n- [ ] a task")
    page = f"{sec_path}/Versioned"
    info = run(capsys, "page", page, "-f", "json")
    assert info["version"] and info["markdown"].startswith("# Versioned")
    time.sleep(1.1)
    run(capsys, "append", page, "--text", "changed meanwhile")
    assert main(["check", page, "a task", "--expect-version", info["version"]]) == 2
    err = capsys.readouterr().err
    assert "changed after you read it" in err
    fresh = run(capsys, "page", page, "-f", "json")["version"]
    run(capsys, "check", page, "a task", "--expect-version", fresh)
    assert "- [x] a task" in read_md(info["id"])
