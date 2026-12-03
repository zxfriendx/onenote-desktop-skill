# Contributing

Thanks for helping. Bug reports, fixes and small focused features are all welcome.

## Setup

```powershell
git clone https://github.com/zxfriendx/onenote-desktop-skill
cd onenote-desktop-skill
python -m venv .venv; .venv\Scripts\activate
pip install -e ".[dev,mcp]"
onenote-desktop doctor
```

## Tests

- **Unit tests** (`pytest`) use hand-written XML fixtures and fake clients. They
  run on any OS and need no OneNote. CI runs them on Windows and Linux.
- **Live tests** (`$env:ONENOTE_LIVE=1; pytest tests/live`) drive the real
  OneNote desktop app. Each session creates a throwaway notebook in a temp folder
  and closes and deletes it afterwards, so your notebooks are never touched. Run
  them for any change to writing, editing or COM calls. CI can't run them.

New behaviour needs a unit test, and anything that writes to OneNote needs a live
test too.

## Privacy rules

- **Never commit real notes.** Fixtures must be synthetic. Don't paste page XML
  from your own notebooks into tests, issues or PRs; reduce it to a small
  made-up example first.
- Exports and backups contain personal data. Keep them out of the repo; the
  `.gitignore` covers the usual folders.

## OneNote API quirks (learned the hard way)

Read these before changing `write.py`, `edit.py` or `backup.py`:

- `IDispatch` doesn't work: use comtypes with the type library and
  `QueryInterface(IApplication)`.
- Pass `0.0`, not a datetime, for `dateExpectedLastModified`. A stale value raises
  `0x80042010`.
- `TagDef` elements must come before `QuickStyleDef` elements, or you get
  `0x80042001` (invalid XML).
- Style and tag indexes in an update resolve against the definitions *in that
  update document*, so declare every style you use.
- Updating an `Outline` by `objectID` **replaces all its children**. To change one
  paragraph, resend the whole outline (fetched with binary data so images survive).
- `<br>` inside a `<one:T>` run is dropped. Use separate paragraphs.
- Moving a page between sections with `UpdateHierarchy` **crashes OneNote**.
  `move-page` copies the page and deletes the original instead.
- The page-level `lastModifiedTime` doesn't change on API writes; see
  `page_version()` for the content fingerprint used instead.
- Images in cloud notebooks may not be downloaded yet: `GetBinaryPageContent`
  returns `0x8004200F`.

## Pull requests

- Keep PRs focused, and update `README.md`, `SKILL.md` and `CHANGELOG.md` when
  behaviour changes.
- Include the output of `onenote-desktop doctor` if the change touches COM.
