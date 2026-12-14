"""从报告 Markdown 中提取并渲染中文执行摘要。"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable

from markdown_it import MarkdownIt


_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")
_HTML_TAG = re.compile(r"<[^>]+>")
_NUMBER = re.compile(r"(?<![A-Za-z0-9_.,])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*(?:%|％|万元|亿元|元|人|家|项|天|周|月|年|单|件|次)?")
_THEMATIC_BREAK = re.compile(r"^ {0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$")


def _front_matter_span(lines: list[str]) -> tuple[int, int] | None:
    """Return the leading YAML/TOML front matter span, when it is complete."""
    start = next((index for index, line in enumerate(lines) if line.strip()), None)
    if start is None or lines[start].strip() not in {"---", "+++"}:
        return None
    marker = lines[start].strip()
    closing = {marker, "..."} if marker == "---" else {marker}
    for index in range(start + 1, len(lines)):
        if lines[index].strip() in closing:
            return start, index + 1
    return None


def _clean_text(value: str) -> str:
    value = html.unescape(_HTML_TAG.sub("", value))
    value = re.sub(r"`([^`]*)`", r"\1", value)
    value = re.sub(r"!?(?:\[([^\]]*)\]\([^)]*\))", r"\1", value)
    value = re.sub(r"[*_~]{1,3}", "", value)
    return re.sub(r"\s+", " ", value).strip()


def extract_sections(markdown: str) -> list[dict[str, str]]:
    """按 Markdown 标题拆分报告，保留各章节正文和表格原文。"""
    lines = (markdown or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if front_matter := _front_matter_span(lines):
        start, end = front_matter
        lines[start:end] = [""] * (end - start)
    tokens = MarkdownIt("commonmark", {"html": False}).parse("\n".join(lines))
    headings = [
        (token.map[0], token.map[1], _clean_text(tokens[index + 1].content))
        for index, token in enumerate(tokens[:-1])
        if token.type == "heading_open" and token.map
    ]
    sections: list[dict[str, str]] = []

    def add(title: str, content: str) -> None:
        sections.append({
            "id": f"section-{len(sections) + 1}",
            "title": title or "未命名章节",
            "content": content.strip(),
        })

    preamble_end = headings[0][0] if headings else len(lines)
    preamble = "\n".join(lines[:preamble_end]).strip()
    if preamble:
        add("正文", preamble)
    for index, (_, heading_end, title) in enumerate(headings):
        end = headings[index + 1][0] if index + 1 < len(headings) else len(lines)
        add(title, "\n".join(lines[heading_end:end]))
    return sections


def _report_title(markdown: str, title: str) -> str:
    if isinstance(title, str) and title.strip():
        return _clean_text(title)
    lines = (markdown or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    metadata_title = ""
    if front_matter := _front_matter_span(lines):
        start, end = front_matter
        for line in lines[start + 1:end - 1]:
            match = re.match(r"^\s*title\s*:\s*(.+?)\s*$", line, re.I)
            if match:
                metadata_title = _clean_text(match.group(1).strip("'\""))
                break
        lines = lines[end:]
    if metadata_title:
        return metadata_title
    for line in lines:
        match = _HEADING.match(line)
        if match and len(match.group(1)) == 1:
            return _clean_text(match.group(2))
        if line.strip() and not _THEMATIC_BREAK.match(line.strip()):
            return _clean_text(line)
    return metadata_title or "报告执行摘要"


def _table_cells(line: str) -> list[str]:
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|"):
        value = value[:-1]
    cells = re.split(r"(?<!\\)\|", value)
    return [_clean_text(cell.replace(r"\|", "|")) for cell in cells]


def _table_at(lines: list[str], index: int) -> tuple[list[str], list[list[str]], int] | None:
    if index + 1 >= len(lines) or not _TABLE_SEPARATOR.match(lines[index + 1]):
        return None
    # A pipe in the header disambiguates a one-column table from a paragraph
    # followed by a thematic break.
    if "|" not in lines[index]:
        return None
    headers = _table_cells(lines[index])
    rows: list[list[str]] = []
    index += 2
    while index < len(lines) and lines[index].strip() and ("|" in lines[index] or len(headers) == 1):
        cells = _table_cells(lines[index])
        if len(cells) < len(headers):
            cells.extend([""] * (len(headers) - len(cells)))
        rows.append(cells[: len(headers)])
        index += 1
    return headers, rows, index


def _table_rows(content: str) -> list[tuple[list[str], list[list[str]]]]:
    lines = content.splitlines()
    tables: list[tuple[list[str], list[list[str]]]] = []
    index = 0
    while index < len(lines) - 1:
        table = _table_at(lines, index)
        if table is None:
            index += 1
            continue
        headers, rows, index = table
        tables.append((headers, rows))
    return tables


def _sentences(content: str) -> list[str]:
    content_lines = content.splitlines()
    table_lines: set[int] = set()
    code_lines: set[int] = set()
    in_fence = False
    fence_character = ""
    fence_length = 0
    for index, line in enumerate(content_lines):
        fence = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence:
            marker = fence.group(1)
            if not in_fence:
                in_fence = True
                fence_character = marker[0]
                fence_length = len(marker)
            elif marker[0] == fence_character and len(marker) >= fence_length:
                in_fence = False
            code_lines.add(index)
        elif in_fence:
            code_lines.add(index)

    index = 0
    while index < len(content_lines) - 1:
        if index in code_lines:
            index += 1
            continue
        table = _table_at(content_lines, index)
        if table is None:
            index += 1
            continue
        _, _, end = table
        table_lines.update(range(index, end))
        index = end

    sentences = []
    for index, line in enumerate(content_lines):
        if index in table_lines or index in code_lines:
            continue
        stripped = line.strip()
        if not stripped or _HEADING.match(stripped) or _THEMATIC_BREAK.match(stripped):
            continue
        stripped = re.sub(r"^\s*(?:[-*+]\s+|\d+[.)、]\s+)", "", stripped)
        cleaned = _clean_text(stripped)
        if cleaned:
            sentences.extend(part.strip() for part in re.split(r"(?<=[。！？!?；;])\s*", cleaned) if part.strip())
    return sentences


def _clip(text: str, limit: int = 72) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip("，；、。 ") + "…"


def _take_unique(items: Iterable[str], limit: int, item_length: int = 72) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        item = _clip(item, item_length)
        key = item.casefold()
        if item and key not in seen:
            seen.add(key)
            result.append(item)
            if len(result) >= limit:
                break
    return result


def _derive_fields(sections: list[dict[str, str]]) -> dict[str, object]:
    title_matches = [
        section for section in sections
        if re.search(r"摘要|结论|总结|主要发现|关键发现|决策", section["title"], re.I)
    ]
    narrative = _sentences("\n".join(section["content"] for section in title_matches))
    all_sentences = _sentences("\n".join(section["content"] for section in sections))
    conclusion = _clip(narrative[0] if narrative else (all_sentences[0] if all_sentences else "报告已选择章节进行整理，建议结合下列数据和事项审阅。"), 100)

    table_candidates: list[tuple[str, list[list[str]], list[str], list[int]]] = []
    for section in sections:
        for headers, rows in _table_rows(section["content"]):
            ranked_rows = sorted(rows, key=lambda row: not any(re.search(r"合计|总计|总额|总量|累计", cell) for cell in row))
            identity = next((index for index, header in enumerate(headers)
                             if re.search(r"项目|指标|区域|地区|部门|名称|类别|类型|产品|渠道", header)), 0)
            metrics = [index for index, header in enumerate(headers)
                       if index != identity and re.search(r"数|金额|收入|销售额|成本|预算|实际|完成率|差异|同比|环比|占比|增长|毛利|回款|余额|净利|时长|比例|达成|目标", header)]
            columns = [identity] + (metrics or [index for index in range(len(headers)) if index != identity])[:3]
            table_candidates.append((section["title"], ranked_rows[:2], headers, columns))

    key_data: list[str] = []
    for row_index in range(2):
        for section_title, rows, headers, columns in table_candidates:
            if row_index >= len(rows):
                continue
            row = rows[row_index]
            values = [f"{headers[index]}：{row[index]}" for index in columns if headers[index] and row[index]]
            if values:
                key_data.append(f"{section_title}｜" + "；".join(values))
            if len(key_data) >= 5:
                break
        if len(key_data) >= 5:
            break
    if len(key_data) < 5:
        key_data.extend(
            f"{section['title']}｜{sentence}"
            for section in sections for sentence in _sentences(section["content"])
            if _NUMBER.search(sentence)
        )
    key_data = _take_unique(key_data, 5, 110)

    sourced_sentences = [
        (section["title"], sentence)
        for section in sections for sentence in _sentences(section["content"])
    ]

    risks = _take_unique(
        [f"{source}｜{sentence}" for source, sentence in sourced_sentences
         if re.search(r"风险|问题|不确定|不足|待核|延迟|缺失|缺少|受限|未能|未完成|下降|滞后|逾期|超出|异常", source + sentence)],
        2,
    )
    recommendations = _take_unique(
        [f"{source}｜{sentence}" for source, sentence in sourced_sentences
         if re.search(r"建议|推荐|可考虑|应当|应优先|需优先|需要优先", source + sentence)],
        2,
    )
    actions = _take_unique(
        [f"{source}｜{sentence}" for source, sentence in sourced_sentences
         if re.search(r"下一步|后续|行动|计划|负责人|待办|请在|跟进|核实|确认|补齐|提交|复核|落实", source + sentence)],
        2,
    )
    return {
        "conclusion": conclusion,
        "key_data": key_data,
        "risks": risks,
        "recommendations": recommendations,
        "actions": actions,
    }


def _apply_edits(summary: dict[str, object], edits: dict | None) -> dict[str, object]:
    if not edits:
        return summary
    result = dict(summary)
    for field in ("title", "conclusion"):
        if field in edits and isinstance(edits[field], str):
            result[field] = edits[field].strip()
    for field in ("key_data", "risks", "recommendations", "actions"):
        if field not in edits:
            continue
        value = edits[field]
        if isinstance(value, str):
            value = [line.strip(" -*\t") for line in value.splitlines() if line.strip(" -*\t")]
        if isinstance(value, (list, tuple)):
            result[field] = [str(item).strip() for item in value if str(item).strip()]
    if isinstance(edits.get("markdown"), str):
        result["markdown"] = edits["markdown"]
    return result


def _md_text(value: object) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    for char in "\\`*_{}[]<>#|":
        text = text.replace(char, "\\" + char)
    return text


def render_summary_markdown(summary: dict[str, object]) -> str:
    lines = [
        "# 执行摘要",
        "",
        f"**报告：** {_md_text(summary.get('title', '报告执行摘要'))}",
        "",
        "## 核心结论",
        "",
        _md_text(summary.get("conclusion", "")),
        "",
        "## 关键数据",
        "",
    ]
    for item in summary.get("key_data", []):
        lines.append(f"- {_md_text(item)}")
    if not summary.get("key_data"):
        lines.append("- 报告未提供可提取的关键表格数据。")
    for field, heading, empty_text in (
        ("risks", "风险与待关注事项", "报告未明确列出风险事项。"),
        ("recommendations", "建议", "结合报告结论确定后续建议。"),
        ("actions", "下一步行动", "确认后续行动的负责人和完成时间。"),
    ):
        lines.extend(["", f"## {heading}", ""])
        values = summary.get(field, [])
        if values:
            lines.extend(f"- {_md_text(item)}" for item in values)
        else:
            lines.append(empty_text)
    lines.extend(["", "*由报告所选章节生成，可在工作台中编辑。*"])
    return "\n".join(lines).rstrip() + "\n"


def summary_html(summary: dict[str, object]) -> str:
    """渲染适合浏览器预览和打印的摘要 HTML，所有正文按纯文本转义。"""
    markdown = summary.get("markdown")
    if not isinstance(markdown, str):
        markdown = render_summary_markdown(summary)
    body = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False}).enable("table").render(markdown)
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>执行摘要</title><style>
@page{size:A4;margin:12mm}*{box-sizing:border-box}body{margin:0;color:#182b28;font:10.5pt/1.45 "Noto Sans CJK SC","Microsoft YaHei",sans-serif}
main{max-width:190mm;margin:0 auto}header{border-bottom:2px solid #176a61;padding-bottom:8px;margin-bottom:10px}h1{font-size:18pt;margin:0 0 3px;color:#176a61}h2{font-size:11pt;margin:10px 0 4px;padding-bottom:2px;border-bottom:1px solid #dce6e2}header p{margin:0;color:#536760;font-size:9pt}p{margin:4px 0}ul{margin:3px 0 6px;padding-left:18px}li{margin:2px 0;break-inside:avoid}section{break-inside:avoid}.conclusion{font-size:11pt;font-weight:600;background:#f0f6f3;padding:8px;border-radius:4px}
@media print{body{font-size:10pt}main{max-width:none}a{color:inherit;text-decoration:none}}
</style></head><body><main>""" + body + """</main></body></html>"""


def generate_summary(
    markdown: str,
    title: str = "",
    selected_sections: list[str] | None = None,
    edits: dict | None = None,
) -> dict[str, object]:
    """基于报告所选章节生成可编辑摘要及 Markdown、HTML 导出内容。"""
    sections = extract_sections(markdown)
    if selected_sections is not None:
        selected = set(selected_sections)
        sections = [section for section in sections if section["id"] in selected]
    summary: dict[str, object] = {
        "title": _report_title(markdown, title),
        **_derive_fields(sections),
        "source_sections": [{"id": section["id"], "title": section["title"]} for section in sections],
    }
    summary = _apply_edits(summary, edits)
    if not isinstance(summary.get("markdown"), str):
        summary["markdown"] = render_summary_markdown(summary)
    summary["html"] = summary_html(summary)
    return summary
