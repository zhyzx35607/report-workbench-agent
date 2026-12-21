from __future__ import annotations

import csv
import io
import re
from io import BytesIO
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from report_workbench.app import create_app
from report_workbench_agent.offline_html._search import SEARCH_SCRIPT


CSV_CONTENT = (
    "区域,销售额,渠道\n"
    "华东,10,直营\n"
    "华东,20,直营\n"
    "华南,5,代理\n"
    "华北,7,代理\n"
).encode("utf-8")

TWO_GROUP_CSV_CONTENT = (
    "区域,销售额,渠道\n"
    "华东,10.5,直营\n"
    "华东,-2.5,直营\n"
    "华东,3,代理\n"
    ",4,直营\n"
    "华东,-1.25,\n"
    ",0.25,\n"
).encode("utf-8")

SUMMARY_ENDPOINTS = (
    "/api/grouped-csv-summary",
    "/api/grouped-csv-summary/export",
    "/api/grouped-csv-summary/export.md",
    "/api/grouped-csv-summary/export.xlsx",
    "/api/grouped-csv-summary/export.pdf",
    "/api/grouped-csv-summary/export.html",
)


def _csv_file(content: bytes = CSV_CONTENT):
    return {"file": ("sales.csv", content, "text/csv")}


def _assert_chinese_error(response):
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert any("\u4e00" <= character <= "\u9fff" for character in detail)


