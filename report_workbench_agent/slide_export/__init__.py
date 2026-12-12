from __future__ import annotations

import base64
import io
import json
import math
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from report_workbench_agent.brand_kit import normalize_brand_kit
from report_workbench_agent.source_footnotes import prepare_source_footnotes

NAVY = RGBColor(28, 48, 58)
TEAL = RGBColor(24, 106, 97)
PALE = RGBColor(241, 247, 244)
INK = RGBColor(38, 57, 64)
MUTED = RGBColor(100, 119, 115)
WHITE = RGBColor(255, 255, 255)
LINE = RGBColor(220, 231, 226)
SOURCE_CITATION = re.compile(r"@@CITE:(\d+):(\d+)@@")
SOURCE_FOOTNOTE_LINK = re.compile(
    r'(?:<a id="source-(?P<anchor>\d+)-ref"></a>)?'
    r'\[(?P<number>\d+)\]\(#source-(?P<source_id>\d+)\)'
)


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
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        preceding_slashes = len(line[:-1]) - len(line[:-1].rstrip("\\"))
        if preceding_slashes % 2 == 0:
            line = line[:-1]
    cells: list[str] = []
    current: list[str] = []
    index = 0
    while index < len(line):
        character = line[index]
        escaped_punctuation = (
            character == "\\"
            and index + 1 < len(line)
            and line[index + 1] in {"\\", "|"}
        )
        if escaped_punctuation:
            current.append(line[index + 1])
            index += 2
            continue
        if character == "|":
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(character)
        index += 1
    cells.append("".join(current).strip())
    return cells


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


def _source_entries(evidence: list[dict] | None) -> list[dict[str, str | int]]:
    entries = []
    for index, item in enumerate(evidence or [], 1):
        if not isinstance(item, dict):
            continue
        nested = item.get("source")
        nested = nested if isinstance(nested, dict) else {}
        name = (
            item.get("name") or item.get("title") or item.get("source_name")
            or nested.get("name") or nested.get("title")
        )
        url = (
            item.get("url") or item.get("href") or item.get("link")
            or nested.get("url") or nested.get("href") or nested.get("link")
        )
        entries.append({
            "index": index,
            "name": str(name or url or f"Source {index}"),
            "url": str(url) if url else "",
        })
    return entries


def _source_names(evidence: list[dict] | None) -> list[str]:
    names = []
    for entry in _source_entries(evidence):
        name = str(entry["name"])
        if name not in names:
            names.append(name)
    return names


def _prepare_citations(
    markdown: str, sources: list[dict] | None
) -> tuple[str, list[dict[str, str | int]], dict[int, int]]:
    prepared, footnotes = prepare_source_footnotes(markdown, sources or [])
    citation_numbers = {
        int(str(footnote["id"]).removeprefix("source-")): int(footnote["number"])
        for footnote in footnotes
    }

    def replace_link(match: re.Match) -> str:
        source_id = int(match.group("source_id"))
        number = int(match.group("number"))
        anchor = match.group("anchor")
        if (
            citation_numbers.get(source_id) != number
            or (anchor is not None and int(anchor) != source_id)
        ):
            return match.group(0)
        return f"@@CITE:{source_id}:{number}@@"

    tokenized = SOURCE_FOOTNOTE_LINK.sub(replace_link, prepared)
    source_entries = [
        {
            "index": int(str(footnote["id"]).removeprefix("source-")),
            "number": int(footnote["number"]),
            "name": str(footnote["name"]),
            "url": str(footnote["url"]),
        }
        for footnote in footnotes
    ]
    return tokenized, source_entries, citation_numbers


def _safe_source_url(value: object) -> str:
    url = str(value or "").strip()
    if not url or any(ord(character) < 32 or ord(character) == 127 for character in url):
        return ""
    try:
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return ""
        parsed.port
    except ValueError:
        return ""
    return url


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


