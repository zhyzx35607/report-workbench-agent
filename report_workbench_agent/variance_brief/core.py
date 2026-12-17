from __future__ import annotations

import csv
import html
import io
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any


_NUMBER = re.compile(r"[+-]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")


def _number(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == 0:
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _display(value: Decimal | None, *, signed: bool = False) -> str:
    if value is None:
        return "n/a"
    text = format(value, "+,f" if signed else ",f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def inspect_csv(text: str) -> dict[str, Any]:
    """Validate an uploaded CSV and return its columns and a small preview."""
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        headers = next(reader, None)
        if not headers or not any(header.strip() for header in headers):
            raise ValueError("CSV must contain a header row")
        columns = [header.strip() for header in headers]
        if any(not column for column in columns) or len(set(columns)) != len(columns):
            raise ValueError("CSV column names must be non-empty and unique")
        preview: list[list[str]] = []
        row_count = 0
        for line, row in enumerate(reader, 2):
            if not any(value.strip() for value in row):
                continue
            if len(row) != len(headers):
                raise ValueError(f"CSV row {line} has {len(row)} values; expected {len(headers)}")
            row_count += 1
            if len(preview) < 8:
                preview.append(row)
    except csv.Error as exc:
        raise ValueError("CSV format is invalid") from exc
    if not row_count:
        raise ValueError("CSV must contain at least one data row")
    return {"columns": columns, "preview": preview, "row_count": row_count}


def _read_period(
    text: str,
    selected: dict[str, str],
    label: str,
    aggregation: str,
) -> tuple[dict[str, list[Decimal]], list[dict[str, Any]]]:
    preview = inspect_csv(text)
    columns = preview["columns"]
    if not isinstance(selected, dict) or set(selected) != {"metric", "group"}:
        raise ValueError(f"{label} columns must map metric and group")
    missing = [key for key, column in selected.items() if column not in columns]
    if missing:
        details = ", ".join(f"{key} column {selected[key]!r}" for key in missing)
        raise ValueError(f"{label} CSV is missing selected {details}")
    group_index, metric_index = columns.index(selected["group"]), columns.index(selected["metric"])
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    next(reader)
    values: dict[str, list[Decimal]] = defaultdict(list)
    source_rows: list[dict[str, Any]] = []
    for line, row in enumerate(reader, 2):
        if not any(value.strip() for value in row):
            continue
        group = row[group_index].strip() or "(blank)"
        raw = row[metric_index].strip()
        amount: Decimal | None = None
        if aggregation != "count":
            if not _NUMBER.fullmatch(raw):
                raise ValueError(f"{label} CSV row {line} has a non-numeric {selected['metric']} value: {raw!r}")
            try:
                amount = Decimal(raw.replace(",", ""))
            except InvalidOperation as exc:
                raise ValueError(f"{label} CSV row {line} has a non-numeric {selected['metric']} value: {raw!r}") from exc
            if (not amount.is_finite() or amount.adjusted() > 38
                    or not -38 <= amount.as_tuple().exponent <= 38):
                raise ValueError(f"{label} CSV row {line} metric exceeds supported precision")
        values[group].append(amount if amount is not None else Decimal(1))
        source_rows.append({
            "row": line,
            "group": group,
            "metric": _number(amount) if amount is not None else raw,
            "values": {column: value for column, value in zip(columns, row)},
        })
    return dict(values), source_rows


def _period_total(groups: dict[str, list[Decimal]], aggregation: str) -> Decimal:
    all_values = [value for group_values in groups.values() for value in group_values]
    if aggregation == "count":
        return Decimal(len(all_values))
    total = sum(all_values, Decimal(0))
    return total / len(all_values) if aggregation == "average" else total


def _segment_value(values: list[Decimal] | None, aggregation: str) -> Decimal | None:
    if not values:
        return None
    if aggregation == "count":
        return Decimal(len(values))
    total = sum(values, Decimal(0))
    return total / len(values) if aggregation == "average" else total


def _contributions(
    baseline: dict[str, list[Decimal]], current: dict[str, list[Decimal]], aggregation: str
) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    baseline_count = sum(len(values) for values in baseline.values())
    current_count = sum(len(values) for values in current.values())
    for group in sorted(set(baseline) | set(current), key=str.casefold):
        old_values, new_values = baseline.get(group, []), current.get(group, [])
        old, new = _segment_value(old_values, aggregation), _segment_value(new_values, aggregation)
        if aggregation in {"sum", "count"}:
            contribution = (new or Decimal(0)) - (old or Decimal(0))
        else:
            # Symmetric share-and-rate decomposition: mix change and within-group
            # average change sum exactly to the change in the overall mean.
            old_share = Decimal(len(old_values)) / baseline_count if baseline_count else Decimal(0)
            new_share = Decimal(len(new_values)) / current_count if current_count else Decimal(0)
            old_rate = old if old is not None else new or Decimal(0)
            new_rate = new if new is not None else old or Decimal(0)
            contribution = (
                (old_share + new_share) / 2 * (new_rate - old_rate)
                + (old_rate + new_rate) / 2 * (new_share - old_share)
            )
        segments.append({
            "segment": group,
            "baseline_value": _number(old),
            "current_value": _number(new),
            "baseline_rows": len(old_values),
            "current_rows": len(new_values),
            "contribution": contribution,
        })
    # Decimal division can round repeating means; put any final-context residue
    # on the first segment so serialized contributions still reconcile exactly.
    if segments:
        target = _period_total(current, aggregation) - _period_total(baseline, aggregation)
        residue = target - sum((item["contribution"] for item in segments), Decimal(0))
        segments[0]["contribution"] += residue
    return segments


def _default_commentary(
    metric: str,
    aggregation: str,
    change: Decimal,
    percent: Decimal | None,
    positives: list[dict[str, Any]],
    negatives: list[dict[str, Any]],
) -> str:
    direction = "increased" if change > 0 else "decreased" if change < 0 else "was unchanged"
    amount = _display(abs(change))
    percentage = f" ({_display(abs(percent))}%)" if percent is not None else ""
    top_positive = positives[0] if positives else None
    top_negative = negatives[0] if negatives else None
    main = f"{metric} {direction} by {amount}{percentage}."
    details = []
    if top_positive:
        details.append(f"{top_positive['segment']} contributed +{_display(Decimal(top_positive['contribution']))}")
    if top_negative:
        details.append(f"{top_negative['segment']} contributed {_display(Decimal(top_negative['contribution']), signed=True)}")
    if details:
        main += " The largest observed segment contributions were " + " and ".join(details) + "."
    if aggregation == "average":
        main += " Contributions decompose the average change across shifts in segment mix and within-segment averages."
    main += " These are observed period differences; the data does not establish their causes."
    return main


def _waterfall_svg(segments: list[dict[str, Any]], baseline: Decimal, current: Decimal) -> str:
    ordered = sorted(segments, key=lambda item: (-abs(item["contribution"]), item["segment"].casefold()))
    height = max(170, 98 + len(ordered) * 35)
    width, left, right = 820, 180, 50
    chart_width = width - left - right
    running = baseline
    points = [baseline]
    for item in ordered:
        running += item["contribution"]
        points.append(running)
    low = min([Decimal(0), *points, current])
    high = max([Decimal(0), *points, current])
    span = high - low or Decimal(1)
    scale = Decimal(chart_width) / span
    x = lambda value: float(Decimal(left) + (value - low) * scale)
    zero = x(Decimal(0))
    lines = [
        f'<line x1="{zero:.1f}" y1="20" x2="{zero:.1f}" y2="{height - 12}" stroke="#aebcb5"/>',
    ]
    y = 30
    for label, value, color, is_total in [("Baseline", baseline, "#526d67", True)]:
        x0, x1 = sorted((zero, x(value)))
        lines.append(f'<text x="{left - 12}" y="{y + 15}" text-anchor="end">{label}</text>')
        lines.append(f'<rect x="{x0:.1f}" y="{y}" width="{max(1, x1 - x0):.1f}" height="20" rx="3" fill="{color}"/>')
        lines.append(f'<text x="{min(width - right, x1 + 6):.1f}" y="{y + 15}">{_display(value)}</text>')
        y += 34
    running = baseline
    for item in ordered:
        end = running + item["contribution"]
        x0, x1 = sorted((x(running), x(end)))
        color = "#27836f" if item["contribution"] >= 0 else "#c65b4b"
        lines.append(f'<text x="{left - 12}" y="{y + 15}" text-anchor="end">{html.escape(item["segment"])}</text>')
        lines.append(f'<rect x="{x0:.1f}" y="{y}" width="{max(1, x1 - x0):.1f}" height="20" rx="3" fill="{color}"/>')
        lines.append(f'<text x="{min(width - right, x1 + 6):.1f}" y="{y + 15}">{_display(item["contribution"], signed=True)}</text>')
        running = end
        y += 34
    x0, x1 = sorted((zero, x(current)))
    lines.append(f'<text x="{left - 12}" y="{y + 15}" text-anchor="end">Current</text>')
    lines.append(f'<rect x="{x0:.1f}" y="{y}" width="{max(1, x1 - x0):.1f}" height="20" rx="3" fill="#526d67"/>')
    lines.append(f'<text x="{min(width - right, x1 + 6):.1f}" y="{y + 15}">{_display(current)}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
            f'aria-label="Contribution waterfall from {_display(baseline)} to {_display(current)}" '
            f'style="width:100%;height:auto;font:13px system-ui,sans-serif">{"".join(lines)}</svg>')


def _render_markdown(result: dict[str, Any]) -> str:
    lines = [
        "# Variance Brief", "",
        f"**Metric:** {_cell(result['metric'])}  ",
        f"**Aggregation:** {_cell(result['aggregation'])}  ",
        f"**Segmented by:** {_cell(result['group_by'])}", "",
        "## Commentary", "", result["commentary"], "",
        "## Period comparison", "",
        "| Period | Total | Rows |", "| --- | ---: | ---: |",
        f"| Baseline · {_cell(result['baseline']['source_name'])} | {_display(Decimal(result['baseline']['total']))} | {result['baseline']['rows']} |",
        f"| Current · {_cell(result['current']['source_name'])} | {_display(Decimal(result['current']['total']))} | {result['current']['rows']} |",
        f"| Change | {_display(Decimal(result['change']), signed=True)} ({_display(Decimal(result['change_percent'])) + '%' if result['change_percent'] is not None else 'n/a'}) | — |",
        "", "## Segment contributions", "",
        "Positive values increased the KPI; negative values reduced it. Contributions reconcile to the total change.", "",
        f"| Rank | Segment | Baseline | Current | Contribution | Baseline rows | Current rows |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for segment in result["segments"]:
        lines.append(
            f"| {segment['rank']} | {_cell(segment['segment'])} | "
            f"{_display(Decimal(segment['baseline_value'])) if segment['baseline_value'] is not None else '—'} | "
            f"{_display(Decimal(segment['current_value'])) if segment['current_value'] is not None else '—'} | "
            f"{_display(Decimal(segment['contribution']), signed=True)} | {segment['baseline_rows']} | {segment['current_rows']} |"
        )
    lines.extend(["", f"**Reconciliation:** contributions total {_display(Decimal(result['contribution_total']), signed=True)}; KPI change is {_display(Decimal(result['change']), signed=True)}.", ""])
    return "\n".join(lines)


def _render_html(result: dict[str, Any]) -> str:
    row_html = "".join(
        f"<tr><td>{segment['rank']}</td><th scope=\"row\">{html.escape(segment['segment'])}</th>"
        f"<td>{_display(Decimal(segment['baseline_value'])) if segment['baseline_value'] is not None else '—'}</td>"
        f"<td>{_display(Decimal(segment['current_value'])) if segment['current_value'] is not None else '—'}</td>"
        f"<td class=\"{'positive' if Decimal(segment['contribution']) >= 0 else 'negative'}\">{_display(Decimal(segment['contribution']), signed=True)}</td>"
        f"<td>{segment['baseline_rows']}</td><td>{segment['current_rows']}</td></tr>"
        for segment in result["segments"]
    )
    styles = """
body{max-width:1000px;margin:32px auto;padding:0 20px;font:15px/1.55 system-ui,sans-serif;color:#1b302e;background:#f4f8f6}
header,section{background:white;border:1px solid #dce7e1;border-radius:14px;padding:22px;margin:14px 0}
h1{margin:0}.muted{color:#657a73;font-size:.9rem}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}.metric{padding:14px;background:#f3f7f5;border-radius:9px}.metric span{display:block;color:#657a73}.metric strong{font-size:1.4rem}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:9px;border-bottom:1px solid #e4ebe7}td:nth-child(n+3){text-align:right}.positive{color:#16745f}.negative{color:#b74338}[contenteditable=true]{outline:1px dashed #85a79e;padding:12px;border-radius:8px;min-height:44px}figure{margin:8px 0}@media print{body{margin:0;background:white}header,section{break-inside:avoid;border-color:#bbb}}
"""
    total_pct = _display(Decimal(result["change_percent"])) + "%" if result["change_percent"] is not None else "n/a"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>Variance Brief</title><style>{styles}</style></head><body>
<header><h1>Variance Brief</h1><div class="muted">{html.escape(result['metric'])} · {html.escape(result['aggregation'])} by {html.escape(result['group_by'])}</div><div class="muted">Baseline: {html.escape(result['baseline']['source_name'])} · Current: {html.escape(result['current']['source_name'])}</div></header>
<section><h2>Commentary</h2><div contenteditable="true" aria-label="Editable commentary">{html.escape(result['commentary'])}</div></section>
<section><h2>Period comparison</h2><div class="metrics"><div class="metric"><span>Baseline · {html.escape(result['baseline']['source_name'])}</span><strong>{_display(Decimal(result['baseline']['total']))}</strong><span>{result['baseline']['rows']} rows</span></div><div class="metric"><span>Current · {html.escape(result['current']['source_name'])}</span><strong>{_display(Decimal(result['current']['total']))}</strong><span>{result['current']['rows']} rows</span></div><div class="metric"><span>Change</span><strong>{_display(Decimal(result['change']), signed=True)}</strong><span>{total_pct}</span></div></div></section>
<section><h2>Contribution waterfall</h2><figure>{result['waterfall_svg']}<figcaption class="muted">Each step shows a segment's observed contribution. Causes are not inferred.</figcaption></figure></section>
<section><h2>Segment contributions</h2><p class="muted">Positive and negative contributions reconcile to the total KPI change.</p><table><thead><tr><th>Rank</th><th>Segment</th><th>Baseline</th><th>Current</th><th>Contribution</th><th>Baseline rows</th><th>Current rows</th></tr></thead><tbody>{row_html}</tbody></table></section>
</body></html>"""


def render_group_html(result: dict[str, Any], group: str) -> str:
    """Render a standalone HTML report for one selected group."""
    def escape(value: object) -> str:
        return html.escape(str(value), quote=True)

    source_rows = result.get("source_rows", {})
    period_rows = {
        period: [
            row for row in source_rows.get(period, [])
            if row.get("group") == group
        ]
        for period in ("baseline", "current")
    }
    segment = next(
        (item for item in result.get("segments", []) if item.get("segment") == group),
        None,
    )
    has_rows = any(period_rows.values())
    raw_fields = list(dict.fromkeys(
        field
        for period in ("baseline", "current")
        for row in period_rows[period]
        for field in (row.get("values", {}) if isinstance(row.get("values", {}), dict) else {})
    ))
    if not raw_fields:
        raw_fields = ["分组", "指标值"]

    def detail_table(period: str, label: str) -> str:
        rows = period_rows[period]
        headers = "".join(f"<th scope=\"col\">{escape(field)}</th>" for field in raw_fields)
        body: list[str] = []
        for row in rows:
            values = row.get("values", {})
            if not isinstance(values, dict):
                values = {}
            if raw_fields == ["group", "metric"] and not values:
                cells = (row.get("group", ""), row.get("metric", ""))
            else:
                cells = tuple(values.get(field, "") for field in raw_fields)
            body.append(
                f"<tr><td>{escape(row.get('row', ''))}</td>"
                + "".join(f"<td>{escape(value)}</td>" for value in cells)
                + "</tr>"
            )
        if not body:
            body.append(
                f"<tr><td colspan=\"{len(raw_fields) + 1}\" class=\"muted\">"
                "此期间没有该分组的来源行。</td></tr>"
            )
        return (
            f"<section><h2>{escape(label)} · {escape(result[period]['source_name'])}</h2>"
            f"<div class=\"table-wrap\"><table><thead><tr><th scope=\"col\">CSV 行号</th>{headers}</tr></thead>"
            f"<tbody>{''.join(body)}</tbody></table></div></section>"
        )

    styles = """
body{max-width:1100px;margin:32px auto;padding:0 20px;font:15px/1.55 system-ui,sans-serif;color:#1b302e;background:#f4f8f6}
header,section{background:white;border:1px solid #dce7e1;border-radius:14px;padding:22px;margin:14px 0}
h1{margin:0}.muted{color:#657a73;font-size:.9rem}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}.metric{padding:14px;background:#f3f7f5;border-radius:9px}.metric span{display:block;color:#657a73}.metric strong{font-size:1.4rem}
.table-wrap{overflow-x:auto}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:9px;border-bottom:1px solid #e4ebe7;overflow-wrap:anywhere}.notice{border-color:#e2b869;background:#fff9e9}.commentary{white-space:pre-wrap}
@media print{body{margin:0;background:white}header,section{break-inside:avoid;border-color:#bbb}}
"""
    escaped_group = escape(group)
    title = escape(f"KPI 差异简报 · {group}")
    metadata = f"{escape(result['metric'])} · {escape(result['aggregation'])} · 按 {escape(result['group_by'])} 分组"
    baseline_total = _display(Decimal(result["baseline"]["total"]))
    current_total = _display(Decimal(result["current"]["total"]))
    change = _display(Decimal(result["change"]), signed=True)
    change_percent = (
        f"{_display(Decimal(result['change_percent']))}%"
        if result.get("change_percent") is not None else "基准值为 0，无法计算"
    )
    overall_summary = (
        "<section><h2>简报总体指标</h2><div class=\"metrics\">"
        f"<div class=\"metric\"><span>基准期间 · {escape(result['baseline']['source_name'])}</span>"
        f"<strong>{escape(baseline_total)}</strong><span>{escape(result['baseline']['rows'])} 条记录</span></div>"
        f"<div class=\"metric\"><span>当前期间 · {escape(result['current']['source_name'])}</span>"
        f"<strong>{escape(current_total)}</strong><span>{escape(result['current']['rows'])} 条记录</span></div>"
        f"<div class=\"metric\"><span>总变化</span><strong>{escape(change)}</strong>"
        f"<span>变化率：{escape(change_percent)}</span></div></div></section>"
    )
    commentary = result.get("commentary", "")
    commentary_section = (
        f"<section><h2>简报说明</h2><p class=\"commentary\">{escape(commentary)}</p></section>"
        if commentary else ""
    )
    if segment is None:
        summary = (
            f'<section class="notice" role="status"><h2>没有匹配结果</h2>'
            f'<p>所选分组 <strong>{escaped_group}</strong> 在基准期间和当前期间均没有匹配数据。</p></section>'
        )
    else:
        baseline_value = segment.get("baseline_value")
        current_value = segment.get("current_value")
        baseline_display = _display(Decimal(baseline_value)) if baseline_value is not None else "—"
        current_display = _display(Decimal(current_value)) if current_value is not None else "—"
        contribution_display = _display(Decimal(segment["contribution"]), signed=True)
        summary = (
            f"<section><h2>所选分组汇总 · {escaped_group}</h2><div class=\"metrics\">"
            f"<div class=\"metric\"><span>基准期间 · {escape(result['baseline']['source_name'])}</span>"
            f"<strong>{escape(baseline_display)}</strong><span>{escape(segment['baseline_rows'])} 条来源行</span></div>"
            f"<div class=\"metric\"><span>当前期间 · {escape(result['current']['source_name'])}</span>"
            f"<strong>{escape(current_display)}</strong><span>{escape(segment['current_rows'])} 条来源行</span></div>"
            f"<div class=\"metric\"><span>分组贡献</span><strong>{escape(contribution_display)}</strong></div>"
            "</div></section>"
        )

    no_rows_notice = "" if has_rows or segment is None else (
        f'<section class="notice" role="status"><p>所选分组 <strong>{escaped_group}</strong> 在两期均没有来源明细。</p></section>'
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>{title}</title><style>{styles}</style></head><body>
<header><h1>KPI 差异简报</h1><div class="muted">{metadata}</div><p>筛选分组：<strong>{escaped_group}</strong></p></header>
{overall_summary}{commentary_section}{summary}{no_rows_notice}{detail_table('baseline', '基准期间明细')}{detail_table('current', '当前期间明细')}
</body></html>"""


def _csv_text(value: object) -> str:
    text = str(value)
    dangerous = text.lstrip().startswith(("=", "+", "-", "@"))
    return "'" + text if dangerous or text.startswith(("\t", "\r")) else text


def _render_csv(result: dict[str, Any]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "metric", "aggregation", "group_by", "baseline_period", "baseline_total",
        "current_period", "current_total", "change", "change_percent", "commentary",
        "rank", "segment", "baseline_value", "current_value", "contribution",
        "baseline_rows", "current_rows",
    ])
    for item in result["segments"]:
        writer.writerow([
            _csv_text(result["metric"]), _csv_text(result["aggregation"]), _csv_text(result["group_by"]),
            _csv_text(result["baseline"]["source_name"]), result["baseline"]["total"],
            _csv_text(result["current"]["source_name"]), result["current"]["total"],
            result["change"], result["change_percent"] or "", _csv_text(result["commentary"]),
            item["rank"], _csv_text(item["segment"]),
            item["baseline_value"] if item["baseline_value"] is not None else "",
            item["current_value"] if item["current_value"] is not None else "",
            item["contribution"], item["baseline_rows"], item["current_rows"],
        ])
    return output.getvalue()


def build_variance_brief(
    baseline_text: str,
    current_text: str,
    columns: dict[str, dict[str, str]],
    aggregation: str = "sum",
    *,
    baseline_name: str = "baseline.csv",
    current_name: str = "current.csv",
    narrative: str | None = None,
) -> dict[str, Any]:
    """Compare two CSV periods and attribute the KPI change to selected groups."""
    aggregation = aggregation.casefold().replace("avg", "average")
    if aggregation not in {"sum", "average", "count"}:
        raise ValueError("aggregation must be sum, average, or count")
    if not isinstance(columns, dict) or set(columns) != {"baseline", "current"}:
        raise ValueError("columns must provide baseline and current mappings")
    for side in ("baseline", "current"):
        if not isinstance(columns[side], dict) or set(columns[side]) != {"metric", "group"}:
            raise ValueError(f"{side} columns must map metric and group")

    baseline, baseline_rows = _read_period(baseline_text, columns["baseline"], "Baseline", aggregation)
    current, current_rows = _read_period(current_text, columns["current"], "Current", aggregation)
    all_values = [value for groups in (baseline, current) for values in groups.values() for value in values if value]
    precision = 28
    if all_values:
        precision = max(
            precision,
            max(value.adjusted() for value in all_values)
            + len(str(len(all_values)))
            - min(value.as_tuple().exponent for value in all_values)
            + 2,
        )
    if aggregation == "average" and precision > 28:
        precision += len(str(max(len(baseline_rows), len(current_rows))))
    with localcontext() as context:
        context.prec = max(context.prec, precision)
        return _build_variance_brief_result(
            baseline,
            current,
            baseline_rows,
            current_rows,
            columns,
            aggregation,
            baseline_name,
            current_name,
            narrative,
        )


def _build_variance_brief_result(
    baseline: dict[str, list[Decimal]],
    current: dict[str, list[Decimal]],
    baseline_rows: list[dict[str, Any]],
    current_rows: list[dict[str, Any]],
    columns: dict[str, dict[str, str]],
    aggregation: str,
    baseline_name: str,
    current_name: str,
    narrative: str | None,
) -> dict[str, Any]:
    metric = columns["current"]["metric"]
    group_by = columns["current"]["group"]
    baseline_total = _period_total(baseline, aggregation)
    current_total = _period_total(current, aggregation)
    change = current_total - baseline_total
    change_percent = change / baseline_total * Decimal(100) if baseline_total else None
    raw_segments = _contributions(baseline, current, aggregation)
    raw_segments.sort(key=lambda item: (-abs(item["contribution"]), item["segment"].casefold()))
    segments: list[dict[str, Any]] = []
    for rank, item in enumerate(raw_segments, 1):
        segments.append({**item, "rank": rank, "contribution": _number(item["contribution"])})
    positive = [item for item in segments if Decimal(item["contribution"]) > 0]
    negative = [item for item in segments if Decimal(item["contribution"]) < 0]
    contribution_total = sum((Decimal(item["contribution"]) for item in segments), Decimal(0))
    commentary = narrative if narrative is not None else _default_commentary(
        metric, aggregation, change, change_percent, positive, negative
    )
    result: dict[str, Any] = {
        "metric": metric,
        "group_by": group_by,
        "aggregation": aggregation,
        "baseline": {"source_name": baseline_name, "total": _number(baseline_total), "rows": len(baseline_rows)},
        "current": {"source_name": current_name, "total": _number(current_total), "rows": len(current_rows)},
        "change": _number(change),
        "change_percent": _number(change_percent),
        "segments": segments,
        "positive_contributions": positive,
        "negative_contributions": negative,
        "contribution_total": _number(contribution_total),
        "commentary": commentary,
        "source_rows": {"baseline": baseline_rows, "current": current_rows},
    }
    result["waterfall_svg"] = _waterfall_svg(raw_segments, baseline_total, current_total)
    result["html"] = _render_html(result)
    result["markdown"] = _render_markdown(result)
    result["csv"] = _render_csv(result)
    return result


def with_commentary(result: dict[str, Any], narrative: str) -> dict[str, Any]:
    """Return the same analysis with analyst-edited commentary in its exports."""
    updated = {**result, "commentary": narrative}
    updated["html"] = _render_html(updated)
    updated["markdown"] = _render_markdown(updated)
    updated["csv"] = _render_csv(updated)
    return updated