def test_grouped_csv_summary_columns_aggregation_and_csv_export(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        columns = client.post(
            "/api/grouped-csv-summary/columns",
            files=_csv_file(),
        )
        assert columns.status_code == 200, columns.text
        assert columns.json()["columns"] == ["区域", "销售额", "渠道"]

        form = {"group_column": "区域", "metric_column": "销售额"}
        summary = client.post(
            "/api/grouped-csv-summary",
            data=form,
            files=_csv_file(),
        )
        assert summary.status_code == 200, summary.text
        result = summary.json()
        assert result["group_column"] == "区域"
        assert result["group_columns"] == ["区域"]
        assert result["row_count"] == 4
        assert result["skipped_rows"] == 0
        assert result["totals"] == {
            "count": 4,
            "total": "42",
            "average": "10.5",
        }
        groups = {row["group"]: row for row in result["groups"]}
        assert groups == {
            "华东": {
                "group": "华东", "group_values": ["华东"],
                "count": 2, "total": "30", "average": "15",
            },
            "华南": {
                "group": "华南", "group_values": ["华南"],
                "count": 1, "total": "5", "average": "5",
            },
            "华北": {
                "group": "华北", "group_values": ["华北"],
                "count": 1, "total": "7", "average": "7",
            },
        }
        assert isinstance(result["markdown"], str)
        assert "区域" in result["markdown"]
        assert "华东" in result["markdown"]

        exported = client.post(
            "/api/grouped-csv-summary/export",
            data=form,
            files=_csv_file(),
        )
        assert exported.status_code == 200, exported.text
        rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
        assert {row["group"]: row for row in rows} == {
            "华东": {"group": "华东", "count": "2", "total": "30", "average": "15"},
            "华南": {"group": "华南", "count": "1", "total": "5", "average": "5"},
            "华北": {"group": "华北", "count": "1", "total": "7", "average": "7"},
        }

        markdown_exported = client.post(
            "/api/grouped-csv-summary/export.md",
            data=form,
            files=_csv_file(),
        )
        assert markdown_exported.status_code == 200, markdown_exported.text
        assert markdown_exported.headers["content-type"] == "text/markdown; charset=utf-8"
        assert "attachment;" in markdown_exported.headers["content-disposition"]
        assert ".md" in markdown_exported.headers["content-disposition"]
        assert markdown_exported.text == result["markdown"]

        xlsx_exported = client.post(
            "/api/grouped-csv-summary/export.xlsx",
            data=form,
            files=_csv_file(),
        )
        assert xlsx_exported.status_code == 200, xlsx_exported.text
        assert "spreadsheetml.sheet" in xlsx_exported.headers["content-type"]
        assert 'filename="grouped-summary-sales.xlsx"' in xlsx_exported.headers[
            "content-disposition"
        ]
        workbook = load_workbook(BytesIO(xlsx_exported.content), data_only=True)
        assert workbook.sheetnames == ["分组汇总"]
        sheet = workbook["分组汇总"]
        assert sheet["A1"].value == "分组统计"
        assert tuple(cell.value for cell in sheet[2]) == (
            "区域",
            "记录数",
            "合计",
            "平均值",
        )
        data_rows = [
            tuple(cell.value for cell in row)
            for row in sheet.iter_rows(min_row=3, max_row=5)
        ]
        assert data_rows == [
            ("华东", 2, 30, 15),
            ("华南", 1, 5, 5),
            ("华北", 1, 7, 7),
        ]
        for row_number in (3, 4, 5):
            assert all(
                sheet.cell(row=row_number, column=column).data_type == "n"
                for column in (2, 3, 4)
            )


def test_grouped_csv_summary_two_groups_blank_values_and_exports(tmp_path, monkeypatch):
    pdf_documents = []
    monkeypatch.setattr(
        "report_workbench.app.export_pdf",
        lambda document: pdf_documents.append(document) or b"%PDF-two-groups",
    )
    form = {
        "group_column": "区域",
        "group_column_2": "渠道",
        "metric_column": "销售额",
    }
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/grouped-csv-summary",
            data=form,
            files=_csv_file(TWO_GROUP_CSV_CONTENT),
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["group_columns"] == ["区域", "渠道"]
        assert result["metric_column"] == "销售额"
        assert result["row_count"] == 6
        assert result["skipped_rows"] == 0
        assert result["totals"] == {
            "count": 6,
            "total": "14",
            "average": "2.333333333333333333333333333",
        }
        assert result["groups"] == [
            {"group_values": ["华东", "直营"], "count": 2, "total": "8", "average": "4"},
            {"group_values": ["华东", "代理"], "count": 1, "total": "3", "average": "3"},
            {"group_values": ["", "直营"], "count": 1, "total": "4", "average": "4"},
            {"group_values": ["华东", ""], "count": 1, "total": "-1.25", "average": "-1.25"},
            {"group_values": ["", ""], "count": 1, "total": "0.25", "average": "0.25"},
        ]
        markdown = result["markdown"]
        assert "| 区域 | 渠道 | 记录数 | 合计 | 平均值 |" in markdown
        assert "| 华东 | 直营 | 2 | 8 | 4 |" in markdown
        assert "| （空白） | 直营 | 1 | 4 | 4 |" in markdown
        assert "| 华东 | （空白） | 1 | -1.25 | -1.25 |" in markdown
        assert "-1.25" in markdown
        assert "0.25" in markdown
        assert "总计" in markdown

        csv_exported = client.post(
            "/api/grouped-csv-summary/export",
            data=form,
            files=_csv_file(TWO_GROUP_CSV_CONTENT),
        )
        assert csv_exported.status_code == 200, csv_exported.text
        assert list(csv.reader(io.StringIO(csv_exported.content.decode("utf-8-sig")))) == [
            ["区域", "渠道", "count", "total", "average"],
            ["华东", "直营", "2", "8", "4"],
            ["华东", "代理", "1", "3", "3"],
            ["（空白）", "直营", "1", "4", "4"],
            ["华东", "（空白）", "1", "-1.25", "-1.25"],
            ["（空白）", "（空白）", "1", "0.25", "0.25"],
        ]

        markdown_exported = client.post(
            "/api/grouped-csv-summary/export.md",
            data=form,
            files=_csv_file(TWO_GROUP_CSV_CONTENT),
        )
        assert markdown_exported.status_code == 200, markdown_exported.text
        assert markdown_exported.headers["content-type"] == "text/markdown; charset=utf-8"
        assert "attachment;" in markdown_exported.headers["content-disposition"]
        assert markdown_exported.text == markdown

        xlsx_exported = client.post(
            "/api/grouped-csv-summary/export.xlsx",
            data=form,
            files=_csv_file(TWO_GROUP_CSV_CONTENT),
        )
        assert xlsx_exported.status_code == 200, xlsx_exported.text
        workbook = load_workbook(BytesIO(xlsx_exported.content), data_only=True)
        sheet = workbook["分组汇总"]
        assert tuple(cell.value for cell in sheet[2]) == (
            "区域", "渠道", "记录数", "合计", "平均值",
        )
        assert "A1:E1" in sheet.merged_cells
        assert sheet.freeze_panes == "A3"
        assert sheet.auto_filter.ref == "A2:E7"
        data_rows = [
            tuple((cell.value or "") if cell.column <= 2 else cell.value for cell in row)
            for row in sheet.iter_rows(min_row=3, max_row=7)
        ]
        assert data_rows == [
            ("华东", "直营", 2, 8, 4),
            ("华东", "代理", 1, 3, 3),
            ("（空白）", "直营", 1, 4, 4),
            ("华东", "（空白）", 1, -1.25, -1.25),
            ("（空白）", "（空白）", 1, 0.25, 0.25),
        ]
        for row in sheet.iter_rows(min_row=3, max_row=7, min_col=3, max_col=5):
            assert all(cell.data_type == "n" for cell in row)

        pdf_exported = client.post(
            "/api/grouped-csv-summary/export.pdf",
            data=form,
            files=_csv_file(TWO_GROUP_CSV_CONTENT),
        )
        assert pdf_exported.status_code == 200, pdf_exported.text
        assert pdf_exported.headers["content-type"] == "application/pdf"
        assert "attachment;" in pdf_exported.headers["content-disposition"]
        assert pdf_exported.content == b"%PDF-two-groups"

    assert len(pdf_documents) == 1
    document = pdf_documents[0]
    assert "<th>区域</th><th>渠道</th>" in document
    assert 'colspan="2"' in document
    for expected in ("华东", "直营", "代理", "（空白）", "-1.25", "0.25", "总计", "14"):
        assert expected in document


@pytest.mark.parametrize("second_group", [None, "渠道"])
def test_grouped_csv_summary_keeps_entirely_blank_groups(tmp_path, second_group):
    content = "区域,销售额,渠道\n,0,\n,-1.5,\n".encode("utf-8")
    form = {"group_column": "区域", "metric_column": "销售额"}
    if second_group is not None:
        form["group_column_2"] = second_group
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/grouped-csv-summary",
            data=form,
            files=_csv_file(content),
        )
    assert response.status_code == 200, response.text
    result = response.json()
    group_columns = ["区域", "渠道"] if second_group else ["区域"]
    group = {
        "group_values": [""] * len(group_columns),
        "count": 2,
        "total": "-1.5",
        "average": "-0.75",
    }
    if second_group is None:
        group["group"] = ""
    assert result["group_columns"] == group_columns
    assert result["groups"] == [group]
    assert result["row_count"] == 2
    assert result["skipped_rows"] == 0
    assert result["totals"] == {"count": 2, "total": "-1.5", "average": "-0.75"}


