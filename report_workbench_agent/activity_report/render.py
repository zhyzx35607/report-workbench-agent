from __future__ import annotations

import csv
import io
from html import escape
from pathlib import Path
from typing import Any

from markdown_it import MarkdownIt


_NO_ACTIVITY = "所选日期范围内暂无活动记录"
_CSV_FIELDS = (
    "date_range", "start_date", "end_date", "commit_count", "author_count",
    "active_days", "status", "sha", "committed_at", "author", "subject",
)


def _markdown_cell(value: object) -> str:
    text = escape(str(value), quote=False)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")
    for character in "\\`*_{}[]()!":
        text = text.replace(character, "\\" + character)
    return text.replace("|", "&#124;")


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Git 项目活动报告",
        "",
        f"- 仓库：{_markdown_cell(report['repository'])}",
        f"- 日期范围：{_markdown_cell(report['period_label'])}",
        f"- 开始日期：{_markdown_cell(report['start_date'] or '不限')}",
        f"- 结束日期：{_markdown_cell(report['end_date'] or '不限')}",
        f"- 提交数：{report['commit_count']}",
        f"- 作者数：{report['author_count']}",
        f"- 活动天数：{report['active_days']}",
        "",
        "## 提交明细",
        "",
    ]
    if report["commits"]:
        lines.extend([
            "| 提交 | 提交时间 | 作者 | 主题 |",
            "| --- | --- | --- | --- |",
        ])
        for commit in report["commits"]:
            values = (commit[field] for field in ("sha", "committed_at", "author", "subject"))
            lines.append("| " + " | ".join(_markdown_cell(value) for value in values) + " |")
    else:
        lines.append(_NO_ACTIVITY)
    return "\n".join(lines) + "\n"


def render_html(report: dict[str, Any]) -> str:
    content = MarkdownIt("commonmark", {"html": False}).enable("table").render(
        render_markdown(report)
    )
    return (
        '<!doctype html>\n<html lang="zh-CN">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<title>Git 项目活动报告</title>\n'
        '<style>body{max-width:1100px;margin:2rem auto;padding:0 1rem;'
        'font-family:system-ui,sans-serif;line-height:1.6;color:#1f2937}'
        'table{width:100%;border-collapse:collapse;overflow-wrap:anywhere}'
        'th,td{padding:.6rem;border:1px solid #d1d5db;text-align:left}'
        'th{background:#f3f4f6}h1,h2{line-height:1.3}</style>\n'
        '</head>\n<body>\n' + content + '</body>\n</html>\n'
    )


def render_csv(report: dict[str, Any]) -> str:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=_CSV_FIELDS)
    writer.writeheader()
    metadata = {
        "date_range": report["period_label"],
        "start_date": report["start_date"] or "",
        "end_date": report["end_date"] or "",
        "commit_count": report["commit_count"],
        "author_count": report["author_count"],
        "active_days": report["active_days"],
        "status": "有活动记录" if report["commits"] else _NO_ACTIVITY,
    }
    if report["commits"]:
        for commit in report["commits"]:
            writer.writerow({
                **metadata,
                **{field: commit[field] for field in ("sha", "committed_at", "author", "subject")},
            })
    else:
        writer.writerow(metadata)
    return output.getvalue()


def write_reports(report: dict[str, Any], out: Path) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "html": out / "activity.html",
        "markdown": out / "activity.md",
        "csv": out / "activity.csv",
    }
    paths["html"].write_text(render_html(report), encoding="utf-8")
    paths["markdown"].write_text(render_markdown(report), encoding="utf-8")
    paths["csv"].write_text(render_csv(report), encoding="utf-8", newline="")
    return paths
