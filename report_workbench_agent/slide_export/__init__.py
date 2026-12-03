from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches, Pt

NAVY = RGBColor(28, 48, 58)
TEAL = RGBColor(24, 106, 97)
PALE = RGBColor(241, 247, 244)
INK = RGBColor(38, 57, 64)
MUTED = RGBColor(100, 119, 115)
WHITE = RGBColor(255, 255, 255)
LINE = RGBColor(220, 231, 226)


@dataclass
class Block:
    kind: str
    text: str = ""
    rows: list[list[str]] = field(default_factory=list)


@dataclass
class Section:
    title: str
    blocks: list[Block] = field(default_factory=list)


def _plain(text: str) -> str:
    text = re.sub(r"!\[([^]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    return re.sub(r"[*_~]", "", text).strip()


def _table_cells(line: str) -> list[str]:
    return [
        cell.strip().replace(r"\|", "|") for cell in line.strip().strip("|").split("|")
    ]


def _is_table_rule(cells: list[str]) -> bool:
    return bool(cells) and all(
        re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells
    )


def _parse(markdown: str) -> tuple[str, list[Section], str]:
    title = "Business brief"
    introduction: list[str] = []
    sections: list[Section] = []
    section: Section | None = None
    lines = markdown.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        heading = re.match(r"^(#{1,3})\s+(.+?)\s*#*\s*$", line)
        if heading:
            depth, heading_text = len(heading.group(1)), _plain(heading.group(2))
            if depth == 1:
                title = heading_text
            elif depth == 2:
                section = Section(heading_text)
                sections.append(section)
            elif section is not None:
                section.blocks.append(Block("subheading", heading_text))
            index += 1
            continue
        if not line:
            index += 1
            continue
        if line.startswith("|"):
            rows = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                cells = _table_cells(lines[index].strip())
                if not _is_table_rule(cells):
                    rows.append([_plain(cell) for cell in cells])
                index += 1
            if rows:
                (section.blocks if section else []).append(
                    Block("table", rows=rows)
                ) if section else None
            continue
        bullet = re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)(.*)$", line)
        if bullet:
            block = Block("bullet", _plain(bullet.group(1)))
        else:
            parts = [line]
            index += 1
            while index < len(lines):
                following = lines[index].strip()
                if (
                    not following
                    or following.startswith("|")
                    or re.match(r"^#{1,3}\s+", following)
                    or re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)", following)
                ):
                    break
                parts.append(following)
                index += 1
            block = Block("paragraph", _plain(" ".join(parts)))
            (section.blocks if section else introduction).append(
                block if section else block.text
            )
            continue
        (section.blocks if section else introduction).append(
            block if section else block.text
        )
        index += 1
    return title, sections, " ".join(introduction)


def _source_names(evidence: list[dict] | None) -> list[str]:
    names: list[str] = []
    for item in evidence or []:
        name = item.get("name") or (item.get("source") or {}).get("name")
        if name and name not in names:
            names.append(str(name))
    return names


def _summary(sections: list[Section], introduction: str) -> str:
    candidate = ""
    for section in sections:
        heading = section.title.casefold()
        if any(
            word in heading
            for word in ("summary", "finding", "conclusion", "摘要", "结论", "发现")
        ):
            for block in section.blocks:
                if block.kind in {"paragraph", "bullet"} and block.text:
                    candidate = block.text
                    break
        if candidate:
            break
    for section in sections:
        if candidate:
            break
        for block in section.blocks:
            if block.kind in {"paragraph", "bullet"} and block.text:
                candidate = block.text
                break
    candidate = candidate or introduction
    if len(candidate) > 260:
        candidate = candidate[:257].rsplit(" ", 1)[0].rstrip("，。；,;:") + "…"
    return candidate


def _add_text(
    slide,
    text: str,
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    size: float = 16,
    color=INK,
    bold: bool = False,
    bullet: bool = False,
):
    shape = slide.shapes.add_textbox(
        Inches(x), Inches(y), Inches(width), Inches(height)
    )
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = Inches(0.04)
    frame.margin_right = Inches(0.04)
    frame.margin_top = Inches(0.01)
    frame.margin_bottom = Inches(0.01)
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    paragraph.font.name = "Aptos"
    paragraph.font.size = Pt(size)
    paragraph.font.bold = bold
    paragraph.font.color.rgb = color
    if bullet:
        paragraph.level = 0
        paragraph.text = "•  " + text
    return shape


def _add_footer(slide, sources: list[str], page: int):
    note = "Source: " + (", ".join(sources) if sources else "report evidence")
    if len(note) > 105:
        note = note[:102].rstrip() + "…"
    line = slide.shapes.add_shape(
        1, Inches(0.62), Inches(7.03), Inches(12.05), Inches(0.012)
    )
    line.fill.solid()
    line.fill.fore_color.rgb = LINE
    line.line.fill.background()
    _add_text(slide, note, 0.7, 7.08, 11.2, 0.22, size=9, color=MUTED)
    _add_text(slide, f"{page:02d}", 12.0, 7.06, 0.55, 0.24, size=9, color=MUTED)