def test_grouped_csv_summary_uses_distinct_tuple_keys(tmp_path):
    content = "区域,渠道,销售额\n甲|乙,丙,1\n甲,乙|丙,2\n甲|乙,丙,3\n".encode("utf-8")
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/grouped-csv-summary",
            data={"group_column": "区域", "group_column_2": "渠道", "metric_column": "销售额"},
            files=_csv_file(content),
        )
    assert response.status_code == 200, response.text
    assert response.json()["groups"] == [
        {"group_values": ["甲|乙", "丙"], "count": 2, "total": "4", "average": "2"},
        {"group_values": ["甲", "乙|丙"], "count": 1, "total": "2", "average": "2"},
    ]


@pytest.mark.parametrize("second_group", [None, "渠道"])
def test_grouped_csv_summary_preserves_exact_decimal_precision(tmp_path, second_group):
    content = (
        "区域,销售额,渠道\n"
        "华东,9007199254740993.125,直营\n"
        "华东,-9007199254740993.1,直营\n"
        "华南,0.005,代理\n"
    ).encode("utf-8")
    form = {"group_column": "区域", "metric_column": "销售额"}
    if second_group is not None:
        form["group_column_2"] = second_group
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/grouped-csv-summary",
            data=form,
            files=_csv_file(content),
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["groups"][0]["total"] == "0.025"
    assert result["groups"][0]["average"] == "0.0125"
    assert result["groups"][1]["total"] == "0.005"
    assert result["totals"] == {"count": 3, "total": "0.03", "average": "0.01"}
    assert result["skipped_rows"] == 0
    assert "0.025" in result["markdown"]
    assert "0.0125" in result["markdown"]


