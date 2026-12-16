from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient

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
