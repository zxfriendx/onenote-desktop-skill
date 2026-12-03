from onenote_test_data import PAGE

from onenote_desktop import convert_page


def test_full_page_markdown():
    md = convert_page(PAGE).markdown
    expected = """# Welcome **page**

## Overview

Plain with **bold** and *italic*, a [link](https://example.com/a%20b) & `code()`.

- First bullet
  1. Nested number
  2. Second number
- Second bullet
- [x] Done task
- [ ] Open task

[Important] Flagged line

```
x = 1
print(x)
```

| Name | Value |
| --- | --- |
| a\\|b | line1<br>line2 |

*[image: A diagram]*

Footer: reviewed

Second outline, lower on the page.
"""
    assert md == expected


def test_plain_text_and_title():
    page = convert_page(PAGE)
    assert page.title == "Welcome page"
    assert "Plain with bold and italic, a link & code()." in page.text
    assert "\t" in page.text  # table rows are tab-separated


def test_embed_handler_and_ocr():
    seen = []

    def handler(emb):
        seen.append(emb)
        return "assets/img.png"

    page = convert_page(PAGE, embed_handler=handler, include_ocr=True)
    assert seen[0].kind == "image" and seen[0].callback_id == "{IMG1}"
    assert "![A diagram](assets/img.png)\n\n> Text in image" in page.markdown


def test_heading_offset_and_no_title():
    md = convert_page(PAGE, heading_offset=0, include_title=False).markdown
    assert md.startswith("# Overview")


def test_inline_edge_cases():
    ns = 'xmlns:one="http://schemas.microsoft.com/office/onenote/2013/onenote"'
    xml = (f'<one:Page {ns} ID="x" name="t"><one:Outline><one:OEChildren>'
           f'<one:OE><one:T><![CDATA[a<br />b <span style="text-decoration:line-through">gone</span>'
           f' <span style="font-weight:700">x</span><span style="font-weight:700">y</span>]]></one:T></one:OE>'
           f'</one:OEChildren></one:Outline></one:Page>')
    md = convert_page(xml, include_title=False).markdown
    assert md == "a  \nb ~~gone~~ **xy**\n"


def _inline(cdata):
    ns = 'xmlns:one="http://schemas.microsoft.com/office/onenote/2013/onenote"'
    xml = (f'<one:Page {ns} ID="x" name="t"><one:Outline><one:OEChildren>'
           f'<one:OE><one:T><![CDATA[{cdata}]]></one:T></one:OE>'
           f'</one:OEChildren></one:Outline></one:Page>')
    return convert_page(xml, include_title=False).markdown.rstrip("\n")


def test_emphasis_markers_never_collide():
    b, bi = "<span style='font-weight:bold'>", "<span style='font-weight:bold;font-style:italic'>"
    assert _inline(f"{b}One </span>{bi}two</span>{b} three</span> plain") == \
        "**One *two* three** plain"
    assert _inline(f"{b}Padding</span>{b}<br>Why</span>") == "**Padding**  \n**Why**"
    assert _inline(f"{b}a </span>{b}b</span>") == "**a b**"


def test_nbsp_and_literal_tags():
    assert _inline("a&nbsp;b &lt;role&gt; x &lt; 3") == r"a b \<role> x < 3"
    # but not inside code
    assert _inline("see <span style='font-family:Consolas'>&lt;tag&gt;</span>") == "see `<tag>`"
    # an all-monospace paragraph becomes a fenced block
    assert _inline("<span style='font-family:Consolas'>&lt;tag&gt;</span>") == "```\n<tag>\n```"


def test_localized_todo_tag_is_detected_by_symbol():
    ns = 'xmlns:one="http://schemas.microsoft.com/office/onenote/2013/onenote"'
    xml = (f'<one:Page {ns} ID="x" name="t"><one:TagDef index="0" type="0" symbol="3" name="Tâche"/>'
           f'<one:TagDef index="1" type="1" symbol="13" name="Wichtig"/>'
           f'<one:Outline><one:OEChildren>'
           f'<one:OE><one:Tag index="0" completed="true"/><one:T><![CDATA[erledigt]]></one:T></one:OE>'
           f'<one:OE><one:Tag index="1"/><one:T><![CDATA[note]]></one:T></one:OE>'
           f'</one:OEChildren></one:Outline></one:Page>')
    md = convert_page(xml, include_title=False).markdown
    assert md == "- [x] erledigt\n\n[Wichtig] note\n"
