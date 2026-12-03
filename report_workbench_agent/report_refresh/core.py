from __future__ import annotations

import csv
import html
import io
import json
import textwrap
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

_AGGREGATIONS = {"sum", "average", "min", "max", "count"}


def _validate_template(template: Any) -> dict[str, Any]:
    if not isinstance(template, dict):
        raise ValueError("Template must be a JSON object")
    if not isinstance(template.get("name"), str) or not template["name"].strip():
        raise ValueError("Template needs a non-empty name")

    mapping = template.get("source_mapping")
    if not isinstance(mapping, dict):
        raise ValueError("Template needs source_mapping dimensions and metrics")
    for group in ("dimensions", "metrics"):
        values = mapping.get(group)
        if not isinstance(values, dict) or any(
            not isinstance(key, str) or not key.strip()
            or not isinstance(column, str) or not column.strip()
            for key, column in values.items()
        ):
            raise ValueError(f"source_mapping.{group} must map names to CSV columns")
    if not mapping["metrics"]:
        raise ValueError("source_mapping.metrics must include at least one metric")

    filters = template.get("filters", [])
    if not isinstance(filters, list):
        raise ValueError("filters must be a list")
    for item in filters:
        if not isinstance(item, dict) or not isinstance(item.get("column"), str):
            raise ValueError("Each filter needs a CSV column")
        if ("equals" in item) == ("one_of" in item):
            raise ValueError("Each filter must specify equals or one_of")
        if "one_of" in item and not isinstance(item["one_of"], list):
            raise ValueError("Filter one_of must be a list")

    kpis = template.get("kpis", [])
    if not isinstance(kpis, list) or not kpis:
        raise ValueError("Template needs at least one KPI")
    seen_kpis: set[str] = set()
    for item in kpis:
        if not isinstance(item, dict):
            raise ValueError("Each KPI must be an object")
        identifier = item.get("id")
        metric = item.get("metric")
        aggregation = item.get("aggregation", "sum")
        if not isinstance(identifier, str) or not identifier.strip() or identifier in seen_kpis:
            raise ValueError("KPI ids must be non-empty and unique")
        if metric not in mapping["metrics"]:
            raise ValueError(f"KPI {identifier!r} refers to an unknown metric: {metric!r}")
        if aggregation not in _AGGREGATIONS:
            raise ValueError(f"KPI {identifier!r} has an unsupported aggregation")
        if not isinstance(item.get("label", identifier), str):
            raise ValueError(f"KPI {identifier!r} label must be text")
        seen_kpis.add(identifier)

    charts = template.get("charts", [])
    if not isinstance(charts, list):
        raise ValueError("charts must be a list")
    chart_ids: set[str] = set()
    for index, item in enumerate(charts, start=1):
        if not isinstance(item, dict):
            raise ValueError("Each chart must be an object")
        identifier = item.get("id", f"chart_{index}")
        if not isinstance(identifier, str) or not identifier.strip() or identifier in chart_ids:
            raise ValueError("Chart ids must be non-empty and unique")
        chart_ids.add(identifier)
        if item.get("type", "bar") != "bar":
            raise ValueError("Only bar charts are supported")
        if item.get("dimension") not in mapping["dimensions"]:
            raise ValueError(f"Chart refers to an unknown dimension: {item.get('dimension')!r}")
        if item.get("metric") not in mapping["metrics"]:
            raise ValueError(f"Chart refers to an unknown metric: {item.get('metric')!r}")
        if item.get("aggregation", "sum") not in _AGGREGATIONS - {"count"}:
            raise ValueError("Chart aggregation must be sum, average, min, or max")

    narratives = template.get("narrative_blocks", [])
    if not isinstance(narratives, list) or any(
        not isinstance(item, dict)
        or not isinstance(item.get("text"), str)
        or not isinstance(item.get("title", ""), str)
        for item in narratives
    ):
        raise ValueError("narrative_blocks must contain objects with text and optional title")
    settings = template.get("export_settings", {})
    if not isinstance(settings, dict):
        raise ValueError("export_settings must be an object")
    for key in ("title", "subtitle"):
        if key in settings and not isinstance(settings[key], str):
            raise ValueError(f"export_settings.{key} must be text")
    return template


