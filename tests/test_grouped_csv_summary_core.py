from __future__ import annotations

import csv
import io

import pytest
from markdown_it import MarkdownIt
from openpyxl import load_workbook

from report_workbench_agent.grouped_csv_summary import (
    inspect_csv,
    render_csv,
    render_markdown,
    render_xlsx,
    summarize_csv,
)
from report_workbench_agent.grouped_csv_summary.comparison import compare_grouped_csvs
from report_workbench_agent.grouped_csv_summary.core import _read_csv


def test_summarize_csv_keeps_single_dimension_contract_and_exact_decimal_totals():
    summary = summarize_csv("区域,金额\n华东,0.1\n华东,0.2\n,1.25\n", "区域", "金额")

    assert summary["group_column"] == "区域"
    assert summary["group_columns"] == ["区域"]
    assert summary["groups"] == [
        {"group": "华东", "group_values": ["华东"], "count": 2, "total": "0.3", "average": "0.15"},
        {"group": "", "group_values": [""], "count": 1, "total": "1.25", "average": "1.25"},
    ]
    assert summary["totals"] == {
        "count": 3,
        "total": "1.55",
        "average": "0.5166666666666666666666666667",
    }
    assert summary["row_count"] == 3
    assert summary["skipped_rows"] == 0


def test_summarize_csv_groups_by_two_distinct_dimensions_and_retains_blanks():
    summary = summarize_csv(
        "区域,渠道,金额\n华东,直营,10\n华东,代理,5\n华东,直营,20\n,直营,-2\n华东,,3\n",
        " 区域 ",
        " 金额 ",
        " 渠道 ",
    )

    assert summary["group_columns"] == ["区域", "渠道"]
    assert summary["groups"] == [
        {"group_values": ["华东", "直营"], "count": 2, "total": "30", "average": "15"},
        {"group_values": ["华东", "代理"], "count": 1, "total": "5", "average": "5"},
        {"group_values": ["", "直营"], "count": 1, "total": "-2", "average": "-2"},
        {"group_values": ["华东", ""], "count": 1, "total": "3", "average": "3"},
    ]
    assert summary["totals"] == {"count": 5, "total": "36", "average": "7.2"}


@pytest.mark.parametrize("second_column", [None, "", "   "])
def test_summarize_csv_allows_omitting_second_dimension(second_column):
    summary = summarize_csv("区域,金额\n华东,2\n", "区域", "金额", second_column)

    assert summary["group_columns"] == ["区域"]
    assert summary["groups"][0]["group"] == "华东"


@pytest.mark.parametrize(
    ("second_column", "message"),
    [("区域", "不能相同"), (" 区域 ", "不能相同"), ("不存在", "缺少分组字段"), (3, "分组字段名无效")],
)
def test_summarize_csv_rejects_invalid_second_dimension(second_column, message):
    with pytest.raises(ValueError, match=message):
        summarize_csv("区域,金额\n华东,2\n", "区域", "金额", second_column)


@pytest.mark.parametrize("metric", ["", " ", "无效", "NaN", "sNaN", "Infinity", "-Infinity"])
def test_summarize_csv_rejects_missing_invalid_and_nonfinite_metrics(metric):
    with pytest.raises(ValueError) as error:
        summarize_csv(f"区域,金额\n华东,1\n\n华南,{metric}\n", "区域", "金额")

    assert "第4行" in str(error.value)
    assert "第2列" in str(error.value)
    assert "金额" in str(error.value)
    assert "数值" in str(error.value)


def test_summarize_csv_error_uses_logical_record_physical_start_line():
    text = '区域,金额\n\n"华\n东",2\n\n华南,"not\na number"\n'

    with pytest.raises(ValueError, match="第6行") as error:
        summarize_csv(text, "区域", "金额")

    assert "第2列" in str(error.value)
    assert "金额" in str(error.value)


def test_summarize_csv_rejects_missing_metric_even_when_both_fields_are_empty():
    with pytest.raises(ValueError, match="第2行.*金额.*不能为空"):
        summarize_csv("区域,金额\n,\n", "区域", "金额")


def test_summarize_csv_keeps_composite_keys_distinct_and_large_sums_exact():
    summary = summarize_csv(
        '第一列,第二列,金额\n"A,B",C,10000000000000000000000000000000000000000000000000\n'
        '"A,B",C,0.01\nA,"B,C",0.02\n',
        "第一列",
        "金额",
        "第二列",
    )

    assert len(summary["groups"]) == 2
    assert summary["groups"][0]["total"] == "10000000000000000000000000000000000000000000000000.01"
    assert summary["totals"]["total"] == "10000000000000000000000000000000000000000000000000.03"