def _findings(sections: list[Section], introduction: str) -> list[str]:
    findings = []
    for section in sections:
        if not any(
            word in section.title.casefold()
            for word in ("summary", "finding", "conclusion", "摘要", "结论", "发现")
        ):
            continue
        findings.extend(
            block.text for block in section.blocks
            if block.kind in {"paragraph", "bullet"} and block.text
        )
    if not findings:
        summary = _summary(sections, introduction)
        return [summary] if summary else []
    return [
        finding[:162].rsplit(" ", 1)[0].rstrip("，。；,;:") + "…"
        if len(finding) > 165 else finding
        for finding in findings[:4]
    ]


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
    citation_numbers: dict[int, int] | None = None,
    citation_runs: list | None = None,
    external_link: str | None = None,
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
    paragraph.font.name = "Aptos"
    paragraph.font.size = Pt(size)
    paragraph.font.bold = bold
    paragraph.font.color.rgb = color
    if bullet:
        text = "•  " + text
    _set_paragraph_text(paragraph, text, citation_numbers, citation_runs)
    if external_link and paragraph.runs:
        paragraph.runs[0].hyperlink.address = external_link
    return shape


def _set_paragraph_text(
    paragraph,
    text: str,
    citation_numbers: dict[int, int] | None,
    citation_runs: list | None,
):
    matches = [
        match for match in SOURCE_CITATION.finditer(text)
        if citation_numbers
        and citation_numbers.get(int(match.group(1))) == int(match.group(2))
    ]
    if not matches:
        paragraph.text = text
        return
    paragraph.text = ""
    position = 0
    for match in matches:
        if position < match.start():
            paragraph.add_run().text = text[position : match.start()]
        source_id = int(match.group(1))
        display_number = int(match.group(2))
        run = paragraph.add_run()
        run.text = f"[{display_number}]"
        run.font.color.rgb = TEAL
        run.font.underline = True
        if citation_runs is not None:
            citation_runs.append((run, source_id))
        position = match.end()
    if position < len(text):
        paragraph.add_run().text = text[position:]


def _link_run_to_slide(run, source_slide, target_slide):
    relationship_id = source_slide.part.relate_to(target_slide.part, RT.SLIDE)
    hyperlink = OxmlElement("a:hlinkClick")
    hyperlink.set(qn("r:id"), relationship_id)
    hyperlink.set("action", "ppaction://hlinksldjump")
    run._r.get_or_add_rPr().append(hyperlink)


def _brand_color(brand_kit: dict | None, field: str, default):
    if not brand_kit:
        return default
    return RGBColor.from_string(brand_kit[field].lstrip("#"))


def _add_footer(slide, sources: list[str], page: int, brand_kit: dict | None = None):
    note = "Source: " + (", ".join(sources) if sources else "report evidence")
    if len(note) > 105:
        note = note[:102].rstrip() + "…"
    if brand_kit and brand_kit["footer_text"]:
        line_y = 6.82
        footer_color = _brand_color(brand_kit, "primary_color", NAVY)
        _add_text(
            slide,
            brand_kit["footer_text"],
            0.7,
            6.85,
            11.9,
            0.36,
            size=9,
            color=footer_color,
        )
        source_y = 7.24
    else:
        line_y = 7.03
        source_y = 7.08
    line = slide.shapes.add_shape(
        1, Inches(0.62), Inches(line_y), Inches(12.05), Inches(0.012)
    )
    line.fill.solid()
    line.fill.fore_color.rgb = LINE
    line.line.fill.background()
    _add_text(slide, note, 0.7, source_y, 11.2, 0.2, size=8 if brand_kit else 9, color=MUTED)
    _add_text(slide, f"{page:02d}", 12.0, source_y - 0.02, 0.55, 0.24, size=9, color=MUTED)