def load_template(path: str | Path) -> dict[str, Any]:
    """Load and validate a saved report template from JSON."""
    try:
        with Path(path).open(encoding="utf-8") as template_file:
            template = json.load(template_file)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Template JSON is invalid: {exc.msg}") from exc
    return _validate_template(template)


def _read_csv(text: str, label: str) -> tuple[list[str], list[list[str]]]:
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        headers = next(reader, None)
        if not headers or not any(header.strip() for header in headers):
            raise ValueError(f"{label} CSV must contain a header row")
        columns = [header.strip() for header in headers]
        if any(not column for column in columns) or len(set(columns)) != len(columns):
            raise ValueError(f"{label} CSV column names must be non-empty and unique")
        rows: list[list[str]] = []
        for line, row in enumerate(reader, start=2):
            if not any(value.strip() for value in row):
                continue
            if len(row) != len(columns):
                raise ValueError(f"{label} CSV row {line} has {len(row)} values; expected {len(columns)}")
            rows.append([value.strip() for value in row])
    except csv.Error as exc:
        raise ValueError(f"{label} CSV format is invalid") from exc
    if not rows:
        raise ValueError(f"{label} CSV must contain at least one data row")
    return columns, rows


def inspect_csv(text: str) -> dict[str, Any]:
    """Return headers and a short preview after validating a CSV file."""
    columns, rows = _read_csv(text, "Input")
    return {"columns": columns, "preview": rows[:8], "row_count": len(rows)}


def _decimal_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def _mapped_filter_column(rule: dict[str, Any], mapping: dict[str, Any]) -> str:
    semantic = rule["column"]
    for group in ("dimensions", "metrics"):
        if semantic in mapping[group]:
            return mapping[group][semantic]
    return semantic


def _filtered_rows(
    columns: list[str], rows: list[list[str]], filters: list[dict[str, Any]],
    mapping: dict[str, Any], label: str,
) -> list[dict[str, str]]:
    indices: dict[str, int] = {}
    for rule in filters:
        column = _mapped_filter_column(rule, mapping)
        if column not in columns:
            raise ValueError(f"{label} CSV is missing filter column: {column!r}")
        indices[rule["column"]] = columns.index(column)
    result: list[dict[str, str]] = []
    for row in rows:
        values = dict(zip(columns, row, strict=True))
        include = True
        for rule in filters:
            value = row[indices[rule["column"]]]
            if "equals" in rule and value != str(rule["equals"]).strip():
                include = False
            if "one_of" in rule and value not in {str(option).strip() for option in rule["one_of"]}:
                include = False
        if include:
            result.append(values)
    return result


def _number(value: str, column: str, label: str, line: int) -> Decimal:
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{label} CSV row {line} has a non-numeric value in {column!r}: {value!r}") from exc
    if not number.is_finite():
        raise ValueError(f"{label} CSV row {line} value in {column!r} must be finite")
    return number


def _aggregate(
    rows: list[dict[str, str]], column: str, aggregation: str, label: str
) -> Decimal | None:
    if aggregation == "count":
        return Decimal(sum(bool(row[column]) for row in rows))
    values: list[Decimal] = []
    for line, row in enumerate(rows, start=2):
        if row[column]:
            values.append(_number(row[column], column, label, line))
    if not values:
        return None
    if aggregation == "sum":
        return sum(values, Decimal(0))
    if aggregation == "average":
        return sum(values, Decimal(0)) / Decimal(len(values))
    if aggregation == "min":
        return min(values)
    return max(values)


def _aggregate_pair(
    previous: Decimal | None, current: Decimal | None
) -> tuple[str | None, str | None, str | None, str | None]:
    if previous is None or current is None:
        return _decimal_text(previous), _decimal_text(current), None, None
    delta = current - previous
    delta_percent = None if previous == 0 else _decimal_text(delta / previous * Decimal(100))
    return (
        _decimal_text(previous) or "0",
        _decimal_text(current) or "0",
        _decimal_text(delta) or "0",
        delta_percent,
    )


