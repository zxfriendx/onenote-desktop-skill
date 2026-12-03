---
name: onenote-desktop
description: Read, search, export and write notes in the Microsoft OneNote desktop app on Windows (via its COM API, no Microsoft Graph or sign-in). Use when the user asks to find, read, summarize or export OneNote notes, or to create, append to, rename or reorganize OneNote pages and sections.
---

# OneNote desktop

The `onenote-desktop` CLI drives the OneNote desktop app on this Windows machine.
It reads pages as Markdown and writes Markdown back as native OneNote formatting.

## Check it's available

```powershell
onenote-desktop doctor
```

- **"onenote-desktop" not found:** Python's Scripts folder may not be on PATH.
  Try `python -m onenote_desktop doctor`. If that works, use
  `python -m onenote_desktop` in place of `onenote-desktop` in every command below.
- **Package not installed** (`No module named onenote_desktop`): ask the user before
  installing it, then run
  `python -m pip install "git+https://github.com/zxfriendx/onenote-desktop-skill"`.
- **Any `FAIL` line in `doctor`:** show the user its hint. It needs Windows, Python
  3.9+, and the **OneNote desktop app** (Microsoft 365 / 2016). The Store app
  "OneNote for Windows 10" has no COM API.

The first command may take a few seconds while OneNote starts.

## Addressing things

Everything is addressed by **path** or **ID**:

- Section: `Notebook/Section`, or `Notebook/Group/Section` for sections inside groups
- Page: `Notebook/[Group/]Section/Page title`
- IDs look like `{GUID}{1}{E1...}` and come from `scan --json`, `search --json`
  and the JSON that write commands print

Paths are case-insensitive. If two pages share a title, the command fails and
lists their IDs. Retry with an ID.

## Reading

```powershell
onenote-desktop scan                       # notebooks / groups / sections
onenote-desktop scan "Work" -p             # ...with page titles, limited to a notebook
onenote-desktop scan --json                # full tree with IDs and timestamps
onenote-desktop search "quarterly budget" --json    # OneNote's own full-text index
onenote-desktop page "Work/Meetings/Weekly sync"    # page as Markdown
onenote-desktop todos --json                        # open to-dos everywhere (--all: done too)
onenote-desktop todos "Work" --since 14d            # faster: only recently changed pages
onenote-desktop recent --since 7d                   # what changed lately (12h, today, 2026-11-01)
onenote-desktop page <ID> -f txt           # plain text; -f xml for raw OneNote XML
onenote-desktop export "Work/Projects" -o <dir> --images   # bulk export to .md files
```

Prefer `search` over reading many pages to find something. For big jobs, such as
summarizing a whole notebook, `export` to a temp directory and read the files.
That's much faster than calling `page` repeatedly.

## Writing

All write commands take Markdown via `--text "..."`, `--file path.md`, or stdin.
They print one JSON line, for example `{"id": "...", "path": "..."}`.

```powershell
onenote-desktop create-page "Work/Inbox" --text "# Title`n`nBody with **bold** and - [ ] tasks"
onenote-desktop create-page "Work/Inbox" --file notes.md        # '# Title' line -> page title
onenote-desktop import ./notes-folder --to "Work/Imported"      # one page per .md file (-r: subfolders)
onenote-desktop append "Work/Inbox/Title" --text "## Update`n- new item"
onenote-desktop replace "Work/Inbox/Title" --file revised.md    # replaces the whole body
onenote-desktop check "Work/Inbox/Title" "buy milk"              # tick a to-do (--uncheck to undo)
onenote-desktop edit "Work/Inbox/Title" "old wording" --text "new **wording**"
onenote-desktop edit "Work/Inbox/Title" "obsolete line" --delete
onenote-desktop insert "Work/Inbox/Title" --after-heading "Next steps" --text "- [ ] follow up"
onenote-desktop rename-page "Work/Inbox/Title" "Better title"
onenote-desktop create-section "Work" "New section"             # --group for a section group
onenote-desktop move-page "Work/Inbox/Title" --to "Work/Archive" # page gets a new ID
onenote-desktop page-level "Work/Inbox/Detail" 2                # make it a subpage of the page above
onenote-desktop rename-section "Work/Inbox" "Triage"
onenote-desktop delete-section "Work/Old stuff"                 # pages backed up, section to recycle bin
onenote-desktop delete-page "Work/Inbox/Old page"               # goes to the recycle bin
onenote-desktop open "Work/Inbox/Title"                         # show it in the OneNote window
onenote-desktop link "Work/Inbox/Title"                         # onenote: link to share (--web: browser URL)
onenote-desktop backups "Work/Inbox/Title"                      # automatic backups of a page
onenote-desktop restore "Work/Inbox/Title" --latest             # undo the last destructive change
```

Add `--dry-run` to any write command to see what it would do (JSON) without
changing anything.

For multi-line content, write a temp `.md` file and use `--file`. That avoids
shell-quoting problems. Images referenced as `![alt](path)` on their own line are
embedded when the path exists; relative paths resolve against the file's folder.

Supported Markdown: headings (`##` = OneNote Heading 1, `###` = Heading 2...),
paragraphs, nested `-` / `1.` lists, `- [ ]` / `- [x]` to-do tags, **bold**,
*italic*, ~~strike~~, `code`, links, fenced code blocks, pipe tables, `> quotes`
(rendered in italics), and images. Ink, audio and equations are not supported.

## Rules for writing

1. **Locate before writing.** Confirm the target section or page exists with
   `scan`/`search`. Never guess a path.
2. **Make the smallest change.** To change one thing, use `check`, `edit` or
   `insert`, which leave everything else on the page untouched. To add content, use
   `append`. Use `replace` only for a full rewrite: it deletes the page's existing
   content, including images and ink, before writing. If a match is ambiguous, the
   command lists the candidates. Pick a more specific match from that list rather
   than adding `--all`, unless every match really should change.
3. **Ask the user first** before `replace`, `delete-page`, `delete-section`, `move-page` or `--permanent`, and
   before writing to many pages. Say exactly which pages will change. When unsure
   what a command will do, run it with `--dry-run` first.
4. **Mention the backup.** Destructive commands print a `backup` ID. Tell the user
   the change can be undone with `restore <id>`, and run that if they ask to undo.
5. **Guard edits you planned earlier.** If time passes between reading a page and
   editing it (for example, you showed the user a summary first), read it with
   `page <page> -f json` and pass its `version` as `--expect-version`. If the user
   changed the page meanwhile, the command fails with "changed after you read it".
   Re-read the page and redo the edit rather than forcing it.
6. **Read before you edit.** To edit a page, `page` it, change the Markdown, and
   `replace` it, but only after confirming with the user. Text-only round trips
   are faithful; images, ink, attachments and colours on that page would be lost.
7. Report the page path and ID from the JSON output, so the user can find the
   page (or run `open`).

## Troubleshooting

- `error: ... HRESULT 0x80042014` / "No page ...": the object no longer exists, or
  the path is wrong. Re-run `scan`.
- Password-protected sections fail until the user unlocks them in OneNote.
- `*[image: ...]*` placeholders in exports mean OneNote hasn't downloaded that
  image from the cloud yet. Opening the page in OneNote fixes it.
- "Could not load the OneNote type library": the OneNote desktop app isn't
  installed (or only the Store app is).