def _new_slide(
    prs: Presentation,
    title: str,
    sources: list[str],
    page: int,
    brand_kit: dict | None = None,
):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    background = slide.background.fill
    background.solid()
    background.fore_color.rgb = PALE
    header = slide.shapes.add_shape(
        1, Inches(0), Inches(0), Inches(13.333), Inches(1.22)
    )
    header.fill.solid()
    header.fill.fore_color.rgb = _brand_color(brand_kit, "primary_color", NAVY)
    header.line.fill.background()
    accent = slide.shapes.add_shape(
        1, Inches(0.58), Inches(0.43), Inches(0.075), Inches(0.42)
    )
    accent.fill.solid()
    accent.fill.fore_color.rgb = _brand_color(brand_kit, "accent_color", TEAL)
    accent.line.fill.background()
    _add_text(slide, title, 0.82, 0.31, 11.85, 0.64, size=25, color=WHITE, bold=True)
    card = slide.shapes.add_shape(
        1, Inches(0.58), Inches(1.48), Inches(12.17), Inches(5.3)
    )
    card.fill.solid()
    card.fill.fore_color.rgb = WHITE
    card.line.color.rgb = LINE
    _add_footer(slide, sources, page, brand_kit)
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


def _add_table(
    slide,
    rows: list[list[str]],
    y: float,
    *,
    compact: bool = False,
    citation_numbers: dict[int, int] | None = None,
    citation_runs: list | None = None,
) -> float:
    columns = max(len(row) for row in rows)
    normalized = [row + [""] * (columns - len(row)) for row in rows]
    row_count = len(normalized)
    x, width = 0.9, 11.55
    font_size = (10 if compact else 11) if columns < 5 else 8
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
                _set_paragraph_text(paragraph, value, citation_numbers, citation_runs)
                paragraph.font.name = "Aptos"
                paragraph.font.size = Pt(font_size)
                paragraph.font.bold = row_index == 0
                paragraph.font.color.rgb = WHITE if row_index == 0 else INK
    return y + height + 0.18


def _render_section(
    prs: Presentation,
    section: Section,
    sources: list[str],
    page: int,
    *,
    slide_title: str,
    layout: str,
    notes: str,
    brand_kit: dict | None = None,
    citation_numbers: dict[int, int] | None = None,
    citation_refs: list | None = None,
) -> int:
    compact = layout in {"compact", "table"}
    slide = _new_slide(prs, slide_title, sources, page, brand_kit)
    _add_notes(slide, notes)
    y = 1.72 if compact else 1.78
    content_bottom = 6.7 if compact else 6.55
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
                        prs, slide_title + " · continued", sources, page, brand_kit
                    )
                    _add_notes(slide, notes)
                    y = 1.72 if compact else 1.78
                citation_runs = []
                y = _add_table(
                    slide,
                    rows,
                    y,
                    compact=compact,
                    citation_numbers=citation_numbers,
                    citation_runs=citation_runs,
                )
                if citation_refs is not None:
                    citation_refs.extend(
                        (slide, run, source_id)
                        for run, source_id in citation_runs
                    )
            continue
        size = (
            (16 if compact else 18)
            if block.kind == "subheading"
            else (13 if compact else 15)
        )
        color = TEAL if block.kind == "subheading" else INK
        for chunk in _chunks(block.text):
            height = _block_height(chunk, size)
            if y + height > content_bottom and y > 1.8:
                page += 1
                slide = _new_slide(
                    prs, slide_title + " · continued", sources, page, brand_kit
                )
                _add_notes(slide, notes)
                y = 1.72 if compact else 1.78
            citation_runs = []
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
                citation_numbers=citation_numbers,
                citation_runs=citation_runs,
            )
            if citation_refs is not None:
                citation_refs.extend(
                    (slide, run, source_id)
                    for run, source_id in citation_runs
                )
            y += height + 0.1
    return page


def _section_selection(parsed: list[Section], selected, default_layout: str):
    if selected is None:
        return [
            (f"section-{index}", section, section.title, default_layout)
            for index, section in enumerate(parsed)
        ]

    requested = []
    for selection_index, item in enumerate(selected):
        if isinstance(item, str):
            section_id, title, included, slide_title, layout = (
                f"section-{selection_index}", item, True, item, default_layout
            )
        else:
            section_id = str(item.get("id") or f"section-{selection_index}")
            title = str(item.get("title", ""))
            included = item.get("included", True)
            slide_title = str(item.get("slide_title") or title)
            layout = str(item.get("layout") or default_layout)
        if not included:
            continue
        index_match = re.fullmatch(r"section-(\d+)", section_id)
        if index_match:
            section_index = int(index_match.group(1))
            section = parsed[section_index] if section_index < len(parsed) else None
            if section is not None and section.title != title:
                raise ValueError(f"Section id does not match report section: {title}")
        else:
            section = next((candidate for candidate in parsed if candidate.title == title), None)
        if section is None:
            raise ValueError(f"Unknown report section: {title}")
        if layout not in {"standard", "compact", "table"}:
            raise ValueError(f"Unknown slide layout: {layout}")
        requested.append((section_id, section, slide_title, layout))
    return requested