def _chart_rows(
    template: dict[str, Any],
    chart: dict[str, Any],
    period_rows: dict[str, list[dict[str, str]]],
    period_mappings: dict[str, dict[str, Any]],
) -> list[dict[str, str | None]]:
    grouped: dict[str, dict[str, list[dict[str, str]]]] = {
        period: defaultdict(list) for period in ("previous", "current")
    }
    for period, rows in period_rows.items():
        dimension_column = period_mappings[period]["dimensions"][chart["dimension"]]
        for row in rows:
            grouped[period][row[dimension_column]].append(row)
    labels = sorted(set(grouped["previous"]) | set(grouped["current"]), key=str.casefold)
    categories: list[dict[str, str | None]] = []
    aggregation = chart.get("aggregation", "sum")
    for name in labels:
        values: dict[str, str | None] = {}
        for period in ("previous", "current"):
            metric_column = period_mappings[period]["metrics"][chart["metric"]]
            values[period] = (
                _decimal_text(_aggregate(grouped[period][name], metric_column, aggregation, period.title()))
                if name in grouped[period]
                else None
            )
        categories.append({"label": name, **values})
    return categories


def _chart_svg(title: str, categories: list[dict[str, str | None]]) -> str:
    width, row_height = 760, 54
    height = max(115, 58 + len(categories) * row_height)
    label_width, bar_width = 190, 480
    parsed: list[tuple[str, Decimal | None, Decimal | None]] = []
    for item in categories:
        previous = Decimal(item["previous"]) if item["previous"] is not None else None
        current = Decimal(item["current"]) if item["current"] is not None else None
        parsed.append((item["label"] or "", previous, current))
    numbers = [value for _, previous, current in parsed for value in (previous, current) if value is not None]
    minimum = min([Decimal(0), *numbers])
    maximum = max([Decimal(0), *numbers])
    span = maximum - minimum or Decimal(1)
    zero_x = label_width + float(-minimum / span) * bar_width
    rows: list[str] = [
        '<text x="190" y="21" fill="#50615e">Previous</text>',
        '<text x="270" y="21" fill="#176a61">Current</text>',
        f'<line x1="{zero_x:.1f}" y1="30" x2="{zero_x:.1f}" y2="{height - 12}" stroke="#b9c8c3"/>',
    ]
    for index, (label, previous, current) in enumerate(parsed):
        y = 42 + index * row_height
        rows.append(f'<text x="{label_width - 12}" y="{y + 18}" text-anchor="end">{html.escape(label)}</text>')
        for item, value, offset, color in (
            ("previous", previous, 0, "#9aa9a5"),
            ("current", current, 20, "#176a61"),
        ):
            if value is None:
                continue
            bar_size = float(abs(value / span)) * bar_width
            x = zero_x if value >= 0 else zero_x - bar_size
            rows.append(
                f'<rect x="{x:.1f}" y="{y + offset}" width="{bar_size:.1f}" height="13" rx="2" fill="{color}"/>'
            )
            value_text = _decimal_text(value) or "0"
            value_x = min(label_width + bar_width + 38, max(label_width + 8, x + bar_size + 6))
            if value < 0:
                value_x = max(label_width + 4, x - 40)
            rows.append(f'<text x="{value_x:.1f}" y="{y + offset + 11}">{html.escape(value_text)}</text>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{html.escape(title, quote=True)} previous and current comparison" '
        'style="width:100%;height:auto;font:12px system-ui,sans-serif">'
        + "".join(rows)
        + "</svg>"
    )


def _narratives(template: dict[str, Any], kpis: list[dict[str, Any]]) -> list[dict[str, str]]:
    values: dict[str, str] = {}
    for kpi in kpis:
        values[kpi["id"]] = kpi["current"] or "unavailable"
        values[f"{kpi['id']}_current"] = kpi["current"] or "unavailable"
        values[f"{kpi['id']}_previous"] = kpi["previous"] or "unavailable"
        values[f"{kpi['id']}_delta"] = kpi["delta"] or "unavailable"
    narratives: list[dict[str, str]] = []
    for block in template.get("narrative_blocks", []):
        try:
            rendered = block["text"].format_map(values)
        except KeyError as exc:
            raise ValueError(f"Narrative block uses an unknown KPI placeholder: {exc.args[0]!r}") from exc
        narratives.append({"title": block.get("title", ""), "text": rendered})
    return narratives


