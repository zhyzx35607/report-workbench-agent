from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import html
import io
import json
import os
import re
import ssl
import smtplib
from collections import OrderedDict
from contextlib import asynccontextmanager
from decimal import Decimal
from email import message_from_bytes
from email.policy import default as email_policy
from email.utils import getaddresses
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt
from pydantic import BaseModel, Field, ValidationError

from report_workbench_agent.weekly_brief import build_brief
from report_workbench_agent.email_digest import DEFAULT_SECTIONS, render_digest
from report_workbench_agent.budget_variance import calculate_variance, inspect_csv
from report_workbench_agent.grouped_csv_summary import (
    inspect_csv as inspect_grouped_csv,
    render_csv as render_grouped_csv,
    render_markdown as render_grouped_markdown,
    render_xlsx as render_grouped_xlsx,
    summarize_csv as summarize_grouped_csv,
)
from report_workbench_agent.grouped_csv_summary.comparison import (
    compare_grouped_csvs,
)
from report_workbench_agent.csv_crosstab import (
    cross_tabulate as cross_tabulate_csv,
    inspect_csv as inspect_crosstab_csv,
    render_csv as render_crosstab_csv,
)
from report_workbench_agent.period_comparison import (
    compare_periods as compare_period_csvs,
    inspect_csv as inspect_period_csv,
    render_markdown as render_period_comparison_markdown,
    render_review_csv as render_period_comparison_csv,
)
from report_workbench_agent.scenario_forecast import build_forecast, inspect_timeseries_csv
from report_workbench_agent.target_attainment.core import (
    calculate_target_attainment,
    render_target_attainment_markdown,
)
from report_workbench_agent.variance_brief import build_variance_brief, render_filtered_html, with_commentary
from report_workbench_agent.variance_brief.core import render_group_html
from report_workbench_agent.slide_export import export_pptx
from report_workbench_agent.report_templates import (
    built_in_templates, capture_sections, create_template, export_template,
    import_template, render_template, validate_template,
)
from report_workbench_agent.chart_blocks import (
    aggregate_csv,
    chart_block_html,
    chart_block_markdown,
    inspect_csv as inspect_chart_csv,
    render_chart_block_svg,
    validate_chart_block,
)
from report_workbench_agent.chart_blocks.tables import (
    aggregate_report_table,
    ensure_report_table_ids,
    inspect_report_tables,
    refresh_chart_blocks,
    strip_report_table_ids,
    unpack_report_table_ids,
)
from report_workbench_agent.report_table_refresh.core import (
    markdown_revision,
    preview_table_refresh,
    refresh_table_ids,
)
from report_workbench_agent.table_workbook import list_tables
from report_workbench_agent.docx_import import convert_docx
from report_workbench_agent.docx_export import export_docx
from report_workbench_agent.pdf_export import export_pdf
from report_workbench_agent.offline_html import export_offline_html
from report_workbench_agent.version_compare.core import compare_sections, export_markdown_summary
from report_workbench_agent.section_version_compare import compare_section_versions
from report_workbench_agent.chapter_reorder import (
    apply_chapter_operations,
    chapter_outline,
    preview_structure,
)
from report_workbench_agent.review_comments import ReviewCommentNotFound, ReviewComments
from report_workbench_agent.review_sharing import ReviewShareNotFound, ReviewSharing
from report_workbench_agent.brand_kit import (
    brand_kit_markup,
    normalize_brand_kit,
    preview_brand_kit_html,
)
from report_workbench_agent.cover_style_library import normalize_style_name
from report_workbench_agent.section_checklists.core import (
    normalize_section_checklists,
    section_checklists_markdown,
)
from report_workbench_agent.outline_export import (
    extract_outline,
    render_outline_markdown,
    render_outline_text,
)
from report_workbench_agent.table_of_contents import markdown_with_toc, render_markdown
from report_workbench_agent.print_layout.core import apply_print_layout, normalize_print_layout
from report_workbench_agent.source_footnotes import (
    prepare_source_footnotes,
    source_footnotes_html,
    source_footnotes_markdown,
)
from report_workbench_agent.report_source_index import (
    build_source_index,
    render_source_index_markdown,
)

from . import agent, engine
from .charts import chart_specs, compare_reports, render_charts, render_svg
from .connectors import load_tables
from .faithfulness import verify_numbers
from .store import Store

STATIC = Path(__file__).parent / "static"
TERMINAL = {"completed", "failed", "cancelled"}
MAX_DOCX_BYTES = 6 * 1024 * 1024
MAX_REPORT_IMAGE_BYTES = 4 * 1024 * 1024
REPORT_IMAGE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
}


class BudgetVarianceNotes(BaseModel):
    notes: str = Field(max_length=10000)


class VarianceBriefCommentary(BaseModel):
    commentary: str = Field(max_length=10000)


class WeeklyBriefSlideExport(BaseModel):
    markdown: str = Field(min_length=1, max_length=30000)
    title: str = Field(min_length=1, max_length=200)
    source_name: str = Field(min_length=1, max_length=240)


