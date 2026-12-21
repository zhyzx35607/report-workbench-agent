"""Extract Markdown report tables and export them as CSV or XLSX files."""

from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re

from markdown_it import MarkdownIt
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter


_MARKED_CELL = re.compile(
    r"\s*<span\s+data-type\s*=\s*(?P<quote>[\"'])(?P<kind>number|date)(?P=quote)\s*>"
    r"(?P<value>.*?)</span>\s*",
    re.IGNORECASE | re.DOTALL,
)
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z")
_CSV_NUMBER = re.compile(
    r"[+-]?(?:(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]*)?|\.[0-9]+)"
    r"(?:[eE][+-]?[0-9]+)?%?\Z"
)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_CAPTION = re.compile(
    r"\s*(?:\*\*)?(?:表格?|Table)\s*(?:[0-9０-９一二三四五六七八九十]+)?"
    r"\s*[：:、.．-]\s*(?P<caption>.+?)\s*(?:\*\*)?\s*",
    re.IGNORECASE,
)


def _inline_text(token) -> str:
    """Return visible inline text without Markdown or HTML tag syntax."""
    pieces: list[str] = []
    for child in token.children or []:
        if child.type in {"text", "code_inline"}:
            pieces.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            pieces.append("\n")
        elif child.type == "image":
            pieces.append(child.content)
    return "".join(pieces)


def _cell(token) -> tuple[str, str, str | None]:
    """Return visible value, original cell source, and an explicit source type."""
    raw = token.content
    marker = _MARKED_CELL.fullmatch(raw)
    if marker:
        return marker.group("value"), raw, marker.group("kind").lower()
    return _inline_text(token), raw, None


def _caption_before(lines: list[str], start_line: int) -> str | None:
    line = start_line - 1
    if line >= 0 and not lines[line].strip():
        line -= 1
        if line >= 0 and not lines[line].strip():
            return None
    if line < 0:
        return None
    match = _CAPTION.fullmatch(lines[line])
    return match.group("caption").strip() if match else None


def _table_id(section: str, caption: str | None, headers: list[str], rows: list[list[str]],
              cell_types: list[list[str | None]], duplicate: int) -> str:
    payload = json.dumps(
        [section, caption, headers, rows, cell_types, duplicate],
        ensure_ascii=False, separators=(",", ":"),
    )
    return "table-" + sha256(payload.encode("utf-8")).hexdigest()[:12]


def _extract(markdown: str) -> list[dict]:
    if not isinstance(markdown, str):
        raise TypeError("报告内容必须是文本")

    lines = markdown.splitlines()
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(markdown)
    headings: list[tuple[int, str]] = []
    found: list[dict] = []
    duplicates: dict[str, int] = {}
    index = 0

    while index < len(tokens):
        token = tokens[index]
        if token.type == "heading_open":
            level = int(token.tag[1:])
            inline = tokens[index + 1]
            title = _inline_text(inline).strip()
            headings = [(depth, value) for depth, value in headings if depth < level]
            headings.append((level, title))
        elif token.type == "table_open":
            cells: list[list[tuple[str, str, str | None]]] = []
            row: list[tuple[str, str, str | None]] = []
            end = index + 1
            while end < len(tokens) and tokens[end].type != "table_close":
                current = tokens[end]
                if current.type in {"th_open", "td_open"}:
                    inline = tokens[end + 1]
                    row.append(_cell(inline))
                    end += 1
                elif current.type == "tr_close":
                    cells.append(row)
                    row = []
                end += 1

            if cells:
                headers = [cell[0] for cell in cells[0]]
                data = cells[1:]
                section = " / ".join(value for _, value in headings) or "未分章"
                start_line = token.map[0] if token.map else 0
                caption = _caption_before(lines, start_line)
                values = [[cell[0] for cell in data_row] for data_row in data]
                types = [[cell[2] for cell in data_row] for data_row in data]
                identity_payload = json.dumps(
                    [section, caption, headers, values, types],
                    ensure_ascii=False, separators=(",", ":"),
                )
                occurrence = duplicates.get(identity_payload, 0) + 1
                duplicates[identity_payload] = occurrence
                found.append({
                    "id": _table_id(section, caption, headers, values, types, occurrence),
                    "section": section,
                    "caption": caption,
                    "headers": headers,
                    "rows": values,
                    "cell_types": types,
                    "_source_rows": [[cell[1] for cell in data_row] for data_row in data],
                })
            index = end
        index += 1

    return found


def list_tables(markdown: str) -> list[dict]:
    """List Markdown report tables in document order for a selection preview."""
    return [
        {key: table[key] for key in ("id", "section", "caption", "headers", "rows", "cell_types")}
        for table in _extract(markdown)
    ]


def _csv_value(value: str) -> str:
    """Keep numeric spelling and prefix spreadsheet formula text with a quote."""
    content = value.lstrip()
    leading_whitespace = value[:len(value) - len(content)]
    if any(character in leading_whitespace for character in "\t\r\n"):
        return "'" + value
    if content.startswith(("=", "+", "-", "@")) and not _CSV_NUMBER.fullmatch(content.rstrip()):
        return "'" + value
    return value


