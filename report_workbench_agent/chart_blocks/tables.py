"""Stable links from editable Markdown tables to stored chart blocks."""

from __future__ import annotations

import re
from collections import Counter
from uuid import uuid4

from markdown_it import MarkdownIt

from .core import MAX_COLUMNS, MAX_PREVIEW_ROWS, MAX_ROWS, _aggregate_rows, _decimal, _is_missing, validate_chart_block


_MARKER = re.compile(r"\s*<!-- report-table:([A-Za-z0-9][A-Za-z0-9_-]{0,79}) -->\s*\Z")
_CAPTION = re.compile(r"\s*(?:\*\*)?表格?\s*(?:[0-9０-９一二三四五六七八九十]+)?\s*[：:、.．-]\s*(.*?)\s*(?:\*\*)?\s*\Z")


def _content(line: str) -> str:
    return re.sub(r"^[ \t]*(?:>[ \t]*)*", "", line)


_LIST_TABLE = re.compile(r"^((?:[ \t]*>[ \t]*)*[ \t]*)([-+*]|\d+[.)])([ \t]+)(\|.*?)(\r?\n)?$")
_LIST_MARKER = re.compile(
    r"^((?:[ \t]*>[ \t]*)*[ \t]*)([-+*]|\d+[.)])([ \t]+)"
    r"<!-- report-table:[A-Za-z0-9][A-Za-z0-9_-]{0,79} -->[ \t]*(?:\r?\n)?$"
)


def _inline_text(token) -> str:
    return "".join(
        child.content if child.type in {"text", "code_inline", "image"} else " "
        for child in token.children or []
        if child.type in {"text", "code_inline", "image", "softbreak", "hardbreak"}
    ).strip()


def _extract(markdown: str, *, marker_lines: set[int] | None = None) -> list[dict]:
    if not isinstance(markdown, str):
        raise ValueError("报告内容必须是文本")
    lines = markdown.splitlines()
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(markdown)
    markers = {
        token.map[0]: match.group(1) for token in tokens
        if token.type == "html_block" and token.map and (match := _MARKER.fullmatch(token.content))
    }
    if marker_lines is not None:
        marker_lines.update(markers)
    id_counts = Counter(markers.values())
    headings: list[tuple[int, str]] = []
    tables: list[dict] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.type == "heading_open":
            depth = int(token.tag[1:])
            headings = [(level, title) for level, title in headings if level < depth]
            headings.append((depth, _inline_text(tokens[index + 1])))
        elif token.type == "table_open":
            cells: list[list[str]] = []
            row: list[str] = []
            end = index + 1
            while end < len(tokens) and tokens[end].type != "table_close":
                current = tokens[end]
                if current.type in {"th_open", "td_open"}:
                    row.append(_inline_text(tokens[end + 1]))
                    end += 1
                elif current.type == "tr_close":
                    cells.append(row)
                    row = []
                end += 1
            start = token.map[0] if token.map else 0
            previous = start - 1
            while previous >= 0 and not lines[previous].strip():
                previous -= 1
            marked_id = markers.get(previous)
            marker_line = previous if marked_id else None
            stable = bool(marked_id and id_counts[marked_id] == 1)
            table_id = marked_id if stable else f"table-{len(tables) + 1}"
            while not stable and table_id in id_counts:
                table_id += "-"
            if marked_id:
                previous -= 1
                while previous >= 0 and not lines[previous].strip():
                    previous -= 1
            caption_match = _CAPTION.fullmatch(_content(lines[previous])) if previous >= 0 else None
            section = " / ".join(title for _, title in headings) or "未分章"
            caption = caption_match.group(1).strip() if caption_match else None
            columns = cells[0] if cells else []
            source_rows = cells[1:]
            error = ""
            if len(columns) > MAX_COLUMNS:
                error = "表格最多支持 100 列"
            elif any(not name for name in columns) or len({name.casefold() for name in columns}) != len(columns):
                error = "表格列名不能为空或重复"
            elif len(source_rows) > MAX_ROWS:
                error = "表格最多支持 50000 行"
            tables.append({
                "id": table_id, "label": caption or f"{section} · 表格 {len(tables) + 1}",
                "section": section, "caption": caption, "columns": columns,
                "_rows": source_rows, "_start": start, "_marker_line": marker_line,
                "_stable": stable, "_error": error,
            })
            index = end
        index += 1
    return tables


def ensure_report_table_ids(markdown: str) -> str:
    """Stamp real tables with hidden IDs that survive row, column and heading edits.

    Callers must persist the returned Markdown before using table IDs. The exact
    ``<!-- report-table:… -->`` comments are metadata and should be removed by
    text renderers; HTML renderers already hide them as comments.
    """
    tables = _extract(markdown)
    lines = markdown.splitlines(keepends=True)
    for table in reversed(tables):
        if table["_stable"]:
            continue
        marker_text = f"<!-- report-table:{uuid4().hex} -->"
        direct_item = _LIST_TABLE.fullmatch(lines[table["_start"]])
        if direct_item:
            prefix, bullet, spacing, header, newline = direct_item.groups()
            ending = newline or ""
            lines[table["_start"]] = f"{prefix}{bullet}{spacing}{marker_text}\n"
            lines.insert(table["_start"] + 1,
                         f"{prefix}{' ' * (len(bullet) + len(spacing))}{header}{ending}")
            continue
        prefix = re.match(r"^[ \t]*(?:>[ \t]*)*", lines[table["_start"]]).group(0)
        marker = f"{prefix}{marker_text}\n"
        if table["_marker_line"] is not None:
            old_marker = lines[table["_marker_line"]]
            marker_prefix = old_marker[:old_marker.index("<!-- report-table:")]
            lines[table["_marker_line"]] = f"{marker_prefix}{marker_text}\n"
        else:
            lines.insert(table["_start"], marker)
    return "".join(lines)


