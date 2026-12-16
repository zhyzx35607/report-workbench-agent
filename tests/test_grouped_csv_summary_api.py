from __future__ import annotations

import csv
import io
from io import BytesIO
from urllib.parse import quote

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from report_workbench.app import create_app


CSV_CONTENT = (
    "区域,销售额,渠道\n"
    "华东,10,直营\n"
    "华东,20,直营\n"
    "华南,5,代理\n"
    "华北,无效,代理\n"
).encode("utf-8")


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
        assert result["row_count"] == 4
        assert result["skipped_rows"] == 1
        assert result["totals"] == {
            "count": 3,
            "total": "35",
            "average": "11.66666666666666666666666667",
        }
        groups = {row["group"]: row for row in result["groups"]}
        assert groups == {
            "华东": {"group": "华东", "count": 2, "total": "30", "average": "15"},
            "华南": {"group": "华南", "count": 1, "total": "5", "average": "5"},
        }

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
        }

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
            for row in sheet.iter_rows(min_row=3, max_row=4)
        ]
        assert data_rows == [
            ("华东", 2, 30, 15),
            ("华南", 1, 5, 5),
        ]
        for row_number in (3, 4):
            assert all(
                sheet.cell(row=row_number, column=column).data_type == "n"
                for column in (2, 3, 4)
            )


def test_grouped_csv_summary_rejects_missing_column_and_no_numeric_rows_in_chinese(tmp_path):
    no_numeric_values = "区域,销售额\n华东,无效\n华南,\n".encode("utf-8")
    with TestClient(create_app(tmp_path)) as client:
        missing_column = client.post(
            "/api/grouped-csv-summary",
            data={"group_column": "不存在的列", "metric_column": "销售额"},
            files=_csv_file(),
        )
        _assert_chinese_error(missing_column)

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
        "30",
        "5",
        "总计",
        "35",
        "11.66666666666666666666666667",
    ):
        assert expected in pdf_documents[0]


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
