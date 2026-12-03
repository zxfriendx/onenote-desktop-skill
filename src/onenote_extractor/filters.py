"""Ready-made page filters. A filter is any ``callable(ExtractedPage) -> ExtractedPage | None``;
return ``None`` to drop the page. Write your own and pass them to
:class:`~onenote_extractor.Extractor` / the ``--filter`` CLI option.
"""

from __future__ import annotations

import re
from typing import Optional, Union

from .extractor import ExtractedPage, PageFilter

Pattern = Union[str, "re.Pattern[str]"]


def _compile(patterns, flags: int):
    return [p if isinstance(p, re.Pattern) else re.compile(p, flags) for p in patterns]


def _strip_trailing(text: str, compiled, keep_blank_separators: bool) -> str:
    lines = text.rstrip().split("\n")
    sep = re.compile(r"^\s*(---|\*\*\*|___|>)?\s*$")
    changed = True
    while changed and lines:
        changed = False
        while lines and any(p.search(lines[-1]) for p in compiled):
            lines.pop()
            changed = True
        while lines and sep.match(lines[-1]):
            lines.pop()
    return "\n".join(lines)


def strip_trailing_lines(*patterns: Pattern, flags: int = re.IGNORECASE) -> PageFilter:
    """Remove lines matching any pattern from the *end* of a page.

    Useful for footers, checklists or tracking notes you keep at the bottom of
    pages. Blank lines and horizontal rules between those lines are removed too;
    stripping stops at the first line that doesn't match.

    >>> strip_trailing_lines(r"^- \\[[ x]\\] (Reviewed|Published)$", r"^Tags?:")
    """
    compiled = _compile(patterns, flags)

    def _filter(page: ExtractedPage) -> ExtractedPage:
        page.markdown = _strip_trailing(page.markdown, compiled, True) + "\n"
        page.text = _strip_trailing(page.text, compiled, True)
        return page

    return _filter


def remove_lines(*patterns: Pattern, flags: int = re.IGNORECASE) -> PageFilter:
    """Remove every line matching any pattern, anywhere on the page."""
    compiled = _compile(patterns, flags)

    def _filter(page: ExtractedPage) -> ExtractedPage:
        def clean(s: str) -> str:
            return "\n".join(ln for ln in s.split("\n") if not any(p.search(ln) for p in compiled))

        page.markdown = clean(page.markdown)
        page.text = clean(page.text)
        return page

    return _filter


def replace(pattern: Pattern, repl: str, flags: int = 0) -> PageFilter:
    """Regex substitution applied to both Markdown and text."""
    rx = pattern if isinstance(pattern, re.Pattern) else re.compile(pattern, flags)

    def _filter(page: ExtractedPage) -> ExtractedPage:
        page.markdown = rx.sub(repl, page.markdown)
        page.text = rx.sub(repl, page.text)
        return page

    return _filter


def skip_titles(*patterns: Pattern, flags: int = re.IGNORECASE) -> PageFilter:
    """Drop pages whose title matches any pattern."""
    compiled = _compile(patterns, flags)

    def _filter(page: ExtractedPage) -> Optional[ExtractedPage]:
        return None if any(p.search(page.title) for p in compiled) else page

    return _filter


def min_length(chars: int) -> PageFilter:
    """Drop pages whose body text is shorter than ``chars`` characters."""

    def _filter(page: ExtractedPage) -> Optional[ExtractedPage]:
        return page if len(page.text.strip()) >= chars else None

    return _filter


def max_level(level: int) -> PageFilter:
    """Drop subpages deeper than ``level`` (1 = top-level pages only)."""

    def _filter(page: ExtractedPage) -> Optional[ExtractedPage]:
        return page if page.level <= level else None

    return _filter