def _new_slide(prs: Presentation, title: str, sources: list[str], page: int):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    background = slide.background.fill
    background.solid()
    background.fore_color.rgb = PALE
    header = slide.shapes.add_shape(
        1, Inches(0), Inches(0), Inches(13.333), Inches(1.22)
    )
    header.fill.solid()
    header.fill.fore_color.rgb = NAVY
    header.line.fill.background()
    accent = slide.shapes.add_shape(
        1, Inches(0.58), Inches(0.43), Inches(0.075), Inches(0.42)
    )
    accent.fill.solid()
    accent.fill.fore_color.rgb = TEAL
    accent.line.fill.background()
    _add_text(slide, title, 0.82, 0.31, 11.85, 0.64, size=25, color=WHITE, bold=True)
    card = slide.shapes.add_shape(
        1, Inches(0.58), Inches(1.48), Inches(12.17), Inches(5.3)
    )
    card.fill.solid()
    card.fill.fore_color.rgb = WHITE
    card.line.color.rgb = LINE
    _add_footer(slide, sources, page)
    return slide


def _chunks(text: str, limit: int = 420) -> list[str]:
    if len(text) <= limit:
        return [text]
    sentences = re.split(r"(?<=[.!?。！？])\s+", text)
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        while len(sentence) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(sentence[:limit])
            sentence = sentence[limit:]
        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > limit:
            chunks.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _block_height(text: str, size: int) -> float:
    lines = max(1, math.ceil(len(text) / (85 if size >= 15 else 115)))
    return max(0.34, lines * (size / 72 * 1.45) + 0.1)


def _add_table(slide, rows: list[list[str]], y: float) -> float:
    columns = max(len(row) for row in rows)
    normalized = [row + [""] * (columns - len(row)) for row in rows]
    row_count = len(normalized)
    x, width = 0.9, 11.55
    font_size = 11 if columns < 5 else 8
    row_heights = [
        max(
            0.42,
            math.ceil(max(map(len, row), default=0) / (95 if columns < 5 else 55))
            * 0.22,
        )
        for row in normalized
    ]
    height = sum(row_heights)
    table = slide.shapes.add_table(
        row_count, columns, Inches(x), Inches(y), Inches(width), Inches(height)
    ).table
    for column in table.columns:
        column.width = Inches(width / columns)
    for row_index, values in enumerate(normalized):
        table.rows[row_index].height = Inches(row_heights[row_index])
        for column_index, value in enumerate(values):
            cell = table.cell(row_index, column_index)
            cell.text = value
            cell.margin_left = Inches(0.07)
            cell.margin_right = Inches(0.05)
            cell.margin_top = Inches(0.02)
            cell.margin_bottom = Inches(0.02)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = (
                NAVY if row_index == 0 else (PALE if row_index % 2 == 0 else WHITE)
            )
            for paragraph in cell.text_frame.paragraphs:
                paragraph.font.name = "Aptos"
                paragraph.font.size = Pt(font_size)
                paragraph.font.bold = row_index == 0
                paragraph.font.color.rgb = WHITE if row_index == 0 else INK
    return y + height + 0.18


def _render_section(
    prs: Presentation, section: Section, sources: list[str], page: int
) -> int:
    slide = _new_slide(prs, section.title, sources, page)
    y = 1.78
    content_bottom = 6.55
    for block in section.blocks:
        if block.kind == "table":
            header, *data = block.rows
            for start in range(0, max(1, len(data)), 10):
                rows = [header, *data[start : start + 10]]
                estimated_height = sum(
                    max(0.42, math.ceil(max(map(len, row), default=0) / 55) * 0.22)
                    for row in rows
                )
                if y + estimated_height > content_bottom and y > 1.8:
                    page += 1
                    slide = _new_slide(
                        prs, section.title + " · continued", sources, page
                    )
                    y = 1.78
                y = _add_table(slide, rows, y)
            continue
        size = 18 if block.kind == "subheading" else 15
        color = TEAL if block.kind == "subheading" else INK
        for chunk in _chunks(block.text):
            height = _block_height(chunk, size)
            if y + height > content_bottom and y > 1.8:
                page += 1
                slide = _new_slide(prs, section.title + " · continued", sources, page)
                y = 1.78
            _add_text(
                slide,
                chunk,
                0.92,
                y,
                11.45,
                height,
                size=size,
                color=color,
                bold=block.kind == "subheading",
                bullet=block.kind == "bullet",
            )
            y += height + 0.1
    return page


def export_pptx(markdown: str, title: str, evidence: list[dict] | None = None) -> bytes:
    """Create a concise PowerPoint deck from a report's Markdown and evidence."""
    _, sections, introduction = _parse(markdown)
    sources = _source_names(evidence)
    summary = _summary(sections, introduction)
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    prs.core_properties.title = title
    prs.core_properties.subject = "Business brief presentation"

    cover = prs.slides.add_slide(prs.slide_layouts[6])
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = NAVY
    strip = cover.shapes.add_shape(1, Inches(0), Inches(0), Inches(0.18), Inches(7.5))
    strip.fill.solid()
    strip.fill.fore_color.rgb = TEAL
    strip.line.fill.background()
    _add_text(
        cover,
        "BUSINESS BRIEF",
        0.9,
        1.15,
        10.9,
        0.38,
        size=14,
        color=RGBColor(127, 201, 183),
        bold=True,
    )
    _add_text(cover, title, 0.9, 1.75, 11.5, 1.35, size=36, color=WHITE, bold=True)
    if summary:
        _add_text(cover, summary, 0.95, 3.55, 10.9, 1.8, size=20, color=WHITE)
    if sources:
        _add_text(
            cover,
            "Source notes: " + ", ".join(sources),
            0.95,
            6.55,
            11.1,
            0.42,
            size=11,
            color=RGBColor(191, 211, 204),
        )
    page = 2
    for section in sections:
        page = _render_section(prs, section, sources, page) + 1

    output = io.BytesIO()
    prs.save(output)
    return output.getvalue()


__all__ = ["export_pptx"]