class PresentationSection(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    included: bool = True
    slide_title: str = Field(max_length=200)
    layout: Literal["standard", "compact", "table"] = "standard"


class PresentationExport(BaseModel):
    sections: list[PresentationSection] = Field(default_factory=list, max_length=80)
    chart_ids: list[str] = Field(default_factory=list, max_length=80)
    chart_titles: dict[str, str] = Field(default_factory=dict)
    slide_titles: dict[str, str] = Field(default_factory=dict)
    slide_order: list[str] = Field(default_factory=list, max_length=164)
    include_title: bool = True
    include_findings: bool = True
    include_toc: bool = False
    include_review_comments: bool = False
    filters: str = Field(default="", max_length=2000)
    deck_title: str | None = Field(default=None, max_length=200)


class EmailDigestRequest(BaseModel):
    report_id: str
    report_type: Literal["job", "weekly_brief"] = "job"
    sections: list[str] = Field(default_factory=lambda: list(DEFAULT_SECTIONS))
    theme: str = "evergreen"
    recipients: list[str] = Field(default_factory=list)
    scheduled_at: str | None = None


class SaveReportTemplate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    report_id: str
    markdown: str | None = Field(default=None, max_length=30000)
    sections: list[str] = Field(min_length=1, max_length=40)
    fields: list[dict[str, object]] = Field(default_factory=list, max_length=40)


class SectionChecklistItem(BaseModel):
    id: str | None = Field(default=None, max_length=160)
    text: str = Field(min_length=1, max_length=500)
    completed: bool = False


class SectionChecklistGroup(BaseModel):
    section: str = Field(min_length=1, max_length=200)
    items: list[SectionChecklistItem] = Field(min_length=1, max_length=100)


class ReportTemplateUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    sections: list[dict[str, object]] = Field(min_length=1, max_length=40)
    fields: list[dict[str, object]] = Field(default_factory=list, max_length=40)


class ReusableBlockPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(default="通用", max_length=80)
    body: str = Field(min_length=1, max_length=20000)


class TemplateValues(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)


class NewTemplateReport(TemplateValues):
    title: str = Field(min_length=1, max_length=120)


class ImportReportTemplate(BaseModel):
    template: dict[str, object]


class EditSavedReport(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    markdown: str = Field(min_length=1, max_length=30000)
    chart_blocks: list[dict] = Field(default_factory=list, max_length=12)
    version_name: str | None = Field(default=None, max_length=80)
    section_checklists: list[SectionChecklistGroup] | None = Field(default=None, max_length=80)


class ReportChartTablesRequest(BaseModel):
    markdown: str = Field(min_length=1, max_length=30000)


class TableRefreshPreviewRequest(BaseModel):
    table_id: str = Field(min_length=1, max_length=80)
    csv_text: str = Field(max_length=2_000_000)


class TableRefreshRequest(TableRefreshPreviewRequest):
    source_name: str = Field(min_length=1, max_length=240)
    revision: str = Field(min_length=1, max_length=128)


def _report_refresh_catalog(markdown: str) -> tuple[list[dict], list[str]]:
    clean_markdown, _ = unpack_report_table_ids(markdown)
    tables = list_tables(clean_markdown)
    refresh_ids = refresh_table_ids(markdown)
    if len(tables) != len(refresh_ids):
        raise ValueError("无法安全匹配报告表格")
    return tables, refresh_ids


def _resolve_report_refresh_table(markdown: str, table_id: str) -> tuple[dict, str]:
    tables, refresh_ids = _report_refresh_catalog(markdown)
    _, source_ids = unpack_report_table_ids(markdown)
    if not source_ids:
        source_ids = [""] * len(tables)
    if len(source_ids) != len(tables):
        raise ValueError("无法安全匹配报告表格")
    matches = {
        index
        for index, (table, refresh_id) in enumerate(zip(tables, refresh_ids))
        if table_id in {table["id"], refresh_id, source_ids[index]}
    }
    if len(matches) != 1:
        raise ValueError("所选表格不存在、已移除或无法唯一匹配")
    index = matches.pop()
    return tables[index], refresh_ids[index]


class ReportTableChartPreviewRequest(ReportChartTablesRequest):
    source_table_id: str = Field(min_length=1, max_length=80)
    category_column: str = Field(min_length=1, max_length=160)
    value_column: str = Field(min_length=1, max_length=160)
    aggregation: Literal["sum", "count"] = "sum"
    sort_order: Literal["source", "value_desc", "value_asc", "category_asc", "category_desc"] = "source"
    chart_type: Literal["bar", "line"] = "bar"
    title: str = Field(default="", max_length=200)
    unit: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=4000)


class ChapterReorderOperation(BaseModel):
    type: Literal["move", "move_up", "move_down", "indent", "outdent"]
    anchor: str = Field(min_length=1, max_length=240)
    target_anchor: str | None = Field(default=None, max_length=240)
    placement: Literal["before", "after", "inside"] = "before"


class ChapterReorderRequest(BaseModel):
    markdown: str = Field(max_length=30000)
    operations: list[ChapterReorderOperation] = Field(default_factory=list, max_length=40)


class PrintLayoutUpdate(BaseModel):
    cover_title: str = Field(default="", max_length=200)
    author: str = Field(default="", max_length=120)
    header: str = Field(default="", max_length=160)
    footer: str = Field(default="", max_length=160)
    page_break_before_h1: bool = False


class PrintLayoutStyleSave(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    settings: PrintLayoutUpdate


class ApplyPrintLayoutStyle(BaseModel):
    style_id: str = Field(min_length=1, max_length=80)


class CitationCheckRequest(BaseModel):
    markdown: str | None = Field(default=None, max_length=30000)


class TableWorkbookExport(BaseModel):
    table_ids: list[str] = Field(min_length=1, max_length=80)


class ExecutiveSummaryGenerate(BaseModel):
    selected_sections: list[str] = Field(default_factory=list)


class ExecutiveSummarySave(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    markdown: str = Field(min_length=1, max_length=30000)
    selected_sections: list[str] = Field(default_factory=list)


class NewReviewComment(BaseModel):
    anchor_type: Literal["section", "block"]
    anchor_id: str = Field(min_length=1, max_length=160)
    anchor_label: str = Field(min_length=1, max_length=240)
    body: str = Field(min_length=1, max_length=10000)
    author: str = Field(min_length=1, max_length=120)


class ReviewCommentUpdate(BaseModel):
    body: str | None = Field(default=None, min_length=1, max_length=10000)
    status: Literal["open", "resolved"] | None = None


class NewReviewReply(BaseModel):
    body: str = Field(min_length=1, max_length=10000)
    author: str = Field(min_length=1, max_length=120)


class ReviewReplyUpdate(BaseModel):
    body: str = Field(min_length=1, max_length=10000)


class ReportCompareRequest(BaseModel):
    left: str = Field(min_length=1, max_length=80)
    right: str = Field(min_length=1, max_length=80)


class EditionCompareRequest(BaseModel):
    previous_id: str = Field(min_length=1, max_length=80)
    current_id: str = Field(min_length=1, max_length=80)
    section_matches: dict[str, str] = Field(default_factory=dict, max_length=80)
    changes_only: bool = False


async def read_variance_csv(file: UploadFile):
    filename = (file.filename or "").replace("\\", "/").split("/")[-1]
    if Path(filename).suffix.lower() != ".csv":
        await file.close()
        raise HTTPException(415, "请选择 CSV 文件")
    raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
    await file.close()
    if len(raw) > engine.MAX_SOURCE_BYTES:
        raise HTTPException(413, "CSV 文件不得超过 1 MiB")
    try:
        content = raw.decode("utf-8-sig")
        inspect_csv(content)
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "CSV 必须使用 UTF-8 编码") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return filename, content


async def read_grouped_csv(file: UploadFile):
    filename = (file.filename or "").replace("\\", "/").split("/")[-1]
    if Path(filename).suffix.lower() != ".csv":
        await file.close()
        raise HTTPException(400, "请选择 CSV 文件")
    raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
    await file.close()
    if len(raw) > engine.MAX_SOURCE_BYTES:
        raise HTTPException(400, "CSV 文件不得超过 1 MiB")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(400, "CSV 必须使用 UTF-8 编码") from exc
    return filename, content


async def read_period_comparison_csv(file: UploadFile):
    try:
        return await read_variance_csv(file)
    except HTTPException as exc:
        if exc.status_code == 422 and "UTF-8" not in str(exc.detail):
            raise HTTPException(422, "CSV 格式无效，请检查表头、数据行及列数。") from exc
        raise


async def read_client_packs_csv(file: UploadFile):
    filename, content = await read_variance_csv(file)
    from report_workbench_agent.client_packs import inspect_csv

    try:
        inspected = await asyncio.to_thread(inspect_csv, content)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return filename, content, inspected


def variance_chart_svg(result: dict) -> str:
    """Draw the largest category-period amount variances for the report."""
    rows = sorted(result.get("rows", []),
                  key=lambda row: abs(Decimal(row["amount_variance"])) if row.get("amount_variance") is not None else Decimal(-1),
                  reverse=True)[:12]
    width, label_width, right = 760, 240, 70
    row_height, top = 34, 38
    height = max(118, top + len(rows) * row_height + 22)
    chart_width = width - label_width - right
    values = [Decimal(row["amount_variance"]) for row in rows if row.get("amount_variance") is not None]
    largest = max((abs(value) for value in values), default=Decimal(0)) or Decimal(1)
    center = label_width + chart_width / 2
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="Largest budget variances" style="width:100%;height:auto;font:12px system-ui,sans-serif">',
             f'<line x1="{center:.1f}" y1="22" x2="{center:.1f}" y2="{height - 12}" stroke="#81958e"/>']
    if not rows:
        return parts[0] + f'<text x="{width/2:.1f}" y="65" text-anchor="middle" fill="#617579">No budget and actual rows to compare</text></svg>'
    favorable = result.get("direction") == "lower"
    for index, row in enumerate(rows):
        y = top + index * row_height
        label = html.escape(f"{row.get('period', '')} · {row.get('category', '')}")
        raw = row.get("amount_variance")
        if raw is None:
            parts.append(f'<text x="{label_width - 10}" y="{y + 15}" text-anchor="end" fill="#617579">{label}</text><text x="{center + 8:.1f}" y="{y + 15}" fill="#81958e">unmatched</text>')
            continue
        value = Decimal(raw)
        magnitude = float(abs(value) / largest) * (chart_width / 2 - 6)
        # A positive actual-minus-budget change is unfavorable when lower is preferred.
        is_favorable = value < 0 if favorable else value > 0
        color = "#2c806e" if is_favorable else "#bb684a" if value else "#91a59d"
        x = center if value >= 0 else center - magnitude
        parts.append(f'<text x="{label_width - 10}" y="{y + 15}" text-anchor="end" fill="#344b4d">{label}</text>')
        parts.append(f'<rect x="{x:.1f}" y="{y}" width="{max(magnitude, 1):.1f}" height="20" rx="3" fill="{color}"><title>{label}: {html.escape(str(raw))}</title></rect>')
        amount_label = html.escape(str(raw))
        label_x = min(width - right + 5, center + magnitude + 7) if value >= 0 else max(label_width, center - magnitude - 7)
        anchor = "start" if value >= 0 else "end"
        parts.append(f'<text x="{label_x:.1f}" y="{y + 15}" text-anchor="{anchor}" fill="#344b4d">{amount_label}</text>')
    parts.append("</svg>")
    return "".join(parts)


def variance_html(result: dict) -> str:
    def cell(value):
        return "—" if value is None else html.escape(str(value))

    def percent(row):
        value = row.get("percent_variance")
        if value is None:
            return "未定义（预算为 0）" if row.get("percent_status") == "zero_budget" else "—"
        return f"{cell(value)}%"

    def favorable(row):
        value = row.get("favorable")
        return "有利" if value is True else "不利" if value is False else "不可比较"

    rows = "".join(
        "<tr>" + "".join(f"<td>{cell(row.get(key))}</td>" for key in
        ("period", "category", "budget", "actual", "amount_variance")) +
        f"<td>{percent(row)}</td><td>{favorable(row)}</td></tr>"
        for row in result.get("rows", []))

    def aggregate_table(collection, key):
        rendered = []
        for row in result.get(collection, []):
            missing = f"{row.get('missing_budget_count', 0)} / {row.get('missing_actual_count', 0)}"
            rendered.append("<tr>" + "".join(f"<td>{value}</td>" for value in (
                cell(row.get(key)), cell(row.get("budget")), cell(row.get("actual")),
                cell(row.get("amount_variance")), percent(row), cell(missing))) + "</tr>")
        if not rendered:
            rendered.append('<tr><td colspan="6">没有汇总数据</td></tr>')
        return "".join(rendered)

    notes = html.escape(result.get("notes", "")).replace("\n", "<br>") or "尚未添加说明。"
    title = html.escape("预算与实际支出差异报告")
    totals = result.get("totals", {})
    budget_text = "金额越低越有利" if result.get("direction") == "lower" else "金额越高越有利"
    summary = "".join(f"<tr><th>{label}</th><td>{cell(totals.get(key))}</td></tr>" for label, key in
                      (("预算合计", "budget"), ("实际合计", "actual"),
                       ("金额差异", "amount_variance")))
    total_status = "；存在未配对组合，整体差异不可完整比较" if totals.get("percent_status") == "missing_side" else ""
    summary += f"<tr><th>差异率</th><td>{percent(totals)}{total_status}</td></tr>"
    presence = f"预算记录 {cell(totals.get('budget_record_count'))} 行，实际记录 {cell(totals.get('actual_record_count'))} 行；缺失预算组合 {cell(totals.get('missing_budget_count'))} 个，缺失实际组合 {cell(totals.get('missing_actual_count'))} 个。"
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>{title}</title><style>body{{font:15px system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 24px;color:#203b41;line-height:1.6}}h1{{font-size:28px}}.chart{{margin:24px 0;padding:14px;border:1px solid #dce6e1;border-radius:8px}}table{{border-collapse:collapse;width:100%;font-size:13px;margin:12px 0 24px}}td,th{{text-align:left;padding:8px;border:1px solid #dce6e1}}th{{background:#eff5f2}}.notes{{white-space:normal;background:#f7faf8;padding:14px;border-radius:8px}}@media print{{body{{margin:0;max-width:none}}}}</style><main><h1>{title}</h1><p>{budget_text}；差异 = 实际 − 预算；差异率 = 差异 ÷ 预算。— 表示没有记录该组合，0 表示有记录且金额为零。{presence}</p><section class="chart">{result.get('chart_svg', '')}</section><h2>总计</h2><table><tbody>{summary}</tbody></table><h2>按分类汇总</h2><table><thead><tr><th>分类</th><th>预算</th><th>实际</th><th>差异</th><th>差异率</th><th>缺失预算 / 实际组合</th></tr></thead><tbody>{aggregate_table('category_totals', 'category')}</tbody></table><h2>按期间汇总</h2><table><thead><tr><th>期间</th><th>预算</th><th>实际</th><th>差异</th><th>差异率</th><th>缺失预算 / 实际组合</th></tr></thead><tbody>{aggregate_table('period_totals', 'period')}</tbody></table><h2>说明</h2><p class="notes">{notes}</p><h2>期间与分类明细</h2><table><thead><tr><th>期间</th><th>分类</th><th>预算</th><th>实际</th><th>差异</th><th>差异率</th><th>有利程度</th></tr></thead><tbody>{rows}</tbody></table></main></html>'''


def scenario_chart_svg(result: dict) -> str:
    """Render the observations and three forecast paths as a compact inline SVG."""
    observed_periods = result["observed_periods"]
    observed = [float(value) for value in result["observed_values"]]
    forecast_periods = result["forecast_periods"]
    series = {
        "基线": [float(value) for value in result["baseline"]],
        "乐观": [float(value) for value in result["optimistic"]],
        "自定义": [float(value) for value in result["custom"]],
    }
    width, height = 800, 360
    left, right, top, bottom = 62, 24, 28, 62
    plot_width, plot_height = width - left - right, height - top - bottom
    all_values = observed + [value for values in series.values() for value in values]
    low, high = min(all_values), max(all_values)
    spread = high - low or max(abs(high), 1)
    low -= spread * .12
    high += spread * .12
    count = max(len(observed) + len(forecast_periods), 2)

    def x(index):
        return left + plot_width * index / (count - 1)

    def y(value):
        return top + plot_height * (high - value) / (high - low)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="Historical KPI and scenario forecast chart" style="display:block;width:100%;height:auto;font:12px system-ui,sans-serif">']
    for step in range(5):
        value = high - (high - low) * step / 4
        yy = top + plot_height * step / 4
        parts.append(f'<line x1="{left}" y1="{yy:.1f}" x2="{width-right}" y2="{yy:.1f}" stroke="#e3ebe7"/><text x="{left-8}" y="{yy+4:.1f}" text-anchor="end" fill="#687d78">{value:,.3g}</text>')
    axis_labels = list(observed_periods) + list(forecast_periods)
    label_step = max(1, len(axis_labels) // 7)
    for index, label in enumerate(axis_labels):
        if index % label_step == 0 or index == len(axis_labels) - 1:
            parts.append(f'<text x="{x(index):.1f}" y="{height-34}" text-anchor="middle" fill="#687d78">{html.escape(str(label))}</text>')
    observed_points = " ".join(f"{x(index):.1f},{y(value):.1f}" for index, value in enumerate(observed))
    parts.append(f'<polyline fill="none" stroke="#344e59" stroke-width="3" points="{observed_points}"/>')
    for name, values, color, dash in (("基线", series["基线"], "#5578a2", ""),
                                      ("乐观", series["乐观"], "#27866f", "6 4"),
                                      ("自定义", series["自定义"], "#c66c3d", "")):
        points = [(x(len(observed)-1), y(observed[-1]))]
        points.extend((x(len(observed)+index), y(value)) for index, value in enumerate(values))
        rendered = " ".join(f"{px:.1f},{py:.1f}" for px, py in points)
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.5"{dash_attr} points="{rendered}"/>')
    legend = (("历史", "#344e59"), ("基线", "#5578a2"), ("乐观", "#27866f"), ("自定义", "#c66c3d"))
    legend_width = 105
    start_x = (width - len(legend) * legend_width) / 2
    for index, (name, color) in enumerate(legend):
        xx = start_x + index * legend_width
        parts.append(f'<line x1="{xx:.1f}" y1="{height-12}" x2="{xx+18:.1f}" y2="{height-12}" stroke="{color}" stroke-width="3"/><text x="{xx+24:.1f}" y="{height-8}" fill="#344e59">{name}</text>')
    parts.append("</svg>")
    return "".join(parts)


def scenario_markdown(result: dict, filename: str) -> str:
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")

    title = f"{result['value_column']} KPI 情景预测"
    rows = [f"# {cell(title)}", "",
            f"- 来源：{cell(filename)} · 指标：{cell(result['value_column'])} · 期间：{cell(result['frequency'])}",
            f"- 预测范围：{cell(result['forecast_periods'][0])} 至 {cell(result['forecast_periods'][-1])}（{len(result['forecast_periods'])} 期）", "",
            "## 假设", "",
            "| 情景 | 每期增长 | 季节性 | 成本变化 | 计算方式 |",
            "| --- | ---: | --- | ---: | --- |",
            "| 基线 | 0% | 否 | 0% | 延续最近期间的 KPI |",
            "| 乐观 | +5% | 否 | 0% | 基线每期增长 5% |",
            f"| 自定义 | {cell(result['assumptions']['growth_pct'])}% | {'是' if result['assumptions']['seasonality'] else '否'} | {cell(result['assumptions']['cost_change_pct'])}% | 应用自定义增长、季节性指数和成本变化 |",
            "", f"基线说明：{cell(result['formula'])}", "",
            "## 预测结果", "",
            "图表对比历史数据、基线、乐观和自定义预测。下表列出历史值与各预测路径。", "",
            "| 期间 | 历史值 | 基线 | 乐观 | 自定义 |", "| --- | ---: | ---: | ---: | ---: |"]
    for period, value in zip(result["observed_periods"], result["observed_values"]):
        rows.append(f"| {cell(period)} | {cell(value)} | — | — | — |")
    for index, period in enumerate(result["forecast_periods"]):
        rows.append(f"| {cell(period)} | — | {cell(result['baseline'][index])} | {cell(result['optimistic'][index])} | {cell(result['custom'][index])} |")
    return "\n".join(rows) + "\n"


def scenario_html(result: dict, filename: str, markdown: str, chart: str) -> str:
    rendered = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").render(markdown)
    title = html.escape(f"{result['value_column']} KPI 情景预测")
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'"><title>{title}</title><style>body{{font:15px/1.65 system-ui,sans-serif;max-width:1000px;margin:40px auto;padding:0 24px;color:#203b41}}h1{{font-size:28px}}table{{border-collapse:collapse;width:100%;font-size:13px;margin:12px 0 24px}}td,th{{text-align:left;padding:8px;border:1px solid #dce6e1}}th{{background:#eff5f2}}figure{{margin:24px 0;padding:16px;border:1px solid #dce6e1;border-radius:9px}}@media print{{body{{margin:0;max-width:none}}}}</style><main><figure aria-label="Scenario comparison chart">{chart}</figure>{rendered}<p>来源文件：{html.escape(filename)}</p></main></html>'''


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            return await self.app(scope, receive, send)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > 8 * 1024 * 1024:
                await Response("请求超过 8 MiB 上限", status_code=413)(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def normalize_workspace(value: str | None) -> str:
    try:
        return str(UUID(value or ""))
    except (ValueError, AttributeError) as exc:
        raise HTTPException(400, "需要有效的工作区标识") from exc


def brand_kit_markdown(brand_kit: dict | None, report_title: str) -> tuple[str, str]:
    """Return readable Markdown cover and footer text for a saved team style."""
    if not brand_kit:
        return "", ""
    kit = normalize_brand_kit(brand_kit)

    def plain_text(value: str) -> str:
        value = " ".join(value.split())
        return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", value)

    cover = [f"# {plain_text(kit['cover_title'] or report_title)}", "",
             f"**团队：** {plain_text(kit['name'])}"]
    if kit["logo_text"]:
        cover.append(f"**标识文字：** {plain_text(kit['logo_text'])}")
    elif kit["logo_data_url"]:
        cover.append("**标识图片：** 已配置（Markdown 不嵌入图片）")
    if kit["cover_subtitle"]:
        cover.append(f"**副标题：** {plain_text(kit['cover_subtitle'])}")
    if kit["cover_text"]:
        cover.append(f"**封面说明：** {plain_text(kit['cover_text'])}")
    footer = f"**页脚信息：** {plain_text(kit['footer_text'])}" if kit["footer_text"] else ""
    return "\n".join(cover), footer


def export_html(
    markdown: str, title: str, evidence: list[dict] | None = None,
    chart_blocks: list[dict] | None = None, appendix_markdown: str = "",
    brand_kit: dict | None = None, include_toc: bool = False,
    sources: list[dict] | None = None, toc_max_level: int = 3,
) -> str:
    markdown, source_ids = unpack_report_table_ids(markdown)
    markdown, footnotes = prepare_source_footnotes(markdown, sources or [])
    reference_anchors = {}
    for footnote in footnotes:
        anchor = f'<a id="{html.escape(footnote["id"] + "-ref", quote=True)}"></a>'
        token = f"SOURCE_FOOTNOTE_REF_{uuid4().hex}"
        markdown = markdown.replace(anchor, token, 1)
        reference_anchors[token] = anchor
    table_charts = {source_id: [] for source_id in source_ids if source_id}
    trailing = []
    for block in chart_blocks or []:
        table_charts.get(block.get("source_table_id"), trailing).append(block)
    rendered = render_markdown(
        markdown, include_toc=include_toc, max_level=toc_max_level,
        after_tables=[chart_blocks_html(table_charts.get(source_id)) for source_id in source_ids],
    )
    for token, anchor in reference_anchors.items():
        rendered = rendered.replace(html.escape(token), anchor)
    rendered_appendix = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").render(appendix_markdown) if appendix_markdown else ""
    rendered_footnotes = source_footnotes_html(footnotes) if footnotes else ""
    branding = brand_kit_markup(brand_kit, title) if brand_kit else None
    brand_css = f"{branding['css']}" if branding else ""
    cover = branding["cover_html"] if branding else ""
    footer = branding["footer_html"] if branding else ""
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:">
<title>{html.escape(title)}</title><style>body{{font-family:system-ui,sans-serif;max-width:960px;margin:48px auto;padding:0 24px;color:#172a35;line-height:1.75}}table{{border-collapse:collapse;width:100%;font-size:.88rem;display:block;overflow:auto}}td,th{{padding:8px 12px;border:1px solid #ccd8dc;text-align:left}}th{{background:#eef5f5}}pre{{white-space:pre-wrap}}code{{overflow-wrap:anywhere}}blockquote{{border-left:3px solid #2e8b85;padding-left:18px;color:#475d67}}.report-toc{{margin:0 0 2rem;padding:16px 20px;border:1px solid #dce6e1;border-radius:10px;background:#f6faf8}}.report-toc::before{{content:'目录';display:block;font-weight:700}}.report-toc ol{{margin:.55rem 0 0;padding-left:1.3rem}}.report-toc li{{margin:.2rem 0}}.report-toc-level-2{{margin-left:1.2rem}}.report-toc-level-3{{margin-left:2.4rem}}.report-toc a{{color:#176a61;text-decoration:underline;text-underline-offset:2px}}.data-chart,.report-chart-block{{margin:20px 0;border:1px solid #dce6e1;padding:16px;border-radius:10px;break-inside:avoid}}.data-chart svg,.report-chart-block svg{{width:100%;height:auto}}figcaption{{font-size:12px;color:#61756c}}.source-footnotes{{margin-top:2rem}}@media print{{body{{margin:0;max-width:none}}table{{font-size:9pt}}}}{brand_css}</style><body>{cover}<article>{render_charts(evidence or [])}{rendered}{chart_blocks_html(trailing)}{rendered_appendix}{rendered_footnotes}</article>{footer}</body></html>"""


def inline_report_resources(markdown: str, report_id: str, workspace: str, resources: list[dict]) -> str:
    for resource in resources:
        path = f"/api/jobs/{report_id}/resources/{resource['id']}?workspace={workspace}"
        image = base64.b64encode(resource["content"]).decode("ascii")
        data_uri = f"data:{resource['media_type']};base64,{image}"
        markdown = markdown.replace(f"]({path})", f"]({data_uri})")
    return markdown


def uncited_source_links_html(markdown: str, sources: list[dict]) -> str:
    """Keep saved source links that are absent from the report's footnotes."""
    _, cited = prepare_source_footnotes(markdown, sources)
    markers = " ".join(f"[^source-{index}]" for index in range(1, len(sources) + 1))
    _, all_sources = prepare_source_footnotes(markers, sources)
    seen = {source["url"] or source["id"] for source in cited}
    items = []
    for source in all_sources:
        key = source["url"] or source["id"]
        if key in seen:
            continue
        seen.add(key)
        name = html.escape(source["name"])
        url = html.escape(source["url"], quote=True)
        entry = f'<a href="{url}" rel="noopener noreferrer">{name}</a>' if url else name
        items.append(f"<li>{entry}</li>")
    if not items:
        return ""
    heading = "其他资料来源" if cited else "资料来源"
    return f'<section class="offline-source-links"><h2>{heading}</h2><ul>{"".join(items)}</ul></section>'


def comparison_table_html(rows: list[list[str]], cell_changes: list[dict]) -> str:
    changed = {
        (change['row'], change['column'])
        for change in cell_changes
    }
    rendered_rows = []
    for row_index, row in enumerate(rows):
        tag = 'th' if row_index == 0 else 'td'
        cells = []
        for column_index, value in enumerate(row):
            changed_class = ' class="changed-cell"' if (row_index, column_index) in changed else ''
            cells.append(f'<{tag}{changed_class}>{html.escape(value)}</{tag}>')
        rendered_rows.append(f'<tr>{"".join(cells)}</tr>')
    return f'<table>{"".join(rendered_rows)}</table>'


def chart_blocks_markdown(blocks: list[dict] | None) -> str:
    return "\n\n".join(chart_block_markdown(block) for block in blocks or [])


def chart_blocks_html(blocks: list[dict] | None) -> str:
    return "".join(chart_block_html(block) for block in blocks or [])


def chart_blocks_for_presentation(blocks: list[dict] | None) -> list[dict]:
    charts = []
    for block in blocks or []:
        points = [
            {"row": row["category"], "value": float(Decimal(str(row["value"]))) if row["value"] is not None else None}
            for row in block["rows"][:30]
        ]
        note = "\n".join(part for part in (
            f"单位：{block['unit']}" if block.get("unit") else "",
            block.get("description", ""),
            f"来源：{block.get('source_name', '')}" if block.get("source_name") else "",
            f"图表显示前 30 项，共 {len(block['rows'])} 项，完整汇总表见报告。" if len(block["rows"]) > 30 else "",
        ) if part)
        charts.append({
            "id": f"chart-block-{block['id']}", "kind": block["chart_type"],
            "title": block["title"], "series": [(block["title"], points)], "note": note,
            "svg": render_chart_block_svg(block) if block.get("source_table_id") else None,
        })
    return charts


def create_app(data_dir: Path | None = None) -> FastAPI:
    tasks: dict[str, asyncio.Task] = {}
    retry_requests = OrderedDict()

    @asynccontextmanager
    async def lifespan(app):
        try:
            concurrency = int(os.getenv("REPORT_QUEUE_CONCURRENCY", "1"))
        except ValueError as exc:
            raise ValueError("REPORT_QUEUE_CONCURRENCY must be an integer from 1 to 4") from exc
        if not 1 <= concurrency <= 4:
            raise ValueError("REPORT_QUEUE_CONCURRENCY must be an integer from 1 to 4")
        app.state.queue_concurrency = concurrency
        app.state.queue_slot = asyncio.Semaphore(concurrency)
        app.state.store = Store(data_dir or Path(os.getenv("REPORT_DATA_DIR", "data")))
        app.state.review_comments = ReviewComments(app.state.store)
        app.state.review_sharing = ReviewSharing(app.state.store)
        yield
        for task in list(tasks.values()):
            task.cancel()
        if tasks:
            await asyncio.gather(*list(tasks.values()), return_exceptions=True)

    app = FastAPI(title="Report Workbench Agent", lifespan=lifespan)
    app.add_middleware(BodyLimitMiddleware)

    async def process(job_id: str, request: engine.ReportRequest):
        store = app.state.store
        trace = []
        attempt = 1

        async def record_step(entry):
            trace.append({**entry, "attempt": attempt})
            store.update(job_id, trace=json.dumps(trace, ensure_ascii=False), stage=entry['summary'],
                         progress=60 + min(entry['round'], agent.MAX_ROUNDS) * 4)
            await asyncio.sleep(0)

        for attempt in range(1, request.retries + 2):
            try:
                store.update(job_id, status="running", stage="读取与校验输入", progress=5, attempt=attempt)
                evidence = []
                for i, source in enumerate(request.sources):
                    store.update(job_id, stage=f"分析 {source.name}", progress=10 + int(i / len(request.sources) * 50))
                    evidence.append(await asyncio.to_thread(engine.analyze_source, source))
                model_text = None
                tool_results = []
                if request.mode == "model":
                    store.update(job_id, stage="等待模型分析统计与摘录", progress=65)
                    model_text = await engine.call_model(engine.effective_instruction(request), engine.model_evidence(evidence))
                elif request.mode == "agent":
                    tables = await asyncio.to_thread(load_tables, request.sources)
                    model_text = await agent.run_agent(engine.effective_instruction(request), engine.model_evidence(evidence),
                                                       record_step, tables, tool_results)
                store.update(job_id, stage="核验数值并整理报告", progress=90)
                audit = await asyncio.to_thread(verify_numbers, model_text, evidence, tool_results) if model_text is not None else None
                report = await asyncio.to_thread(engine.compose_report, request, evidence, model_text, trace, audit)
                store.update(job_id, status="completed", stage="报告已保存", progress=100, markdown=report,
                             faithfulness=json.dumps(audit, ensure_ascii=False), evidence=json.dumps(evidence, ensure_ascii=False))
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                error = str(exc) if isinstance(exc, ValueError) else "内部处理错误，未生成报告"
                if trace:
                    trace.append({"attempt": attempt, "round": trace[-1]['round'], "kind": "error", "status": "failed", "summary": error})
                if attempt > request.retries:
                    store.update(job_id, status="failed", stage="处理失败", error=error, trace=json.dumps(trace, ensure_ascii=False))
                    return
                store.update(job_id, stage=f"第 {attempt} 次尝试失败，等待重试", trace=json.dumps(trace, ensure_ascii=False))
                await asyncio.sleep(0.1 * attempt)

    async def queued_process(job_id, request, workspace, prerequisites):
        store = app.state.store
        try:
            if prerequisites:
                store.update(job_id, stage="等待前置任务")
                for parent_id, done in prerequisites:
                    await done.wait()
                    if store.get(parent_id, workspace)["status"] != "completed":
                        store.update(job_id, status="failed", stage="前置任务未完成", error="前置任务未成功，未运行此报告")
                        return
            async with app.state.queue_slot:
                await process(job_id, request)
        except asyncio.CancelledError:
            store.update(job_id, status='cancelled', stage='已取消', error='')
            raise

    def enqueue(job_id, request, workspace, prerequisites=(), done=None):
        retry_requests[job_id] = request
        while len(retry_requests) > 16:
            retry_requests.popitem(last=False)
        task = asyncio.create_task(queued_process(job_id, request, workspace, prerequisites))
        tasks[job_id] = task

        def finished(_):
            tasks.pop(job_id, None)
            if done is not None:
                done.set()

        task.add_done_callback(finished)

    def check_capacity(workspace, count, mode):
        if mode in {'model', 'agent'} and not engine.model_configured():
            raise HTTPException(400, '模型模式尚未配置；请使用规则模式或配置模型环境变量')
        if len(tasks) + count > 16 or app.state.store.pending(workspace) + count > 9:
            raise HTTPException(429, '队列已满：每工作区最多 9 个未结束任务，全局最多 16 个')

    def owned_batch(batch_id, workspace):
        batch = app.state.store.batch(batch_id, workspace)
        if batch is None:
            raise HTTPException(404, '找不到该工作区的批次')
        return batch

    def owned(job_id, workspace):
        job = app.state.store.get(job_id, workspace)
        if job is None:
            raise HTTPException(404, "找不到该工作区的报告")
        return job

    def report_comparison(left, right, workspace):
        if left == right:
            raise HTTPException(422, '请选择两份不同报告')
        left_report, right_report = owned(left, workspace), owned(right, workspace)
        if left_report['status'] != 'completed' or right_report['status'] != 'completed':
            raise HTTPException(409, '只能比较已完成报告')
        if not left_report['evidence'] or not right_report['evidence']:
            raise HTTPException(409, '旧版报告缺少指标快照，请重新生成后比较')
        return compare_reports(left_report, right_report)

    def built_in_report_templates():
        ids = {
            "Client project status": "builtin-client-project-status",
            "Client KPI review": "builtin-client-kpi-review",
        }
        return [{**template, "id": ids[template["name"]], "built_in": True}
                for template in built_in_templates()]

    def report_template(template_id: str, workspace: str):
        template = next((item for item in built_in_report_templates() if item["id"] == template_id), None)
        if template is None:
            template = app.state.store.report_template(template_id, workspace)
        if template is None:
            raise HTTPException(404, "找不到该工作区的报告模板")
        return template

    def resolve_digest_report(report_id: str, report_type: str, workspace: str, request: Request):
        if report_type == "weekly_brief":
            report = app.state.store.weekly_brief(report_id, workspace)
            if report is None:
                raise HTTPException(404, "找不到该工作区的周度简报")
            report_url = str(request.url_for("weekly_brief_preview", brief_id=report_id).include_query_params(workspace=workspace))
            return report, report_url
        report = owned(report_id, workspace)
        if report["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以生成邮件摘要")
        report_url = str(request.url_for("preview", job_id=report_id).include_query_params(workspace=workspace))
        return report, report_url

    def digest_document(report: dict, report_type: str, report_url: str) -> dict:
        if report_type == "weekly_brief":
            source_name = report.get("source_name") or "Weekly brief source"
            return {
                **report,
                "sources": [{"name": source_name, "url": report_url, "note": "Source details in the saved brief"}],
            }

        sources = [
            {
                "name": source.get("name", "Source"),
                "url": report_url,
                "note": source.get("kind", "Evidence in saved report"),
            }
            for source in report.get("sources", [])
        ]
        kpis = {}
        rankings = []
        for source in report.get("evidence", []):
            analysis = source.get("analysis", {})
            source_name = source.get("source", {}).get("name", "")
            for column in analysis.get("columns", []):
                if column.get("type") == "numeric" and column.get("total") is not None:
                    label = " · ".join(part for part in (source_name, column.get("name", "")) if part)
                    kpis[label or "Total"] = column["total"]
                    if len(kpis) == 4:
                        break
            if not rankings:
                charts = analysis.get("charts", [])
                if charts:
                    rankings = [
                        {"category": f"Row {point['row']}", "total": point["value"]}
                        for point in charts[0].get("points", [])
                        if point.get("value") is not None
                    ]
            if len(kpis) == 4:
                break
        return {
            "title": report["title"],
            "markdown": report["markdown"],
            "sources": sources,
            "kpis": kpis,
            "rankings": rankings,
        }

    def render_email_digest(payload: EmailDigestRequest, workspace: str, request: Request):
        report, report_url = resolve_digest_report(payload.report_id, payload.report_type, workspace, request)
        document = digest_document(report, payload.report_type, report_url)
        try:
            return render_digest(
                document,
                sections=payload.sections,
                theme=payload.theme,
                report_url=report_url,
                recipients=payload.recipients,
                scheduled_at=payload.scheduled_at,
                sender=os.getenv("REPORT_EMAIL_FROM", "Report Workbench <reports@localhost>"),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/config")
    def config():
        return {"model_available": engine.model_configured(), "max_source_bytes": engine.MAX_SOURCE_BYTES,
                "max_total_bytes": engine.MAX_TOTAL_BYTES, "max_sources": 8, "agent_max_rounds": agent.MAX_ROUNDS,
                'templates': engine.TEMPLATES, 'queue_concurrency': app.state.queue_concurrency, 'version': '2.0.0'}

    @app.post("/api/uploads")
    async def upload(file: UploadFile = File(...), x_workspace_id: str | None = Header(default=None)):
        normalize_workspace(x_workspace_id)
        filename = (file.filename or "").replace("\\", "/").split("/")[-1]
        kind = Path(filename).suffix.lower().lstrip(".")
        kind = {"sqlite3": "sqlite", "db": "sqlite"}.get(kind, kind)
        if kind not in {"md", "txt", "csv", "json", "jsonl", "csv_collection", "sheets", "sqlite"}:
            await file.close()
            raise HTTPException(415, "支持 .md、.txt、.csv、.json、.jsonl、.sheets 与 SQLite 快照")
        raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
        await file.close()
        if len(raw) > engine.MAX_SOURCE_BYTES:
            raise HTTPException(413, "单个输入不得超过 1 MiB")
        try:
            text = base64.b64encode(raw).decode("ascii") if kind == "sqlite" else raw.decode("utf-8-sig")
            source = engine.Source(name=filename, kind=kind, content=text)
            if kind not in {"md", "txt"}:
                await asyncio.to_thread(load_tables, [source])
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "文件必须使用 UTF-8 编码") from exc
        except (ValidationError, ValueError) as exc:
            message = "输入无效、为空或超过限制" if isinstance(exc, ValidationError) else str(exc)
            raise HTTPException(422, message) from exc
        return source.model_dump()

    @app.post("/api/docx-import", status_code=201)
    async def import_docx(file: UploadFile = File(...), x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        filename = (file.filename or "Word 报告.docx").replace("\\", "/").split("/")[-1]
        if Path(filename).suffix.lower() != ".docx":
            await file.close()
            raise HTTPException(415, "请选择 DOCX 格式的 Word 文件")
        raw = await file.read(MAX_DOCX_BYTES + 1)
        await file.close()
        if len(raw) > MAX_DOCX_BYTES:
            raise HTTPException(413, "Word 文件不得超过 6 MiB")
        try:
            document = await asyncio.to_thread(convert_docx, raw)
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(422, f"无法读取 Word 文件：{exc}") from exc
        markdown = document["markdown"]
        if not markdown.strip():
            raise HTTPException(422, "Word 文件中没有可导入的正文")
        if len(markdown) > 30000:
            raise HTTPException(422, "转换后的报告超过 30000 字符，请拆分文档后再导入")

        report_id = str(uuid4())
        resources = []
        for index, image in enumerate(document["images"]):
            resource_id = str(uuid4())
            resource = {
                "id": resource_id,
                "filename": Path(image["filename"]).name or f"图片-{index + 1}",
                "media_type": image["media_type"],
                "content": image["content"],
            }
            resources.append(resource)
            resource_url = f"/api/jobs/{report_id}/resources/{resource_id}?workspace={workspace}"
            markdown = markdown.replace(f"](docx-image:{index})", f"]({resource_url})")

        title = (document.get("title") or "").strip() or Path(filename).stem or "导入的 Word 报告"
        title = title[:120]
        source = {
            "name": filename[:240], "kind": "docx", "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        app.state.store.create_imported_report(
            report_id, workspace, title, markdown, source, document["summary"], resources,
        )
        return {"id": report_id, "title": title, "summary": document["summary"]}

    @app.get("/api/jobs/{job_id}/resources/{resource_id}")
    def report_resource(job_id: str, resource_id: str, workspace: str = Query(...)):
        workspace_id = normalize_workspace(workspace)
        owned(job_id, workspace_id)
        resource = app.state.store.report_resource(job_id, resource_id, workspace_id)
        if resource is None:
            raise HTTPException(404, "找不到该报告图片")
        return Response(
            resource["content"], media_type=resource["media_type"],
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"},
        )

    @app.post("/api/jobs/{job_id}/resources", status_code=201)
    async def upload_report_image(
        job_id: str, file: UploadFile = File(...), x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以插入图片")
        filename = (file.filename or "").replace("\\", "/").split("/")[-1]
        media_type = REPORT_IMAGE_TYPES.get(Path(filename).suffix.lower())
        if media_type is None:
            await file.close()
            raise HTTPException(415, "支持 PNG、JPEG、GIF、WebP 与 BMP 图片")
        raw = await file.read(MAX_REPORT_IMAGE_BYTES + 1)
        await file.close()
        if not raw:
            raise HTTPException(422, "图片文件不能为空")
        if len(raw) > MAX_REPORT_IMAGE_BYTES:
            raise HTTPException(413, "图片文件不得超过 4 MiB")
        resource = {
            "id": str(uuid4()), "filename": filename[:240],
            "media_type": media_type, "content": raw,
        }
        app.state.store.save_report_resource(job_id, workspace, resource)
        resource_url = f"/api/jobs/{job_id}/resources/{resource['id']}?workspace={workspace}"
        return {"id": resource["id"], "markdown": f"![新插入的图片]({resource_url})"}

    @app.post("/api/client-packs/columns")
    async def client_pack_columns(file: UploadFile = File(...)):
        filename, _, inspected = await read_client_packs_csv(file)
        return {"filename": filename, **inspected}

    async def build_client_pack_request(
        file: UploadFile,
        client_column: str,
        project_column: str,
        status_column: str,
        note_column: str,
        due_column: str,
        introduction: str,
    ):
        filename, content, _ = await read_client_packs_csv(file)
        from report_workbench_agent.client_packs import build_client_packs

        try:
            return await asyncio.to_thread(
                build_client_packs,
                content,
                client_column=client_column,
                project_column=project_column,
                status_column=status_column,
                note_column=note_column or None,
                due_column=due_column or None,
                introduction=introduction,
                source_name=filename,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/client-packs/preview")
    async def client_pack_preview(
        file: UploadFile = File(...),
        client_column: str = Form(...),
        project_column: str = Form(...),
        status_column: str = Form(...),
        note_column: str = Form(""),
        due_column: str = Form(""),
        introduction: str = Form(""),
    ):
        result = await build_client_pack_request(
            file, client_column, project_column, status_column,
            note_column, due_column, introduction,
        )
        return {"clients": result["clients"]}

    @app.post("/api/client-packs/export.zip")
    async def client_pack_export_zip(
        file: UploadFile = File(...),
        client_column: str = Form(...),
        project_column: str = Form(...),
        status_column: str = Form(...),
        note_column: str = Form(""),
        due_column: str = Form(""),
        introduction: str = Form(""),
    ):
        result = await build_client_pack_request(
            file, client_column, project_column, status_column,
            note_column, due_column, introduction,
        )
        return Response(
            result["zip_bytes"],
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="client-packs.zip"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/api/weekly-brief/columns")
    async def weekly_brief_columns(file: UploadFile = File(...)):
        filename = (file.filename or "").replace("\\", "/").split("/")[-1]
        if Path(filename).suffix.lower() != ".csv":
            await file.close()
            raise HTTPException(415, "请选择 CSV 文件")
        raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
        await file.close()
        if len(raw) > engine.MAX_SOURCE_BYTES:
            raise HTTPException(413, "CSV 文件不得超过 1 MiB")
        try:
            rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
            columns = next(rows, None)
        except (UnicodeDecodeError, csv.Error) as exc:
            raise HTTPException(422, "CSV 必须使用 UTF-8 编码且格式有效") from exc
        if not columns or not any(column.strip() for column in columns):
            raise HTTPException(422, "CSV 必须包含列名行")
        preview = []
        row_count = 0
        for row in rows:
            if not any(value.strip() for value in row):
                continue
            row_count += 1
            if len(preview) < 8:
                preview.append(row)
        return {"filename": filename, "columns": columns, "preview": preview, "row_count": row_count}

    @app.post("/api/weekly-brief")
    async def create_weekly_brief(
        file: UploadFile = File(...),
        date_column: str = Form(...),
        metric_column: str = Form(...),
        group_column: str = Form(...),
        week_start: str = Form(...),
        narrative: str = Form(""),
        x_workspace_id: str | None = Header(default=None),
    ):
        filename = (file.filename or "").replace("\\", "/").split("/")[-1]
        if Path(filename).suffix.lower() != ".csv":
            await file.close()
            raise HTTPException(415, "请选择 CSV 文件")
        raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
        await file.close()
        if len(raw) > engine.MAX_SOURCE_BYTES:
            raise HTTPException(413, "CSV 文件不得超过 1 MiB")
        try:
            csv_text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "CSV 必须使用 UTF-8 编码") from exc
        try:
            brief = await asyncio.to_thread(
                build_brief, csv_text, date_column, metric_column, group_column, week_start,
                source_name=filename, narrative=narrative.strip() or None,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        workspace = normalize_workspace(x_workspace_id) if x_workspace_id else "00000000-0000-0000-0000-000000000000"
        report_id = str(uuid4())
        title = f"Weekly Business Brief · {brief['current_period']['start']}"
        app.state.store.save_weekly_brief(report_id, workspace, title, brief)
        return {**brief, "id": report_id, "title": title}

    @app.get("/api/weekly-brief/{brief_id}/preview", name="weekly_brief_preview")
    def weekly_brief_preview(brief_id: str, workspace: str = Query(...)):
        brief = app.state.store.weekly_brief(brief_id, normalize_workspace(workspace))
        if brief is None:
            raise HTTPException(404, "找不到该工作区的周度简报")
        return HTMLResponse(brief["html"])

    @app.post("/api/weekly-brief/export/pptx")
    def export_weekly_brief_pptx(body: WeeklyBriefSlideExport):
        if not body.markdown.strip() or not body.title.strip() or not body.source_name.strip():
            raise HTTPException(422, "简报标题、内容和来源名称均为必填项")
        content = export_pptx(body.markdown, body.title, [{"name": body.source_name}])
        return Response(
            content,
            media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            headers={
                "Content-Disposition": 'attachment; filename="weekly-business-brief.pptx"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/api/scenario-forecast/columns")
    async def scenario_forecast_columns(file: UploadFile = File(...)):
        filename, csv_text = await read_variance_csv(file)
        try:
            result = await asyncio.to_thread(inspect_timeseries_csv, csv_text)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"filename": filename, **result}

    @app.post("/api/period-comparison/columns")
    async def period_comparison_columns(
        previous_file: UploadFile | None = File(default=None),
        current_file: UploadFile | None = File(default=None),
        file: UploadFile | None = File(default=None),
    ):
        if file is not None:
            if previous_file is not None or current_file is not None:
                raise HTTPException(422, "请提供单个 file，或同时提供 previous_file 和 current_file。")
            filename, csv_text = await read_period_comparison_csv(file)
            try:
                result = await asyncio.to_thread(inspect_period_csv, csv_text)
            except ValueError as exc:
                raise HTTPException(422, "CSV 格式无效，请检查表头、数据行及列数。") from exc
            return {"filename": filename, **result}

        if previous_file is None or current_file is None:
            raise HTTPException(422, "请同时提供 previous_file 和 current_file。")
        previous_filename, previous_text = await read_period_comparison_csv(previous_file)
        current_filename, current_text = await read_period_comparison_csv(current_file)
        try:
            previous, current = await asyncio.gather(
                asyncio.to_thread(inspect_period_csv, previous_text),
                asyncio.to_thread(inspect_period_csv, current_text),
            )
        except ValueError as exc:
            raise HTTPException(422, "CSV 格式无效，请检查表头、数据行及列数。") from exc
        return {
            "previous_filename": previous_filename,
            "current_filename": current_filename,
            "columns": {
                "previous": previous["columns"],
                "current": current["columns"],
            },
            "previous_preview": previous["preview"],
            "current_preview": current["preview"],
        }

    @app.post("/api/period-comparison/compare")
    async def create_period_comparison(
        previous_file: UploadFile = File(...),
        current_file: UploadFile = File(...),
        previous_key_column: str | None = Form(default=None),
        previous_value_column: str | None = Form(default=None),
        current_key_column: str | None = Form(default=None),
        current_value_column: str | None = Form(default=None),
        key_column: str | None = Form(default=None),
        value_column: str | None = Form(default=None),
        title: str | None = Form(default=None),
        x_workspace_id: str | None = Header(default=None),
    ):
        report_title = (title or "").strip() or "期间 CSV 对比报告"
        if len(report_title) > 120:
            raise HTTPException(400, "报告标题不能超过 120 个字符")
        workspace = normalize_workspace(x_workspace_id)
        previous_filename, previous_text = await read_period_comparison_csv(previous_file)
        current_filename, current_text = await read_period_comparison_csv(current_file)
        try:
            result = await asyncio.to_thread(
                compare_period_csvs,
                previous_text,
                current_text,
                previous_key_column=previous_key_column,
                previous_value_column=previous_value_column,
                current_key_column=current_key_column,
                current_value_column=current_value_column,
                key_column=key_column,
                value_column=value_column,
                previous_filename=previous_filename,
                current_filename=current_filename,
            )
        except ValueError as exc:
            raise HTTPException(422, "比较失败，请检查所选列、数值格式及 CSV 中的重复键值。") from exc
        markdown = render_period_comparison_markdown(result)
        report_id = str(uuid4())
        app.state.store.create_template_report(
            report_id,
            workspace,
            report_title,
            markdown,
            "period-comparison",
        )
        return {
            **result,
            "markdown": markdown,
            "csv": render_period_comparison_csv(result),
            "report_id": report_id,
            "title": report_title,
        }

    @app.post("/api/grouped-csv-summary/columns")
    async def grouped_csv_summary_columns(file: UploadFile | None = File(default=None)):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(inspect_grouped_csv, csv_text)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"filename": filename, **result}

    @app.post("/api/grouped-csv-summary")
    async def create_grouped_csv_summary(
        file: UploadFile | None = File(default=None),
        group_column: str | None = Form(default=None),
        group_column_2: str | None = Form(default=None),
        metric_column: str | None = Form(default=None),
    ):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        if not group_column or not group_column.strip() or not metric_column or not metric_column.strip():
            raise HTTPException(400, "请选择分组列和数值列")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(
                summarize_grouped_csv, csv_text, group_column, metric_column, group_column_2,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "filename": filename,
            **result,
            "markdown": render_grouped_markdown(result, filename=filename),
        }

    @app.post("/api/grouped-csv-summary/export.md")
    async def export_grouped_csv_summary_markdown(
        file: UploadFile | None = File(default=None),
        group_column: str | None = Form(default=None),
        group_column_2: str | None = Form(default=None),
        metric_column: str | None = Form(default=None),
    ):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        if not group_column or not group_column.strip() or not metric_column or not metric_column.strip():
            raise HTTPException(400, "请选择分组列和数值列")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(
                summarize_grouped_csv, csv_text, group_column, metric_column, group_column_2,
            )
            rendered = render_grouped_markdown(result, filename=filename)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        download_name = f"分组汇总-{Path(filename).stem}.md"
        return Response(
            rendered,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f"attachment; filename*=UTF-8''{quote(download_name, safe='')}; "
                    'filename="grouped-summary.md"'
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/grouped-csv-summary/export.html")
    async def export_grouped_csv_summary_html(
        file: UploadFile | None = File(default=None),
        group_column: str | None = Form(default=None),
        group_column_2: str | None = Form(default=None),
        metric_column: str | None = Form(default=None),
    ):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        if not group_column or not group_column.strip() or not metric_column or not metric_column.strip():
            raise HTTPException(400, "请选择分组列和数值列")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(
                summarize_grouped_csv, csv_text, group_column, metric_column, group_column_2,
            )
            markdown = await asyncio.to_thread(render_grouped_markdown, result, filename=filename)
            document = await asyncio.to_thread(export_html, markdown, "CSV 分组汇总报告")
            document = await asyncio.to_thread(export_offline_html, document)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        download_name = f"分组汇总-{Path(filename).stem}.html"
        return Response(
            document,
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f"attachment; filename*=UTF-8''{quote(download_name, safe='')}; "
                    'filename="grouped-summary.html"'
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/grouped-csv-comparison/columns")
    async def grouped_csv_comparison_columns(
        previous_file: UploadFile | None = File(default=None),
        current_file: UploadFile | None = File(default=None),
    ):
        if previous_file is None or current_file is None:
            raise HTTPException(400, "请同时上传 previous_file 和 current_file")
        previous_filename, previous_text = await read_grouped_csv(previous_file)
        current_filename, current_text = await read_grouped_csv(current_file)
        try:
            previous, current = await asyncio.gather(
                asyncio.to_thread(inspect_grouped_csv, previous_text),
                asyncio.to_thread(inspect_grouped_csv, current_text),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "previous_filename": previous_filename,
            "current_filename": current_filename,
            "columns": {
                "previous": previous["columns"],
                "current": current["columns"],
            },
            "previous_preview": previous["preview"],
            "current_preview": current["preview"],
        }

    @app.post("/api/target-attainment/columns")
    async def target_attainment_columns(
        actual_file: UploadFile | None = File(default=None),
        target_file: UploadFile | None = File(default=None),
    ):
        if actual_file is None or target_file is None:
            raise HTTPException(400, "请同时上传实际值 CSV 和目标值 CSV")
        actual_filename, actual_text = await read_grouped_csv(actual_file)
        target_filename, target_text = await read_grouped_csv(target_file)
        try:
            actual, target = await asyncio.gather(
                asyncio.to_thread(inspect_grouped_csv, actual_text),
                asyncio.to_thread(inspect_grouped_csv, target_text),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {
            "actual_filename": actual_filename,
            "target_filename": target_filename,
            "columns": {
                "actual": actual["columns"],
                "target": target["columns"],
            },
            "actual_preview": actual["preview"],
            "target_preview": target["preview"],
        }

    @app.post("/api/target-attainment")
    async def create_target_attainment(
        actual_file: UploadFile | None = File(default=None),
        target_file: UploadFile | None = File(default=None),
        actual_key_column: str | None = Form(default=None),
        actual_metric_column: str | None = Form(default=None),
        target_key_column: str | None = Form(default=None),
        target_metric_column: str | None = Form(default=None),
    ):
        if actual_file is None or target_file is None:
            raise HTTPException(400, "请同时上传实际值 CSV 和目标值 CSV")
        if any(
            not value or not value.strip()
            for value in (
                actual_key_column,
                actual_metric_column,
                target_key_column,
                target_metric_column,
            )
        ):
            raise HTTPException(400, "请选择实际值和目标值 CSV 的关联键列及数值列")
        actual_filename, actual_text = await read_grouped_csv(actual_file)
        target_filename, target_text = await read_grouped_csv(target_file)
        try:
            result = await asyncio.to_thread(
                calculate_target_attainment,
                actual_text,
                target_text,
                actual_key_column,
                actual_metric_column,
                target_key_column,
                target_metric_column,
            )
            markdown = await asyncio.to_thread(render_target_attainment_markdown, result)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {
            "actual_filename": actual_filename,
            "target_filename": target_filename,
            **result,
            "markdown": markdown,
        }

    @app.post("/api/target-attainment/export.md")
    async def export_target_attainment_markdown(
        actual_file: UploadFile | None = File(default=None),
        target_file: UploadFile | None = File(default=None),
        actual_key_column: str | None = Form(default=None),
        actual_metric_column: str | None = Form(default=None),
        target_key_column: str | None = Form(default=None),
        target_metric_column: str | None = Form(default=None),
    ):
        if actual_file is None or target_file is None:
            raise HTTPException(400, "请同时上传实际值 CSV 和目标值 CSV")
        if any(
            not value or not value.strip()
            for value in (
                actual_key_column,
                actual_metric_column,
                target_key_column,
                target_metric_column,
            )
        ):
            raise HTTPException(400, "请选择实际值和目标值 CSV 的关联键列及数值列")
        actual_filename, actual_text = await read_grouped_csv(actual_file)
        target_filename, target_text = await read_grouped_csv(target_file)
        try:
            result = await asyncio.to_thread(
                calculate_target_attainment,
                actual_text,
                target_text,
                actual_key_column,
                actual_metric_column,
                target_key_column,
                target_metric_column,
            )
            markdown = await asyncio.to_thread(render_target_attainment_markdown, result)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        download_name = (
            f"目标完成率-{Path(actual_filename).stem}-{Path(target_filename).stem}.md"
        )
        return Response(
            markdown,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f"attachment; filename*=UTF-8''{quote(download_name, safe='')}; "
                    'filename="target-attainment.md"'
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/target-attainment/export.html")
    async def export_target_attainment_html(
        actual_file: UploadFile | None = File(default=None),
        target_file: UploadFile | None = File(default=None),
        actual_key_column: str | None = Form(default=None),
        actual_metric_column: str | None = Form(default=None),
        target_key_column: str | None = Form(default=None),
        target_metric_column: str | None = Form(default=None),
    ):
        if actual_file is None or target_file is None:
            raise HTTPException(400, "请同时上传实际值 CSV 和目标值 CSV")
        if any(
            not value or not value.strip()
            for value in (
                actual_key_column,
                actual_metric_column,
                target_key_column,
                target_metric_column,
            )
        ):
            raise HTTPException(400, "请选择实际值和目标值 CSV 的关联键列及数值列")
        actual_filename, actual_text = await read_grouped_csv(actual_file)
        target_filename, target_text = await read_grouped_csv(target_file)
        try:
            result = await asyncio.to_thread(
                calculate_target_attainment,
                actual_text,
                target_text,
                actual_key_column,
                actual_metric_column,
                target_key_column,
                target_metric_column,
            )
            markdown = await asyncio.to_thread(render_target_attainment_markdown, result)
            document = await asyncio.to_thread(
                export_html, markdown, "目标完成率与缺口报告"
            )
            document = await asyncio.to_thread(export_offline_html, document)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        download_name = (
            f"目标完成率-{Path(actual_filename).stem}-{Path(target_filename).stem}.html"
        )
        return Response(
            document,
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f"attachment; filename*=UTF-8''{quote(download_name, safe='')}; "
                    'filename="target-attainment.html"'
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/grouped-csv-comparison")
    async def create_grouped_csv_comparison(
        previous_file: UploadFile = File(...),
        current_file: UploadFile = File(...),
        previous_group_column: str | None = Form(default=None),
        previous_metric_column: str | None = Form(default=None),
        current_group_column: str | None = Form(default=None),
        current_metric_column: str | None = Form(default=None),
        title: str | None = Form(default=None),
        x_workspace_id: str | None = Header(default=None),
    ):
        if any(
            not value or not value.strip()
            for value in (
                previous_group_column,
                previous_metric_column,
                current_group_column,
                current_metric_column,
            )
        ):
            raise HTTPException(400, "请选择较早和较新 CSV 的分组列及指标列")
        workspace = normalize_workspace(x_workspace_id)
        previous_filename, previous_text = await read_grouped_csv(previous_file)
        current_filename, current_text = await read_grouped_csv(current_file)
        try:
            result = await asyncio.to_thread(
                compare_grouped_csvs,
                previous_text,
                current_text,
                previous_group_column=previous_group_column,
                previous_metric_column=previous_metric_column,
                current_group_column=current_group_column,
                current_metric_column=current_metric_column,
                previous_filename=previous_filename,
                current_filename=current_filename,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

        report_title = (title or "").strip() or "分组 CSV 对比报告"
        if len(report_title) > 120:
            raise HTTPException(400, "报告标题不能超过 120 个字符")
        report_id = str(uuid4())
        app.state.store.create_template_report(
            report_id,
            workspace,
            report_title,
            result["markdown"],
            "grouped-csv-comparison",
        )
        return {**result, "report_id": report_id, "title": report_title}

    @app.post("/api/grouped-csv-summary/export")
    async def export_grouped_csv_summary(
        file: UploadFile | None = File(default=None),
        group_column: str | None = Form(default=None),
        group_column_2: str | None = Form(default=None),
        metric_column: str | None = Form(default=None),
    ):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        if not group_column or not group_column.strip() or not metric_column or not metric_column.strip():
            raise HTTPException(400, "请选择分组列和数值列")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(
                summarize_grouped_csv, csv_text, group_column, metric_column, group_column_2,
            )
            rendered = await asyncio.to_thread(render_grouped_csv, result)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        download_name = f"grouped-summary-{quote(Path(filename).stem, safe='')}.csv"
        return Response(
            rendered,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{download_name}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/api/grouped-csv-summary/export.xlsx")
    async def export_grouped_csv_summary_xlsx(
        file: UploadFile | None = File(default=None),
        group_column: str | None = Form(default=None),
        group_column_2: str | None = Form(default=None),
        metric_column: str | None = Form(default=None),
    ):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        if not group_column or not group_column.strip() or not metric_column or not metric_column.strip():
            raise HTTPException(400, "请选择分组列和数值列")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(
                summarize_grouped_csv, csv_text, group_column, metric_column, group_column_2,
            )
            rendered = await asyncio.to_thread(render_grouped_xlsx, result)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        download_name = f"grouped-summary-{quote(Path(filename).stem, safe='')}.xlsx"
        return Response(
            rendered,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="{download_name}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/grouped-csv-summary/export.pdf")
    async def export_grouped_csv_summary_pdf(
        file: UploadFile | None = File(default=None),
        group_column: str | None = Form(default=None),
        group_column_2: str | None = Form(default=None),
        metric_column: str | None = Form(default=None),
    ):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        if not group_column or not group_column.strip() or not metric_column or not metric_column.strip():
            raise HTTPException(400, "请选择分组列和数值列")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(
                summarize_grouped_csv, csv_text, group_column, metric_column, group_column_2,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

        groups = result.get("groups")
        totals = result.get("totals")
        if not groups or not isinstance(totals, dict) or any(
            key not in totals for key in ("count", "total", "average")
        ):
            raise HTTPException(400, "没有可导出的汇总数据")

        def escaped(value: object) -> str:
            return html.escape(str(value), quote=True)

        group_columns = result.get("group_columns") or [result["group_column"]]
        table_headers = "".join(f"<th>{escaped(column)}</th>" for column in group_columns)
        table_rows = "".join(
            "<tr>"
            + "".join(
                f"<td>{escaped(value or '（空白）')}</td>"
                for value in item.get("group_values", [item.get("group")])
            )
            + f"<td class=\"numeric\">{escaped(item['count'])}</td>"
            + f"<td class=\"numeric\">{escaped(item['total'])}</td>"
            + f"<td class=\"numeric\">{escaped(item['average'])}</td>"
            + "</tr>"
            for item in groups
        )
        document = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>CSV 分组汇总报告</title>
<style>
@page {{ size: A4; margin: 18mm 16mm; }}
body {{ color: #202a35; font-family: sans-serif; font-size: 11pt; }}
h1 {{ color: #173b57; font-size: 22pt; margin: 0 0 8mm; }}
.source, .columns {{ color: #536575; margin: 0 0 3mm; }}
table {{ border-collapse: collapse; margin-top: 8mm; width: 100%; }}
thead {{ display: table-header-group; }}
th, td {{ border: 1px solid #cbd5df; padding: 8px 10px; text-align: left; }}
th {{ background: #eaf1f6; color: #173b57; }}
tbody tr {{ break-inside: avoid; }}
.numeric {{ text-align: right; font-variant-numeric: tabular-nums; }}
.total {{ background: #f1f5f8; font-weight: bold; }}
</style>
</head>
<body>
<h1>CSV 分组汇总报告</h1>
<p class="source">来源文件：{escaped(filename)}</p>
<p class="columns">分组列：{escaped('、'.join(group_columns))}　数值列：{escaped(result['metric_column'])}</p>
<p class="columns">空分组以“（空白）”显示，仍计入记录数与总计。</p>
<table>
<thead><tr>{table_headers}<th>记录数</th><th>合计</th><th>平均值</th></tr></thead>
<tbody>
{table_rows}
<tr class="total"><th scope="row" colspan="{len(group_columns)}">总计</th><td class="numeric">{escaped(totals['count'])}</td><td class="numeric">{escaped(totals['total'])}</td><td class="numeric">{escaped(totals['average'])}</td></tr>
</tbody>
</table>
</body>
</html>"""
        pdf = await asyncio.to_thread(export_pdf, document)
        download_name = f"分组汇总-{Path(filename).stem}.pdf"
        return Response(
            pdf,
            media_type="application/pdf",
            headers={
                "Content-Disposition": (
                    f"attachment; filename*=UTF-8''{quote(download_name, safe='')}; "
                    'filename="grouped-summary.pdf"'
                ),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/csv-crosstab/columns")
    async def csv_crosstab_columns(file: UploadFile | None = File(default=None)):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(inspect_crosstab_csv, csv_text)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"filename": filename, **result}

    @app.post("/api/csv-crosstab")
    async def create_csv_crosstab(
        file: UploadFile | None = File(default=None),
        row_column: str | None = Form(default=None),
        column_column: str | None = Form(default=None),
        aggregation: str = Form(default="count"),
        value_column: str | None = Form(default=None),
    ):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        if not row_column or not row_column.strip() or not column_column or not column_column.strip():
            raise HTTPException(400, "请选择行字段和列字段")
        if row_column.strip() == column_column.strip():
            raise HTTPException(400, "行字段和列字段不能相同")
        if aggregation not in {"count", "sum"}:
            raise HTTPException(400, "请选择数量或合计")
        if aggregation == "sum" and (not value_column or not value_column.strip()):
            raise HTTPException(400, "请选择数值字段")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(
                cross_tabulate_csv,
                csv_text,
                row_column=row_column,
                column_column=column_column,
                aggregation=aggregation,
                value_column=value_column,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"filename": filename, **result}

    @app.post("/api/csv-crosstab/export")
    async def export_csv_crosstab(
        file: UploadFile | None = File(default=None),
        row_column: str | None = Form(default=None),
        column_column: str | None = Form(default=None),
        aggregation: str = Form(default="count"),
        value_column: str | None = Form(default=None),
    ):
        if file is None:
            raise HTTPException(400, "请上传 CSV 文件")
        if not row_column or not row_column.strip() or not column_column or not column_column.strip():
            raise HTTPException(400, "请选择行字段和列字段")
        if row_column.strip() == column_column.strip():
            raise HTTPException(400, "行字段和列字段不能相同")
        if aggregation not in {"count", "sum"}:
            raise HTTPException(400, "请选择数量或合计")
        if aggregation == "sum" and (not value_column or not value_column.strip()):
            raise HTTPException(400, "请选择数值字段")
        filename, csv_text = await read_grouped_csv(file)
        try:
            result = await asyncio.to_thread(
                cross_tabulate_csv,
                csv_text,
                row_column=row_column,
                column_column=column_column,
                aggregation=aggregation,
                value_column=value_column,
            )
            rendered = await asyncio.to_thread(render_crosstab_csv, result)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        download_name = f"csv-crosstab-{quote(Path(filename).stem, safe='')}.csv"
        return Response(
            rendered,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{download_name}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/api/scenario-forecast/preview")
    async def create_scenario_forecast(
        file: UploadFile = File(...),
        date_column: str = Form(...),
        value_column: str = Form(...),
        horizon: int = Form(6, ge=1, le=36),
        growth_pct: float = Form(0, ge=-100, le=100),
        seasonality: bool = Form(False),
        cost_change_pct: float = Form(0, ge=-100, le=100),
    ):
        filename, csv_text = await read_variance_csv(file)
        assumptions = {"growth_pct": growth_pct, "seasonality": seasonality,
                       "cost_change_pct": cost_change_pct}
        try:
            result = await asyncio.to_thread(
                build_forecast, csv_text, date_column, value_column, horizon, assumptions,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        chart = scenario_chart_svg(result)
        markdown = scenario_markdown(result, filename)
        return {**result, "filename": filename, "chart_svg": chart,
                "markdown": markdown, "html": scenario_html(result, filename, markdown, chart)}

    @app.post("/api/budget-variance/columns")
    async def budget_variance_columns(budget_file: UploadFile = File(...), actual_file: UploadFile = File(...)):
        budget_name, budget_text = await read_variance_csv(budget_file)
        actual_name, actual_text = await read_variance_csv(actual_file)
        budget = await asyncio.to_thread(inspect_csv, budget_text)
        actual = await asyncio.to_thread(inspect_csv, actual_text)
        return {
            "budget_filename": budget_name,
            "actual_filename": actual_name,
            "columns": {"budget": budget["columns"], "actual": actual["columns"]},
            "budget_preview": budget["preview"],
            "actual_preview": actual["preview"],
            "budget_rows": budget["row_count"],
            "actual_rows": actual["row_count"],
        }

    @app.post("/api/budget-variance/preview")
    async def create_budget_variance_preview(
        budget_file: UploadFile = File(...),
        actual_file: UploadFile = File(...),
        budget_period: str = Form(...),
        budget_category: str = Form(...),
        budget_amount: str = Form(...),
        actual_period: str = Form(...),
        actual_category: str = Form(...),
        actual_amount: str = Form(...),
        favorable: str = Form("lower"),
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        budget_name, budget_text = await read_variance_csv(budget_file)
        actual_name, actual_text = await read_variance_csv(actual_file)
        columns = {
            "budget": {"period": budget_period, "category": budget_category, "amount": budget_amount},
            "actual": {"period": actual_period, "category": actual_category, "amount": actual_amount},
        }
        try:
            result = await asyncio.to_thread(calculate_variance, budget_text, actual_text, columns, favorable)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        report_id = str(uuid4())
        result.update({
            "id": report_id,
            "budget_filename": budget_name,
            "actual_filename": actual_name,
            "columns": columns,
            "notes": "",
        })
        for row in result["rows"]:
            row["budget_recorded"] = row["budget_present"]
            row["actual_recorded"] = row["actual_present"]
        result["chart_svg"] = variance_chart_svg(result)
        app.state.store.save_budget_variance(report_id, workspace, result)
        return result

    @app.get("/api/budget-variance/{report_id}")
    def get_budget_variance(report_id: str, x_workspace_id: str | None = Header(default=None)):
        result = app.state.store.budget_variance(report_id, normalize_workspace(x_workspace_id))
        if result is None:
            raise HTTPException(404, "找不到该工作区的预算差异报告")
        return result

    @app.patch("/api/budget-variance/{report_id}/notes")
    def update_budget_variance_notes(report_id: str, body: BudgetVarianceNotes,
                                     x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        if not app.state.store.update_budget_variance_notes(report_id, workspace, body.notes):
            raise HTTPException(404, "找不到该工作区的预算差异报告")
        return {"id": report_id, "notes": body.notes}

    @app.get("/api/budget-variance/{report_id}/export.csv")
    def export_budget_variance_csv(report_id: str, x_workspace_id: str | None = Header(default=None)):
        result = app.state.store.budget_variance(report_id, normalize_workspace(x_workspace_id))
        if result is None:
            raise HTTPException(404, "找不到该工作区的预算差异报告")
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        fields = ("scope", "period", "category", "budget", "actual", "amount_variance", "percent_variance",
                  "percent_status", "favorable", "budget_present", "actual_present", "notes")
        writer.writerow(fields)
        def write_row(scope, row):
            values = [scope, *(row.get(key) for key in fields[1:-1]), result.get("notes", "")]
            for index in (1, 2, 11):
                if isinstance(values[index], str) and values[index].lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                    values[index] = "'" + values[index]
            writer.writerow(values)
        for row in result.get("rows", []):
            write_row("detail", row)
        for scope, collection, key in (("category_total", "category_totals", "category"),
                                       ("period_total", "period_totals", "period")):
            for row in result.get(collection, []):
                write_row(scope, row)
        write_row("grand_total", result.get("totals", {}))
        content = stream.getvalue()
        return Response(content, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="budget-variance-{report_id[:8]}.csv"',
                                 "X-Content-Type-Options": "nosniff"})

    @app.get("/api/budget-variance/{report_id}/export.html")
    def export_budget_variance_html(report_id: str, x_workspace_id: str | None = Header(default=None)):
        result = app.state.store.budget_variance(report_id, normalize_workspace(x_workspace_id))
        if result is None:
            raise HTTPException(404, "找不到该工作区的预算差异报告")
        return Response(variance_html(result), media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="budget-variance-{report_id[:8]}.html"',
                                 "X-Content-Type-Options": "nosniff"})

    @app.post("/api/variance-brief/columns")
    async def variance_brief_columns(baseline_file: UploadFile = File(...), current_file: UploadFile = File(...)):
        baseline_name, baseline_text = await read_variance_csv(baseline_file)
        current_name, current_text = await read_variance_csv(current_file)
        baseline = inspect_csv(baseline_text)
        current = inspect_csv(current_text)
        return {
            "baseline_filename": baseline_name, "current_filename": current_name,
            "columns": {"baseline": baseline["columns"], "current": current["columns"]},
            "baseline_preview": baseline["preview"], "current_preview": current["preview"],
            "baseline_rows": baseline["row_count"], "current_rows": current["row_count"],
        }

    @app.post("/api/variance-brief/compare")
    async def create_variance_brief(
        baseline_file: UploadFile = File(...),
        current_file: UploadFile = File(...),
        baseline_metric: str = Form(...),
        baseline_group: str = Form(...),
        current_metric: str = Form(...),
        current_group: str = Form(...),
        aggregation: str = Form("sum"),
        commentary: str = Form(""),
        commentary_edited: bool = Form(False),
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        baseline_name, baseline_text = await read_variance_csv(baseline_file)
        current_name, current_text = await read_variance_csv(current_file)
        columns = {
            "baseline": {"metric": baseline_metric, "group": baseline_group},
            "current": {"metric": current_metric, "group": current_group},
        }
        try:
            result = await asyncio.to_thread(
                build_variance_brief, baseline_text, current_text, columns, aggregation,
                baseline_name=baseline_name, current_name=current_name,
                narrative=commentary.strip() or None,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        report_id = str(uuid4())
        result.update({"id": report_id, "columns": columns, "aggregation": aggregation,
                       "commentary_edited": commentary_edited})
        app.state.store.save_variance_brief(report_id, workspace, result)
        return result

    @app.patch("/api/variance-brief/{report_id}/commentary")
    def update_variance_brief_commentary(report_id: str, body: VarianceBriefCommentary,
                                         x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        result = app.state.store.variance_brief(report_id, workspace)
        if result is None:
            raise HTTPException(404, "找不到该工作区的 Variance Brief")
        updated = with_commentary(result, body.commentary)
        updated["id"] = report_id
        updated["commentary_edited"] = True
        if not app.state.store.update_variance_brief(report_id, workspace, updated):
            raise HTTPException(404, "找不到该工作区的 Variance Brief")
        return {"id": report_id, "commentary": updated.get("commentary", "")}

    @app.get("/api/variance-brief/{report_id}/export.{format}")
    def export_variance_brief(report_id: str, format: str, group: str | None = Query(default=None),
                              x_workspace_id: str | None = Header(default=None)):
        result = app.state.store.variance_brief(report_id, normalize_workspace(x_workspace_id))
        if result is None:
            raise HTTPException(404, "找不到该工作区的 Variance Brief")
        exports = {"html": ("text/html; charset=utf-8", result.get("html", "")),
                   "md": ("text/markdown; charset=utf-8", result.get("markdown", "")),
                   "csv": ("text/csv; charset=utf-8", result.get("csv", ""))}
        if format not in exports:
            raise HTTPException(404, "只支持 HTML、Markdown 与 CSV 导出")
        media_type, content = exports[format]
        if format == "html" and group is not None:
            content = render_group_html(result, group)
        elif group is not None:
            raise HTTPException(422, "所选分组参数仅适用于 HTML 导出")
        return Response(content, media_type=media_type,
                        headers={"Content-Disposition": f'attachment; filename="variance-brief-{report_id[:8]}.{format}"',
                                 "X-Content-Type-Options": "nosniff"})

    @app.get("/api/variance-brief/{report_id}/source-rows.html")
    def export_variance_brief_filtered_html(
        report_id: str,
        group: str = Query(...),
        x_workspace_id: str | None = Header(default=None),
    ):
        result = app.state.store.variance_brief(report_id, normalize_workspace(x_workspace_id))
        if result is None:
            raise HTTPException(404, "找不到该工作区的 KPI 差异简报")
        return Response(
            render_filtered_html(result, group),
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="variance-brief-{report_id[:8]}-source-rows.html"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/variance-brief/{report_id}/source-rows.csv")
    def export_variance_brief_source_rows(
        report_id: str,
        group: str = Query(...),
        x_workspace_id: str | None = Header(default=None),
    ):
        result = app.state.store.variance_brief(report_id, normalize_workspace(x_workspace_id))
        if result is None:
            raise HTTPException(404, "找不到该工作区的 Variance Brief")

        source_rows = result.get("source_rows", {})
        periods = (("baseline", "基准期间"), ("current", "当前期间"))
        raw_fields = list(dict.fromkeys(
            field
            for period, _ in periods
            for row in source_rows.get(period, [])
            for field in row.get("values", {})
        ))
        headers = ["期间", "CSV 行", "分组", "指标原值"]
        used_headers = set(headers)
        raw_headers = []
        for field in raw_fields:
            label = field
            if label in used_headers:
                label = f"{field}（原始）"
                suffix = 2
                while label in used_headers:
                    label = f"{field}（原始 {suffix}）"
                    suffix += 1
            raw_headers.append(label)
            used_headers.add(label)
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow([*headers, *raw_headers])
        for period, period_label in periods:
            for row in source_rows.get(period, []):
                if row.get("group") != group:
                    continue
                values = row.get("values", {})
                writer.writerow([
                    period_label,
                    row.get("row", ""),
                    row.get("group", ""),
                    row.get("metric", ""),
                    *(values.get(field, "") for field in raw_fields),
                ])
        return Response(
            stream.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="variance-brief-{report_id[:8]}-source-rows.csv"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/variance-brief/{report_id}")
    def get_variance_brief(report_id: str, x_workspace_id: str | None = Header(default=None)):
        result = app.state.store.variance_brief(report_id, normalize_workspace(x_workspace_id))
        if result is None:
            raise HTTPException(404, "找不到该工作区的 Variance Brief")
        return result

    def normalized_brand_kit(payload: dict[str, object]):
        try:
            return normalize_brand_kit(payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def owned_brand_kit(brand_kit_id: str, workspace: str):
        brand_kit = app.state.store.brand_kit(brand_kit_id, workspace)
        if brand_kit is None:
            raise HTTPException(404, "找不到该工作区的团队样式")
        return brand_kit

    @app.get("/api/reusable-blocks")
    def list_reusable_blocks(query: str = Query(default="", max_length=200),
                             x_workspace_id: str | None = Header(default=None)):
        blocks = app.state.store.list_reusable_blocks(normalize_workspace(x_workspace_id), query)
        return {"blocks": blocks}

    @app.post("/api/reusable-blocks", status_code=201)
    def create_reusable_block(body: ReusableBlockPayload,
                              x_workspace_id: str | None = Header(default=None)):
        try:
            return app.state.store.create_reusable_block(
                normalize_workspace(x_workspace_id), body.name, body.category, body.body,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/api/reusable-blocks/{block_id}")
    def edit_reusable_block(block_id: str, body: ReusableBlockPayload,
                            x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        try:
            return app.state.store.update_reusable_block(
                workspace, block_id, body.name, body.category, body.body,
            )
        except ValueError as exc:
            if str(exc) == "找不到该常用片段":
                raise HTTPException(404, "找不到该工作区的常用片段") from exc
            raise HTTPException(422, str(exc)) from exc

    @app.delete("/api/reusable-blocks/{block_id}", status_code=204)
    def remove_reusable_block(block_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        if not app.state.store.delete_reusable_block(workspace, block_id):
            raise HTTPException(404, "找不到该工作区的常用片段")
        return Response(status_code=204)

    @app.get("/api/brand-kits")
    def list_brand_kits(x_workspace_id: str | None = Header(default=None)):
        return app.state.store.brand_kits(normalize_workspace(x_workspace_id))

    @app.post("/api/brand-kits", status_code=201)
    def create_brand_kit(body: dict[str, object], x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        brand_kit = normalized_brand_kit(body)
        kit_id = str(uuid4())
        result = {"id": kit_id, **brand_kit}
        app.state.store.save_brand_kit(kit_id, workspace, result)
        return result

    @app.post("/api/brand-kits/preview", response_class=HTMLResponse)
    def preview_unsaved_brand_kit(body: dict[str, object]):
        brand_kit = normalized_brand_kit(body)
        return HTMLResponse(preview_brand_kit_html(brand_kit), headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/brand-kits/{brand_kit_id}/preview", response_class=HTMLResponse)
    def preview_saved_brand_kit(brand_kit_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        brand_kit = owned_brand_kit(brand_kit_id, workspace)
        return HTMLResponse(preview_brand_kit_html(brand_kit), headers={"X-Content-Type-Options": "nosniff"})

    @app.get("/api/brand-kits/{brand_kit_id}")
    def get_brand_kit(brand_kit_id: str, x_workspace_id: str | None = Header(default=None)):
        return owned_brand_kit(brand_kit_id, normalize_workspace(x_workspace_id))

    @app.put("/api/brand-kits/{brand_kit_id}")
    def edit_brand_kit(brand_kit_id: str, body: dict[str, object],
                       x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        owned_brand_kit(brand_kit_id, workspace)
        updated = {"id": brand_kit_id, **normalized_brand_kit(body)}
        app.state.store.update_brand_kit(brand_kit_id, workspace, updated)
        return updated

    @app.delete("/api/brand-kits/{brand_kit_id}", status_code=204)
    def remove_brand_kit(brand_kit_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        if not app.state.store.delete_brand_kit(brand_kit_id, workspace):
            raise HTTPException(404, "找不到该工作区的团队样式")
        return Response(status_code=204)

    @app.post("/api/jobs", status_code=202)
    async def create_job(request: engine.ReportRequest, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        check_capacity(workspace, 1, request.mode)
        job_id = str(uuid4())
        brand_kit = None
        if request.brand_kit_id:
            brand_kit = {"id": request.brand_kit_id, **owned_brand_kit(request.brand_kit_id, workspace)}
        app.state.store.create(job_id, workspace, request.title, request.mode,
                               [engine.metadata(s) for s in request.sources], request.template,
                               brand_kit=brand_kit, original_sources=request.sources)
        enqueue(job_id, request, workspace)
        return {"id": job_id}

    @app.post('/api/batches', status_code=202)
    async def create_batch(request: engine.BatchRequest, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        check_capacity(workspace, len(request.templates), request.mode)
        batch_id = str(uuid4())
        jobs = [(str(uuid4()), engine.ReportRequest(**{**request.model_dump(exclude={'templates', 'dependencies'}),
                 'template': template, 'title': request.title[:108] + ' · ' + engine.TEMPLATES[template]['name']}))
                for template in request.templates]
        brand_kit = None
        if request.brand_kit_id:
            brand_kit = {"id": request.brand_kit_id, **owned_brand_kit(request.brand_kit_id, workspace)}
        app.state.store.create_batch(batch_id, workspace, request.title, jobs, brand_kit)
        nodes = {value.template: (job_id, asyncio.Event()) for job_id, value in jobs}
        for job_id, value in jobs:
            prerequisites = [nodes[parent] for parent in request.dependencies.get(value.template, [])]
            enqueue(job_id, value, workspace, prerequisites, nodes[value.template][1])
        app.state.store.attach_dependencies(workspace, [(job_id, [parent for parent, _ in
            [nodes[t] for t in request.dependencies.get(value.template, [])]]) for job_id, value in jobs])
        return {'id': batch_id, 'job_ids': [job_id for job_id, _ in jobs]}

    @app.post("/api/jobs/{job_id}/brand-kit")
    def apply_report_brand_kit(job_id: str, body: dict[str, str],
                               x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        owned(job_id, workspace)
        brand_kit_id = body.get("brand_kit_id")
        if not brand_kit_id:
            raise HTTPException(422, "请选择团队样式")
        brand_kit = owned_brand_kit(brand_kit_id, workspace)
        snapshot = {"id": brand_kit_id, **brand_kit}
        if not app.state.store.update_job_brand_kit(job_id, workspace, snapshot):
            raise HTTPException(404, "找不到该工作区的报告")
        return owned(job_id, workspace)

    @app.put("/api/jobs/{job_id}/brand-kit")
    def edit_report_brand_kit(job_id: str, body: dict[str, object],
                              x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        current = owned(job_id, workspace)
        snapshot = normalized_brand_kit(body)
        current_kit_id = (current.get("brand_kit") or {}).get("id")
        if current_kit_id:
            snapshot = {"id": current_kit_id, **snapshot}
        if not app.state.store.update_job_brand_kit(job_id, workspace, snapshot):
            raise HTTPException(404, "找不到该工作区的报告")
        return owned(job_id, workspace)

    @app.get('/api/batches')
    def batches(x_workspace_id: str | None = Header(default=None)):
        return app.state.store.batches(normalize_workspace(x_workspace_id))

    @app.get('/api/batches/{batch_id}')
    def batch(batch_id: str, x_workspace_id: str | None = Header(default=None)):
        result = owned_batch(batch_id, normalize_workspace(x_workspace_id))
        for job in result['jobs']:
            for key in ('markdown', 'evidence', 'faithfulness'):
                job.pop(key, None)
        return result

    @app.get('/api/batches/{batch_id}/export/zip')
    def batch_zip(batch_id: str, x_workspace_id: str | None = Header(default=None)):
        result = owned_batch(batch_id, normalize_workspace(x_workspace_id))
        if not result['terminal']:
            raise HTTPException(409, '请等待批次全部结束后导出，或取消未完成任务')
        if not result['completed']:
            raise HTTPException(409, '批次没有已完成报告可导出')
        buffer = io.BytesIO()
        manifest = {'batch_id': batch_id, 'title': result['title'], 'jobs': []}
        with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
            for job in result['jobs']:
                # Entry names use server UUIDs only, never titles or uploaded filenames.
                prefix = str(UUID(job['id']))
                files = []
                if job['status'] == 'completed':
                    checklist_markdown = section_checklists_markdown(job.get('section_checklists', []))
                    markdown = "\n\n".join(part for part in (
                        job['markdown'], chart_blocks_markdown(job.get('chart_blocks', [])),
                        checklist_markdown,
                    ) if part)
                    markdown = strip_report_table_ids(markdown)
                    markdown, footnotes = prepare_source_footnotes(
                        markdown, job.get('sources', [])
                    )
                    cover, footer = brand_kit_markdown(job.get('brand_kit'), job['title'])
                    source_notes = source_footnotes_markdown(footnotes) if footnotes else ""
                    markdown = "\n\n".join(
                        part for part in (cover, markdown, source_notes, footer) if part
                    )
                    for suffix, content in [('md', markdown), ('html', export_html(
                        job['markdown'], job['title'], job['evidence'],
                        job.get('chart_blocks', []), checklist_markdown,
                        job.get('brand_kit'), sources=job.get('sources', []),
                    ))]:
                        filename = prefix + '.' + suffix
                        archive.writestr(filename, content)
                        files.append(filename)
                manifest['jobs'].append({'id': job['id'], 'title': job['title'], 'template': job['template'], 'status': job['status'], 'files': files})
            archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        return Response(buffer.getvalue(), media_type='application/zip', headers={'Content-Disposition': f'attachment; filename="batch-{batch_id[:8]}.zip"', 'X-Content-Type-Options': 'nosniff'})

    @app.get('/api/compare')
    def compare(left: str, right: str, x_workspace_id: str | None = Header(default=None)):
        return report_comparison(left, right, normalize_workspace(x_workspace_id))

    @app.post('/api/compare/export')
    def export_comparison(body: ReportCompareRequest, x_workspace_id: str | None = Header(default=None)):
        result = report_comparison(body.left, body.right, normalize_workspace(x_workspace_id))
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        fields = ('source', 'table', 'column', 'metric', 'left', 'right', 'delta')
        numeric_cell = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z')

        def safe_cell(value):
            text = '' if value is None else str(value)
            content = text.lstrip()
            whitespace = text[:len(text) - len(content)]
            if any(character in whitespace for character in '\t\r\n') or (
                content.startswith(('=', '+', '-', '@')) and not numeric_cell.fullmatch(content.rstrip())
            ):
                return "'" + text
            return text

        def write_row(values):
            writer.writerow([safe_cell(value) for value in values])

        metadata = [result[side][key] for side in ('left', 'right') for key in ('id', 'title')]
        write_row(('record_type', 'left_report_id', 'left_report_title', 'right_report_id',
                   'right_report_title', 'status', 'count', *fields))
        for status in ('added', 'removed', 'changed', 'unchanged'):
            rows = result['field_summary'][status]
            write_row(('summary', *metadata, status, len(rows), *('' for _ in fields)))
        for status in ('added', 'removed', 'changed', 'unchanged'):
            for row in result['field_summary'][status]:
                write_row(('field', *metadata, status, '', *(row.get(field) for field in fields)))
        filename = f'report-comparison-{quote(body.left[:8], safe="")}-{quote(body.right[:8], safe="")}.csv'
        return Response(stream.getvalue(), media_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="{filename}"',
                                 'X-Content-Type-Options': 'nosniff'})

    def edition_comparison(body: EditionCompareRequest, workspace: str, request: Request):
        if body.previous_id == body.current_id:
            raise HTTPException(422, '请选择两份不同的报告版本')
        previous = owned(body.previous_id, workspace)
        current = owned(body.current_id, workspace)
        if previous['status'] != 'completed' or current['status'] != 'completed':
            raise HTTPException(409, '只能比较已完成的报告版本')
        from report_workbench_agent.edition_compare import compare_reports as compare_editions

        def comparison_report(job):
            url = str(request.url_for('preview', job_id=job['id']).include_query_params(workspace=workspace))
            return {'id': job['id'], 'title': job['title'], 'markdown': job['markdown'], 'url': url}

        try:
            previous_report = comparison_report(previous)
            current_report = comparison_report(current)
            result = compare_editions(
                previous_report, current_report, body.section_matches or None, body.changes_only
            )
            result.setdefault('previous_report', {key: previous_report[key] for key in ('id', 'title', 'url')})
            result.setdefault('current_report', {key: current_report[key] for key in ('id', 'title', 'url')})
            result['changes_only'] = body.changes_only
            return result
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post('/api/edition-compare')
    def compare_editions(body: EditionCompareRequest, request: Request,
                         x_workspace_id: str | None = Header(default=None)):
        return edition_comparison(body, normalize_workspace(x_workspace_id), request)

    @app.post('/api/edition-compare/export')
    def export_edition_comparison(body: EditionCompareRequest, request: Request,
                                  x_workspace_id: str | None = Header(default=None)):
        from report_workbench_agent.edition_compare import export_html as export_edition_html

        result = edition_comparison(body, normalize_workspace(x_workspace_id), request)
        content = export_edition_html(result)
        filename = f'edition-comparison-{body.previous_id[:8]}-{body.current_id[:8]}.html'
        return Response(content, media_type='text/html; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="{filename}"',
                                 'X-Content-Type-Options': 'nosniff'})

    @app.get("/api/jobs")
    def history(x_workspace_id: str | None = Header(default=None)):
        return app.state.store.history(normalize_workspace(x_workspace_id))

    @app.get("/api/report-templates")
    def list_report_templates(x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        return built_in_report_templates() + app.state.store.report_templates(workspace)

    @app.post("/api/report-templates", status_code=201)
    def save_report_template(body: SaveReportTemplate, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        source = owned(body.report_id, workspace)
        if source["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以保存为模板")
        source_markdown = body.markdown if body.markdown is not None else source["markdown"]
        try:
            sections = capture_sections(source_markdown, body.sections)
            template = create_template(body.name, sections, body.fields)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        section_text = "\n".join(section["markdown"] for section in sections)
        for field in template["fields"]:
            marker = "{{field:" + field["name"] + "}}"
            if marker not in section_text:
                raise HTTPException(422, f"字段 {field['label']} 尚未插入所选章节")
        template.update({"id": str(uuid4()), "built_in": False})
        app.state.store.save_report_template(template["id"], workspace, template)
        return template

    @app.post("/api/report-templates/import", status_code=201)
    def import_report_template(body: ImportReportTemplate,
                               x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        try:
            template = import_template(json.dumps(body.template, ensure_ascii=False))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        template.update({"id": str(uuid4()), "built_in": False})
        app.state.store.save_report_template(template["id"], workspace, template)
        return template

    @app.get("/api/report-templates/{template_id}/export")
    def export_report_template(template_id: str, x_workspace_id: str | None = Header(default=None)):
        template = report_template(template_id, normalize_workspace(x_workspace_id))
        content = export_template(template)
        return Response(content, media_type="application/json; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="report-template.json"',
                                 "X-Content-Type-Options": "nosniff"})

    @app.get("/api/report-templates/{template_id}")
    def get_report_template(template_id: str, x_workspace_id: str | None = Header(default=None)):
        return report_template(template_id, normalize_workspace(x_workspace_id))

    @app.put("/api/report-templates/{template_id}")
    def update_report_template(template_id: str, body: ReportTemplateUpdate,
                               x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        current = report_template(template_id, workspace)
        if current.get("built_in"):
            raise HTTPException(409, "内置模板不能直接修改")
        try:
            updated = validate_template(body.model_dump())
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        updated.update({"id": template_id, "built_in": False})
        if not app.state.store.update_report_template(template_id, workspace, updated):
            raise HTTPException(404, "找不到该工作区的报告模板")
        return updated

    @app.post("/api/report-templates/{template_id}/preview")
    def preview_report_template(template_id: str, body: TemplateValues,
                               x_workspace_id: str | None = Header(default=None)):
        template = report_template(template_id, normalize_workspace(x_workspace_id))
        try:
            return render_template(template, body.values)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/report-templates/{template_id}/reports", status_code=201)
    def create_report_from_template(template_id: str, body: NewTemplateReport,
                                    x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        template = report_template(template_id, workspace)
        if not body.title.strip():
            raise HTTPException(422, "请填写报告标题")
        try:
            rendered = render_template(template, body.values)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if rendered["missing"]:
            missing = ", ".join(field["label"] for field in rendered["missing"])
            raise HTTPException(422, f"请填写必填字段：{missing}")
        report_id = str(uuid4())
        app.state.store.create_template_report(report_id, workspace, body.title.strip(),
                                               rendered["markdown"], template_id)
        return {"id": report_id}

    @app.get("/api/jobs/{job_id}/template-sections")
    def get_template_sections(job_id: str, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以保存为模板")
        try:
            return capture_sections(job["markdown"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.patch("/api/jobs/{job_id}")
    def edit_saved_report(job_id: str, body: EditSavedReport,
                          x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以编辑")
        if not body.title.strip() or not body.markdown.strip():
            raise HTTPException(422, "报告标题和 Markdown 内容不能为空")
        try:
            chart_blocks = [validate_chart_block(block) for block in body.chart_blocks]
            for block in chart_blocks:
                block.setdefault("id", str(uuid4()))
            if any(block.get("source_table_id") for block in chart_blocks):
                markdown = ensure_report_table_ids(body.markdown)
            else:
                markdown = strip_report_table_ids(body.markdown)
            chart_blocks = refresh_chart_blocks(markdown, chart_blocks)
        except (TypeError, ValueError, KeyError) as exc:
            raise HTTPException(422, f"图表数据无效：{exc}") from exc
        block_ids = [block["id"] for block in chart_blocks]
        if len(block_ids) != len(set(block_ids)):
            raise HTTPException(422, "图表标识不能重复")
        section_checklists = None
        if body.section_checklists is not None:
            section_checklists = normalize_section_checklists(
                [group.model_dump() for group in body.section_checklists]
            )
        if not app.state.store.update_completed_report(job_id, workspace, body.title.strip(), markdown,
                                                       chart_blocks, body.version_name, section_checklists):
            raise HTTPException(409, "报告状态已变化，请重新打开后再保存")
        return owned(job_id, workspace)

    @app.post("/api/jobs/{job_id}/chapter-reorder")
    def reorder_report_chapters(job_id: str, body: ChapterReorderRequest,
                                x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以调整章节")
        operations = [operation.model_dump(exclude_none=True) for operation in body.operations]
        if any(operation["type"] == "move" and not operation.get("target_anchor")
               for operation in operations):
            raise HTTPException(422, "拖动章节时必须指定目标章节")
        try:
            markdown = apply_chapter_operations(body.markdown, operations)
            sections = chapter_outline(markdown)
            structure = preview_structure(job["markdown"], markdown)
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"markdown": markdown, "sections": sections, "structure": structure}

    def completed_report(job_id: str, workspace: str):
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以添加审阅意见")
        return job

    def review_comment(job_id: str, workspace: str, comment_id: str):
        try:
            return app.state.review_comments.get(job_id, workspace, comment_id)
        except ReviewCommentNotFound as exc:
            raise HTTPException(404, "找不到该审阅意见") from exc

    @app.get("/api/jobs/{job_id}/review-comments")
    def list_review_comments(
        job_id: str, status: Literal["all", "open"] = Query(default="all"),
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        completed_report(job_id, workspace)
        comments = app.state.review_comments.list(job_id, workspace, unresolved_only=status == "open")
        return {"comments": comments, "progress": app.state.review_comments.summary(job_id, workspace)}

    @app.post("/api/jobs/{job_id}/review-comments", status_code=201)
    def add_review_comment(
        job_id: str, body: NewReviewComment, x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        completed_report(job_id, workspace)
        try:
            comment = app.state.review_comments.create(
                job_id, workspace, body.anchor_type, body.anchor_id.strip(), body.anchor_label.strip(),
                body.body.strip(), body.author.strip(),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {**comment, "progress": app.state.review_comments.summary(job_id, workspace)}

    @app.patch("/api/jobs/{job_id}/review-comments/{comment_id}")
    def update_review_comment(
        job_id: str, comment_id: str, body: ReviewCommentUpdate,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        completed_report(job_id, workspace)
        comment = review_comment(job_id, workspace, comment_id)
        fields = body.model_fields_set
        if not fields:
            raise HTTPException(422, "请提供需要更新的内容")
        if ("body" in fields and body.body is None) or ("status" in fields and body.status is None):
            raise HTTPException(422, "更新内容不能为空")
        try:
            if "body" in fields:
                app.state.review_comments.edit(job_id, workspace, comment_id, body.body.strip())
            if "status" in fields:
                app.state.review_comments.set_resolved(job_id, workspace, comment_id, body.status == "resolved")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        updated = review_comment(job_id, workspace, comment_id)
        return {**updated, "progress": app.state.review_comments.summary(job_id, workspace)}

    @app.post("/api/jobs/{job_id}/review-comments/{comment_id}/replies", status_code=201)
    def add_review_reply(
        job_id: str, comment_id: str, body: NewReviewReply,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        completed_report(job_id, workspace)
        review_comment(job_id, workspace, comment_id)
        try:
            updated = app.state.review_comments.reply(
                job_id, workspace, comment_id, body.body.strip(), body.author.strip(),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {**updated, "progress": app.state.review_comments.summary(job_id, workspace)}

    @app.patch("/api/jobs/{job_id}/review-comments/{comment_id}/replies/{reply_id}")
    def update_review_reply(
        job_id: str, comment_id: str, reply_id: str, body: ReviewReplyUpdate,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        completed_report(job_id, workspace)
        review_comment(job_id, workspace, comment_id)
        try:
            updated = app.state.review_comments.edit_reply(
                job_id, workspace, comment_id, reply_id, body.body.strip(),
            )
        except ReviewCommentNotFound as exc:
            raise HTTPException(404, "找不到该回复") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {**updated, "progress": app.state.review_comments.summary(job_id, workspace)}

    @app.get("/api/jobs/{job_id}/review-share")
    def get_review_share(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        completed_report(job_id, workspace)
        active = app.state.review_sharing.active(job_id, workspace)
        return {"share": {"active": True} if active else None}

    @app.post("/api/jobs/{job_id}/review-share", status_code=201)
    def create_review_share(
        job_id: str, request: Request, x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        completed_report(job_id, workspace)
        try:
            token = app.state.review_sharing.create(job_id, workspace)
        except ReviewShareNotFound as exc:
            raise HTTPException(404, "找不到可分享的已完成报告") from exc
        return {"token": token, "url": f"{str(request.base_url).rstrip('/')}/review/{token}"}

    @app.delete("/api/jobs/{job_id}/review-share")
    def revoke_review_share(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        completed_report(job_id, workspace)
        return {"revoked": app.state.review_sharing.revoke(job_id, workspace)}

    def shared_report(token: str):
        try:
            report_id, workspace = app.state.review_sharing.resolve(token)
        except ReviewShareNotFound as exc:
            raise HTTPException(404, "审阅链接无效或已撤销") from exc
        job = app.state.store.get(report_id, workspace)
        if job is None or job["status"] != "completed":
            raise HTTPException(404, "审阅链接无效或已撤销")
        return report_id, workspace, job

    @app.get("/api/review-shares/{token}")
    def get_shared_report(token: str):
        report_id, workspace, job = shared_report(token)
        resources = app.state.store.report_resources(report_id, workspace)
        markdown = inline_report_resources(job["markdown"], report_id, workspace, resources)
        checklist_markdown = section_checklists_markdown(job.get("section_checklists", []))
        rendered = export_html(
            markdown, job["title"], job.get("evidence", []), job.get("chart_blocks", []),
            checklist_markdown, job.get("brand_kit"), sources=job.get("sources", []),
        )
        report = {
            "title": job["title"],
            "html": rendered,
            "markdown": job["markdown"],
            "chart_blocks": job.get("chart_blocks", []),
            "section_checklists": job.get("section_checklists", []),
        }
        comments = app.state.review_comments.list(report_id, workspace)
        return {"report": report, "comments": comments}

    @app.post("/api/review-shares/{token}/comments", status_code=201)
    def add_shared_review_comment(token: str, body: NewReviewComment):
        report_id, workspace, _ = shared_report(token)
        try:
            return app.state.review_comments.create(
                report_id, workspace, body.anchor_type, body.anchor_id.strip(),
                body.anchor_label.strip(), body.body.strip(), body.author.strip(),
            )
        except ReviewCommentNotFound as exc:
            raise HTTPException(404, "报告或章节不存在") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/review/{token}")
    def shared_review_page(token: str):
        shared_report(token)
        return FileResponse(STATIC / "review.html")

    @app.get("/api/jobs/{job_id}/versions")
    def report_versions(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job['status'] != 'completed':
            raise HTTPException(409, '只有已完成的报告可以查看保存版本')
        return {'versions': app.state.store.report_versions(job_id, workspace)}

    def version_pair(job_id: str, workspace: str, left_id: str, right_id: str):
        job = owned(job_id, workspace)
        if job['status'] != 'completed':
            raise HTTPException(409, '只有已完成的报告可以比较保存版本')
        left = app.state.store.report_version(job_id, workspace, left_id)
        right = app.state.store.report_version(job_id, workspace, right_id)
        if left is None or right is None:
            raise HTTPException(404, '找不到所选保存版本')
        return left, right

    def version_comparison(left: dict, right: dict, changes_only: bool):
        return {
            'left': {key: left[key] for key in ('id', 'name', 'saved_at')},
            'right': {key: right[key] for key in ('id', 'name', 'saved_at')},
            'sections': compare_sections(left['markdown'], right['markdown'], changes_only),
        }

    @app.get('/api/jobs/{job_id}/compare')
    def compare_saved_report_versions(
        job_id: str, left: str = Query(...), right: str = Query(...),
        changes_only: bool = Query(default=False),
        x_workspace_id: str | None = Header(default=None),
    ):
        versions = version_pair(job_id, normalize_workspace(x_workspace_id), left, right)
        return version_comparison(*versions, changes_only)

    @app.get('/api/jobs/{job_id}/versions/compare-section')
    def compare_saved_report_section_versions(
        job_id: str, left: str = Query(...), right: str = Query(...),
        section: str = Query(..., min_length=1, max_length=500),
        occurrence: int = Query(default=1, ge=1),
        changes_only: bool = Query(default=False),
        x_workspace_id: str | None = Header(default=None),
    ):
        versions = version_pair(job_id, normalize_workspace(x_workspace_id), left, right)
        section_result = compare_section_versions(
            versions[0]['markdown'], versions[1]['markdown'], section.strip(),
            occurrence=occurrence, changes_only=changes_only,
        )
        if section_result is None:
            raise HTTPException(404, '所选章节在保存版本中没有对应内容')
        return {
            'left': {key: versions[0][key] for key in ('id', 'name', 'saved_at')},
            'right': {key: versions[1][key] for key in ('id', 'name', 'saved_at')},
            'sections': [section_result],
        }

    @app.get('/api/jobs/{job_id}/versions/export.html')
    def export_saved_report_version_comparison(
        job_id: str, left: str = Query(...), right: str = Query(...),
        changes_only: bool = Query(default=False),
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        versions = version_pair(job_id, workspace, left, right)
        comparison = version_comparison(*versions, changes_only)
        image_data = [{
            f'/api/jobs/{job_id}/resources/{resource["id"]}?workspace={workspace}':
                f'data:{resource["media_type"]};base64,{base64.b64encode(resource["content"]).decode("ascii")}'
            for resource in version['resources']
        } for version in versions]
        sections = []
        for section in comparison['sections']:
            changes = []
            for change in section['changes']:
                before = html.escape(change['before']).replace('\n', '<br>')
                after = html.escape(change['after']).replace('\n', '<br>')
                if change['type'] == 'image':
                    before_source = change.get('before_url', '')
                    after_source = change.get('after_url', '')
                    before_url = image_data[0].get(before_source, before_source if before_source.startswith('data:image/') else '')
                    after_url = image_data[1].get(after_source, after_source if after_source.startswith('data:image/') else '')
                    before = f'<img alt="{html.escape(change.get("before_alt", ""), quote=True)}" src="{html.escape(before_url, quote=True)}">' if before_url else ''
                    after = f'<img alt="{html.escape(change.get("after_alt", ""), quote=True)}" src="{html.escape(after_url, quote=True)}">' if after_url else ''
                elif change['type'] == 'text':
                    before_parts, after_parts = [], []
                    for segment in change['segments']:
                        text = html.escape(segment['text']).replace('\n', '<br>')
                        if segment['kind'] in {'same', 'removed'}:
                            before_parts.append(f'<del>{text}</del>' if segment['kind'] == 'removed' else text)
                        if segment['kind'] in {'same', 'added'}:
                            after_parts.append(f'<ins>{text}</ins>' if segment['kind'] == 'added' else text)
                    before, after = ''.join(before_parts), ''.join(after_parts)
                elif change['type'] == 'table':
                    before = comparison_table_html(change['rows_before'], change['cell_changes'])
                    after = comparison_table_html(change['rows_after'], change['cell_changes'])
                kind = {'text': '文字', 'table': '表格', 'image': '图片'}[change['type']]
                changes.append(f'<article class="change {change["status"]}"><h4>{kind} · {change["status"]}</h4><div class="sides"><div><b>旧版</b>{before or "<p>—</p>"}</div><div><b>新版</b>{after or "<p>—</p>"}</div></div></article>')
            sections.append(f'<section><h2>{html.escape(section["title"])}</h2>{"".join(changes) if changes else "<p>本章节没有变化。</p>"}</section>')
        title = f'{comparison["left"]["name"]} 与 {comparison["right"]["name"]} 的报告改动清单'
        metadata = ''.join(
            f'<p>{label}：{html.escape(comparison[key]["name"])} · 保存时间 {html.escape(comparison[key]["saved_at"])}</p>'
            for key, label in (('left', '旧版本'), ('right', '新版本'))
        )
        document = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"><title>{html.escape(title)}</title><style>body{{font:15px/1.65 system-ui,sans-serif;max-width:1000px;margin:36px auto;padding:0 24px;color:#203b41}}h1{{font-size:26px}}section{{border-top:1px solid #dce6e1;padding:12px 0}}.change{{padding:12px;margin:12px 0;background:#f7faf8;border-radius:8px}}.sides{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}.sides>div{{min-width:0;overflow-wrap:anywhere}}table{{border-collapse:collapse;width:100%;margin:8px 0;font-size:13px}}th,td{{border:1px solid #cbd8d2;padding:6px;text-align:left}}th{{background:#eef5f1}}.changed-cell{{background:#fff0c9}}del{{background:#ffe5de;color:#8a321e}}ins{{background:#dff4e6;color:#145c37;text-decoration:none}}img{{display:block;max-width:100%;max-height:320px;object-fit:contain}}@media(max-width:640px){{.sides{{grid-template-columns:1fr}}}}@media print{{body{{margin:0;max-width:none}}}}</style><main><h1>{html.escape(title)}</h1>{metadata}{''.join(sections)}</main></html>'''
        headers = {'Content-Disposition': f'attachment; filename="report-changes-{job_id[:8]}.html"',
                   'X-Content-Type-Options': 'nosniff'}
        return HTMLResponse(document, headers=headers)

    @app.get('/api/jobs/{job_id}/versions/export.md')
    def export_saved_report_version_summary(
        job_id: str, left: str = Query(...), right: str = Query(...),
        changes_only: bool = Query(default=True),
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        versions = version_pair(job_id, workspace, left, right)
        comparison = version_comparison(*versions, changes_only)
        summary = export_markdown_summary(
            comparison['left'], comparison['right'], comparison['sections'],
        )
        headers = {
            'Content-Disposition': f'attachment; filename="report-change-summary-{job_id[:8]}.md"',
            'X-Content-Type-Options': 'nosniff',
        }
        return Response(summary, media_type='text/markdown', headers=headers)

    @app.get('/api/jobs/{job_id}/versions/{version_id}/export.docx')
    def export_saved_report_version_docx(
        job_id: str, version_id: str,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job['status'] != 'completed':
            raise HTTPException(409, '只有已完成的报告可以导出保存版本')
        version = app.state.store.report_version(job_id, workspace, version_id)
        if version is None:
            raise HTTPException(404, '找不到所选保存版本')
        version_name = re.sub(
            r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", " ".join(version['name'].split()),
        )
        version_metadata = "\n\n".join((
            '**保存版本信息**',
            f"- 名称：{version_name}",
            f"- 保存时间：{version['saved_at']}",
            f"- 版本编号：`{version['id']}`",
        ))
        executive_summary = app.state.store.latest_executive_summary(job_id, workspace)
        report_markdown, _ = unpack_report_table_ids(version['markdown'])
        checklist_markdown = section_checklists_markdown(version.get('section_checklists', []))
        markdown = '\n\n'.join(part for part in (
            version_metadata,
            executive_summary['markdown'] if executive_summary else '',
            report_markdown, chart_blocks_markdown(version.get('chart_blocks', [])),
            checklist_markdown,
        ) if part)
        markdown = inline_report_resources(markdown, job_id, workspace, version['resources'])
        content = export_docx(markdown, version['title'])
        headers = {
            'Content-Disposition': f'attachment; filename="report-version-{job_id[:8]}-{version_id}.docx"',
            'X-Report-Version-Id': version['id'],
            'X-Report-Version-Saved-At': version['saved_at'],
            'X-Content-Type-Options': 'nosniff',
        }
        return Response(
            content,
            media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            headers=headers,
        )

    @app.get('/api/jobs/{job_id}/versions/{version_id}')
    def get_saved_report_version(
        job_id: str, version_id: str,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job['status'] != 'completed':
            raise HTTPException(409, '只有已完成的报告可以读取保存版本')
        version = app.state.store.report_version(job_id, workspace, version_id)
        if version is None:
            raise HTTPException(404, '找不到所选保存版本')
        resources = [
            {
                'id': resource['id'],
                'filename': resource['filename'],
                'media_type': resource['media_type'],
                'url': f'/api/jobs/{job_id}/resources/{resource["id"]}?workspace={workspace}',
            }
            for resource in version['resources']
        ]
        return {
            key: version[key]
            for key in ('id', 'name', 'saved_at', 'title', 'markdown', 'chart_blocks', 'section_checklists')
        } | {'resources': resources}

    @app.post('/api/jobs/{job_id}/versions/{version_id}/restore')
    def restore_saved_report_version(
        job_id: str, version_id: str,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job['status'] != 'completed':
            raise HTTPException(409, '只有已完成的报告可以恢复保存版本')
        restored = app.state.store.restore_completed_report_version(job_id, workspace, version_id)
        if restored is None:
            raise HTTPException(404, '找不到所选保存版本')
        if restored is False:
            raise HTTPException(409, '报告状态已变化，请重新打开后再恢复')
        return restored

    @app.get("/api/email-digest/reports")
    def email_digest_reports(x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        jobs = [
            {"id": job["id"], "report_type": "job", "title": job["title"], "created_at": job["created_at"]}
            for job in app.state.store.history(workspace)
            if job["status"] == "completed"
        ]
        briefs = [
            {"id": brief["id"], "report_type": "weekly_brief", "title": brief["title"], "created_at": brief["created_at"]}
            for brief in app.state.store.weekly_briefs(workspace)
        ]
        reports = sorted(jobs + briefs, key=lambda report: report["created_at"], reverse=True)
        return {"reports": reports, "smtp_enabled": bool(os.getenv("REPORT_SMTP_HOST", "").strip())}

    @app.post("/api/email-digest/preview")
    def email_digest_preview(
        payload: EmailDigestRequest,
        request: Request,
        x_workspace_id: str | None = Header(default=None),
    ):
        rendered = render_email_digest(payload, normalize_workspace(x_workspace_id), request)
        return {
            "subject": rendered["subject"],
            "html": rendered["html"],
            "text": rendered["text"],
            "sections": rendered["sections"],
            "theme": rendered["theme"],
            "scheduled_at": rendered["scheduled_at"],
        }

    @app.post("/api/email-digest/eml")
    def email_digest_eml(
        payload: EmailDigestRequest,
        request: Request,
        x_workspace_id: str | None = Header(default=None),
    ):
        rendered = render_email_digest(payload, normalize_workspace(x_workspace_id), request)
        return Response(
            rendered["eml"],
            media_type="message/rfc822",
            headers={"Content-Disposition": 'attachment; filename="report-digest.eml"', "X-Content-Type-Options": "nosniff"},
        )

    @app.post("/api/email-digest/send")
    def email_digest_send(
        payload: EmailDigestRequest,
        request: Request,
        x_workspace_id: str | None = Header(default=None),
    ):
        host = os.getenv("REPORT_SMTP_HOST", "").strip()
        if not host:
            raise HTTPException(503, "SMTP 尚未配置")
        try:
            port = int(os.getenv("REPORT_SMTP_PORT", "587"))
        except ValueError as exc:
            raise HTTPException(503, "REPORT_SMTP_PORT 必须是有效端口") from exc
        if not 1 <= port <= 65535:
            raise HTTPException(503, "REPORT_SMTP_PORT 必须在 1 到 65535 之间")
        rendered = render_email_digest(payload, normalize_workspace(x_workspace_id), request)
        message = message_from_bytes(rendered["eml"], policy=email_policy)
        recipients = [address for _, address in getaddresses(message.get_all("to", [])) if address]
        if not recipients:
            raise HTTPException(422, "请至少添加一位收件人")
        starttls = os.getenv("REPORT_SMTP_STARTTLS", "true").strip().lower() not in {"0", "false", "no"}
        username = os.getenv("REPORT_SMTP_USERNAME", "")
        password = os.getenv("REPORT_SMTP_PASSWORD", "")
        try:
            with smtplib.SMTP(host, port, timeout=10) as server:
                if starttls:
                    server.starttls(context=ssl.create_default_context())
                if username:
                    server.login(username, password)
                refused = server.send_message(message, to_addrs=recipients)
        except (OSError, smtplib.SMTPException) as exc:
            raise HTTPException(502, "SMTP delivery failed") from exc
        if refused:
            raise HTTPException(502, "SMTP 拒绝了一位或多位收件人")
        return {"status": "sent", "recipient_count": len(recipients)}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, x_workspace_id: str | None = Header(default=None)):
        return owned(job_id, normalize_workspace(x_workspace_id))

    @app.get("/api/jobs/{job_id}/source-index")
    def report_source_index(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以生成来源清单")
        source_index = build_source_index(job_id, job["title"], job["markdown"], job.get("sources", []))
        content_availability = {}
        for section in source_index["sections"]:
            entries = [section["sources"]]
            entries.extend(paragraph["sources"] for paragraph in section["paragraphs"])
            for sources in entries:
                for source in sources:
                    index = source["source_index"]
                    if index not in content_availability:
                        content_availability[index] = (
                            app.state.store.report_source_content(job_id, workspace, index) is not None
                        )
                    if content_availability[index]:
                        source["content_url"] = (
                            f"/api/jobs/{quote(job_id, safe='')}/sources/{index}/content"
                            f"?workspace={quote(workspace, safe='')}"
                        )
        return source_index

    @app.get("/api/jobs/{job_id}/sources/{source_index}/content")
    def report_source_content(job_id: str, source_index: int, workspace: str):
        workspace_id = normalize_workspace(workspace)
        job = owned(job_id, workspace_id)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以读取来源原文")
        source = app.state.store.report_source_content(job_id, workspace_id, source_index)
        if source is None:
            raise HTTPException(404, "找不到已保存的来源原文")
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        }
        if source["kind"] == "sqlite":
            headers["Content-Disposition"] = f'attachment; filename="source-{source_index}.sqlite"'
            return Response(source["content"], media_type="application/octet-stream", headers=headers)
        return Response(source["content"], media_type="text/plain; charset=utf-8", headers=headers)

    @app.get("/api/jobs/{job_id}/source-index.md")
    def export_report_source_index(job_id: str, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以导出来源清单")
        source_index = build_source_index(job_id, job["title"], job["markdown"], job.get("sources", []))
        filename = f"报告来源清单-{job_id[:8]}.md"
        filename_encoded = quote(filename)
        headers = {
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{filename_encoded}; "
                f'filename="report-source-index-{job_id[:8]}.md"'
            ),
            "X-Content-Type-Options": "nosniff",
        }
        return Response(
            render_source_index_markdown(source_index),
            media_type="text/markdown; charset=utf-8",
            headers=headers,
        )

    @app.get("/api/jobs/{job_id}/executive-summary")
    def executive_summary_context(job_id: str, x_workspace_id: str | None = Header(default=None)):
        from report_workbench_agent.executive_summary import extract_sections

        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以生成执行摘要")
        return {
            "report_id": job_id,
            "title": job["title"],
            "sections": extract_sections(job["markdown"]),
            "latest": app.state.store.latest_executive_summary(job_id, workspace),
        }

    @app.post("/api/jobs/{job_id}/executive-summary/generate")
    def generate_executive_summary(
        job_id: str, body: ExecutiveSummaryGenerate,
        x_workspace_id: str | None = Header(default=None),
    ):
        from report_workbench_agent.executive_summary import extract_sections, generate_summary

        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以生成执行摘要")
        sections = extract_sections(job["markdown"])
        available = {section["id"] for section in sections}
        if any(section not in available for section in body.selected_sections):
            raise HTTPException(422, "所选章节不属于该报告")
        return generate_summary(
            job["markdown"], title=job["title"],
            selected_sections=body.selected_sections or None,
        )

    @app.get("/api/jobs/{job_id}/executive-summary/versions")
    def executive_summary_versions(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        owned(job_id, workspace)
        return {"versions": app.state.store.executive_summary_versions(job_id, workspace)}

    @app.post("/api/jobs/{job_id}/executive-summary/versions", status_code=201)
    def save_executive_summary(
        job_id: str, body: ExecutiveSummarySave,
        x_workspace_id: str | None = Header(default=None),
    ):
        from report_workbench_agent.executive_summary import extract_sections

        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以保存执行摘要")
        available = {
            section["id"]
            for section in extract_sections(job["markdown"])
        }
        if any(section not in available for section in body.selected_sections):
            raise HTTPException(422, "所选章节不属于该报告")
        return app.state.store.save_executive_summary(
            str(uuid4()), job_id, workspace, body.title.strip(), body.markdown,
            body.selected_sections,
        )

    @app.get("/api/jobs/{job_id}/executive-summary/versions/{version_id}")
    def get_executive_summary_version(
        job_id: str, version_id: str,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        owned(job_id, workspace)
        version = app.state.store.executive_summary_version(job_id, workspace, version_id)
        if version is None:
            raise HTTPException(404, "找不到该执行摘要版本")
        return version

    @app.get("/api/jobs/{job_id}/executive-summary/export/{format}")
    def export_executive_summary(
        job_id: str, format: Literal["md", "html", "print"],
        version_id: str | None = Query(default=None),
        x_workspace_id: str | None = Header(default=None),
    ):
        from report_workbench_agent.executive_summary import summary_html

        workspace = normalize_workspace(x_workspace_id)
        owned(job_id, workspace)
        summary = (
            app.state.store.executive_summary_version(job_id, workspace, version_id)
            if version_id else app.state.store.latest_executive_summary(job_id, workspace)
        )
        if summary is None:
            raise HTTPException(404, "找不到该执行摘要版本" if version_id else "请先保存执行摘要，再导出")
        headers = {
            "Content-Disposition": f'attachment; filename="executive-summary-{job_id[:8]}.{"md" if format == "md" else "html"}"',
            "X-Content-Type-Options": "nosniff",
        }
        if format == "md":
            return Response(
                summary["markdown"], media_type="text/markdown; charset=utf-8", headers=headers,
            )
        if format == "print":
            document = summary_html(summary)
            return HTMLResponse(document, headers={"X-Content-Type-Options": "nosniff"})
        return Response(
            summary_html(summary), media_type="text/html; charset=utf-8", headers=headers,
        )

    @app.get("/api/jobs/{job_id}/tables")
    def report_tables(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以查看表格目录")

        markdown, source_ids = unpack_report_table_ids(job["markdown"])
        tables = list_tables(markdown)
        refresh_ids = refresh_table_ids(job["markdown"])
        if len(tables) != len(refresh_ids):
            raise HTTPException(422, "无法安全匹配报告表格")
        return {
            "title": job["title"],
            "tables": [
                {
                    "id": table["id"],
                    "refresh_id": refresh_ids[index],
                    **({"source_table_id": source_ids[index]} if index < len(source_ids) and source_ids[index] else {}),
                    "section": table["section"],
                    "caption": table.get("caption", ""),
                    "headers": table["headers"],
                    "preview": table["rows"][:3],
                    "row_count": len(table["rows"]),
                }
                for index, table in enumerate(tables)
            ],
        }

    @app.post("/api/jobs/{job_id}/tables/refresh-preview")
    def preview_report_table_refresh(
        job_id: str,
        body: TableRefreshPreviewRequest,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以预览 CSV 表格更新")
        try:
            table, refresh_id = _resolve_report_refresh_table(job["markdown"], body.table_id)
            preview = preview_table_refresh(job["markdown"], refresh_id, body.csv_text)
        except (TypeError, ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from exc
        preview["table"] = {
            "id": table["id"],
            "refresh_id": refresh_id,
            "section": table["section"],
            "caption": table.get("caption"),
        }
        return {
            "table": preview["table"],
            "headers": preview["headers"],
            "rows": preview["rows"],
            "row_count": preview["row_count"],
            "revision": markdown_revision(job["markdown"]),
        }

    @app.post("/api/jobs/{job_id}/tables/refresh")
    def refresh_report_table(
        job_id: str,
        body: TableRefreshRequest,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以更新表格")

        current_revision = markdown_revision(job["markdown"])
        if body.revision != current_revision:
            raise HTTPException(409, "报告内容已更新，请重新预览 CSV 后再保存")

        try:
            _, refresh_id = _resolve_report_refresh_table(job["markdown"], body.table_id)
            refreshed = preview_table_refresh(job["markdown"], refresh_id, body.csv_text)
            markdown = refreshed["updated_markdown"]
            chart_blocks = refresh_chart_blocks(markdown, job.get("chart_blocks") or [])
        except (TypeError, ValueError, KeyError) as exc:
            raise HTTPException(422, f"CSV 表格更新失败：{exc}") from exc

        source_name = body.source_name.strip() or "数据文件.csv"
        version_name = f"CSV 更新：{source_name[:65]}"
        if not app.state.store.update_completed_report(
            job_id,
            workspace,
            job["title"],
            markdown,
            chart_blocks,
            version_name,
            expected_markdown=job["markdown"],
            expected_updated_at=job["updated_at"],
        ):
            raise HTTPException(409, "报告内容已更新，请重新预览 CSV 后再保存")

        updated_job = owned(job_id, workspace)
        return {**updated_job, "revision": markdown_revision(updated_job["markdown"])}

    @app.post("/api/jobs/{job_id}/chart-tables")
    def mark_report_chart_tables(
        job_id: str,
        body: ReportChartTablesRequest,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以创建表格图表")
        try:
            markdown = ensure_report_table_ids(body.markdown)
            tables = inspect_report_tables(markdown)
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, f"无法读取报告表格：{exc}") from exc
        return {"markdown": markdown, "tables": tables}

    @app.post("/api/jobs/{job_id}/chart-tables/preview")
    def preview_report_table_chart(
        job_id: str,
        body: ReportTableChartPreviewRequest,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以预览表格图表")
        try:
            markdown = ensure_report_table_ids(body.markdown)
            tables = inspect_report_tables(markdown)
            table = next((item for item in tables if item["id"] == body.source_table_id), None)
            if table is None:
                raise ValueError("来源表格不存在或已被移除，请重新选择报告表格。")
            data = aggregate_report_table(
                markdown, body.source_table_id, body.category_column, body.value_column,
                body.aggregation, body.sort_order,
            )
            block = validate_chart_block({
                **data,
                "id": str(uuid4()),
                "chart_type": body.chart_type,
                "title": body.title.strip() or f"{body.category_column}汇总",
                "unit": body.unit,
                "description": body.description,
            })
            svg = render_chart_block_svg(block)
        except (TypeError, ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return {
            "block": block,
            "columns": table["columns"],
            "numeric_columns": table["numeric_columns"],
            "svg": svg,
        }

    @app.post("/api/jobs/{job_id}/tables/export")
    def export_report_tables(
        job_id: str,
        body: TableWorkbookExport,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以导出表格")

        from report_workbench_agent.table_workbook import build_workbook, list_tables

        markdown = strip_report_table_ids(job["markdown"])
        available_ids = {table["id"] for table in list_tables(markdown)}
        table_ids = list(dict.fromkeys(body.table_ids))
        if any(table_id not in available_ids for table_id in table_ids):
            raise HTTPException(422, "所选表格已不在报告中，请刷新表格目录")
        try:
            content = build_workbook(job["title"], markdown, table_ids)
        except ValueError as exc:
            raise HTTPException(422, f"无法导出所选表格：{exc}") from exc
        return Response(
            content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="report-tables-{job_id[:8]}.xlsx"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    @app.post("/api/jobs/{job_id}/citation-check")
    def check_report_citations(
        job_id: str,
        body: CitationCheckRequest,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有已完成的报告可以检查引用")
        from report_workbench_agent.citation_checker import check_citations

        return check_citations(body.markdown if body.markdown is not None else job["markdown"])

    @app.post("/api/chart-blocks/preview")
    async def preview_chart_block(
        file: UploadFile = File(...),
        category_column: str = Form(default=""),
        value_column: str = Form(default=""),
        aggregation: Literal["sum", "count"] = Form(default="sum"),
        sort_order: str = Form(default="value_desc"),
        chart_type: Literal["bar", "line"] = Form(default="bar"),
        title: str = Form(default=""),
        unit: str = Form(default=""),
        description: str = Form(default=""),
    ):
        filename = (file.filename or "销售数据.csv").replace("\\", "/").split("/")[-1]
        if Path(filename).suffix.lower() != ".csv":
            await file.close()
            raise HTTPException(415, "请选择 CSV 文件")
        raw = await file.read(engine.MAX_SOURCE_BYTES + 1)
        await file.close()
        if len(raw) > engine.MAX_SOURCE_BYTES:
            raise HTTPException(413, "CSV 文件不得超过 1 MiB")
        try:
            inspection = await asyncio.to_thread(inspect_chart_csv, raw)
            result = {**inspection, "source_name": filename, "block": None, "svg": ""}
            if category_column:
                if not value_column:
                    raise ValueError("请选择数值列")
                block = await asyncio.to_thread(
                    aggregate_csv, raw, category_column, value_column, aggregation, sort_order,
                    source_name=filename,
                )
                block.update({
                    "id": str(uuid4()), "chart_type": chart_type,
                    "title": title.strip() or f"{category_column}汇总",
                    "unit": unit.strip(), "description": description.strip(),
                })
                block = validate_chart_block(block)
                result["block"] = block
                result["svg"] = await asyncio.to_thread(render_chart_block_svg, block)
            return result
        except (UnicodeDecodeError, TypeError, ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from exc

    def presentation_sections(markdown: str) -> list[dict]:
        sections = []
        current = None
        for line in markdown.splitlines():
            match = re.match(r"^##\s+(.+?)\s*#*\s*$", line.strip())
            if match:
                title = match.group(1).strip()
                title = re.sub(r"!\[([^]]*)\]\([^)]*\)", r"\1", title)
                title = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", title)
                title = re.sub(r"[`*_~]", "", title).strip()
                current = {
                    "id": f"section-{len(sections)}",
                    "title": title,
                    "preview": "",
                }
                sections.append(current)
            elif current and line.strip():
                current["preview"] += " " + line.strip()
        for section in sections:
            preview = section["preview"]
            preview = re.sub(r"!?\[([^]]*)\]\([^)]*\)", r"\1", preview)
            preview = re.sub(r"[`*_>#]", "", preview)
            preview = re.sub(r"\|(?:\s*:?-{3,}:?\s*\|)+", " ", preview)
            section["preview"] = re.sub(r"\s+", " ", preview).strip()[:240]
        return sections

    def presentation_findings_preview(sections: list[dict]) -> str:
        for section in sections:
            is_finding = any(
                word in section["title"].casefold()
                for word in ("summary", "finding", "conclusion", "摘要", "结论", "发现")
            )
            if is_finding and section["preview"]:
                return section["preview"]
        return next((section["preview"] for section in sections if section["preview"]), "")

    def presentation_report(job_id: str, workspace: str):
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有完成的报告可以制作演示文稿")
        return {**job, "markdown": strip_report_table_ids(job["markdown"])}

    def presentation_sources(job: dict) -> list[dict]:
        """Keep stable source fingerprints with the names shown in deck notes."""
        return [
            {
                "name": source.get("name", "Source"),
                "kind": source.get("kind", ""),
                "sha256": source.get("sha256", ""),
            }
            for source in job.get("sources", [])
        ]

    @app.get("/api/jobs/{job_id}/presentation")
    def presentation(job_id: str, x_workspace_id: str | None = Header(default=None)):
        job = presentation_report(job_id, normalize_workspace(x_workspace_id))
        checklist_markdown = section_checklists_markdown(job.get("section_checklists", []))
        report_markdown = "\n\n".join(part for part in (job["markdown"], checklist_markdown) if part)
        report_date = job["created_at"][:10]
        sources = presentation_sources(job)
        charts = [
            {"id": spec["id"], "kind": spec["kind"], "title": spec["title"],
             "native": spec["kind"] in {"bar", "line", "grouped-bar"}}
            for spec in chart_specs(job["evidence"])
        ] + [
            {"id": spec["id"], "kind": spec["kind"], "title": spec["title"], "native": not bool(spec.get("svg"))}
            for spec in chart_blocks_for_presentation(job.get("chart_blocks", []))
        ]
        sections = presentation_sections(report_markdown)
        return {
            "id": job["id"], "title": job["title"], "created_at": job["created_at"],
            "report_date": report_date, "sources": sources,
            "sections": sections, "findings_preview": presentation_findings_preview(sections),
            "charts": charts,
        }

    @app.post("/api/jobs/{job_id}/presentation/export")
    def export_presentation(
        job_id: str, body: PresentationExport,
        x_workspace_id: str | None = Header(default=None),
    ):
        job = presentation_report(job_id, normalize_workspace(x_workspace_id))
        checklist_markdown = section_checklists_markdown(job.get("section_checklists", []))
        report_markdown = "\n\n".join(part for part in (job["markdown"], checklist_markdown) if part)
        available_sections = presentation_sections(report_markdown)
        section_by_id = {section["id"]: section for section in available_sections}
        checklist_section_id = (
            f"section-{len(presentation_sections(job['markdown']))}"
            if checklist_markdown else None
        )
        requested_sections = {}
        for selection in body.sections:
            if selection.id not in section_by_id:
                raise HTTPException(422, "演示文稿包含无效的报告章节")
            if selection.id in requested_sections:
                raise HTTPException(422, "报告章节不能重复")
            requested_sections[selection.id] = selection
        if checklist_section_id:
            checklist_section = section_by_id[checklist_section_id]
            requested_sections[checklist_section_id] = PresentationSection(
                id=checklist_section_id, included=True,
                slide_title=checklist_section["title"], layout="standard",
            )

        available_charts = chart_specs(job["evidence"]) + chart_blocks_for_presentation(job.get("chart_blocks", []))
        chart_by_id = {chart["id"]: chart for chart in available_charts}
        if len(body.chart_ids) != len(set(body.chart_ids)) or any(chart_id not in chart_by_id for chart_id in body.chart_ids):
            raise HTTPException(422, "演示文稿包含无效或重复的图表")
        if any(
            chart_id not in chart_by_id or len(title) > 200
            for chart_id, title in body.chart_titles.items()
        ):
            raise HTTPException(422, "图表标题无效")
        if any(
            key not in {"title", "findings"} or len(title) > 200
            for key, title in body.slide_titles.items()
        ):
            raise HTTPException(422, "幻灯片标题无效")

        section_order = [
            f"section:{section_id}" for section_id, selection in requested_sections.items()
            if selection.included
        ]
        chart_order = [f"chart:{chart_id}" for chart_id in body.chart_ids]
        available_order = set(section_order + chart_order)
        if body.include_title:
            available_order.add("title")
        if body.include_findings:
            available_order.add("findings")
        order = list(body.slide_order)
        if not order:
            order = (["title"] if body.include_title else [])
            if body.include_findings:
                order.append("findings")
            order.extend(section_order + chart_order)
        elif checklist_section_id:
            checklist_slide = f"section:{checklist_section_id}"
            if checklist_slide not in order:
                order.append(checklist_slide)
        if not available_order:
            raise HTTPException(422, "请至少选择一张幻灯片")
        if len(order) != len(set(order)) or set(order) != available_order:
            raise HTTPException(422, "幻灯片顺序必须恰好包含所有已选内容")

        ordered_sections = []
        ordered_charts = []
        for item in order:
            if item.startswith("section:"):
                section_id = item.removeprefix("section:")
                selection = requested_sections[section_id]
                ordered_sections.append({
                    **section_by_id[section_id], "included": True,
                    "slide_title": selection.slide_title.strip() or section_by_id[section_id]["title"],
                    "layout": selection.layout,
                })
            elif item.startswith("chart:"):
                chart_id = item.removeprefix("chart:")
                spec = {**chart_by_id[chart_id]}
                spec["id"] = chart_id
                spec["title"] = body.chart_titles.get(chart_id, "").strip() or spec["title"]
                ordered_charts.append(spec)

        sources = presentation_sources(job)
        report_date = job["created_at"][:10]
        deck_title = (body.deck_title or "").strip() or job["title"]
        markdown = "\n\n".join(part for part in (
            job["markdown"], checklist_markdown,
            chart_blocks_markdown(job.get("chart_blocks", [])),
        ) if part)
        if body.include_review_comments:
            appendix = app.state.review_comments.appendix(job_id, normalize_workspace(x_workspace_id))
            if appendix:
                markdown += "\n\n" + appendix
                appendix_id = f"section-{len(presentation_sections(markdown)) - 1}"
                ordered_sections.append({
                    "id": appendix_id,
                    "title": "审阅意见",
                    "included": True,
                    "slide_title": "审阅意见",
                    "layout": "standard",
                })
                order.append(f"section:{appendix_id}")
        slide_titles = {
            "title": body.slide_titles.get("title", "").strip() or deck_title,
            "findings": body.slide_titles.get("findings", "").strip() or "关键发现",
        }
        content = export_pptx(
            markdown,
            deck_title, job["evidence"],
            sections=ordered_sections, charts=ordered_charts,
            include_toc=body.include_toc,
            notes={
                "report_dates": {"created": report_date}, "filters": body.filters,
                "sources": sources, "slide_order": order,
                "include_title": body.include_title, "include_findings": body.include_findings,
                "slide_titles": slide_titles,
            },
            brand_kit=job.get("brand_kit"),
            sources=job.get("sources", []),
        )
        return Response(
            content,
            media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            headers={
                "Content-Disposition": f'attachment; filename="presentation-{job_id[:8]}.pptx"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get('/api/jobs/{job_id}/trace')
    def trace_export(job_id: str, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        return Response(json.dumps({'job_id': job['id'], 'status': job['status'], 'mode': job['mode'],
                                    'template': job['template'], 'trace': job['trace']}, ensure_ascii=False, indent=2),
                        media_type='application/json', headers={'Content-Disposition': f'attachment; filename="trace-{job_id[:8]}.json"', 'X-Content-Type-Options': 'nosniff'})

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] in TERMINAL:
            raise HTTPException(409, "任务已经结束")
        task = tasks.get(job_id)
        if task:
            task.cancel()
        trace = job.get('trace', [])
        if trace:
            trace.append({"round": trace[-1]['round'], "kind": "cancel", "status": "cancelled", "summary": "任务已取消，停止后续模型与工具调用"})
        app.state.store.update(job_id, status="cancelled", stage="已取消", trace=json.dumps(trace, ensure_ascii=False))
        return owned(job_id, workspace)

    @app.post("/api/jobs/{job_id}/retry", status_code=202)
    async def retry(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        previous = owned(job_id, workspace)
        request = retry_requests.get(job_id)
        if previous["status"] not in {"failed", "cancelled"} or request is None:
            raise HTTPException(409, "只能重试当前服务会话中仍保留输入的失败或取消任务")
        check_capacity(workspace, 1, request.mode)
        new_id = str(uuid4())
        app.state.store.create(new_id, workspace, request.title, request.mode, previous["sources"], request.template,
                               retry_of=job_id, original_sources=request.sources)
        enqueue(new_id, request, workspace)
        return {"id": new_id}

    @app.get("/api/jobs/{job_id}/charts")
    def charts(job_id: str, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        if job["status"] != "completed":
            raise HTTPException(409, "报告尚未完成")
        return [{key: spec[key] for key in ("id", "kind", "title")} for spec in chart_specs(job["evidence"])]

    @app.get("/api/jobs/{job_id}/charts/{chart_id}.svg")
    def chart(job_id: str, chart_id: str, theme: str = Query("light", pattern="^(light|dark)$"),
              download: bool = False, x_workspace_id: str | None = Header(default=None)):
        job = owned(job_id, normalize_workspace(x_workspace_id))
        if job["status"] != "completed":
            raise HTTPException(409, "报告尚未完成")
        spec = next((spec for spec in chart_specs(job["evidence"]) if spec["id"] == chart_id), None)
        if spec is None:
            raise HTTPException(404, "找不到图表")
        headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"}
        if download:
            headers["Content-Disposition"] = 'attachment; filename="report-chart.svg"'
        return Response(render_svg(spec, theme=theme), media_type="image/svg+xml", headers=headers)

    @app.get("/api/jobs/{job_id}/events")
    async def events(job_id: str, workspace: str = Query(...)):
        owner = normalize_workspace(workspace)
        owned(job_id, owner)

        async def stream():
            previous = None
            while True:
                job = owned(job_id, owner)
                if job["status"] != "completed":
                    job.pop("markdown", None)
                job.pop('evidence', None)
                job.pop('faithfulness', None)
                text = json.dumps(job, ensure_ascii=False)
                if text != previous:
                    yield f"event: progress\ndata: {text}\n\n"
                    previous = text
                if job["status"] in TERMINAL:
                    break
                await asyncio.sleep(0.2)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/jobs/{job_id}/print-layout")
    def get_print_layout(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        owned(job_id, workspace)
        return normalize_print_layout(app.state.store.report_print_layout(job_id, workspace))

    @app.put("/api/jobs/{job_id}/print-layout")
    def update_print_layout(
        job_id: str, body: PrintLayoutUpdate,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        owned(job_id, workspace)
        settings = normalize_print_layout(body.model_dump())
        app.state.store.save_report_print_layout(job_id, workspace, settings)
        return settings

    @app.get("/api/print-layout-styles")
    def list_print_layout_styles(x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        return app.state.store.print_layout_styles(workspace)

    @app.post("/api/print-layout-styles")
    def save_print_layout_style(
        body: PrintLayoutStyleSave,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        try:
            name = normalize_style_name(body.name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        settings = normalize_print_layout(body.settings.model_dump())
        return app.state.store.save_print_layout_style(workspace, name, settings)

    @app.delete("/api/print-layout-styles/{style_id}")
    def delete_print_layout_style(style_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        if not app.state.store.delete_print_layout_style(style_id, workspace):
            raise HTTPException(404, "找不到该打印样式")
        return {"deleted": True}

    @app.post("/api/jobs/{job_id}/print-layout/apply")
    def apply_print_layout_style(
        job_id: str,
        body: ApplyPrintLayoutStyle,
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        owned(job_id, workspace)
        style = app.state.store.print_layout_style(body.style_id, workspace)
        if style is None:
            raise HTTPException(404, "找不到该打印样式")
        settings = normalize_print_layout(style["settings"])
        app.state.store.save_report_print_layout(job_id, workspace, settings)
        return settings

    @app.get("/api/jobs/{job_id}/export/{format}")
    def export(
        job_id: str, format: str, include_toc: bool = Query(default=False),
        include_review_comments: bool = Query(default=False),
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job['status'] != 'completed':
            raise HTTPException(409, "只有完成的报告可以导出")
        if format not in {"md", "html", "offline-html", "pptx", "pdf"}:
            raise HTTPException(400, "只支持 md、html、offline-html、pptx 或 pdf 导出")
        extension = "offline.html" if format == "offline-html" else format
        headers = {"Content-Disposition": f'attachment; filename="report-{job_id[:8]}.{extension}"', "X-Content-Type-Options": "nosniff"}
        executive_summary = app.state.store.latest_executive_summary(job_id, workspace)
        checklist_markdown = section_checklists_markdown(job.get('section_checklists', []))
        markdown = "\n\n".join(part for part in (
            executive_summary['markdown'] if executive_summary else '',
            job['markdown'], chart_blocks_markdown(job.get('chart_blocks', [])), checklist_markdown,
        ) if part)
        if include_review_comments:
            appendix = app.state.review_comments.appendix(job_id, workspace)
            if appendix:
                markdown = "\n\n".join(part for part in (markdown, appendix) if part)
        if format == "md":
            markdown = strip_report_table_ids(markdown)
            markdown, footnotes = prepare_source_footnotes(markdown, job.get('sources', []))
            markdown = markdown_with_toc(markdown, include_toc=include_toc)
            cover, footer = brand_kit_markdown(job.get('brand_kit'), job['title'])
            source_notes = source_footnotes_markdown(footnotes) if footnotes else ""
            markdown = "\n\n".join(part for part in (cover, markdown, source_notes, footer) if part)
            return Response(markdown, media_type="text/markdown; charset=utf-8", headers=headers)
        if format == "pptx":
            content = export_pptx(strip_report_table_ids(markdown), job['title'], job['evidence'],
                                  charts=chart_blocks_for_presentation(job.get('chart_blocks', [])),
                                  sources=job.get('sources', []),
                                  brand_kit=job.get('brand_kit'), include_toc=include_toc)
            return Response(content, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation", headers=headers)
        resources = app.state.store.report_resources(job_id, workspace)
        markdown_with_images = inline_report_resources(
            "\n\n".join(part for part in (
                executive_summary['markdown'] if executive_summary else '', job['markdown'],
            ) if part),
            job_id, workspace, resources,
        )
        appendix_parts = [checklist_markdown]
        if include_review_comments:
            appendix_parts.append(app.state.review_comments.appendix(job_id, workspace))
        appendix = "\n\n".join(part for part in appendix_parts if part)
        document = export_html(
            markdown_with_images, job['title'], job['evidence'], job.get('chart_blocks', []), appendix,
            job.get('brand_kit'), include_toc, job.get('sources', []),
        )
        settings = normalize_print_layout(app.state.store.report_print_layout(job_id, workspace))
        document = apply_print_layout(document, job['title'], settings)
        if format == "pdf":
            return Response(export_pdf(document), media_type="application/pdf", headers=headers)
        if format == "offline-html":
            source_links = uncited_source_links_html(markdown_with_images, job.get('sources', []))
            document = document.replace("</article>", f"{source_links}</article>", 1)
            document = export_offline_html(document)
        return HTMLResponse(document, headers=headers)

    @app.get("/api/jobs/{job_id}/outline")
    def report_outline(job_id: str, x_workspace_id: str | None = Header(default=None)):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有完成的报告可以预览章节大纲")
        return {"title": job["title"], "sections": extract_outline(job["markdown"])}

    @app.get("/api/jobs/{job_id}/outline/export/{format}")
    def export_report_outline(
        job_id: str, format: Literal["md", "txt"],
        x_workspace_id: str | None = Header(default=None),
    ):
        workspace = normalize_workspace(x_workspace_id)
        job = owned(job_id, workspace)
        if job["status"] != "completed":
            raise HTTPException(409, "只有完成的报告可以导出章节大纲")
        renderers = {"md": render_outline_markdown, "txt": render_outline_text}
        content = renderers[format](job["markdown"])
        headers = {
            "Content-Disposition": f'attachment; filename="report-outline-{job_id[:8]}.{format}"',
            "X-Content-Type-Options": "nosniff",
        }
        media_type = "text/markdown; charset=utf-8" if format == "md" else "text/plain; charset=utf-8"
        return Response(content, media_type=media_type, headers=headers)

    @app.get("/api/jobs/{job_id}/preview")
    def preview(
        job_id: str, workspace: str = Query(...), include_toc: bool = Query(default=False),
        include_review_comments: bool = Query(default=False),
    ):
        workspace_id = normalize_workspace(workspace)
        job = owned(job_id, workspace_id)
        if job['status'] != 'completed':
            raise HTTPException(409, "报告尚未完成")
        resources = app.state.store.report_resources(job_id, workspace_id)
        markdown = inline_report_resources(job['markdown'], job_id, workspace_id, resources)
        appendix_parts = [section_checklists_markdown(job.get('section_checklists', []))]
        if include_review_comments:
            appendix_parts.append(app.state.review_comments.appendix(job_id, workspace_id))
        appendix = "\n\n".join(part for part in appendix_parts if part)
        return HTMLResponse(export_html(
            markdown, job['title'], job['evidence'], job.get('chart_blocks', []), appendix,
            job.get('brand_kit'), include_toc, job.get('sources', []),
        ))

    @app.get("/api/jobs/{job_id}/print-preview")
    def print_preview(
        job_id: str, workspace: str = Query(...), include_toc: bool = Query(default=False),
        include_review_comments: bool = Query(default=False),
    ):
        workspace_id = normalize_workspace(workspace)
        job = owned(job_id, workspace_id)
        if job['status'] != 'completed':
            raise HTTPException(409, "只有完成的报告可以预览打印排版")
        resources = app.state.store.report_resources(job_id, workspace_id)
        markdown = inline_report_resources(job['markdown'], job_id, workspace_id, resources)
        appendix_parts = [section_checklists_markdown(job.get('section_checklists', []))]
        if include_review_comments:
            appendix_parts.append(app.state.review_comments.appendix(job_id, workspace_id))
        appendix = "\n\n".join(part for part in appendix_parts if part)
        document = export_html(
            markdown, job['title'], job['evidence'], job.get('chart_blocks', []), appendix,
            job.get('brand_kit'), include_toc, job.get('sources', []),
        )
        settings = normalize_print_layout(app.state.store.report_print_layout(job_id, workspace_id))
        return HTMLResponse(apply_print_layout(document, job['title'], settings))

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