def _note_value(value) -> str:
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _notes_text(notes: dict | None, sources: list[str]) -> str:
    notes = notes or {}
    lines = []
    if notes.get("report_dates"):
        lines.append("Report dates: " + _note_value(notes["report_dates"]))
    if notes.get("filters"):
        lines.append("Filters: " + _note_value(notes["filters"]))
    references = notes.get("sources") or sources
    if references:
        lines.append("Sources:")
        for reference in references:
            if isinstance(reference, dict):
                name = reference.get("name") or reference.get("title") or "Source"
                details = [reference.get(key) for key in ("kind", "url", "reference", "sha256")]
                detail = ", ".join(str(value) for value in details if value)
                lines.append(f"- {name}" + (f" ({detail})" if detail else ""))
            else:
                lines.append(f"- {reference}")
    return "\n".join(lines)


def _add_notes(slide, text: str):
    if text:
        slide.notes_slide.notes_text_frame.text = text


def _native_chart_kind(kind: str):
    from pptx.enum.chart import XL_CHART_TYPE

    return {
        "bar": XL_CHART_TYPE.COLUMN_CLUSTERED,
        "line": XL_CHART_TYPE.LINE_MARKERS,
        "grouped-bar": XL_CHART_TYPE.COLUMN_CLUSTERED,
    }.get(kind)


def _add_chart_slide(
    prs: Presentation,
    chart_spec: dict,
    page: int,
    sources: list[str],
    notes: str,
    brand_kit: dict | None = None,
):
    from pptx.chart.data import CategoryChartData

    from report_workbench.charts import CHART_NAMES, render_svg

    kind = chart_spec["kind"]
    title = str(chart_spec.get("slide_title") or chart_spec.get("title") or "Chart")
    slide = _new_slide(prs, title, sources, page, brand_kit)
    _add_notes(slide, notes)
    svg = chart_spec.get("svg")
    native_kind = (
        _native_chart_kind(kind)
        if not svg and chart_spec.get("native") is not False else None
    )
    if native_kind is not None:
        chart_data = CategoryChartData()
        series = chart_spec.get("series", [])
        category_keys = []
        category_labels = {}
        series_values = []
        for _, points in series:
            occurrences = {}
            values = {}
            for point in points:
                label = str(point["row"])
                occurrence = occurrences.get(label, 0)
                occurrences[label] = occurrence + 1
                key = (label, occurrence)
                if key not in category_labels:
                    category_keys.append(key)
                    category_labels[key] = label
                values[key] = point.get("value")
            series_values.append(values)
        categories = [category_labels[key] for key in category_keys]
        chart_data.categories = categories
        for (name, _), values in zip(series, series_values):
            chart_data.add_series(
                str(name), [values.get(key) for key in category_keys]
            )
        chart = slide.shapes.add_chart(
            native_kind,
            Inches(0.95),
            Inches(1.78),
            Inches(11.45),
            Inches(4.35),
            chart_data,
        ).chart
        chart.chart_style = 10
        chart.has_legend = len(series) > 1
        if chart.has_legend:
            from pptx.enum.chart import XL_LEGEND_POSITION

            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
        chart.category_axis.tick_labels.font.name = "Aptos"
        chart.value_axis.tick_labels.font.name = "Aptos"
        label = "可编辑原生图表 · " + CHART_NAMES[kind]
    else:
        import cairosvg

        image = cairosvg.svg2png(
            bytestring=(svg or render_svg(chart_spec)).encode("utf-8"), scale=2
        )
        picture = slide.shapes.add_picture(io.BytesIO(image), 0, 0, width=Inches(11.3))
        max_height = Inches(4.46)
        if picture.height > max_height:
            picture.width = round(picture.width * max_height / picture.height)
            picture.height = max_height
        picture.left = (prs.slide_width - picture.width) // 2
        picture.top = Inches(1.72) + (max_height - picture.height) // 2
        label = "图表已导出为静态图像 · " + CHART_NAMES.get(kind, kind)
    _add_text(slide, label, 0.95, 6.28, 11.3, 0.25, size=10, color=MUTED)
    chart_note = str(chart_spec.get("note") or "")
    if chart_note:
        _add_notes(slide, "\n".join(part for part in (notes, chart_note) if part))
    return slide