def _render_html(result: dict[str, Any]) -> str:
    template = result["template"]
    export = template.get("export_settings", {})
    title = export.get("title") or template["name"]
    subtitle = export.get("subtitle", "")
    title_html = html.escape(title)
    subtitle_html = html.escape(subtitle)
    previous_name = html.escape(result["prior_name"])
    current_name = html.escape(result["current_name"])
    kpi_cards: list[str] = []
    for item in result["kpis"]:
        previous = html.escape(item["previous"] or "—")
        current = html.escape(item["current"] or "—")
        delta = html.escape(item["delta"] or "—")
        percent = "not available" if item["delta_percent"] is None else f"{html.escape(item['delta_percent'])}%"
        kpi_cards.append(
            '<article class="kpi"><h3>' + html.escape(item["label"]) + '</h3>'
            '<div class="kpi-values"><div><span class="caption">Previous</span><strong>' + previous + '</strong></div>'
            '<div><span class="caption">Current</span><strong>' + current + '</strong></div></div>'
            '<p class="change">Change <strong>' + delta + '</strong> <span>(' + percent + ')</span></p></article>'
        )
    narrative_html = "".join(
        '<section class="narrative"><h2>' + html.escape(block["title"]) + '</h2><p>'
        + html.escape(block["text"]) + '</p></section>'
        for block in result["narrative_blocks"]
    )
    chart_html = "".join(
        '<section class="chart"><h2>' + html.escape(item["title"]) + '</h2>' + item["svg"] + '</section>'
        for item in result["charts"]
    )
    added = ", ".join(result["changed_columns"]["added"]) or "None"
    removed = ", ".join(result["changed_columns"]["removed"]) or "None"
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title_html}</title><style>
:root{{color-scheme:light;--ink:#20312e;--muted:#5f716c;--line:#dce5e1;--accent:#176a61;--paper:#f5f8f6}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 system-ui,sans-serif}}
main{{max-width:980px;margin:0 auto;padding:40px 28px 64px}}header{{border-bottom:2px solid var(--accent);padding-bottom:20px}}
h1{{font-size:32px;line-height:1.15;margin:0 0 8px}}h2{{font-size:20px;margin:0 0 14px}}h3{{font-size:15px;margin:0 0 16px}}
.sources,.caption{{color:var(--muted);font-size:13px}}.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px;margin:24px 0}}
.kpi,.narrative,.chart,.changes{{background:white;border:1px solid var(--line);border-radius:9px;padding:18px}}
.kpi-values{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}.kpi-values div{{display:grid;gap:4px}}.kpi-values strong{{font-size:21px}}
.change{{border-top:1px solid var(--line);padding-top:12px;margin:14px 0 0}}.change span{{color:var(--muted)}}
.narrative,.chart,.changes{{margin:16px 0}}.narrative p{{margin:0}}.changes p{{margin:6px 0}}.chart svg{{display:block;overflow:visible}}
footer{{margin-top:28px;color:var(--muted);font-size:12px}}
@media print{{body{{background:#fff}}main{{max-width:none;padding:0}}.kpi,.narrative,.chart,.changes{{break-inside:avoid}}}}
</style></head><body><main><header><h1>{title_html}</h1>
{f'<p class="subtitle">{subtitle_html}</p>' if subtitle else ''}
<div class="sources">Previous {previous_name} &nbsp;·&nbsp; Current {current_name}</div></header>
<section class="kpis">{''.join(kpi_cards)}</section>{narrative_html}{chart_html}
<section class="changes"><h2>Source columns</h2><p>Added: {html.escape(added)}</p><p>Removed: {html.escape(removed)}</p></section>
<footer>Refreshed from the saved “{html.escape(template['name'])}” report template.</footer></main></body></html>'''


def build_refresh(
    template: dict[str, Any],
    prior_text: str,
    current_text: str,
    prior_name: str = "prior.csv",
    current_name: str = "current.csv",
    current_mapping: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply a saved mapping to both periods and render a comparative report."""
    _validate_template(template)
    previous_columns, previous_raw = _read_csv(prior_text, "Previous")
    current_columns, current_raw = _read_csv(current_text, "Current")
    previous_mapping = template["source_mapping"]
    current_mapping = current_mapping or previous_mapping
    if not isinstance(current_mapping, dict):
        raise ValueError("current_mapping must contain dimensions and metrics")
    for group in ("dimensions", "metrics"):
        selected = current_mapping.get(group)
        expected = previous_mapping[group]
        if not isinstance(selected, dict) or set(selected) != set(expected):
            raise ValueError(f"current_mapping.{group} must map the saved semantic fields")
        if any(not isinstance(column, str) or not column.strip() for column in selected.values()):
            raise ValueError(f"current_mapping.{group} values must be CSV column names")
    required_previous = set(previous_mapping["dimensions"].values()) | set(previous_mapping["metrics"].values())
    required_current = set(current_mapping["dimensions"].values()) | set(current_mapping["metrics"].values())
    for rule in template.get("filters", []):
        required_previous.add(_mapped_filter_column(rule, previous_mapping))
        required_current.add(_mapped_filter_column(rule, current_mapping))
    missing_previous = sorted(required_previous - set(previous_columns))
    missing_current = sorted(required_current - set(current_columns))
    if missing_previous or missing_current:
        messages: list[str] = []
        if missing_previous:
            messages.append(f"Previous CSV is missing mapped columns: {', '.join(missing_previous)}")
        if missing_current:
            messages.append(f"Current CSV is missing mapped columns: {', '.join(missing_current)}")
        raise ValueError("; ".join(messages))

    filters = template.get("filters", [])
    previous_rows = _filtered_rows(previous_columns, previous_raw, filters, previous_mapping, "Previous")
    current_rows = _filtered_rows(current_columns, current_raw, filters, current_mapping, "Current")
    if not previous_rows:
        raise ValueError("Filters removed all previous-period rows")
    if not current_rows:
        raise ValueError("Filters removed all current-period rows")

    kpis: list[dict[str, Any]] = []
    for spec in template["kpis"]:
        aggregation = spec.get("aggregation", "sum")
        previous_column = previous_mapping["metrics"][spec["metric"]]
        current_column = current_mapping["metrics"][spec["metric"]]
        previous = _aggregate(previous_rows, previous_column, aggregation, "Previous")
        current = _aggregate(current_rows, current_column, aggregation, "Current")
        previous_text, current_text_value, delta, delta_percent = _aggregate_pair(previous, current)
        kpis.append({
            "id": spec["id"],
            "label": spec.get("label", spec["id"]),
            "metric": spec["metric"],
            "aggregation": aggregation,
            "previous": previous_text,
            "current": current_text_value,
            "delta": delta,
            "delta_percent": delta_percent,
        })

    period_rows = {"previous": previous_rows, "current": current_rows}
    charts: list[dict[str, Any]] = []
    period_mappings = {"previous": previous_mapping, "current": current_mapping}
    for index, spec in enumerate(template.get("charts", []), start=1):
        categories = _chart_rows(template, spec, period_rows, period_mappings)
        title = spec.get("title", f"Chart {index}")
        charts.append({
            "id": spec.get("id", f"chart_{index}"),
            "title": title,
            "type": "bar",
            "dimension": spec["dimension"],
            "metric": spec["metric"],
            "aggregation": spec.get("aggregation", "sum"),
            "categories": categories,
            "svg": _chart_svg(title, categories),
        })

    result: dict[str, Any] = {
        "template": template,
        "prior_name": prior_name,
        "current_name": current_name,
        "period_mappings": period_mappings,
        "columns": {"previous": previous_columns, "current": current_columns},
        "changed_columns": {
            "added": [column for column in current_columns if column not in previous_columns],
            "removed": [column for column in previous_columns if column not in current_columns],
        },
        "row_counts": {"previous": len(previous_rows), "current": len(current_rows)},
        "kpis": kpis,
        "charts": charts,
        "narrative_blocks": _narratives(template, kpis),
    }
    result["html"] = _render_html(result)
    return result


def _pdf_text(value: str, x: int, y: int, size: int = 10, color: str = "0 0 0") -> str:
    safe = value.encode("cp1252", "replace").decode("cp1252")
    safe = safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    safe = "".join(character if ord(character) >= 32 else " " for character in safe)
    return f"{color} rg BT /F1 {size} Tf {x} {y} Td ({safe}) Tj ET\n"


def _pdf_report_content(result: dict[str, Any]) -> list[bytes]:
    pages: list[bytearray] = [bytearray()]
    y = 750

    def next_page() -> None:
        nonlocal y
        pages.append(bytearray())
        y = 750

    def draw(text: str, size: int = 10, x: int = 44, color: str = "0 0 0", gap: int = 16) -> None:
        nonlocal y
        if y < 54:
            next_page()
        pages[-1].extend(_pdf_text(text, x, y, size, color).encode("cp1252", "replace"))
        y -= gap

    def paragraph(text: str) -> None:
        for line in textwrap.wrap(text, width=94, break_long_words=True, break_on_hyphens=False) or [""]:
            draw(line, gap=14)

    template = result["template"]
    title = template.get("export_settings", {}).get("title") or template["name"]
    draw(title, 21, gap=28)
    subtitle = template.get("export_settings", {}).get("subtitle")
    if subtitle:
        draw(subtitle, 10, color="0.32 0.40 0.38", gap=18)
    draw(f"Previous: {result['prior_name']}   Current: {result['current_name']}", 9, color="0.32 0.40 0.38", gap=26)
    draw("KPI comparison", 14, color="0.09 0.42 0.38", gap=21)
    for item in result["kpis"]:
        percent = "n/a" if item["delta_percent"] is None else f"{item['delta_percent']}%"
        draw(f"{item['label']}: {item['previous']}  ->  {item['current']}   change {item['delta']} ({percent})")
    for block in result["narrative_blocks"]:
        draw(block["title"] or "Narrative", 13, color="0.09 0.42 0.38", gap=20)
        paragraph(block["text"])
        y -= 6
    for chart in result["charts"]:
        draw(chart["title"], 14, color="0.09 0.42 0.38", gap=23)
        draw("Previous and current by " + chart["dimension"], 9, color="0.32 0.40 0.38", gap=16)
        values = [
            Decimal(value)
            for category in chart["categories"]
            for value in (category["previous"], category["current"])
            if value is not None
        ]
        minimum, maximum = min([Decimal(0), *values]), max([Decimal(0), *values])
        span = maximum - minimum or Decimal(1)
        chart_x, chart_width = 220, 300
        zero_x = chart_x + int((-minimum / span) * chart_width)
        for category in chart["categories"]:
            if y < 90:
                next_page()
            draw(category["label"][:26], 9, gap=22)
            for offset, key, color in ((0, "previous", "0.61 0.67 0.65"), (9, "current", "0.09 0.42 0.38")):
                raw_value = category[key]
                if raw_value is None:
                    continue
                value = Decimal(raw_value)
                width = int(abs(value / span) * chart_width)
                x = zero_x if value >= 0 else zero_x - width
                pages[-1].extend(
                    f"{color} rg {x} {y + 3 - offset} {width} 5 re f\n".encode("ascii")
                )
            y -= 13
        y -= 12
    if not result["charts"]:
        draw("No charts selected in the saved template.", 9, color="0.32 0.40 0.38")
    return [bytes(page) for page in pages]


def _pdf_bytes(result: dict[str, Any]) -> bytes:
    contents = _pdf_report_content(result)
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    page_ids: list[int] = []
    for content in contents:
        page_id = len(objects) + 1
        stream_id = page_id + 1
        page_ids.append(page_id)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {stream_id} 0 R >>".encode("ascii")
        )
        objects.append(b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"endstream")
    kids = " ".join(f"{identifier} 0 R" for identifier in page_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for identifier, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{identifier} 0 obj\n".encode("ascii"))
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return bytes(output)


def export_pdf(result: dict[str, Any], path: str | Path) -> Path:
    """Write a compact, print-ready PDF with KPI and chart comparisons."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(_pdf_bytes(result))
    return destination
