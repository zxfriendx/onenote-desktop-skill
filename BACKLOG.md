# Backlog

Work items, in the order they're being tackled. Status: ☐ todo · ◐ in progress · ☑ done.
Each item lists the user problem it solves and what "done" means.

## 0. Live test harness ☑
*Infrastructure for everything below.* Write features can only be trusted after
running against real OneNote, without touching anyone's real notebooks.
- `tests/live/` suite, opt-in via `ONENOTE_LIVE=1`, that creates a throwaway
  notebook in a temp folder, exercises the feature, then closes and deletes it.
- Done when: `ONENOTE_LIVE=1 pytest tests/live` passes on Windows with OneNote,
  and is skipped everywhere else.

## 1. Safe writes: backups, restore, dry run ☑
*`replace` is destructive and an agent may run it.*
- Before any destructive write (`replace`, `delete-page`, targeted edits), save
  the page's full XML (with binary data) to a local backup folder.
- `backups` lists them; `restore <backup>` puts a page back (images included).
- `--dry-run` on write commands prints what would change without writing.
- Done when: replace → restore gives back the original page, images included (live test).

## 2. Targeted edits ☑
*"Tick that task" or "fix this line" shouldn't need a full `replace`.*
- `check` / `uncheck` a to-do by matching text.
- `edit` replaces the text of one paragraph matched by text (or regex).
- `insert --after-heading H` adds Markdown under a heading.
- Edits touch only the matched objects, so images and ink elsewhere survive.
- Done when: live tests show untouched objects keep their objectIDs.

## 3. To-dos and recent changes ☑
*The most common questions: "what's still open?" and "what did I write this week?"*
- `todos [SELECTOR] [--all] [--json]` lists unchecked (or all) to-dos with page paths.
- `recent [--since 7d|DATE] [SELECTOR]` lists recently modified pages; `--since`
  also works on `export`.
- Done when: unit tests cover parsing; live test finds tasks created in the test notebook.

## 4. MCP server ☑
*The skill needs a shell; Claude Desktop and other MCP clients don't have one.*
- `onenote-desktop mcp` runs a stdio MCP server (optional `[mcp]` extra) exposing
  search, read, list, to-dos, recent, create/append/edit, with destructive tools
  clearly marked.
- Done when: an MCP client can list tools and call search/read/append; README has
  the Claude Desktop config snippet.

## 5. Easier install and diagnostics ☑
*On Windows, Python's Scripts folder is often not on PATH.*
- `doctor` command: checks the platform, comtypes, the type library, OneNote's
  version and that it responds.
- SKILL.md falls back to `python -m onenote_desktop`.
- Claude Code plugin + marketplace manifests so install is `/plugin install`.
- Done when: `doctor` passes here; the manifests match the documented format.

## 6. Import Markdown ☑
*Moving in from Obsidian/Notion exports, or restoring an export.*
- `import DIR --to SECTION` creates one page per `.md` file (front matter `title`
  respected, images embedded), with `--update` to replace pages whose
  `onenote_id` front matter matches an existing page (backed up first).
- Done when: export → import into a fresh section reproduces the pages (live test).

## 7. Links ☑
*Exports break OneNote's internal page links; users want a shareable link to a page.*
- `link PAGE` prints the `onenote:` hyperlink (`GetHyperlinkToObject`).
- On export, `onenote:` links to pages that are in the export become relative
  Markdown links.
- Done when: live test exports two linked pages and the link resolves to the file.

## 8. More structure operations ☑
*Reorganizing notes.*
- `move-page PAGE --to SECTION`, `create-page --subpage-of PAGE` / `indent-page`,
  `rename-section`, `delete-section` (recycle bin, backed up), `sync`.
- Done when: live tests cover each.

## 9. Don't overwrite concurrent edits ☑
*An agent's read-modify-write must not clobber what you just typed in OneNote.*
- Finding: OneNote's page-level `lastModifiedTime` does **not** change on API
  writes (checked for 75 s), so it can't detect those changes. Paragraph-level
  times do change.
- `page_version()` fingerprints every object's ID and modified time; `page -f json`
  and `onenote_read_page(with_version=true)` expose it, and `--expect-version` /
  `expect_version` refuse a write if the page changed (ConflictError, exit 2).
- Every write also passes the page-level time from its own read to OneNote's
  native check (`0x80042010`), which covers edits in the OneNote window.
- Done: a live test changes the page between read and write, and all five editing
  operations are refused with content intact.

## 10. Public-repo polish ☑
- CHANGELOG, CONTRIBUTING, issue/PR templates, version bump, tagged GitHub release.
- README demo GIF (`docs/demo.gif`): recorded from a real OneNote window running a
  throwaway demo notebook, cropped to the page canvas; every frame reviewed for
  personal information before publishing.

## 11. Other OneNote versions and languages ◐ (code audit done; real-setup verification needs a human)
- Audit for anything that depends on English names (to-dos are already detected by
  symbol, and quick-style names like `h1` are not localized).
- `doctor` reports the OneNote version for bug reports; README states what's been tested.
- Verifying on OneNote 2016 / non-English Office: **needs a human with that setup**.