def _add_findings_slide(
    prs: Presentation,
    findings: list[str],
    sources: list[str],
    page: int,
    notes: str,
    slide_title: str,
    brand_kit: dict | None = None,
    citation_numbers: dict[int, int] | None = None,
    citation_refs: list | None = None,
):
    slide = _new_slide(prs, slide_title, sources, page, brand_kit)
    y = 1.92
    for finding in findings:
        height = min(0.95, _block_height(finding, 17))
        citation_runs = []
        _add_text(
            slide,
            finding,
            1.0,
            y,
            11.15,
            height,
            size=17,
            color=INK,
            bullet=True,
            citation_numbers=citation_numbers,
            citation_runs=citation_runs,
        )
        if citation_refs is not None:
            citation_refs.extend(
                (slide, run, source_id) for run, source_id in citation_runs
            )
        y += height + 0.22
    _add_notes(slide, notes)
    return slide


def _add_table_of_contents_slide(
    prs: Presentation,
    entries: list[tuple[str, str]],
    sources: list[str],
    page: int,
    brand_kit: dict | None = None,
):
    slide = _new_slide(prs, "章节目录", sources, page, brand_kit)
    links = []
    for index, (title, _) in enumerate(entries):
        link = _add_text(
            slide, f"›  {title}", 1.0, 1.77 + index * 0.3, 11.1, 0.27,
            size=14, color=_brand_color(brand_kit, "primary_color", TEAL),
        )
        links.append(link)
    return slide, links


def _logo_bytes(brand_kit: dict) -> bytes:
    data_url = brand_kit["logo_data_url"]
    media_type, encoded = data_url.split(";base64,", 1)
    content = base64.b64decode(encoded)
    if media_type == "data:image/webp":
        from PIL import Image

        image = Image.open(io.BytesIO(content)).convert("RGBA")
        converted = io.BytesIO()
        image.save(converted, format="PNG")
        return converted.getvalue()
    return content