def test_csv_reading_keeps_original_contract_and_skips_blank_records():
    text = '\ufeff区域,金额\n\n,\n"华\n东",2\n'

    assert _read_csv(text) == (["区域", "金额"], [["华\n东", "2"]])
    assert inspect_csv(text) == {
        "columns": ["区域", "金额"],
        "row_count": 1,
        "preview": [["华\n东", "2"]],
    }


def test_lenient_mode_and_comparison_keep_skipping_blank_groups_and_invalid_metrics():
    text = "区域,金额\n华东,1\n,2\n华东,无效\n华南,\n华北,Infinity\n"

    summary = summarize_csv(text, "区域", "金额", strict_numeric=False)
    assert summary["groups"] == [
        {"group": "华东", "group_values": ["华东"], "count": 1, "total": "1", "average": "1"},
    ]
    assert summary["skipped_rows"] == 4
    comparison = compare_grouped_csvs(text, "区域,金额\n华东,2\n", "区域", "金额", "区域", "金额")
    assert comparison["previous_skipped_rows"] == 4
    assert "" not in {row["group"] for row in comparison["rows"]}


def test_csv_export_preserves_legacy_header_and_displays_blank_groups():
    summary = summarize_csv("区域,金额\n,2\n", "区域", "金额")

    assert render_csv(summary) == "group,count,total,average\n（空白）,1,2,2\n"
    assert summary["groups"][0]["group"] == ""


def test_csv_and_xlsx_exports_use_two_dimensions_and_safe_text_cells():
    summary = summarize_csv("区域,渠道,金额\n,直营,2\n=SUM(A1),,3.5\n", "区域", "金额", "渠道")

    assert list(csv.reader(io.StringIO(render_csv(summary)))) == [
        ["区域", "渠道", "count", "total", "average"],
        ["（空白）", "直营", "1", "2", "2"],
        ["=SUM(A1)", "（空白）", "1", "3.5", "3.5"],
    ]
    workbook = load_workbook(io.BytesIO(render_xlsx(summary)), data_only=False)
    sheet = workbook["分组汇总"]
    assert list(sheet.values) == [
        ("分组统计", None, None, None, None),
        ("区域", "渠道", "记录数", "合计", "平均值"),
        ("（空白）", "直营", 1, 2, 2),
        ("=SUM(A1)", "（空白）", 1, 3.5, 3.5),
    ]
    assert sheet["A4"].data_type == "s"
    assert sheet["D4"].data_type == "n"
    assert sheet.auto_filter.ref == "A2:E4"


def test_markdown_contains_metadata_groups_totals_and_blank_explanation():
    summary = summarize_csv("区域,渠道,金额\n华东,直营,2\n,代理,4\n", "区域", "金额", "渠道")

    markdown = render_markdown(summary, "sales.csv")

    for expected in (
        "# CSV 分组汇总报告",
        "来源文件：sales.csv",
        "分组列：区域、渠道",
        "指标列：金额",
        "| 区域 | 渠道 | 记录数 | 合计 | 平均值 |",
        "| 华东 | 直营 | 1 | 2 | 2 |",
        "| （空白） | 代理 | 1 | 4 | 4 |",
        "| 总计 |  | 2 | 6 | 3 |",
        "空分组值保留为独立分组",
    ):
        assert expected in markdown
    assert "来源文件" not in render_markdown(summary)
    assert summary["groups"][1]["group_values"] == ["", "代理"]


def test_markdown_escapes_untrusted_metadata_and_group_values():
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    group_column = "区域|<b>"
    metric_column = "金额_[恶意](javascript:bad)"
    group = '*粗体*|[链接](javascript:bad)\\`<script>danger</script>\n下一行'
    writer.writerow([group_column, metric_column])
    writer.writerow([group, "2"])
    summary = summarize_csv(text.getvalue(), group_column, metric_column)

    markdown = render_markdown(summary, "<img src=x onerror=bad>|[文件](javascript:bad).csv\n# 假标题")
    html = MarkdownIt("commonmark", {"html": True}).enable("table").render(markdown)

    assert "\\|" in markdown
    assert "\\[链接\\]" in markdown
    assert "&lt;script&gt;" in markdown
    assert "&lt;img" in markdown
    assert "<script>" not in html
    assert "<img" not in html
    assert "<strong>" not in html
    assert "<a " not in html
    assert "<h1>假标题" not in html


@pytest.mark.parametrize("renderer", [render_csv, render_markdown, render_xlsx])
def test_renderers_support_previous_single_dimension_summary_shape(renderer):
    summary = {
        "group_column": "区域",
        "metric_column": "金额",
        "groups": [{"group": "", "count": 1, "total": "2", "average": "2"}],
        "totals": {"count": 1, "total": "2", "average": "2"},
    }

    assert renderer(summary)