def _write_table_csv(table: dict, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as output_file:
        writer = csv.writer(output_file)
        writer.writerow([_csv_value(value) for value in table["headers"]])
        writer.writerows([_csv_value(value) for value in row] for row in table["rows"])
    return output_path


def export_table_csv(markdown: str, table_number: int, output_path: str | Path) -> Path:
    """Export one 1-based table to UTF-8 BOM CSV with formula text escaped."""
    tables = _extract(markdown)
    if not tables:
        raise ValueError("报告中没有 Markdown 表格。")
    if table_number < 1 or table_number > len(tables):
        raise ValueError(f"未找到第 {table_number} 张表格。")
    return _write_table_csv(tables[table_number - 1], Path(output_path))


def export_all_tables_csv(markdown: str, output_dir: str | Path) -> list[Path]:
    """Export every Markdown table to numbered UTF-8 BOM CSV files."""
    tables = _extract(markdown)
    if not tables:
        raise ValueError("报告中没有 Markdown 表格。")

    directory = Path(output_dir)
    return [
        _write_table_csv(table, directory / f"表格-{number:02d}.csv")
        for number, table in enumerate(tables, start=1)
    ]


def _sheet_name(candidate: str, used: set[str]) -> str:
    cleaned = re.sub(r"[\\/*?:\[\]]", " ", candidate).strip(" '\t\r\n") or "表格"
    base = cleaned[:31]
    name = base
    suffix = 2
    while name.casefold() in used:
        tail = f" ({suffix})"
        name = base[:31 - len(tail)] + tail
        suffix += 1
    used.add(name.casefold())
    return name


def _marked_value(source: str, cell, row_number: int, column_number: int) -> None:
    marker = _MARKED_CELL.fullmatch(source)
    if not marker:
        cell.value = _inline_value_from_source(source)
        cell.data_type = "s"
        return

    value = marker.group("value")
    kind = marker.group("kind").lower()
    try:
        if kind == "number":
            if not _NUMBER.fullmatch(value):
                raise ValueError("请使用不含千位分隔符的十进制数字")
            number = Decimal(value)
            if not number.is_finite() or abs(number) > Decimal("9.99999999999999E+307"):
                raise ValueError("数字超出 Excel 可表示范围")
            significant_digits = "".join(str(digit) for digit in number.as_tuple().digits).lstrip("0").rstrip("0")
            if len(significant_digits or "0") > 15:
                raise ValueError("数字超过 Excel 可保留的 15 位有效数字")
            cell.value = number
        else:
            if not _DATE.fullmatch(value):
                raise ValueError("请使用 ISO 日期格式 YYYY-MM-DD")
            cell.value = date.fromisoformat(value)
            cell.number_format = "yyyy-mm-dd"
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(
            f"第 {row_number} 行第 {column_number} 列的明确类型标记无效：{exc}"
        ) from exc


def _inline_value_from_source(source: str) -> str:
    """Render plain source text for cells after the Markdown token is unavailable."""
    token = MarkdownIt("commonmark", {"html": True}).parseInline(source)[0]
    return _inline_text(token)


def build_workbook(title: str, markdown: str, table_ids: list[str]) -> bytes:
    """Build an XLSX workbook with one selected report table per worksheet."""
    tables = _extract(markdown)
    by_id = {table["id"]: table for table in tables}
    selected: list[dict] = []
    seen: set[str] = set()
    for table_id in table_ids:
        if table_id in seen:
            continue
        table = by_id.get(table_id)
        if table is None:
            raise ValueError("所选表格不存在或已从报告中移除")
        seen.add(table_id)
        selected.append(table)
    if not selected:
        raise ValueError("请至少选择一张表格")

    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.title = title
    workbook.properties.subject = "报告表格导出"
    used_names: set[str] = set()

    for ordinal, table in enumerate(selected, 1):
        candidate = table["caption"] or table["section"] or f"表格 {ordinal}"
        worksheet = workbook.create_sheet(_sheet_name(candidate, used_names))
        worksheet.append(["报告标题", title])
        worksheet.append(["来源章节", table["section"]])
        worksheet.append(["表格名称", table["caption"] or f"表格 {ordinal}"])
        for row in worksheet.iter_rows(min_row=1, max_row=3, max_col=2):
            for cell in row:
                cell.data_type = "s"
        for cell in worksheet[1] + worksheet[2] + worksheet[3]:
            if cell.column == 1:
                cell.font = Font(bold=True)

        header_row = 5
        for column, value in enumerate(table["headers"], 1):
            cell = worksheet.cell(header_row, column, value)
            cell.data_type = "s"
            cell.font = Font(bold=True)

        width = len(table["headers"])
        for row_index, values in enumerate(table["_source_rows"], header_row + 1):
            for column_index in range(1, width + 1):
                source = values[column_index - 1] if column_index <= len(values) else ""
                cell = worksheet.cell(row_index, column_index)
                _marked_value(source, cell, row_index - header_row, column_index)

        worksheet.freeze_panes = f"A{header_row + 1}"
        if width:
            worksheet.auto_filter.ref = f"A{header_row}:{get_column_letter(width)}{header_row + len(table['_source_rows'])}"
        for column in range(1, width + 1):
            values = [str(worksheet.cell(row, column).value or "") for row in range(1, worksheet.max_row + 1)]
            worksheet.column_dimensions[get_column_letter(column)].width = min(42, max(12, max(map(len, values), default=0) + 2))

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()