def _add_title_slide(
    prs: Presentation,
    sources: list[str],
    notes: str,
    slide_title: str,
    brand_kit: dict | None = None,
):
    cover = prs.slides.add_slide(prs.slide_layouts[6])
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = _brand_color(brand_kit, "primary_color", NAVY)
    strip = cover.shapes.add_shape(1, Inches(0), Inches(0), Inches(0.18), Inches(7.5))
    strip.fill.solid()
    strip.fill.fore_color.rgb = _brand_color(brand_kit, "accent_color", TEAL)
    strip.line.fill.background()
    branded = bool(brand_kit)
    top = 1.15
    title_top = 1.75
    if branded:
        logo_data_url = brand_kit["logo_data_url"]
        if logo_data_url:
            logo = cover.shapes.add_picture(
                io.BytesIO(_logo_bytes(brand_kit)),
                Inches(0.9),
                Inches(0.64),
                width=Inches(1.8),
            )
            if logo.height > Inches(0.7):
                scale = Inches(0.7) / logo.height
                logo.width = int(logo.width * scale)
                logo.height = Inches(0.7)
        elif brand_kit["logo_text"]:
            logo = cover.shapes.add_shape(
                1, Inches(0.9), Inches(0.62), Inches(1.8), Inches(0.62)
            )
            logo.fill.solid()
            logo.fill.fore_color.rgb = _brand_color(brand_kit, "accent_color", TEAL)
            logo.line.fill.background()
            _add_text(
                cover,
                brand_kit["logo_text"],
                1.0,
                0.72,
                1.6,
                0.35,
                size=15,
                color=WHITE,
                bold=True,
            )
        _add_text(
            cover,
            brand_kit["name"],
            0.9,
            1.36,
            10.9,
            0.3,
            size=12,
            color=RGBColor(191, 211, 204),
            bold=True,
        )
        top = 1.78
        title_top = 2.18
    _add_text(
        cover,
        "BUSINESS REPORT",
        0.9,
        top,
        10.9,
        0.38,
        size=14,
        color=RGBColor(127, 201, 183),
        bold=True,
    )
    cover_title = slide_title
    if branded and brand_kit["cover_title"]:
        cover_title = brand_kit["cover_title"]
    _add_text(cover, cover_title, 0.9, title_top, 11.5, 1.65, size=36, color=WHITE, bold=True)
    if branded and brand_kit["cover_subtitle"]:
        _add_text(
            cover,
            brand_kit["cover_subtitle"],
            0.95,
            4.0,
            10.9,
            0.7,
            size=18,
            color=RGBColor(220, 231, 226),
        )
    if branded and brand_kit["cover_text"]:
        _add_text(
            cover,
            brand_kit["cover_text"],
            0.95,
            4.9,
            10.9,
            0.9,
            size=13,
            color=RGBColor(220, 231, 226),
        )
    if sources:
        _add_text(
            cover,
            "Source notes: " + ", ".join(sources),
            0.95,
            6.75 if branded and brand_kit["footer_text"] else 6.55,
            11.1,
            0.42,
            size=11,
            color=RGBColor(191, 211, 204),
        )
    if branded and brand_kit["footer_text"]:
        _add_text(
            cover,
            brand_kit["footer_text"],
            0.95,
            6.35,
            11.1,
            0.32,
            size=10,
            color=RGBColor(191, 211, 204),
        )
    _add_notes(cover, notes)
    return cover


def _add_source_slides(
    prs: Presentation,
    entries: list[dict[str, str | int]],
    citation_refs: list,
    page: int,
    brand_kit: dict | None = None,
) -> int:
    citation_targets = {}
    for slide, _, source_id in citation_refs:
        citation_targets.setdefault(source_id, slide)

    source_targets = {}
    backlinks = []
    slide = None
    y = 1.78
    content_bottom = 6.55
    for entry in entries:
        source_id = int(entry["index"])
        display_number = int(entry["number"])
        name = str(entry["name"])
        url = _safe_source_url(entry["url"])
        line = f"[{display_number}] {name}" + (f" — {url}" if url else "")
        height = max(0.34, min(1.2, _block_height(line, 12)))
        if slide is None or (y + height > content_bottom and y > 1.78):
            slide = _new_slide(
                prs,
                "资料来源" if slide is None else "资料来源 · 续",
                [],
                page,
                brand_kit,
            )
            page += 1
            y = 1.78
        source_targets.setdefault(source_id, slide)
        source_name = _add_text(
            slide,
            line,
            0.95,
            y,
            10.5,
            height,
            size=12,
            color=INK,
            external_link=url or None,
        )
        if source_id in citation_targets:
            backlink = _add_text(
                slide,
                "↩",
                11.65,
                y,
                0.5,
                0.32,
                size=15,
                color=TEAL,
            )
            backlinks.append((backlink.text_frame.paragraphs[0].runs[0], slide, source_id))
        y += height + 0.12

    for source_slide, run, source_id in citation_refs:
        target_slide = source_targets.get(source_id)
        if target_slide is not None:
            _link_run_to_slide(run, source_slide, target_slide)
    for run, source_slide, source_id in backlinks:
        _link_run_to_slide(run, source_slide, citation_targets[source_id])
    return page


