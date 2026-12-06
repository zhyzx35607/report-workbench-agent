"""Bounded CSV aggregation and self-contained chart block rendering."""
from __future__ import annotations

import csv
import html
import io
import re
from collections import OrderedDict
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import PurePosixPath

MAX_BYTES = 1024 * 1024
MAX_ROWS = 50_000
MAX_COLUMNS = 100
MAX_PREVIEW_ROWS = 8
MAX_CHART_ROWS = 30
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
csv.field_size_limit(MAX_BYTES)


def _read_csv(content: str | bytes) -> tuple[list[str], list[list[str]]]:
    if isinstance(content, bytes):
        if len(content) > MAX_BYTES:
            raise ValueError("CSV 文件不得超过 1 MiB")
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV 必须使用 UTF-8 编码") from exc
    elif isinstance(content, str):
        if len(content.encode("utf-8")) > MAX_BYTES:
            raise ValueError("CSV 文件不得超过 1 MiB")
        text = content.lstrip("\ufeff")
    else:
        raise ValueError("CSV 内容必须是 UTF-8 文本")

    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        headers = [value.strip() for value in next(reader, [])]
        if not headers or any(not name for name in headers):
            raise ValueError("CSV 列名不能为空")
        if len(headers) > MAX_COLUMNS:
            raise ValueError("CSV 最多支持 100 列")
        if len({name.casefold() for name in headers}) != len(headers):
            raise ValueError("CSV 列名不能重复")

        rows: list[list[str]] = []
        for row in reader:
            if not row or not any(value.strip() for value in row):
                continue
            if len(row) != len(headers):
                raise ValueError(f"CSV 第 {reader.line_num} 行列数与表头不一致")
            rows.append([value.strip() for value in row])
            if len(rows) > MAX_ROWS:
                raise ValueError("CSV 最多支持 50000 行")
    except csv.Error as exc:
        raise ValueError("CSV 格式无效") from exc
    if not rows:
        raise ValueError("CSV 必须包含至少一行数据")
    return headers, rows


def inspect_csv(content: str | bytes) -> dict:
    """Return CSV column names, row count, and a bounded preview."""
    headers, rows = _read_csv(content)
    preview = [dict(zip(headers, row)) for row in rows[:MAX_PREVIEW_ROWS]]
    numeric_columns = []
    for index, name in enumerate(headers):
        try:
            for row_number, row in enumerate(rows, start=2):
                if row[index]:
                    _decimal(row[index], row_number, name)
        except ValueError:
            continue
        if any(row[index] for row in rows):
            numeric_columns.append(name)
    return {"columns": headers, "numeric_columns": numeric_columns,
            "row_count": len(rows), "preview": preview}


def _decimal(value: str, row_number: int, column: str) -> Decimal:
    if len(value) > 160 or not _NUMBER.fullmatch(value):
        raise ValueError(f"CSV 第 {row_number} 行的“{column}”不是有效数值")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"CSV 第 {row_number} 行的“{column}”不是有效数值") from exc
    if (not number.is_finite() or number.adjusted() > 38
            or number.as_tuple().exponent < -30 or len(number.as_tuple().digits) > 60):
        raise ValueError(f"CSV 第 {row_number} 行的“{column}”超出支持的数值精度")
    return number


def _filename(value: str) -> str:
    return PurePosixPath(str(value).replace("\\", "/")).name or "数据.csv"


def aggregate_csv(
    content: str | bytes,
    category_column: str,
    value_column: str,
    aggregation: str = "sum",
    sort_order: str = "value_desc",
    source_name: str = "数据.csv",
) -> dict:
    """Aggregate a selected numeric column by category using exact decimals.

    ``count`` counts non-empty numeric values in the selected value column.
    Categories with blank labels are retained as ``（空白）``.
    """
    headers, source_rows = _read_csv(content)
    if category_column not in headers:
        raise ValueError("请选择存在的分类列")
    if value_column not in headers:
        raise ValueError("请选择存在的数值列")
    if aggregation not in {"sum", "count"}:
        raise ValueError("汇总方式必须是求和或计数")
    if sort_order not in {"value_desc", "value_asc", "category_asc", "category_desc"}:
        raise ValueError("排序方式无效")

    category_index = headers.index(category_column)
    value_index = headers.index(value_column)
    grouped: OrderedDict[str, list[object]] = OrderedDict()
    with localcontext() as context:
        context.prec = 220
        for row_number, row in enumerate(source_rows, start=2):
            category = row[category_index] or "（空白）"
            group = grouped.setdefault(category, [Decimal(0), 0])
            raw_value = row[value_index]
            if raw_value:
                number = _decimal(raw_value, row_number, value_column)
                group[0] = group[0] + number
                group[1] = int(group[1]) + 1

        if aggregation == "count":
            values = [(category, Decimal(str(group[1])), int(group[1]))
                      for category, group in grouped.items()]
        else:
            values = [(category, group[0], int(group[1])) for category, group in grouped.items()]
        if sort_order in {"category_asc", "category_desc"}:
            values.sort(key=lambda row: (row[0].casefold(), row[0]), reverse=sort_order == "category_desc")
        elif sort_order == "value_asc":
            values.sort(key=lambda row: (row[1], row[0].casefold(), row[0]))
        else:
            values.sort(key=lambda row: (-row[1], row[0].casefold(), row[0]))
        summary_rows = [
            {"category": category, "value": _number_text(value), "count": count}
            for category, value, count in values
        ]
    return {
        "source_name": _filename(source_name),
        "category_column": category_column,
        "value_column": value_column,
        "aggregation": aggregation,
        "sort_order": sort_order,
        "row_count": len(source_rows),
        "rows": summary_rows,
    }


