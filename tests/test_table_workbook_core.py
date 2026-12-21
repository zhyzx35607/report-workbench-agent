import csv
from datetime import date, datetime
from io import BytesIO

from openpyxl import load_workbook
import pytest

from report_workbench_agent.table_workbook import (
    build_workbook,
    export_all_tables_csv,
    export_table_csv,
    list_tables,
)


REPORT = """# 示例经营报告

## 一、门店表现

表1：门店销售

| 编号 | 日期 | 销售额 |
| --- | --- | ---: |
| 00123 | 2026-12-01 | <span data-type="number">1250.50</span> |

## 二、渠道表现

| 渠道 | 订单数 |
| --- | ---: |
| 线上 | <span data-type='number'>2</span> |
"""


def test_selected_tables_keep_text_types_and_source_metadata():
    tables = list_tables(REPORT)
    assert len(tables) == 2
    assert tables[0]["section"] == "示例经营报告 / 一、门店表现"
    assert tables[0]["headers"] == ["编号", "日期", "销售额"]
    assert tables[0]["rows"][0] == ["00123", "2026-12-01", "1250.50"]

    content = build_workbook("示例经营报告", REPORT, [tables[0]["id"], tables[1]["id"]])
    workbook = load_workbook(BytesIO(content), data_only=False)
    assert len(workbook.sheetnames) == 2

    sheet = workbook[workbook.sheetnames[0]]
    assert sheet["B1"].value == "示例经营报告"
    assert sheet["B2"].value == "示例经营报告 / 一、门店表现"
    assert [sheet.cell(5, col).value for col in range(1, 4)] == ["编号", "日期", "销售额"]
    assert sheet["A6"].value == "00123" and sheet["A6"].data_type == "s"
    assert sheet["B6"].value == "2026-12-01" and sheet["B6"].data_type == "s"
    assert sheet["C6"].value == 1250.5 and sheet["C6"].data_type == "n"

    second = workbook[workbook.sheetnames[1]]
    assert second["B6"].value == 2 and second["B6"].data_type == "n"


def test_explicit_date_marker_is_an_excel_date_and_plain_dates_are_text():
    markdown = """## 日期

| 类型 | 日期 |
| --- | --- |
| 标记 | <span data-type="date">2026-12-11</span> |
| 原文 | 2026-12-11 |
"""
    table = list_tables(markdown)[0]
    workbook = load_workbook(BytesIO(build_workbook("日期报告", markdown, [table["id"]])))
    sheet = workbook.active
    assert sheet["B6"].value == datetime(2026, 12, 11)
    assert sheet["B6"].is_date
    assert sheet["B7"].value == "2026-12-11"
    assert sheet["B7"].data_type == "s"


def test_explicit_numbers_enforce_excel_precision_limit():
    markdown = """| 类型 | 数值 |
| --- | ---: |
| 可保留 | <span data-type="number">123456789012345</span> |
| 超出精度 | <span data-type="number">1234567890123456</span> |
"""
    table = list_tables(markdown)[0]
    with pytest.raises(ValueError, match="15 位有效数字"):
        build_workbook("精度报告", markdown, [table["id"]])

    safe_markdown = """| 类型 | 数值 |
| --- | ---: |
| 可保留 | <span data-type="number">123456789012345</span> |
"""
    safe_table = list_tables(safe_markdown)[0]
    workbook = load_workbook(BytesIO(build_workbook("精度报告", safe_markdown, [safe_table["id"]])))
    assert workbook.active["B6"].value == 123456789012345
    assert workbook.active["B6"].data_type == "n"


def test_csv_exports_preserve_markdown_table_values_and_write_utf8_bom(tmp_path):
    markdown = r'''## 数据

| 地区 | 说明 | 空值 | 路径 |
| --- | --- | --- | --- |
| 华东 | 含逗号,和"引号" |  | A\|B |
'''
    single_path = tmp_path / "单表.csv"
    exported = export_table_csv(markdown, 1, single_path)
    assert exported == single_path
    assert single_path.read_bytes().startswith(b"\xef\xbb\xbf")

    with single_path.open(encoding="utf-8-sig", newline="") as csv_file:
        assert list(csv.reader(csv_file)) == [
            ["地区", "说明", "空值", "路径"],
            ["华东", '含逗号,和"引号"', "", "A|B"],
        ]

    paths = export_all_tables_csv(markdown + "\n\n## 后续\n\n| 项目 | 数值 |\n| --- | --- |\n| 新客 | 3 |\n", tmp_path / "全部")
    assert [path.name for path in paths] == ["表格-01.csv", "表格-02.csv"]
    assert all(path.read_bytes().startswith(b"\xef\xbb\xbf") for path in paths)


def test_csv_exports_escape_formulas_and_keep_signed_numbers(tmp_path):
    markdown = """| =1+2 | 金额 | 备注 | 备注 |
| --- | --- | --- | --- |
| =1+2 | +1+2 | -1+2 | @SUM(1,2) |
| &#32;&#9;=1+2 | &#13;华东 | &#10;华南 | &#32;@SUM(1,2) |
| -001.20 | +002.50 | 1e3 | +1.20e-3 |
| -1,234.50 | -12.50% | +12.50 | -2.5% |
"""
    numeric_rows = [
        ["-001.20", "+002.50", "1e3", "+1.20e-3"],
        ["-1,234.50", "-12.50%", "+12.50", "-2.5%"],
    ]
    table = list_tables(markdown)[0]
    assert table["headers"] == ["=1+2", "金额", "备注", "备注"]
    assert table["rows"] == [
        ["=1+2", "+1+2", "-1+2", "@SUM(1,2)"],
        [" \t=1+2", "\r华东", "\n华南", " @SUM(1,2)"],
        *numeric_rows,
    ]

    single = export_table_csv(markdown, 1, tmp_path / "单表.csv")
    all_tables = export_all_tables_csv(markdown, tmp_path / "全部")
    for path in [single, *all_tables]:
        with path.open(encoding="utf-8-sig", newline="") as csv_file:
            assert list(csv.reader(csv_file)) == [
                ["'=1+2", "金额", "备注", "备注"],
                ["'=1+2", "'+1+2", "'-1+2", "'@SUM(1,2)"],
                ["' \t=1+2", "'\r华东", "'\n华南", "' @SUM(1,2)"],
                *numeric_rows,
            ]


def test_csv_export_rejects_missing_tables_and_table_numbers(tmp_path):
    with pytest.raises(ValueError, match="报告中没有 Markdown 表格"):
        export_all_tables_csv("# 空报告", tmp_path)
    with pytest.raises(ValueError, match="未找到第 2 张表格"):
        export_table_csv("| A |\n| --- |\n| B |", 2, tmp_path / "不存在.csv")
