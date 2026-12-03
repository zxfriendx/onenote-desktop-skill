"""Example filters. Use from the CLI:

    onenote-extract export -o out --filter examples/my_filters.py:strip_footer \
                                  --filter examples/my_filters.py:redact_emails

or from Python:

    from onenote_extractor import Extractor
    from my_filters import strip_footer, redact_emails
    Extractor(filters=[strip_footer, redact_emails])
"""

import re

from onenote_extractor import filters

# Remove a status checklist kept at the bottom of pages, e.g.
#   - [x] Drafted
#   - [ ] Reviewed
#   Status: published 2024-05-01
strip_footer = filters.strip_trailing_lines(
    r"^- \[[ x]\] (Drafted|Reviewed|Published)\b",
    r"^Status:",
)

# Skip scratch pages.
skip_scratch = filters.skip_titles(r"^(Untitled|Scratch|TODO)\b")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def redact_emails(page):
    """Custom filter: replace e-mail addresses before sharing an export."""
    page.markdown = _EMAIL.sub("[email]", page.markdown)
    page.text = _EMAIL.sub("[email]", page.text)
    return page


def tag_by_section(page):
    """Custom filter: stash extra metadata for your own downstream code."""
    page.meta["top_section"] = page.section_path.split("/")[-1]
    return page