def export_pptx(
    markdown: str,
    title: str,
    evidence: list[dict] | None = None,
    *,
    sections=None,
    charts=None,
    notes: dict | None = None,
    layout: str = "standard",
    brand_kit: dict | None = None,
    include_toc: bool = False,
    sources: list[dict] | None = None,
) -> bytes:
    """Build an editable deck from report sections and selected evidence charts."""
    if layout not in {"standard", "compact", "table"}:
        raise ValueError(f"Unknown slide layout: {layout}")
    if brand_kit is not None:
        brand_kit = normalize_brand_kit(brand_kit)
    source_catalog = sources if sources is not None else evidence
    markdown, source_entries, citation_numbers = _prepare_citations(
        markdown, source_catalog
    )
    _, parsed_sections, introduction = _parse(markdown)
    footer_sources = _source_names(
        source_entries if source_entries else source_catalog or evidence
    )
    citation_refs = []
    findings = _findings(parsed_sections, introduction)
    section_slides = _section_selection(parsed_sections, sections, layout)
    chart_slides = list(charts or [])
    chart_ids = [
        str(chart.get("id") or f"chart-{index}")
        for index, chart in enumerate(chart_slides)
    ]
    section_by_order = {
        f"section:{section_id}": (section, slide_title, section_layout)
        for section_id, section, slide_title, section_layout in section_slides
    }
    chart_by_order = {
        f"chart:{chart_id}": chart
        for chart_id, chart in zip(chart_ids, chart_slides)
    }
    speaker_notes = _notes_text(notes, footer_sources)
    slide_titles = (notes or {}).get("slide_titles", {})
    title_slide_title = str(slide_titles.get("title") or title)
    findings_slide_title = str(slide_titles.get("findings") or "Key findings")
    requested_order = (notes or {}).get("slide_order")
    if requested_order:
        order = [str(item) for item in requested_order]
        order = [
            item
            for item in order
            if item in {"title", "findings"}
            or item in section_by_order
            or item in chart_by_order
        ]
    else:
        order = ["title", "findings", *section_by_order, *chart_by_order]
    if (notes or {}).get("include_title") is False:
        order = [item for item in order if item != "title"]
    elif "title" not in order:
        order.insert(0, "title")
    if (notes or {}).get("include_findings") is False:
        order = [item for item in order if item != "findings"]
    elif "findings" not in order:
        order.insert(1 if "title" in order else 0, "findings")
    for key in (*section_by_order, *chart_by_order):
        if key not in order:
            order.append(key)
    if include_toc and section_by_order:
        toc_position = 1 if "title" in order else 0
        order.insert(toc_position, "toc")
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    prs.core_properties.title = title
    prs.core_properties.subject = "Editable report presentation"

    page = 2
    section_targets = {}
    toc_links = []
    for item in order:
        if item == "title":
            _add_title_slide(
                prs, footer_sources, speaker_notes, title_slide_title, brand_kit
            )
        elif item == "toc":
            section_items = [
                (section_by_order[key][1], key)
                for key in order
                if key in section_by_order
            ]
            for start in range(0, len(section_items), 16):
                entries = section_items[start:start + 16]
                toc_slide, links = _add_table_of_contents_slide(
                    prs, entries, footer_sources, page, brand_kit
                )
                toc_links.extend(zip(links, (key for _, key in entries)))
                page += 1
        elif item == "findings":
            _add_findings_slide(
                prs,
                findings,
                footer_sources,
                page,
                speaker_notes,
                findings_slide_title,
                brand_kit,
                citation_numbers,
                citation_refs,
            )
            page += 1
        elif item in section_by_order:
            section, slide_title, section_layout = section_by_order[item]
            section_targets[item] = len(prs.slides)
            page = _render_section(
                prs,
                section,
                footer_sources,
                page,
                slide_title=slide_title,
                layout=section_layout,
                notes=speaker_notes,
                brand_kit=brand_kit,
                citation_numbers=citation_numbers,
                citation_refs=citation_refs,
            ) + 1
        elif item in chart_by_order:
            _add_chart_slide(
                prs, chart_by_order[item], page, footer_sources, speaker_notes, brand_kit
            )
            page += 1

    if source_entries:
        _add_source_slides(
            prs, source_entries, citation_refs, page, brand_kit
        )

    for link, section_key in toc_links:
        link.click_action.target_slide = prs.slides[section_targets[section_key]]

    output = io.BytesIO()
    prs.save(output)
    return output.getvalue()


__all__ = ["export_pptx"]
