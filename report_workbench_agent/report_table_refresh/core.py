"""Preview and apply CSV replacements to a single Markdown report table."""

from __future__ import annotations

import csv
from hashlib import sha256
from io import StringIO
import re

from markdown_it import MarkdownIt

from report_workbench_agent.chart_blocks.tables import unpack_report_table_ids
from report_workbench_agent.table_workbook.core import _extract


def markdown_revision(markdown: str) -> str:
    """Return the SHA-256 revision for a Markdown document."""
    if not isinstance(markdown, str):
        raise TypeError("报告内容必须是文本")
    return sha256(markdown.encode("utf-8")).hexdigest()


def refresh_table_ids(markdown: str) -> list[str]:
    """Return table IDs used by CSV refresh for the original Markdown."""
    return [table["id"] for table in _extract(markdown)]


def _read_csv(csv_text: str) -> tuple[list[str], list[list[str]]]:
    if not isinstance(csv_text, str):
        raise TypeError("CSV 内容必须是文本")
    try:
        records = list(
            csv.reader(StringIO(csv_text.removeprefix("\ufeff"), newline=""), strict=True)
        )
    except csv.Error as exc:
        raise ValueError(f"CSV 格式无效：{exc}") from exc
    if not records or not records[0]:
        raise ValueError("CSV 至少需要一行表头")

    headers = records[0]
    rows = records[1:]
    for row_number, row in enumerate(rows, start=2):
        if len(row) != len(headers):
            raise ValueError(
                f"CSV 第 {row_number} 行有 {len(row)} 列，表头有 {len(headers)} 列"
            )
    return headers, rows


def _escape_cell(value: str) -> str:
    escaped: list[str] = []
    leading_whitespace = len(value) - len(value.lstrip(" \t"))
    trailing_whitespace = len(value.rstrip(" \t"))
    for index, character in enumerate(value):
        if character == "&":
            escaped.append("&amp;")
        elif character == "<":
            escaped.append("&lt;")
        elif character == ">":
            escaped.append("&gt;")
        elif character == "\n":
            escaped.append("&#10;")
        elif character == "\r":
            escaped.append("&#13;")
        elif character == "\t":
            escaped.append("&#9;")
        elif character == " " and (
            index < leading_whitespace or index >= trailing_whitespace
        ):
            escaped.append("&#32;")
        elif character in "\\`*_{}[]()#+-.!|":
            escaped.append("\\" + character)
        else:
            escaped.append(character)
    return "".join(escaped)


def _render_table(
    headers: list[str],
    rows: list[list[str]],
    newline: str,
    first_prefix: str,
    continuation_prefix: str,
) -> str:
    width = len(headers)
    lines = [
        "| " + " | ".join(_escape_cell(value) for value in headers) + " |",
        "| " + " | ".join("---" for _ in range(width)) + " |",
    ]
    lines.extend(
        "| " + " | ".join(_escape_cell(value) for value in row) + " |"
        for row in rows
    )
    return newline.join(
        (first_prefix if index == 0 else continuation_prefix) + line
        for index, line in enumerate(lines)
    )


_CONTAINER_PREFIX = re.compile(
    r"^[ \t]*(?:(?:>[ \t]*)|(?:[-+*][ \t]+)|(?:\d+[.)][ \t]+))*"
)


def _container_prefix(line: str) -> str:
    line = line.removesuffix("\r")
    match = _CONTAINER_PREFIX.match(line)
    return match.group(0) if match else ""


def _table_locations(markdown: str) -> list[tuple[int, int]]:
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(markdown)
    lines = markdown.split("\n")
    offsets = [0]
    for index, line in enumerate(lines):
        offsets.append(offsets[-1] + len(line) + (index < len(lines) - 1))

    locations: list[tuple[int, int]] = []
    for token in tokens:
        if token.type != "table_open" or not token.map:
            continue
        start_line, end_line = token.map
        if start_line < len(offsets) and end_line < len(offsets):
            locations.append((offsets[start_line], offsets[end_line]))
    return locations


def preview_table_refresh(markdown: str, table_id: str, csv_text: str) -> dict:
    """Preview replacement of one existing report table with CSV contents."""
    if not isinstance(markdown, str):
        raise TypeError("报告内容必须是文本")
    if not isinstance(table_id, str):
        raise TypeError("表格 ID 必须是文本")

    headers, rows = _read_csv(csv_text)
    clean_markdown, persistent_ids = unpack_report_table_ids(markdown)
    tables = _extract(clean_markdown)
    raw_tables = _extract(markdown)
    if len(tables) != len(raw_tables):
        raise ValueError("无法安全匹配报告表格")
    if not persistent_ids:
        persistent_ids = [""] * len(tables)
    if len(tables) != len(persistent_ids):
        raise ValueError("无法安全匹配报告表格")
    matches = {
        index
        for index, table in enumerate(tables)
        if table_id in {table["id"], raw_tables[index]["id"], persistent_ids[index]}
    }
    if len(matches) != 1:
        raise ValueError("所选表格不存在或已从报告中移除")
    selected_index = matches.pop()

    locations = _table_locations(markdown)
    if len(locations) != len(tables):
        raise ValueError("无法安全定位所选表格")
    start, end = locations[selected_index]
    newline = "\r\n" if "\r\n" in markdown else "\n"
    source_lines = markdown[start:end].split("\n")
    prefixes = [_container_prefix(line) for line in source_lines]
    first_prefix = prefixes[0] if prefixes else ""
    continuation_prefix = prefixes[1] if len(prefixes) > 1 else first_prefix
    replacement = _render_table(
        headers, rows, newline, first_prefix, continuation_prefix
    )
    if end > start and markdown[start:end].endswith(("\n", "\r")):
        replacement += newline
    updated_markdown = markdown[:start] + replacement + markdown[end:]

    table = tables[selected_index]
    return {
        "headers": headers,
        "rows": rows,
        "row_count": len(rows),
        "updated_markdown": updated_markdown,
        "table": {
            "id": table["id"],
            "section": table["section"],
            "caption": table["caption"],
        },
    }