def _number_text(value: Decimal) -> str:
    if value == 0:
        return "0"
    fixed = format(value, "f")
    return fixed.rstrip("0").rstrip(".") if "." in fixed else fixed


def _markdown_text(value: object) -> str:
    safe = "".join(char if ord(char) >= 32 or char == "\t" else " " for char in str(value))
    safe = safe.replace("\r", " ").replace("\n", " ")
    safe = html.escape(safe, quote=False)
    return re.sub(r"([\\`*_{}\[\]|])", r"\\\1", safe)


def _text(value: object) -> str:
    # Remove control characters before inserting user-provided text into SVG/HTML.
    safe = "".join(char if ord(char) >= 32 or char in "\t\n\r" else " " for char in str(value))
    return html.escape(safe, quote=True)


def _chart_values(block: dict) -> tuple[str, str, str, list[tuple[str, Decimal]]]:
    block = validate_chart_block(block)
    chart_type = block.get("chart_type", "bar")
    if chart_type not in {"bar", "line"}:
        raise ValueError("图表类型必须是柱状图或折线图")
    title = str(block.get("title") or "数据图表")
    unit = str(block.get("unit") or "")
    rows = []
    for row in block.get("rows", []):
        category = str(row.get("category", ""))
        value = Decimal(str(row.get("value", "0")))
        if not value.is_finite():
            raise ValueError("图表数值必须是有限数值")
        rows.append((category, value))
    return chart_type, title, unit, rows


def validate_chart_block(block: dict) -> dict:
    """Validate and normalize a chart block before persistence or export."""
    if not isinstance(block, dict):
        raise ValueError("图表区块必须是对象")
    chart_type = block.get("chart_type", "bar")
    if chart_type not in {"bar", "line"}:
        raise ValueError("图表类型必须是柱状图或折线图")
    aggregation = block.get("aggregation", "sum")
    if aggregation not in {"sum", "count"}:
        raise ValueError("汇总方式必须是求和或计数")
    sort_order = block.get("sort_order", "value_desc")
    if sort_order not in {"value_desc", "value_asc", "category_asc", "category_desc"}:
        raise ValueError("排序方式无效")

    def text_field(key: str, default: str, limit: int, required: bool = False) -> str:
        raw = block.get(key, default)
        if not isinstance(raw, str):
            raise ValueError(f"{key} 必须是文本")
        result = raw.strip()
        if required and not result:
            raise ValueError("图表标题不能为空")
        if len(result) > limit or any(ord(char) < 32 and char not in "\t\n\r" for char in result):
            raise ValueError(f"{key} 超出长度或包含控制字符")
        return result

    title = text_field("title", "数据图表", 200, required=True)
    unit = text_field("unit", "", 80)
    description = text_field("description", "", 4000)
    source_name = text_field("source_name", "数据.csv", 240)
    category_column = text_field("category_column", "分类", 160, required=True)
    value_column = text_field("value_column", "数值", 160, required=True)
    raw_rows = block.get("rows", [])
    if not isinstance(raw_rows, list) or len(raw_rows) > MAX_ROWS:
        raise ValueError("汇总表行数无效")
    rows = []
    categories = set()
    with localcontext() as context:
        context.prec = 220
        for row in raw_rows:
            if not isinstance(row, dict):
                raise ValueError("汇总表数据格式无效")
            category = row.get("category")
            if not isinstance(category, str) or len(category) > 1000:
                raise ValueError("汇总表分类无效")
            if category in categories:
                raise ValueError("汇总表分类不能重复")
            categories.add(category)
            raw_value = row.get("value")
            try:
                value = Decimal(str(raw_value))
            except (InvalidOperation, ValueError) as exc:
                raise ValueError("汇总表数值无效") from exc
            if (not value.is_finite() or value.adjusted() > 44
                    or value.as_tuple().exponent < -30 or len(value.as_tuple().digits) > 60):
                raise ValueError("汇总表数值超出支持精度")
            count = row.get("count", 0)
            if isinstance(count, bool) or not isinstance(count, int) or count < 0 or count > MAX_ROWS:
                raise ValueError("汇总表计数无效")
            rows.append({"category": category, "value": _number_text(value), "count": count})

    result = {
        "source_name": _filename(source_name),
        "category_column": category_column,
        "value_column": value_column,
        "aggregation": aggregation,
        "sort_order": sort_order,
        "row_count": block.get("row_count", sum(row["count"] for row in rows)),
        "chart_type": chart_type,
        "title": title,
        "unit": unit,
        "description": description,
        "rows": rows,
    }
    block_id = block.get("id")
    if block_id is not None:
        if not isinstance(block_id, str) or len(block_id) > 80:
            raise ValueError("图表区块标识无效")
        result["id"] = block_id
    if isinstance(result["row_count"], bool) or not isinstance(result["row_count"], int) or not 0 <= result["row_count"] <= MAX_ROWS:
        raise ValueError("原始数据行数无效")
    return result


