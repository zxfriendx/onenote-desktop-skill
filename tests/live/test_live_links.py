"""Live: onenote: links between pages become relative links on export."""

from onenote_desktop import Exporter, Extractor


def test_export_rewrites_internal_links(client, writer, section, tmp_path):
    target_id = writer.create_page(section[0], "# Target page\n\nhello")
    link = client.hyperlink(target_id)
    assert link.startswith("onenote:") and "page-id=" in link
    writer.create_page(section[0], f"# Source page\n\nsee [the target]({link}) and "
                                   f"[a website](https://example.com)")
    Exporter(Extractor(client), tmp_path).export([section[1]])
    sec_dir = tmp_path / "LiveTestNotebook" / section[1].split("/")[-1]
    md = (sec_dir / "Source page.md").read_text(encoding="utf-8")
    assert "[the target](Target%20page.md)" in md
    assert "[a website](https://example.com)" in md
