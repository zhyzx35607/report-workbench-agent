from __future__ import annotations

import csv
import html
import io
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation


def _parse_date(value: str) -> date | None:
    value = value.strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _money(value: Decimal, *, signed: bool = False) -> str:
    format_spec = "+,f" if signed else ",f"
    text = format(value, format_spec)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _markdown_cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def _svg_chart(rankings: list[dict]) -> str:
    width, height = 760, max(130, 56 + len(rankings) * 34)
    label_width, right_margin = 180, 54
    chart_width = width - label_width - right_margin
    largest = max((item["total"] for item in rankings), default=Decimal(0))
    largest = max(largest, Decimal(1))
    rows = []
    for index, item in enumerate(rankings):
        y = 28 + index * 34
        bar_width = float(item["total"] / largest) * chart_width
        color = "#176a61" if index == 0 else "#5d9d91"
        rows.append(
            f'<text x="{label_width - 12}" y="{y + 15}" text-anchor="end">'
            f'{html.escape(item["category"])}</text>'
            f'<rect x="{label_width}" y="{y}" width="{bar_width:.1f}" '
            f'height="21" rx="3" fill="{color}"/>'
            f'<text x="{min(label_width + bar_width + 8, width - right_margin + 4):.1f}" '
            f'y="{y + 15}">{_money(item["total"])}</text>'
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
        'aria-label="Current week totals by category" style="width:100%;height:auto;font:13px system-ui,sans-serif">'
        f'<line x1="{label_width}" y1="12" x2="{label_width}" y2="{height - 8}" stroke="#ccd8d2"/>'
        + "".join(rows)
        + "</svg>"
    )


def build_brief(
    csv_text: str,
    date_column: str,
    metric_column: str,
    group_column: str,
    week_start: str,
    *,
    source_name: str = "uploaded.csv",
    narrative: str | None = None,
) -> dict:
    """Calculate a Monday-to-Sunday brief and return data plus both export formats."""
    try:
        start = date.fromisoformat(week_start)
    except ValueError as exc:
        raise ValueError("Week must be a date in YYYY-MM-DD format") from exc
    if start.weekday() != 0:
        raise ValueError("Week start must be a Monday")

    reader = csv.DictReader(io.StringIO(csv_text))
    columns = reader.fieldnames or []
    required = [date_column, metric_column, group_column]
    missing = [column for column in required if column not in columns]
    if missing:
        raise ValueError(f"CSV is missing selected column(s): {', '.join(missing)}")

    previous_start = start - timedelta(days=7)
    current_end = start + timedelta(days=7)
    totals = {"current": Decimal(0), "previous": Decimal(0)}
    category_totals: dict[str, Decimal] = {}
    row_counts = {"current": 0, "previous": 0}
    skipped_rows = 0
    for row in reader:
        row_date = _parse_date(row.get(date_column) or "")
        if row_date is None:
            skipped_rows += 1
            continue
        try:
            amount = Decimal((row.get(metric_column) or "").strip().replace(",", ""))
        except InvalidOperation:
            skipped_rows += 1
            continue
        if not amount.is_finite():
            skipped_rows += 1
            continue
        if start <= row_date < current_end:
            period = "current"
        elif previous_start <= row_date < start:
            period = "previous"
        else:
            period = None
        if period is None:
            continue
        totals[period] += amount
        row_counts[period] += 1
        if period == "current":
            category = (row.get(group_column) or "").strip() or "(blank)"
            category_totals[category] = category_totals.get(category, Decimal(0)) + amount

    change = totals["current"] - totals["previous"]
    change_percent = None
    if totals["previous"]:
        change_percent = change / totals["previous"] * 100
    rankings = [
        {"rank": index, "category": category, "total": total}
        for index, (category, total) in enumerate(
            sorted(category_totals.items(), key=lambda item: (-item[1], item[0].casefold())), 1
        )
    ]
    current_end_date = current_end - timedelta(days=1)
    previous_end_date = start - timedelta(days=1)
    current_label = f"{start.isoformat()} to {current_end_date.isoformat()}"
    previous_label = f"{previous_start.isoformat()} to {previous_end_date.isoformat()}"
    if narrative is None:
        if change_percent is None:
            change_text = f"changed by {_money(change)} versus the previous week."
        else:
            direction = "increased" if change > 0 else "decreased" if change < 0 else "was unchanged"
            change_text = (
                f"{direction} by {_money(abs(change))} "
                f"({_money(abs(change_percent))}%) versus the previous week."
            )
        leader = rankings[0] if rankings else None
        if leader:
            category_text = f" {leader['category']} led categories with {_money(leader['total'])}."
        else:
            category_text = " No current-week category totals were available."
        narrative = (
            f"{metric_column} totaled {_money(totals['current'])} for {current_label} "
            f"and {change_text}{category_text}"
        )

    return {
        "source_name": source_name,
        "date_column": date_column,
        "metric_column": metric_column,
        "group_column": group_column,
        "week_start": start.isoformat(),
        "current_period": {
            "start": start.isoformat(),
            "end": current_end_date.isoformat(),
            "total": totals["current"],
            "rows": row_counts["current"],
        },
        "previous_period": {
            "start": previous_start.isoformat(),
            "end": previous_end_date.isoformat(),
            "total": totals["previous"],
            "rows": row_counts["previous"],
        },
        "change": change,
        "change_percent": change_percent,
        "rankings": rankings,
        "skipped_rows": skipped_rows,
        "narrative": narrative,
        "markdown": render_markdown(
            totals,
            change,
            change_percent,
            rankings,
            current_label,
            previous_label,
            row_counts,
            metric_column,
            group_column,
            narrative,
            skipped_rows=skipped_rows,
        ),
        "html": render_html(
            totals,
            change,
            change_percent,
            rankings,
            current_label,
            previous_label,
            row_counts,
            metric_column,
            group_column,
            narrative,
            source_name,
            skipped_rows=skipped_rows,
        ),
    }


