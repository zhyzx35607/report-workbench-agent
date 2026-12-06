from __future__ import annotations

import re
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.text.run import Run


def convert_docx(raw: bytes) -> dict:
    """将 DOCX 正文转为 Markdown，并返回需保存的图片资源。"""
    try:
        document = Document(BytesIO(raw))
    except (BadZipFile, PackageNotFoundError, KeyError, ValueError) as exc:
        raise ValueError("无法读取文件，请选择有效的 DOCX 文档。") from exc

    images: list[dict] = []
    limitations: list[str] = ["页面尺寸、页边距、分页与分栏等复杂排版不会保留。"]
    counts = {"headings": 0, "paragraphs": 0, "list_items": 0, "tables": 0, "table_rows": 0}
    numbering = _numbering_formats(document)
    markdown: list[str] = []
    previous_was_list = False
    first_heading = ""
    first_title = ""

    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            rendered, heading_level, list_info = _render_paragraph(block, images, limitations, numbering)
            if not rendered.strip():
                continue
            title_text = block.text.strip()
            style_name = block.style.name if block.style else ""
            if style_name.casefold() == "title" and not first_title:
                first_title = title_text
            if heading_level == 1 and not first_heading:
                first_heading = title_text
            if heading_level:
                counts["headings"] += 1
                if previous_was_list:
                    markdown.append("")
                markdown.append(f"{'#' * heading_level} {rendered.strip()}")
                markdown.append("")
                previous_was_list = False
            elif list_info:
                counts["list_items"] += 1
                if not previous_was_list and markdown and markdown[-1] != "":
                    markdown.append("")
                marker, level = list_info
                markdown.append(f"{'  ' * level}{marker} {rendered.strip()}")
                previous_was_list = True
            else:
                counts["paragraphs"] += 1
                if previous_was_list:
                    markdown.append("")
                markdown.extend((rendered.strip(), ""))
                previous_was_list = False
        else:
            if previous_was_list:
                markdown.append("")
            table_markdown, row_count = _render_table(block, images, limitations, numbering)
            if table_markdown:
                counts["tables"] += 1
                counts["table_rows"] += row_count
                markdown.extend((table_markdown, ""))
            previous_was_list = False

    if _has_nonempty_headers_or_footers(document):
        _add_limitation(limitations, "页眉与页脚不导入。")
    if "w:ins" in document.element.body.xml or "w:del" in document.element.body.xml:
        _add_limitation(limitations, "修订标记不会合并，正文按当前可见内容转换。")
    if "w:hyperlink" in document.element.body.xml:
        _add_limitation(limitations, "超链接仅保留显示文字，链接目标不保留。")

    title = (document.core_properties.title or first_title or first_heading or "导入的 Word 报告").strip()
    title = title[:120] or "导入的 Word 报告"
    content = "\n".join(markdown).strip()
    if not content:
        raise ValueError("Word 文档没有可导入的正文内容。")
    summary = {
        **counts,
        "images": len(images),
        "limitations": limitations,
    }
    return {
        "title": title,
        "markdown": content,
        "images": images,
        "summary": summary,
    }


def _render_paragraph(paragraph, images: list[dict], limitations: list[str], numbering: dict):
    parts: list[str] = []
    for child in paragraph._p:
        if child.tag == qn("w:r"):
            parts.extend(_render_run(Run(child, paragraph), images, limitations))
        elif child.tag == qn("w:hyperlink"):
            for run_element in child:
                if run_element.tag == qn("w:r"):
                    parts.extend(_render_run(Run(run_element, paragraph), images, limitations))
        elif child.tag in {qn("w:bookmarkStart"), qn("w:bookmarkEnd"), qn("w:pPr")}:
            continue
        elif child.tag in {qn("w:proofErr"), qn("w:commentRangeStart"), qn("w:commentRangeEnd")}:
            if "w:commentRange" in child.tag:
                _add_limitation(limitations, "批注与审阅标记不导入。")
        else:
            _add_limitation(limitations, "文本框等复杂对象不导入。")

    text = "".join(parts)
    style_name = paragraph.style.name if paragraph.style else ""
    heading_level = _heading_level(style_name)
    list_info = None if heading_level else _list_info(paragraph, style_name, numbering)
    return text, heading_level, list_info


def _render_run(run: Run, images: list[dict], limitations: list[str]) -> list[str]:
    parts: list[str] = []
    for child in run._r:
        if child.tag == qn("w:t"):
            value = _escape_markdown(child.text or "")
            if value:
                character_style = run.style
                bold = run.bold is True or (
                    run.bold is None and character_style is not None and character_style.font.bold is True
                )
                italic = run.italic is True or (
                    run.italic is None and character_style is not None and character_style.font.italic is True
                )
                if bold and italic:
                    value = f"***{value}***"
                elif bold:
                    value = f"**{value}**"
                elif italic:
                    value = f"*{value}*"
                parts.append(value)
        elif child.tag == qn("w:tab"):
            parts.append("    ")
        elif child.tag in {qn("w:br"), qn("w:cr")}:
            parts.append("  \n")
        elif child.tag == qn("w:drawing"):
            parts.extend(_render_drawing(child, run, images, limitations))
        elif child.tag == qn("w:pict"):
            parts.extend(_render_drawing(child, run, images, limitations))
        elif child.tag in {qn("w:rPr"), qn("w:lastRenderedPageBreak")}:
            continue
        else:
            _add_limitation(limitations, "文本框等复杂对象不导入。")
    return parts


