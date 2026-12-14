from __future__ import annotations

import base64
import io
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches
from docx.shared import RGBColor
from markdown_it import MarkdownIt
from PIL import Image


class _MarkdownHtmlParser(HTMLParser):
    _void_tags = {"br", "hr", "img"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = {"tag": "root", "attrs": {}, "children": []}
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": dict(attrs), "children": []}
        self.stack[-1]["children"].append(node)
        if tag not in self._void_tags:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1]["children"].append({"tag": tag, "attrs": dict(attrs), "children": []})

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index]["tag"] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1]["children"].append(data)


def _text(node: dict) -> str:
    return "".join(child if isinstance(child, str) else _text(child) for child in node["children"])


def _image_bytes(source: str) -> bytes | None:
    match = re.fullmatch(r"data:image/[^;,]+;base64,([A-Za-z0-9+/=\s]+)", source)
    if not match:
        return None
    try:
        raw = base64.b64decode(match.group(1), validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            converted = image.convert("RGBA" if "A" in image.getbands() else "RGB")
            output = io.BytesIO()
            converted.save(output, format="PNG")
            return output.getvalue()
    except (ValueError, OSError):
        return None


def _append_hyperlink_run(run, hyperlink):
    if hyperlink is None:
        return
    run._r.getparent().remove(run._r)
    hyperlink.append(run._r)
    run.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)
    run.underline = True


def _valid_external_url(href: str) -> bool:
    try:
        parsed = urlsplit(href)
    except ValueError:
        return False
    scheme = parsed.scheme.lower()
    return (
        scheme in {"http", "https"} and bool(parsed.netloc)
    ) or (scheme == "mailto" and bool(parsed.path))


def _add_inline(paragraph, node, bold=False, italic=False, code=False, hyperlink=None):
    if isinstance(node, str):
        if node:
            run = paragraph.add_run(node)
            if bold:
                run.bold = True
            if italic:
                run.italic = True
            if code:
                run.font.name = "Consolas"
            _append_hyperlink_run(run, hyperlink)
        return

    tag = node["tag"]
    if tag == "a":
        href = node["attrs"].get("href", "")
        if _valid_external_url(href):
            external_link = OxmlElement("w:hyperlink")
            relationship_id = paragraph.part.relate_to(href, RT.HYPERLINK, is_external=True)
            external_link.set(qn("r:id"), relationship_id)
            paragraph._p.append(external_link)
            _add_inline_children(paragraph, node, bold, italic, code, external_link)
        else:
            _add_inline_children(paragraph, node, bold, italic, code, hyperlink)
        return
    if tag == "img":
        image = _image_bytes(node["attrs"].get("src", ""))
        if image:
            run = paragraph.add_run()
            run.add_picture(io.BytesIO(image), width=Inches(5.5))
            _append_hyperlink_run(run, hyperlink)
        elif node["attrs"].get("alt"):
            run = paragraph.add_run(node["attrs"]["alt"])
            _append_hyperlink_run(run, hyperlink)
        return
    if tag == "br":
        run = paragraph.add_run()
        run.add_break()
        _append_hyperlink_run(run, hyperlink)
        return
    _add_inline_children(
        paragraph,
        node,
        bold=bold or tag in {"strong", "b"},
        italic=italic or tag in {"em", "i"},
        code=code or tag == "code",
        hyperlink=hyperlink,
    )


def _add_inline_children(paragraph, node, bold=False, italic=False, code=False, hyperlink=None):
    for child in node["children"]:
        _add_inline(paragraph, child, bold=bold, italic=italic, code=code, hyperlink=hyperlink)


def _rows(node: dict) -> list[dict]:
    if node["tag"] == "tr":
        return [node]
    return [row for child in node["children"] if isinstance(child, dict) for row in _rows(child)]


def _table_cells(row: dict) -> list[dict]:
    return [child for child in row["children"]
            if isinstance(child, dict) and child["tag"] in {"td", "th"}]


def _add_table(document, node):
    rows = _rows(node)
    cell_rows = [_table_cells(row) for row in rows]
    column_count = max((len(row) for row in cell_rows), default=0)
    if not column_count:
        return
    table = document.add_table(rows=1, cols=column_count)
    table.style = "Table Grid"
    for row_index, cells in enumerate(cell_rows):
        target = table.rows[0] if row_index == 0 else table.add_row()
        for column_index, source in enumerate(cells):
            paragraph = target.cells[column_index].paragraphs[0]
            _add_inline_children(paragraph, source, bold=source["tag"] == "th")


def _add_list(document, node, depth=0):
    style_base = "List Number" if node["tag"] == "ol" else "List Bullet"
    style = style_base if depth == 0 else f"{style_base} {min(depth + 1, 3)}"
    style_num_id = document.styles[style]._element.pPr.numPr.numId.val
    numbering = document.part.numbering_part.element
    style_num = numbering.num_having_numId(style_num_id)
    list_num = numbering.add_num(style_num.abstractNumId.val)
    start = int(node["attrs"].get("start", "1")) if node["tag"] == "ol" else 1
    if start != 1:
        list_num.add_lvlOverride(0).add_startOverride(start)
    for item in (child for child in node["children"]
                 if isinstance(child, dict) and child["tag"] == "li"):
        paragraph = document.add_paragraph(style=style)
        num_properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        num_properties.get_or_add_ilvl().val = 0
        num_properties.get_or_add_numId().val = list_num.numId
        nested = []
        for child in item["children"]:
            if isinstance(child, dict) and child["tag"] in {"ul", "ol"}:
                nested.append(child)
            elif isinstance(child, dict) and child["tag"] == "p":
                _add_inline_children(paragraph, child)
            else:
                _add_inline(paragraph, child)
        for nested_list in nested:
            _add_list(document, nested_list, depth + 1)


def _add_blocks(document, nodes, quote_depth=0):
    for node in nodes:
        if isinstance(node, str) or node["tag"] in {"thead", "tbody", "tfoot"}:
            continue
        tag = node["tag"]
        if re.fullmatch(r"h[1-6]", tag):
            paragraph = document.add_heading(level=int(tag[1]))
            _add_inline_children(paragraph, node)
        elif tag == "p":
            paragraph = document.add_paragraph(style="Quote" if quote_depth else None)
            _add_inline_children(paragraph, node)
        elif tag in {"ul", "ol"}:
            _add_list(document, node)
        elif tag == "table":
            _add_table(document, node)
        elif tag == "blockquote":
            _add_blocks(document, node["children"], quote_depth + 1)
        elif tag == "pre":
            paragraph = document.add_paragraph(style="No Spacing")
            run = paragraph.add_run(_text(node))
            run.font.name = "Consolas"
        elif tag == "hr":
            document.add_paragraph("—")
        else:
            _add_blocks(document, node["children"], quote_depth)


def export_docx(markdown: str, title: str) -> bytes:
    """Convert report Markdown with tables and embedded images to DOCX bytes."""
    document = Document()
    document.core_properties.title = title
    rendered = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").render(markdown)
    parser = _MarkdownHtmlParser()
    parser.feed(rendered)
    parser.close()
    blocks = parser.root["children"]
    if not any(
        isinstance(node, dict) and node["tag"] == "h1" and _text(node).strip() == title.strip()
        for node in blocks
    ):
        document.add_heading(title, level=0)
    _add_blocks(document, blocks)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()