@pytest.mark.parametrize("second_group", ["", " \t "])
def test_grouped_csv_summary_blank_second_column_keeps_single_group_contract(tmp_path, second_group):
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/grouped-csv-summary",
            data={"group_column": "区域", "group_column_2": second_group, "metric_column": "销售额"},
            files=_csv_file(),
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["group_columns"] == ["区域"]
    assert all(item["group_values"] == [item["group"]] for item in result["groups"])
    assert result["skipped_rows"] == 0


@pytest.mark.parametrize("endpoint", SUMMARY_ENDPOINTS)
def test_grouped_csv_summary_rejects_duplicate_group_columns_on_all_exports(tmp_path, endpoint):
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            endpoint,
            data={"group_column": "区域", "group_column_2": " 区域 ", "metric_column": "销售额"},
            files=_csv_file(),
        )
    _assert_chinese_error(response)
    assert "分组" in response.json()["detail"]
    assert any(word in response.json()["detail"] for word in ("相同", "重复"))


@pytest.mark.parametrize("endpoint", SUMMARY_ENDPOINTS)
@pytest.mark.parametrize("bad_metric", ["", "无效", "NaN", "Infinity", "-Infinity", "sNaN"])
def test_grouped_csv_summary_rejects_bad_metrics_with_physical_line_and_column(
    tmp_path, monkeypatch, endpoint, bad_metric,
):
    pdf_documents = []
    monkeypatch.setattr(
        "report_workbench.app.export_pdf",
        lambda document: pdf_documents.append(document) or b"%PDF-unexpected",
    )
    content = (
        "区域,销售额,渠道\n"
        "\n"
        '"华\n东",10,直营\n'
        "\n"
        f"华南,{bad_metric},代理\n"
        "华北,20,代理\n"
    ).encode("utf-8")
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            endpoint,
            data={"group_column": "区域", "group_column_2": "渠道", "metric_column": "销售额"},
            files=_csv_file(content),
        )
    _assert_chinese_error(response)
    detail = response.json()["detail"]
    assert re.search(r"第\s*6\s*行", detail), detail
    assert re.search(r"第\s*2\s*列", detail), detail
    assert "销售额" in detail
    assert response.headers["content-type"] == "application/json"
    assert "content-disposition" not in response.headers
    assert pdf_documents == []


def test_grouped_csv_summary_rejects_missing_column_and_no_numeric_rows_in_chinese(tmp_path):
    no_numeric_values = "区域,销售额\n华东,无效\n华南,\n".encode("utf-8")
    with TestClient(create_app(tmp_path)) as client:
        missing_column = client.post(
            "/api/grouped-csv-summary",
            data={"group_column": "不存在的列", "metric_column": "销售额"},
            files=_csv_file(),
        )
        _assert_chinese_error(missing_column)

        missing_second_column = client.post(
            "/api/grouped-csv-summary",
            data={"group_column": "区域", "group_column_2": "不存在的列", "metric_column": "销售额"},
            files=_csv_file(),
        )
        _assert_chinese_error(missing_second_column)
        assert "不存在的列" in missing_second_column.json()["detail"]

        no_numeric_rows = client.post(
            "/api/grouped-csv-summary",
            data={"group_column": "区域", "metric_column": "销售额"},
            files=_csv_file(no_numeric_values),
        )
        _assert_chinese_error(no_numeric_rows)