def _render_drawing(drawing, run: Run, images: list[dict], limitations: list[str]) -> list[str]:
    blips = [element for element in drawing.iter() if element.tag == qn("a:blip")]
    if not blips:
        _add_limitation(limitations, "图表、SmartArt 等复杂图形对象不导入。")
        return []
    if any(element.tag == qn("wp:anchor") for element in drawing.iter()):
        _add_limitation(limitations, "浮动图片按文档顺序转为行内图片，定位与环绕方式不保留。")

    rendered = []
    for blip in blips:
        relationship_id = blip.get(qn("r:embed"))
        if not relationship_id:
            _add_limitation(limitations, "外部链接图片不导入。")
            continue
        image_part = run.part.related_parts.get(relationship_id)
        if image_part is None or not image_part.content_type.startswith("image/"):
            _add_limitation(limitations, "无法读取的图片资源不导入。")
            continue
        index = len(images)
        filename = PurePosixPath(str(image_part.partname)).name or f"图片-{index + 1}"
        alt = _drawing_alt(drawing) or f"图片 {index + 1}"
        images.append({
            "filename": filename,
            "media_type": image_part.content_type,
            "content": image_part.blob,
            "alt": alt,
        })
        rendered.append(f"![{_escape_markdown(alt)}](docx-image:{index})")
    return rendered


def _render_table(table, images: list[dict], limitations: list[str], numbering: dict) -> tuple[str, int]:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = []
        seen_cells = set()
        for cell in row.cells:
            if id(cell._tc) in seen_cells:
                _add_limitation(limitations, "合并单元格以普通表格形式导入，原有合并样式不保留。")
            seen_cells.add(id(cell._tc))
            if cell.tables:
                _add_limitation(limitations, "表格内嵌套表格不导入。")
            paragraphs = []
            for paragraph in cell.paragraphs:
                rendered, _, _ = _render_paragraph(paragraph, images, limitations, numbering)
                if rendered.strip():
                    paragraphs.append(rendered.strip().replace("\n", " "))
            cells.append(" ".join(paragraphs))
        rows.append(cells)
    if not rows:
        return "", 0

    width = max(map(len, rows))
    rows = [row + [""] * (width - len(row)) for row in rows]
    header = "| " + " | ".join(rows[0]) + " |"
    separator = "| " + " | ".join("---" for _ in range(width)) + " |"
    body = ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join([header, separator, *body]), len(rows)


def _heading_level(style_name: str) -> int:
    match = re.fullmatch(r"(?:Heading|标题)\s*([1-6])", style_name.strip(), re.IGNORECASE)
    return int(match.group(1)) if match else 0


def _list_info(paragraph, style_name: str, numbering: dict) -> tuple[str, int] | None:
    num_id = None
    level = 0
    properties = paragraph._p.pPr
    if properties is not None and properties.numPr is not None:
        num_properties = properties.numPr
        if num_properties.numId is not None:
            num_id = num_properties.numId.val
        if num_properties.ilvl is not None:
            level = num_properties.ilvl.val
    style_match = re.match(r"List\s+(Bullet|Number)(?:\s+(\d+))?", style_name, re.IGNORECASE)
    if style_match:
        kind = "bullet" if style_match.group(1).casefold() == "bullet" else "number"
        if style_match.group(2):
            level = max(level, int(style_match.group(2)) - 1)
        return ("-" if kind == "bullet" else "1."), level
    if num_id is None:
        return None
    fmt = numbering.get(num_id, {}).get(level, "decimal")
    return ("-" if fmt == "bullet" else "1."), level


def _numbering_formats(document) -> dict[int, dict[int, str]]:
    numbering = document.part.numbering_part.element
    abstract_formats = {}
    for abstract in numbering.iterchildren(qn("w:abstractNum")):
        abstract_id = int(abstract.get(qn("w:abstractNumId"), "0"))
        formats = {}
        for level in abstract.iterchildren(qn("w:lvl")):
            ilvl = int(level.get(qn("w:ilvl"), "0"))
            num_format = next((item.get(qn("w:val")) for item in level if item.tag == qn("w:numFmt")), "decimal")
            formats[ilvl] = num_format
        abstract_formats[abstract_id] = formats
    result = {}
    for num in numbering.iterchildren(qn("w:num")):
        num_id = int(num.get(qn("w:numId"), "0"))
        abstract_id = next((int(item.get(qn("w:val"), "0")) for item in num if item.tag == qn("w:abstractNumId")), 0)
        result[num_id] = abstract_formats.get(abstract_id, {})
    return result


def _drawing_alt(drawing) -> str:
    for element in drawing.iter():
        if element.tag == qn("wp:docPr"):
            return (element.get("descr") or element.get("title") or "").strip()
    return ""


def _has_nonempty_headers_or_footers(document) -> bool:
    for section in document.sections:
        if any(paragraph.text.strip() for paragraph in section.header.paragraphs + section.footer.paragraphs):
            return True
    return False


def _escape_markdown(value: str) -> str:
    return re.sub(r"([\\`*_{}\[\]|#>+\-])", r"\\\1", value.replace("\r", ""))


def _add_limitation(limitations: list[str], message: str) -> None:
    if message not in limitations:
        limitations.append(message)