def unpack_report_table_ids(markdown: str) -> tuple[str, list[str]]:
    """Return clean Markdown and its persistent table IDs in document order."""
    if not isinstance(markdown, str):
        raise ValueError("报告内容必须是文本")
    if "<!-- report-table:" not in markdown:
        return markdown, []

    lines = markdown.splitlines(keepends=True)
    marker_lines: set[int] = set()
    replacements: dict[int, str] = {}
    omitted: set[int] = set()
    tables = _extract(markdown, marker_lines=marker_lines)
    for table in tables:
        marker_line = table["_marker_line"]
        if marker_line is None:
            continue
        match = _LIST_MARKER.fullmatch(lines[marker_line])
        if match is None or marker_line + 1 >= len(lines):
            continue
        prefix, bullet, spacing = match.groups()
        continuation = prefix + " " * (len(bullet) + len(spacing))
        following = lines[marker_line + 1]
        if not following.startswith(continuation):
            continue
        header = following[len(continuation):]
        if not header.lstrip(" \t").startswith("|"):
            continue
        header = header.lstrip(" \t")
        replacements[marker_line] = f"{prefix}{bullet}{spacing}{header}"
        omitted.add(marker_line + 1)

    output = []
    for index, line in enumerate(lines):
        if index in replacements:
            output.append(replacements[index])
        elif index not in marker_lines and index not in omitted:
            output.append(line)
    return "".join(output), [table["id"] if table["_stable"] else "" for table in tables]


def strip_report_table_ids(markdown: str) -> str:
    return unpack_report_table_ids(markdown)[0]


def inspect_report_tables(markdown: str) -> list[dict]:
    """List real Markdown tables, numeric candidates and a bounded preview.

    Unstamped tables have temporary positional IDs. Use
    :func:`ensure_report_table_ids` first when creating a persistent chart link.
    """
    result = []
    for table in _extract(markdown):
        numeric_columns = []
        numeric_errors = {}
        if not table["_error"]:
            for index, name in enumerate(table["columns"]):
                has_value = False
                try:
                    for row_number, row in enumerate(table["_rows"], 2):
                        if not _is_missing(row[index]):
                            _decimal(row[index], row_number, name)
                            has_value = True
                except ValueError as exc:
                    numeric_errors[name] = str(exc).replace("CSV", "表格", 1)
                    continue
                if has_value:
                    numeric_columns.append(name)
                else:
                    numeric_errors[name] = "所选数值列没有可绘制的数值，请选择其他数值列或补充数据。"
        public = {key: table[key] for key in ("id", "label", "section", "caption", "columns")}
        public.update({
            "numeric_columns": numeric_columns,
            "numeric_errors": numeric_errors,
            "row_count": len(table["_rows"]),
            "preview": [dict(zip(table["columns"], row)) for row in table["_rows"][:MAX_PREVIEW_ROWS]],
        })
        if table["_error"]:
            public["error"] = table["_error"]
        result.append(public)
    return result


def aggregate_report_table(
    markdown: str, source_table_id: str, category_column: str, value_column: str,
    aggregation: str = "sum", sort_order: str = "source",
) -> dict:
    """Recompute one selected numeric column from a linked report table."""
    table = next((table for table in _extract(markdown) if table["id"] == source_table_id), None)
    if table is None:
        raise ValueError("来源表格不存在或已被移除，请重新选择报告表格。")
    if table["_error"]:
        raise ValueError(table["_error"])
    data = _aggregate_rows(table["columns"], table["_rows"], category_column,
                           value_column, aggregation, sort_order, "表格")
    if not any(row["value"] is not None for row in data["rows"]):
        raise ValueError("所选数值列没有可绘制的数值，请选择其他数值列或补充数据。")
    return {**data, "source_table_id": table["id"], "source_name": table["label"][:240]}


def refresh_chart_blocks(markdown: str, blocks: list[dict]) -> list[dict]:
    """Refresh linked charts, retaining configuration and clearing stale values.

    CSV charts have no source table link and remain snapshots. An unavailable,
    invalid or entirely empty source keeps its configuration with ``rows=[]``
    and a Chinese ``source_error`` for every preview/export renderer.
    """
    refreshed = []
    for raw in blocks:
        block = validate_chart_block(raw)
        if block.get("source_table_id"):
            block.pop("source_error", None)
            try:
                data = aggregate_report_table(
                    markdown, block["source_table_id"], block["category_column"],
                    block["value_column"], block["aggregation"], block["sort_order"],
                )
                block.update(data)
            except ValueError as exc:
                block.update(rows=[], row_count=0, warnings=[], source_error=str(exc))
        refreshed.append(validate_chart_block(block))
    return refreshed
