# onenote-desktop-skill

Read **and write** the Microsoft **OneNote desktop app** from Python, the command
line, or an AI agent. It talks to OneNote through the app's own COM API, so there's
no Microsoft Graph, no Azure app registration and no sign-in: if OneNote on your PC
can open a notebook, this can read and write it. That covers local notebooks and
OneDrive/SharePoint notebooks synced in the app.

![Demo: listing to-dos, ticking one, inserting a task under a heading, and reading the page back as Markdown, with OneNote updating alongside](docs/demo.gif)

*Real commands against a real OneNote window (a throwaway demo notebook).*

Four ways to use it:

- **A skill for AI agents.** [`SKILL.md`](SKILL.md) teaches Claude Code (or any
  agent that supports Agent Skills) to search, read, export and write your notes safely.
- **An MCP server** (`onenote-desktop mcp`) for Claude Desktop and other MCP clients.
- **A CLI**, `onenote-desktop`: scan, search, read, export, create, append, replace…
- **A Python library**: `Extractor`, `Exporter` and `Writer`, with pluggable filters.

```text
$ onenote-desktop scan
[N] My Notebook
    [S] Quick Notes (12 pages)
    [G] Projects
        [S] Website (8 pages)

$ onenote-desktop page "My Notebook/Projects/Website/Launch checklist"
# Launch checklist

- [x] Buy domain
- [ ] Set up **TLS**

$ onenote-desktop append "My Notebook/Projects/Website/Launch checklist" --text "- [ ] Announce"
{"id": "{...}", "path": "My Notebook/Projects/Website/Launch checklist", "appended": true}
```

## Requirements

- Windows with the **OneNote desktop app** (Microsoft 365, OneNote 2016 or later).
  The Microsoft Store app "OneNote for Windows 10" has no COM API and won't work.
- Python 3.9+

## Install

### As a Claude Code plugin (recommended)

In Claude Code (2.1.275 or later):

```text
/plugin install onenote-desktop --marketplace zxfriendx/onenote-desktop-skill
```

On older versions, use two steps:
`/plugin marketplace add zxfriendx/onenote-desktop-skill`, then
`/plugin install onenote-desktop@onenote-desktop-skill`.

The plugin provides the skill; the skill uses the Python package, so install that too:

```powershell
python -m pip install "git+https://github.com/zxfriendx/onenote-desktop-skill"
onenote-desktop doctor        # or: python -m onenote_desktop doctor
```

### As a plain Claude Code skill

```powershell
git clone https://github.com/zxfriendx/onenote-desktop-skill "$env:USERPROFILE\.claude\skills\onenote-desktop"
pip install -e "$env:USERPROFILE\.claude\skills\onenote-desktop"
```

Restart Claude Code and ask things like *"what did I write in OneNote about the
budget?"* or *"add these action items to my Meetings page in OneNote"*. Before
anything destructive, the skill tells the agent to confirm the target and ask you
first. It prefers appending to overwriting, and deleted pages go to OneNote's recycle bin.

### As an MCP server (Claude Desktop, other MCP clients)

```powershell
pip install "onenote-desktop-skill[mcp] @ git+https://github.com/zxfriendx/onenote-desktop-skill"
```

Claude Desktop: add this to `%APPDATA%\Claude\claude_desktop_config.json`, then
restart Claude Desktop:

```json
{
  "mcpServers": {
    "onenote": { "command": "onenote-desktop", "args": ["mcp"] }
  }
}
```

If `onenote-desktop` isn't on your PATH, use the full path to `python.exe` as the
`command`, with `"args": ["-m", "onenote_desktop", "mcp"]`. For Claude Code:
`claude mcp add onenote -- onenote-desktop mcp`.

The server exposes 18 tools (`onenote_search`, `onenote_read_page`,
`onenote_todos`, `onenote_recent`, `onenote_create_page`, `onenote_append`,
`onenote_insert`, `onenote_check_todo`, `onenote_edit_paragraph`,
`onenote_replace_page`, `onenote_delete_page`, `onenote_restore`, and more). Each
tool is marked read-only or destructive, so clients can ask before changes. The
MCP SDK needs Python 3.10+.

