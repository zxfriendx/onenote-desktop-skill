# onenote-extractor

Pull your notes out of the **OneNote desktop app** as clean Markdown, plain text or
JSON, using OneNote's own COM API. No Microsoft Graph, no Azure app registration,
no sign-in: if OneNote can open the notebook, you can export it. That includes local
notebooks and SharePoint/OneDrive notebooks that are synced to the desktop app.

```text
$ onenote-extract scan
[N] My Notebook
    [S] Quick Notes (12 pages)
    [G] Projects
        [S] Website (8 pages)
        [S] Garden (3 pages)

$ onenote-extract export "My Notebook/Projects" -o notes --images
Exporting to C:\Users\me\notes
  written   My Notebook/Projects/Website/Launch checklist.md
  ...
11 written, 0 unchanged, 0 skipped, 0 removed, 0 failed
```

## Features

- **Faithful Markdown**: headings, nested bullet and numbered lists, to-do tags as
  `- [ ]` / `- [x]` task items, tables, bold/italic/strikethrough, links, code
  (monospace text becomes inline code or fenced blocks), images and attachments.
- **Incremental export**: a manifest records each page's last-modified time, so
  re-runs only fetch changed pages. Renamed or moved pages have their old file
  cleaned up, and `--prune` removes files for deleted pages.
- **Selection by path glob**: `"Work"`, `"Work/Projects/*"`, `"*/Journal"`. Nested
  section groups and subpages are supported, and the recycle bin is skipped unless
  you ask for it.
- **Images and OCR**: saves embedded images and files next to each page, and can
  include the text OneNote has already recognised in images.
- **Pluggable filters**: drop pages or rewrite content with small Python functions,
  from the CLI or the library.
- **Library first**: the CLI is a thin layer over a documented Python API. The XML
  parsing and Markdown conversion are pure Python, with no COM needed, so you can
  test them anywhere.

## Requirements

- Windows with the **OneNote desktop app** (Microsoft 365 / OneNote 2016 or later).
  The Microsoft Store app "OneNote for Windows 10" has no COM API and won't work.
- Python 3.9+

## Install

```powershell
pip install git+https://github.com/<you>/onenote-extractor
# or from a clone:
pip install -e .
```

OneNote must be installed. The script starts OneNote, or attaches to it if it's already running.

## CLI

```text
onenote-extract scan   [SELECTOR...] [-p/--pages] [--json] [--include-recycle-bin]
onenote-extract export [SELECTOR...] -o DIR [-f md|txt|json] [--images] [--ocr]
                       [--filter MODULE:FUNC]... [--no-front-matter]
                       [--heading-offset N] [--force] [--prune] [--include-recycle-bin]
onenote-extract page   PAGE_ID [-f md|txt|xml] [--ocr]
onenote-extract search QUERY [--json]
```

`SELECTOR` is a case-insensitive glob over `Notebook/Section Group/Section` paths. A
selector naming a notebook or section group includes everything beneath it. With no
selector, everything is exported.

Output layout:

```text
DIR/
  .onenote-extract.json            # manifest (used for incremental runs)
  My Notebook/
    Projects/
      Website/
        Launch checklist.md
        Launch checklist.assets/   # with --images
          image-1.png
```

Markdown files start with YAML front matter (`title`, `onenote_id`, `section`,
`created`, `modified`). That works with Obsidian, static-site generators and so on.
Use `--no-front-matter` to omit it.

Tips:

- `onenote-extract page <id> -f xml` dumps the raw page XML. It's handy when a page
  converts oddly. Page IDs are shown by `scan --json` and `search`.
- Password-protected sections must be unlocked in OneNote first. Until they are,
  they're reported as failed and the rest of the export continues.
- For cloud notebooks, OneNote sometimes hasn't downloaded an image's data yet.
  Those images are written as `*[image: alt text]*` placeholders and counted in
  the summary. Open the page in OneNote, then re-run with `--force`.

## Filters

A filter is any function that takes an `ExtractedPage` and returns it, a modified
copy, or `None` to drop the page:

```python
# my_filters.py
from onenote_extractor import filters

# Built-ins are factories that return filters:
strip_footer = filters.strip_trailing_lines(r"^Status:", r"^- \[[ x]\] Reviewed$")
no_drafts = filters.skip_titles(r"^DRAFT\b")

# Or write your own:
def redact_emails(page):
    import re
    page.markdown = re.sub(r"\S+@\S+", "[email]", page.markdown)
    return page
```

```powershell
onenote-extract export -o out --filter my_filters.py:strip_footer --filter my_filters.py:redact_emails
```

Built-ins in `onenote_extractor.filters`: `strip_trailing_lines`, `remove_lines`,
`replace`, `skip_titles`, `min_length`, `max_level`. See
[`examples/my_filters.py`](examples/my_filters.py) for more.

## Library

```python
from onenote_extractor import Extractor, Exporter, OneNoteClient, filters

ex = Extractor(filters=[filters.min_length(20)], include_ocr=True)

# Browse the hierarchy
for section in ex.hierarchy.iter_sections():
    print(section.path, len(section.pages))

# Stream pages into your own pipeline (database, search index, LLM, ...)
for page in ex.extract_all(["My Notebook/Projects/*"],
                           on_error=lambda p, e: print("skip", p.path, e)):
    print(page.id, page.path, page.modified, page.content_hash)
    page.markdown, page.text  # converted content

# Or write files, incrementally
Exporter(ex, "out", images=True).export(["My Notebook"], prune=True)

# Lower level: raw XML and the converter
client = OneNoteClient()
xml = client.page_xml(page_id)
from onenote_extractor import convert_page
print(convert_page(xml).markdown)
```

`Extractor` accepts any object implementing the small `PageSource` protocol
(`hierarchy()`, `page_xml(id)`, `binary(page_id, callback_id)`). That makes it easy
to test, or to feed in XML from somewhere else.

## How it works

OneNote exposes `OneNote.Application` as a COM server, but only through a
vtable interface (`IApplication`). Late-bound `IDispatch` clients such as pywin32's
`win32com.client.Dispatch` fail against it. This package loads the OneNote type
library (`{0EA692EE-BB50-4E3C-AEF0-356D91732725}` v1.1) with
[comtypes](https://github.com/enthought/comtypes) and uses `QueryInterface` to get
early-bound access. From there:

1. `GetHierarchy(scope=pages)` returns notebooks, section groups, sections and pages as XML.
2. `GetPageContent` returns each page as XML (2013 schema). The text sits in
   `<one:T>` elements as HTML fragments.
3. `GetBinaryPageContent` fetches images and attachments by their callback ID.
4. `convert.py` walks the outline/paragraph (`OE`) tree and emits Markdown.

## Limitations

- Ink drawings, audio/video recordings and math equations are not converted.
- Page layout is flattened. Separate text containers on a page are emitted
  top-to-bottom, then left-to-right.
- Text colour and highlighting are dropped.

## Development

```powershell
python -m venv .venv; .venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

The tests use hand-written XML fixtures and a fake client, so they run on any OS
without OneNote installed.

## License

MIT