def test_grouped_csv_summary_pdf_export_renders_chinese_totals_and_attachment(tmp_path, monkeypatch):
    pdf_documents = []
    monkeypatch.setattr(
        "report_workbench.app.export_pdf",
        lambda document: pdf_documents.append(document) or b"%PDF-test",
    )
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/grouped-csv-summary/export.pdf",
            data={"group_column": "区域", "metric_column": "销售额"},
            files=_csv_file(),
        )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    content_disposition = response.headers["content-disposition"]
    assert f"filename*=UTF-8''{quote('分组汇总-sales.pdf', safe='')}" in content_disposition
    assert 'filename="grouped-summary.pdf"' in content_disposition
    assert response.content == b"%PDF-test"
    assert len(pdf_documents) == 1
    for expected in (
        "CSV 分组汇总报告",
        "华东",
        "华南",
        "华北",
        "30",
        "5",
        "总计",
        "42",
        "10.5",
    ):
        assert expected in pdf_documents[0]


def test_grouped_csv_summary_html_export_is_standalone_and_escapes_content(tmp_path):
    content = (
        "区域<组>,销售额,渠道\n"
        '<img src=x onerror="alert(1)">,10,直营&代理\n'
        "华南,20,代理\n"
    ).encode("utf-8")
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/grouped-csv-summary/export.html",
            data={
                "group_column": "区域<组>",
                "group_column_2": "渠道",
                "metric_column": "销售额",
            },
            files={"file": ("sales.csv", content, "text/csv")},
        )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    content_disposition = response.headers["content-disposition"]
    assert "attachment;" in content_disposition
    assert ".html" in content_disposition
    assert response.headers["x-content-type-options"] == "nosniff"

    document = response.text
    assert document.lstrip().lower().startswith("<!doctype html>")
    assert '<html lang="zh-CN">' in document
    assert "<title>CSV 分组汇总报告</title>" in document
    assert re.search(r"<h1(?:\s[^>]*)?>CSV 分组汇总报告</h1>", document)
    assert "区域&lt;组&gt;" in document
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in document
    assert "直营&amp;代理" in document
    assert "<img" not in document
    scripts = re.findall(r"<script\b[^>]*>.*?</script\s*>", document, re.IGNORECASE | re.DOTALL)
    assert scripts == [f'<script id="report-search-script">{SEARCH_SCRIPT}</script>']
    assert re.search(r"<th>区域&lt;组&gt;</th>\s*<th>渠道</th>", document)
    assert re.search(r"<td>2</td>\s*<td>30</td>\s*<td>15</td>", document)
    assert re.search(r"<td>1</td>\s*<td>10</td>\s*<td>10</td>", document)
    assert re.search(r"<td>1</td>\s*<td>20</td>\s*<td>20</td>", document)
    assert "<style>" in document
    assert not re.search(r"<(?:link|iframe|object|embed|img)\b", document, re.IGNORECASE)
    assert not re.search(r"(?:src|href)\s*=\s*[\"']?https?://", document, re.IGNORECASE)


def test_grouped_csv_summary_pdf_export_rejects_invalid_and_non_numeric_data(tmp_path):
    no_numeric_values = "区域,销售额\n华东,无效\n华南,\n".encode("utf-8")
    with TestClient(create_app(tmp_path)) as client:
        invalid_column = client.post(
            "/api/grouped-csv-summary/export.pdf",
            data={"group_column": "不存在的列", "metric_column": "销售额"},
            files=_csv_file(),
        )
        _assert_chinese_error(invalid_column)
        assert "不存在的列" in invalid_column.json()["detail"]

        no_numeric_rows = client.post(
            "/api/grouped-csv-summary/export.pdf",
            data={"group_column": "区域", "metric_column": "销售额"},
            files=_csv_file(no_numeric_values),
        )
        _assert_chinese_error(no_numeric_rows)
        assert "数值" in no_numeric_rows.json()["detail"]