### As a CLI / library

```powershell
pip install git+https://github.com/zxfriendx/onenote-desktop-skill
```

## CLI reference

| Command | What it does |
| --- | --- |
| `scan [SELECTOR…] [-p] [--json]` | Show notebooks, section groups, sections (and pages with `-p`). |
| `search QUERY [--json]` | Full-text search using OneNote's own index. |
| `page PAGE [-f md\|txt\|xml]` | Print one page. |
| `todos [SELECTOR…] [--all] [--since WHEN]` | Open (or all) to-dos across notebooks, grouped by page. |
| `recent [SELECTOR…] [--since WHEN]` | Recently modified pages, newest first (default: last 7 days). |
| `export [SELECTOR…] -o DIR` | Export pages to Markdown, text or JSON files, incrementally. |
| `import PATH… --to SECTION [-r] [--update]` | Create pages from Markdown files or folders (the inverse of `export`). |
| `create-page SECTION [-t TITLE]` | Create a page from Markdown. |
| `append PAGE` | Add Markdown below a page's existing content. |
| `replace PAGE [-t TITLE]` | Replace a page's body (and optionally its title). |
| `check PAGE MATCH [--uncheck]` | Tick or untick a to-do by its text. |
| `edit PAGE MATCH --text NEW` / `--delete` | Change or delete one paragraph; everything else is untouched. |
| `insert PAGE --after-heading H` / `--after MATCH` | Insert Markdown at the end of a heading's section, or after a paragraph. |
| `rename-page PAGE TITLE` | Change a page's title. |
| `delete-page PAGE [--permanent]` | Delete a page (to the recycle bin by default). |
| `create-section PARENT NAME [--group]` | Create a section or section group. |
| `move-page PAGE --to SECTION` | Move a page (copied with images, verified, original to the recycle bin; new ID). |
| `page-level PAGE 1\|2\|3` | Make a page a subpage, or top-level again. |
| `rename-section SECTION NAME` | Rename a section or section group. |
| `delete-section SECTION [--permanent]` | Delete a section; every page is backed up first. |
| `sync [REF]` | Ask OneNote to sync now (all notebooks, or one). |
| `open REF` | Show a page/section/notebook in the OneNote window. |
| `link REF [--web]` | Print an `onenote:` link (or the OneNote for the web URL) for sharing. |
| `mcp` | Run as an MCP server on stdio (needs the `[mcp]` extra). |
| `doctor [--json]` | Check Python, OneNote, comtypes, the COM connection, PATH and the backup folder. |
| `backups [PAGE] [--json]` | List automatic page backups, newest first. |
| `restore BACKUP [--latest] [--to SECTION]` | Put a page back from a backup (images included). |

- `PAGE` / `SECTION` / `PARENT` take an ID or a path like
  `Notebook/Group/Section/Page title` (case-insensitive). An ambiguous title is an
  error that lists the matching IDs.
- `SELECTOR` (for `scan`/`export`) is a glob: `"Work"`, `"Work/Projects/*"`, `"*/Journal"`.
- `WHEN` is `30m`, `12h`, `7d`, `2w`, `today`, `yesterday` or a date such as `2026-11-01`.
- Write commands read Markdown from `--text`, `--file FILE` or stdin, and print a
  JSON line with the ID and path.

### Export options

```text
onenote-desktop export [SELECTOR…] -o DIR [-f md|txt|json] [--images] [--ocr]
    [--filter MODULE:FUNC]... [--no-front-matter] [--heading-offset N]
    [--force] [--prune] [--since WHEN] [--include-recycle-bin] [-v]
```

```text
DIR/
  .onenote-desktop.json            # manifest: re-runs only fetch changed pages
  My Notebook/
    Projects/
      Website/
        Launch checklist.md        # YAML front matter + Markdown
        Launch checklist.assets/   # images and attachments (--images)
```

Links between pages that are both in the export become relative Markdown links
(`[Plan](../Projects/Plan.md)`), so the export works in Obsidian, VS Code or on
GitHub. Links to pages outside the export stay as `onenote:` links, which still open
OneNote. Use `--keep-links` to leave every link untouched.