def render_markdown(
    totals: dict,
    change: Decimal,
    change_percent: Decimal | None,
    rankings: list[dict],
    current_label: str,
    previous_label: str,
    row_counts: dict,
    metric_column: str,
    group_column: str,
    narrative: str,
    skipped_rows: int = 0,
) -> str:
    percent_text = "n/a (previous total is zero)"
    if change_percent is not None:
        percent_text = f"{_money(change_percent, signed=True)}%"
    lines = [
        "# Weekly Business Brief",
        "",
        f"**Reporting week:** {current_label}  ",
        f"**Metric:** {_markdown_cell(metric_column)}",
        "",
        "## Executive summary",
        "",
        narrative,
        "",
        "## Period comparison",
        "",
        "| Period | Total | Rows |",
        "| --- | ---: | ---: |",
        f"| Current · {current_label} | {_money(totals['current'])} | {row_counts['current']} |",
        f"| Previous · {previous_label} | {_money(totals['previous'])} | {row_counts['previous']} |",
        f"| Change | {_money(change)} ({percent_text}) | — |",
        "",
        f"Rows skipped due to invalid dates or non-numeric metric values: {skipped_rows}.",
        "",
        f"## Category ranking by {_markdown_cell(group_column)}",
        "",
        "| Rank | Category | Total |",
        "| ---: | --- | ---: |",
    ]
    if rankings:
        lines.extend(
            f"| {item['rank']} | {_markdown_cell(item['category'])} | {_money(item['total'])} |"
            for item in rankings
        )
    else:
        lines.append("| — | No current-week data | 0 |")
    lines.extend(
        ["", "## Chart", "", "Current-period total by category, ranked descending.", ""]
    )
    return "\n".join(lines)


def render_html(
    totals: dict,
    change: Decimal,
    change_percent: Decimal | None,
    rankings: list[dict],
    current_label: str,
    previous_label: str,
    row_counts: dict,
    metric_column: str,
    group_column: str,
    narrative: str,
    source_name: str = "uploaded.csv",
    skipped_rows: int = 0,
) -> str:
    change_label = "n/a"
    if change_percent is not None:
        change_label = f"{_money(change_percent, signed=True)}%"

    table_rows = []
    for item in rankings:
        table_rows.append(
            f"<tr><td>{item['rank']}</td>"
            f"<th scope=\"row\">{html.escape(item['category'])}</th>"
            f"<td>{_money(item['total'])}</td></tr>"
        )
    rows = "".join(table_rows)
    if not rows:
        rows = '<tr><td colspan="3">No current-week data</td></tr>'
    chart = _svg_chart(rankings)
    styles = """
:root {
  font-family: Inter, system-ui, sans-serif;
  color: #172a35;
  background: #f3f7f5;
}
body {
  max-width: 960px;
  margin: 40px auto;
  padding: 0 22px;
  line-height: 1.55;
}
header, section {
  background: #fff;
  border: 1px solid #dce6e1;
  border-radius: 14px;
  padding: 24px;
  margin: 16px 0;
}
h1 { margin: 0 0 5px; font-size: 1.8rem; }
.source { color: #63756e; font-size: .9rem; }
.metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
}
.metric { padding: 16px; border-radius: 10px; background: #f3f7f5; }
.metric span { display: block; color: #63756e; font-size: .85rem; }
.metric strong { font-size: 1.4rem; }
table { border-collapse: collapse; width: 100%; }
td, th { text-align: left; padding: 9px; border-bottom: 1px solid #e0e8e4; }
td:last-child { text-align: right; }
[contenteditable=true] {
  outline: 1px dashed #85a79e;
  padding: 12px;
  border-radius: 8px;
  min-height: 44px;
}
figure { margin: 8px 0; }
figcaption { color: #63756e; font-size: .85rem; }
@media print {
  body { margin: 0; background: white; }
  header, section { break-inside: avoid; border-color: #bbb; }
}
"""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
  <title>Weekly Business Brief · {html.escape(current_label)}</title>
  <style>{styles}</style>
</head>
<body>
  <header>
    <h1>Weekly Business Brief</h1>
    <div class="source">{html.escape(current_label)} · {html.escape(source_name)}</div>
  </header>
  <section>
    <h2>Executive summary</h2>
    <p contenteditable="true" aria-label="Editable narrative">{html.escape(narrative)}</p>
  </section>
  <section>
    <h2>Period comparison</h2>
    <div class="metrics">
      <div class="metric">
        <span>Current · {html.escape(current_label)}</span>
        <strong>{_money(totals['current'])}</strong>
        <span>{row_counts['current']} rows</span>
      </div>
      <div class="metric">
        <span>Previous · {html.escape(previous_label)}</span>
        <strong>{_money(totals['previous'])}</strong>
        <span>{row_counts['previous']} rows</span>
      </div>
      <div class="metric">
        <span>Change · {html.escape(metric_column)}</span>
        <strong>{_money(change)}</strong>
        <span>{change_label}</span>
      </div>
    </div>
    <p class="source">Rows skipped due to invalid dates or non-numeric metric values: {skipped_rows}.</p>
  </section>
  <section>
    <h2>Category ranking · {html.escape(group_column)}</h2>
    <table>
      <thead><tr><th>Rank</th><th>Category</th><th>Total</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </section>
  <section>
    <h2>Current-period totals by category</h2>
    <figure>
      {chart}
      <figcaption>Categories ranked by {html.escape(metric_column)} total.</figcaption>
    </figure>
  </section>
</body>
</html>"""
