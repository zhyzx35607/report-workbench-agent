from __future__ import annotations

import html
from typing import Any


def _text(value: object) -> str:
    return html.escape(str(value)) if value is not None else "—"


def _source_table(rows: list[dict[str, Any]], period_label: str, group: str,
                  fields: list[str], headers: list[str]) -> str:
    if not rows:
        return '<p class="empty">此期间没有该分组的记录。</p>'
    headings = "".join(f"<th scope=\"col\">{_text(label)}</th>" for label in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{_text(value)}</td>" for value in [
            period_label, row["row"], group, row["metric"],
            *(row["values"].get(field, "") for field in fields),
        ]) + "</tr>"
        for row in rows
    )
    return f'<div class="table-wrap"><table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>'


def render_filtered_html(result: dict[str, Any], group: str) -> str:
    source_rows = result["source_rows"]
    selected_rows = {
        period: [row for row in source_rows[period] if row["group"] == group]
        for period in ("baseline", "current")
    }
    fields = list(dict.fromkeys(
        field for period in ("baseline", "current")
        for row in source_rows[period] for field in row["values"]
    ))
    headers = ["期间", "CSV 行", "分组", "指标原值"]
    used_headers = set(headers)
    for field in fields:
        label = field
        if label in used_headers:
            label = f"{field}（原始）"
            suffix = 2
            while label in used_headers:
                label = f"{field}（原始 {suffix}）"
                suffix += 1
        headers.append(label)
        used_headers.add(label)
    segment = next((item for item in result["segments"] if item["segment"] == group), None)
    aggregation = {"sum": "求和", "average": "平均值", "count": "记录数"}[result["aggregation"]]
    metadata = [
        ("筛选字段", result["group_by"]), ("选中分组", group),
        ("指标", result["metric"]), ("汇总方式", aggregation),
    ]
    details = "".join(f"<dt>{_text(label)}</dt><dd>{_text(value)}</dd>" for label, value in metadata)
    if segment is None or not any(selected_rows.values()):
        content = '<p class="empty" role="status">当前筛选无结果，请选择其他分组后重新导出。</p>'
    else:
        metrics = [
            ("基准值", segment["baseline_value"]), ("当前值", segment["current_value"]),
            ("对总体变化的贡献", segment["contribution"]),
            ("基准期间记录数", segment["baseline_rows"]), ("当前期间记录数", segment["current_rows"]),
        ]
        cards = "".join(
            f"<div><dt>{_text(label)}</dt><dd>{_text(value)}</dd></div>" for label, value in metrics
        )
        content = f'<section><h2>当前分组汇总</h2><dl class="metrics">{cards}</dl></section>'
        if result["aggregation"] == "average":
            content += '<p class="note">对总体变化的贡献包含分组均值及记录占比变化，不等同于该组均值之差。</p>'
    for period, label in (("baseline", "基准期间"), ("current", "当前期间")):
        content += (
            f'<section><h2>{label}来源行</h2><p>来源：{_text(result[period]["source_name"])}</p>'
            f'{_source_table(selected_rows[period], label, group, fields, headers)}</section>'
        )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>KPI 差异简报 · {_text(group)}</title>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; color: #172b3a; background: #f2f5f8; font: 16px/1.6 system-ui, sans-serif; }}
main {{ max-width: 1100px; margin: 32px auto; padding: 32px; background: white; border-radius: 12px; }}
h1, h2 {{ line-height: 1.3; }}
h2 {{ margin-top: 32px; font-size: 1.2rem; }}
dl {{ margin: 16px 0; }}
dt {{ color: #4b5b6b; }}
dd {{ margin: 0 0 8px; overflow-wrap: anywhere; }}
.metrics {{ display: flex; flex-wrap: wrap; gap: 16px; }}
.metrics div {{ padding: 16px; background: #f2f5f8; border-radius: 8px; min-width: 150px; }}
.metrics dd {{ font-size: 1.3rem; font-weight: 700; }}
.table-wrap {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ border: 1px solid #ccd5de; padding: 8px 12px; text-align: left; white-space: pre-wrap; overflow-wrap: anywhere; }}
th {{ background: #f2f5f8; }}
.note, footer {{ color: #4b5b6b; }}
.empty {{ padding: 16px; background: #fff4db; }}
footer {{ margin-top: 32px; border-top: 1px solid #ccd5de; padding-top: 16px; }}
@media (max-width: 600px) {{ main {{ margin: 0; padding: 20px; }} }}
@media print {{ body {{ background: white; }} main {{ max-width: none; margin: 0; padding: 0; }} .table-wrap {{ overflow: visible; }} }}
</style>
</head>
<body><main><header><h1>KPI 差异简报</h1><p>当前筛选的分组汇总与明细</p><dl>{details}</dl></header>
{content}
<footer>本文件仅包含所选分组的报告结果，可直接离线打开，无需应用或原始 CSV。</footer>
</main></body>
</html>"""