`import` reads these files back: `title` and `onenote_id` front matter are respected,
images next to the files are embedded, and `--update` replaces the original pages
(backed up first) instead of creating copies. It also works for Markdown from
Obsidian, Notion exports and other tools.

Renamed and moved pages have their old file cleaned up. `--prune` also removes
files for pages that are no longer in the selection.

### Targeted edits

`check`, `edit` and `insert` find a paragraph by text (a case-insensitive substring,
or `--regex`). If several paragraphs match, the command fails and lists them, unless
you pass `--all`. Only the matched paragraph changes: images, ink and other
content keep their identity. Under the hood, OneNote replaces every child of an
outline you update, so the tool fetches the page, edits the paragraph in memory,
and resends the outline with all its existing objects.

## Safety: backups and dry runs

- **Automatic backups.** Before every destructive write (`replace`, `delete-page`,
  `restore`, and the targeted edits), the page's full XML, including images and
  ink, is saved to `%LOCALAPPDATA%\onenote-desktop\backups` (override with
  `ONENOTE_DESKTOP_BACKUP_DIR`). The command's JSON output includes the backup ID.
- **Undo** with `restore <backup-id>`, or `restore "<page>" --latest`. If the page
  was deleted, it is recreated in its original section (or `--to SECTION`).
- **`--dry-run`** on any write command prints the operations it *would* perform,
  as JSON, without changing anything.
- Backups are never deleted automatically. Use `--no-backup` to skip one.
- **No lost edits.** `page -f json` returns the page's `version`. Pass it to a
  later write with `--expect-version V`, and if the page changed in between (for
  example, you typed in OneNote while an agent was working), the write is refused
  instead of overwriting your change. OneNote's page-level timestamp isn't enough
  for this because it doesn't change on API writes, so the version fingerprints
  every object's ID and modified time.

## Markdown ↔ OneNote

The reader and writer use the same Markdown dialect, so a page can be read,
edited and written back.

| Markdown | OneNote |
| --- | --- |
| `# Title` (first line) | Page title |
| `##` … `######` | Heading 1 … Heading 5 (`--heading-offset` to change) |
| `- item`, `1. item`, nested by indent | Bulleted / numbered lists |
| `- [ ] task`, `- [x] task` | "To Do" tag, unchecked / checked |
| `**bold**`, `*italic*`, `~~strike~~`, `[text](url)` | Inline formatting, hyperlinks |
| `` `code` ``, fenced code blocks | Consolas text, one paragraph per line |
| Pipe tables | Tables |
| `> quote` | Italic paragraph |
| `![alt](file.png)` | Embedded image (written from a local file; exported with `--images`) |
| *(read only)* | Other tags as `[Tag name]`, image OCR text (`--ocr`), attachments |

Not supported: ink drawings, audio/video, math equations, and text colour and
highlighting. When reading, page layout is flattened: separate text containers are
emitted top-to-bottom, then left-to-right.

## Python library

```python
from onenote_desktop import Extractor, Exporter, Writer, filters

ex = Extractor(filters=[filters.min_length(20)])

# Browse and look things up
for section in ex.hierarchy.iter_sections():
    print(section.path, len(section.pages))
page = ex.hierarchy.resolve_page("My Notebook/Inbox/Ideas")

# Read
for p in ex.extract_all(["My Notebook/Projects/*"],
                        on_error=lambda pg, e: print("skip", pg.path, e)):
    print(p.id, p.path, p.modified, p.content_hash)
    p.markdown, p.text

# Export to files, incrementally
Exporter(ex, "out", images=True).export(["My Notebook"], prune=True)

# Write
w = Writer()
inbox = ex.hierarchy.resolve_section("My Notebook/Inbox")
new_id = w.create_page(inbox.id, "# Standup\n\n- [ ] Review PR\n- [x] Deploy")
w.append(new_id, "## Notes\nAll green.")
```

### Filters

A filter takes an `ExtractedPage` and returns it (possibly modified), or `None` to
drop the page. You can use filters from Python or with `--filter`:

```python
# my_filters.py
from onenote_desktop import filters

strip_footer = filters.strip_trailing_lines(r"^Status:", r"^- \[[ x]\] Reviewed$")
no_drafts = filters.skip_titles(r"^DRAFT\b")

def redact_emails(page):
    import re
    page.markdown = re.sub(r"\S+@\S+", "[email]", page.markdown)
    return page
```

```powershell
onenote-desktop export -o out --filter my_filters.py:strip_footer --filter my_filters.py:redact_emails
```

Built-ins: `strip_trailing_lines`, `remove_lines`, `replace`, `skip_titles`,
`min_length`, `max_level`. See [`examples/my_filters.py`](examples/my_filters.py).

## Troubleshooting

Run `onenote-desktop doctor` first: it checks each requirement and prints a fix.

| Symptom | Cause / fix |
| --- | --- |
| `onenote-desktop` is not recognized | Python's Scripts folder isn't on PATH. Use `python -m onenote_desktop …`. |
| "Could not load the OneNote type library" | The OneNote desktop app isn't installed (the Store app doesn't count). |
| `HRESULT 0x80042014` | The page or section no longer exists. Re-run `scan`. |
| A section fails to export | It's password-protected. Unlock it in OneNote and re-run. |
| `*[image: …]*` placeholders | OneNote hasn't downloaded that cloud image yet. Open the page in OneNote, then export with `--force`. |
| First command is slow | OneNote is starting up; later commands are fast. |

## How it works

OneNote exposes `OneNote.Application` as a COM server, but only through a vtable
interface (`IApplication`). Late-bound `IDispatch` clients such as pywin32's
`win32com.client.Dispatch` fail against it. This package loads the OneNote type
library (`{0EA692EE-BB50-4E3C-AEF0-356D91732725}` v1.1) with
[comtypes](https://github.com/enthought/comtypes) and gets early-bound access with
`QueryInterface`.

- **Reading:** `GetHierarchy` returns the notebook tree as XML and `GetPageContent`
  returns each page as XML (2013 schema), with text stored as HTML fragments in
  `<one:T>` elements. `convert.py` turns this into Markdown.
- **Writing:** `write.py` turns Markdown into page XML for `UpdatePageContent`.
  A few details of OneNote's behavior shape it:
  - Style and tag indexes resolve against the definitions *in the update document*,
    so every write declares the styles it uses, copied from the page's own.
  - `TagDef` elements must come before `QuickStyleDef` elements.
  - Updating an outline by `objectID` replaces all its children. That's why
    `append` adds a new outline positioned below the existing content instead.
  - `<br>` inside a text run is dropped, so line breaks become separate paragraphs.
  - Moving a page between sections with `UpdateHierarchy` crashes OneNote, so
    `move-page` copies the page from a backup and then deletes the original.

## Compatibility

| | Status |
| --- | --- |
| OneNote for Microsoft 365, 64-bit (16.0.20625), Windows 11, English | Fully tested, including the live suite |
| Python 3.9 and 3.13 on Windows; 3.10 and 3.13 on Linux (converter only) | Unit tests in CI |
| OneNote 2016 (MSI), 32-bit Office, non-English Office | **Untested.** Expected to work; please report results |
| "OneNote for Windows 10" (Store app), OneNote on Mac/web | Not supported (no COM API) |

The code doesn't depend on UI language: to-dos are recognised by their tag symbol
and the recycle bin by attributes. One limitation: when a page doesn't define a
to-do tag yet, a new one is created with the English name "To Do" (it still shows
as a normal checkbox). If something misbehaves on your setup, please open an issue
with the output of `onenote-desktop doctor`, which includes the OneNote version
and whether it's a 32- or 64-bit build.

## Privacy

Everything runs locally against your own OneNote. Nothing is sent anywhere.
Exports contain your notes, so the provided `.gitignore` excludes common output
folders. Keep exports out of public repos.

## Development

```powershell
python -m venv .venv; .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

The tests use hand-written XML fixtures and fake clients (including a Markdown →
OneNote XML → Markdown round trip), so they run on any OS without OneNote.

## License

MIT
