# Changelog

All notable changes to this project. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Demo GIF in the README.

## [0.3.0] - 2026-12-03

### Added
- **Safety:** automatic page backups before every destructive write, `backups`
  and `restore` (recreates deleted pages, images included), and `--dry-run` on
  all write commands.
- **Targeted edits:** `check`/`uncheck` to-dos, `edit` or `--delete` one
  paragraph, `insert` under a heading or after a paragraph. Everything else on the
  page keeps its identity.
- **Questions across notebooks:** `todos` (open or all to-do items) and `recent`
  (pages changed since `7d`, `today`, a date…); `export --since`.
- **MCP server:** `onenote-desktop mcp`, with 18 tools carrying read-only and
  destructive hints, for Claude Desktop and other MCP clients (`[mcp]` extra, Python 3.10+).
- **Install and diagnostics:** `doctor` checks every requirement; Claude Code
  plugin and marketplace manifests; SKILL.md falls back to `python -m onenote_desktop`.
- **Import:** `import` turns Markdown files or folders into pages (front matter
  `title` and `onenote_id`; `--update` replaces the original pages).
- **Links:** export rewrites links between exported pages as relative Markdown
  links (`--keep-links` to disable); `link` prints a page's `onenote:` or web URL.
- **Structure:** `move-page`, `page-level` (subpages), `rename-section`,
  `delete-section` (pages backed up first), `sync`.
- **Concurrency:** `page -f json` returns a content `version`, and
  `--expect-version` refuses writes if the page changed after it was read.
- Opt-in live test suite (`ONENOTE_LIVE=1`) against a throwaway notebook.

### Fixed
- Python 3.9 compatibility in the exporter.
- Two backups taken within the same clock tick no longer overwrite each other.

## [0.2.0] - 2026-12-03

### Added
- Write support: `create-page`, `append`, `replace`, `rename-page`,
  `delete-page`, `create-section`, `open`, with a Markdown → OneNote converter that
  shares the reader's dialect.
- Pages and sections addressable by path as well as ID.
- `SKILL.md` for Claude Code / Agent Skills.

### Changed
- Renamed from `onenote-extractor` to `onenote-desktop-skill`. The package is now
  `onenote_desktop` and the CLI `onenote-desktop`.

## [0.1.0] - 2026-12-03

### Added
- Read-only extractor: hierarchy model, page XML → Markdown/text converter,
  incremental exporter with filters, `scan`/`export`/`page`/`search` CLI.

[0.3.0]: https://github.com/zxfriendx/onenote-desktop-skill/releases/tag/v0.3.0
[0.2.0]: https://github.com/zxfriendx/onenote-desktop-skill/commits/main
[0.1.0]: https://github.com/zxfriendx/onenote-desktop-skill/commits/main