def render_chart_block_svg(block: dict) -> str:
    """Render a standalone, escaped SVG for one stored chart block."""
    chart_type, title, unit, rows = _chart_values(block)
    visible = rows[:MAX_CHART_ROWS]
    width = 760
    height = max(330, 48 + len(visible) * 23 + 56) if chart_type == "bar" else 330
    left, right, top, bottom = 204, 22, 48, 56
    plot_width = width - left - right
    plot_height = height - top - bottom
    numbers = [value for _, value in visible]
    low = min([Decimal(0), *numbers]) if numbers else Decimal(0)
    high = max([Decimal(0), *numbers]) if numbers else Decimal(1)
    if low == high:
        high = low + 1

    def y(value: Decimal) -> float:
        return top + plot_height * float((high - value) / (high - low))

    def label(value: object) -> str:
        return _text(value)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{label(title)}" style="width:100%;height:auto;font:12px system-ui,sans-serif">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{left}" y="25" fill="#203b41" font-size="16" font-weight="600">{label(title)}</text>',
    ]
    baseline = y(Decimal(0))
    parts.append(f'<line x1="{left}" y1="{baseline:.2f}" x2="{width-right}" y2="{baseline:.2f}" stroke="#8ba09b"/>')
    if not visible:
        parts.append(f'<text x="{width/2:.1f}" y="{height/2:.1f}" text-anchor="middle" fill="#617579">暂无汇总数据</text>')
    elif chart_type == "bar":
        row_height = min(27, plot_height / len(visible))
        bar_height = max(8, row_height * .58)
        zero_x = left + plot_width * float((Decimal(0) - low) / (high - low))
        for index, (category, value) in enumerate(visible):
            center_y = top + row_height * (index + .5)
            value_x = left + plot_width * float((value - low) / (high - low))
            bar_x = min(zero_x, value_x)
            bar_width = max(1, abs(value_x - zero_x))
            color = "#176a61" if value >= 0 else "#b45d46"
            parts.append(f'<text x="{left-10}" y="{center_y+4:.2f}" text-anchor="end" fill="#405b5d">{label(category[:38])}</text>')
            parts.append(f'<rect x="{bar_x:.2f}" y="{center_y-bar_height/2:.2f}" width="{bar_width:.2f}" height="{bar_height:.2f}" rx="3" fill="{color}"><title>{label(category)}：{label(_number_text(value))}{label(unit)}</title></rect>')
            if value >= 0:
                label_x = min(width - right, value_x + 5)
                anchor = "start"
            else:
                label_x = max(left, value_x - 5)
                anchor = "end"
            parts.append(f'<text x="{label_x:.2f}" y="{center_y+4:.2f}" text-anchor="{anchor}" fill="#203b41">{label(_number_text(value))}{label(unit)}</text>')
    else:
        values_min = min(numbers)
        values_max = max(numbers)
        if values_min == values_max:
            values_min -= 1
            values_max += 1
        x_step = plot_width / max(1, len(visible)-1)
        points = []
        for index, (category, value) in enumerate(visible):
            x = left + index * x_step if len(visible) > 1 else left + plot_width / 2
            chart_y = top + plot_height * float((values_max-value)/(values_max-values_min))
            points.append((x, chart_y, category, value))
        parts.append('<polyline fill="none" stroke="#176a61" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" points="' + " ".join(f"{x:.2f},{chart_y:.2f}" for x, chart_y, _, _ in points) + '"/>')
        label_stride = max(1, (len(points) + 6) // 7)
        for index, (x, chart_y, category, value) in enumerate(points):
            parts.append(f'<circle cx="{x:.2f}" cy="{chart_y:.2f}" r="4" fill="#176a61"><title>{label(category)}：{label(_number_text(value))}{label(unit)}</title></circle>')
            if index % label_stride == 0 or index == len(points)-1:
                parts.append(f'<text x="{x:.2f}" y="{height-23}" text-anchor="middle" fill="#405b5d">{label(category[:18])}</text>')
    if len(rows) > len(visible):
        parts.append(f'<text x="{width-right}" y="{height-5}" text-anchor="end" fill="#617579">图中显示前 {len(visible)} 项，共 {len(rows)} 项</text>')
    parts.append("</svg>")
    return "".join(parts)


def chart_block_markdown(block: dict) -> str:
    """Return a readable Markdown representation, including every summary row."""
    chart_type, title, unit, rows = _chart_values(block)
    chart_name = "柱状图" if chart_type == "bar" else "折线图"
    description = str(block.get("description") or "")
    source = str(block.get("source_name") or "")
    operation = "求和" if block.get("aggregation") == "sum" else "计数"
    category_column = str(block.get("category_column") or "分类")
    value_column = str(block.get("value_column") or "数值")
    max_value = max((abs(value) for _, value in rows), default=Decimal(0)) or Decimal(1)
    group_counts = {row["category"]: row["count"] for row in block.get("rows", [])}
    lines = [f"### {_markdown_text(title)}", "", f"{chart_name} · {operation} · {_markdown_text(category_column)} / {_markdown_text(value_column)}" + (f" · 单位：{_markdown_text(unit)}" if unit else "")]
    if source:
        lines.append(f"来源：{_markdown_text(source)}")
    if description:
        lines.extend(["", _markdown_text(description)])
    lines.extend(["", f"| {_markdown_text(category_column)} | 汇总值{f'（{_markdown_text(unit)}）' if unit else ''} | 有效值数 | 数值预览 |", "| --- | ---: | --- | --- |"])
    if len(rows) > MAX_CHART_ROWS:
        lines.extend(["", f"图形预览显示前 {MAX_CHART_ROWS} 项；下表保留全部 {len(rows)} 项汇总数据。", ""])
    group_counts = {row["category"]: row["count"] for row in block.get("rows", [])}
    for index, (category, value) in enumerate(rows):
        count = min(20, int(abs(value) * 20 / max_value)) if value else 0
        safe_category = _markdown_text(category)
        row_count = group_counts[category]
        preview = "▇" * count if index < MAX_CHART_ROWS else "—"
        lines.append(f"| {safe_category} | {_number_text(value)} | {row_count} | {preview} |")
    return "\n".join(lines)


def chart_block_html(block: dict) -> str:
    """Return an escaped HTML figure and expandable complete summary table."""
    _, title, unit, rows = _chart_values(block)
    description = str(block.get("description") or "")
    source = str(block.get("source_name") or "")
    category_column = str(block.get("category_column") or "分类")
    value_column = str(block.get("value_column") or "数值")
    table_rows = "".join(
        f"<tr><td>{_text(row['category'])}</td><td>{_text(row['value'])}{_text(unit)}</td><td>{row['count']}</td></tr>"
        for row in block.get("rows", [])
    )
    sample_note = (
        f"图中显示前 {MAX_CHART_ROWS} 项，共 {len(rows)} 项；下表保留完整汇总数据。"
        if len(rows) > MAX_CHART_ROWS else ""
    )
    caption = "<br>".join(value for value in (
        _text(description), _text(sample_note), f"来源：{_text(source)}" if source else ""
    ) if value)
    return (
        '<figure class="report-chart-block">'
        f"{render_chart_block_svg(block)}"
        f"<figcaption>{caption}</figcaption>"
        "<details open><summary>汇总数据</summary>"
        f"<table><thead><tr><th>{_text(category_column)}</th><th>{_text(value_column)}{f'（{_text(unit)}）' if unit else ''}</th><th>有效值数</th></tr></thead>"
        f"<tbody>{table_rows}</tbody></table></details></figure>"
    )
