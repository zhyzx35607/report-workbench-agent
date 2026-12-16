from __future__ import annotations

import csv
import io
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from report_workbench.app import create_app


CSV_CONTENT = (
    "区域,渠道,销售额\n"
    "华东,直营,10\n"
    "华东,直营,20\n"
    "华东,代理,5\n"
    "华南,直营,7\n"
    "华南,代理,8\n"
    "华南,代理,2\n"
).encode("utf-8")

CSV_WITH_INVALID_VALUE = CSV_CONTENT + "华南,代理,无效\n".encode("utf-8")
CSV_WITHOUT_VALID_ROWS = "区域,渠道,销售额\n华东,直营,无效\n".encode("utf-8")
MALFORMED_CSV = '区域,渠道,销售额\n"华东,直营,10\n'.encode("utf-8")


def _csv_file(content: bytes = CSV_CONTENT):
    return {"file": ("sales.csv", content, "text/csv")}


def _number(value) -> Decimal:
    return Decimal(str(value))


def _assert_chinese_error(response):
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert isinstance(detail, str)
    assert any("\u4e00" <= character <= "\u9fff" for character in detail)


def _assert_totals(result, expected_rows, expected_column_totals, grand_total):
    rows = {row["row_value"]: row for row in result["rows"]}

    assert set(rows) == set(expected_rows)
    for row_value, expected_cells in expected_rows.items():
        row = rows[row_value]
        assert isinstance(row["cells"], list)
        assert [_number(value) for value in row["cells"]] == [
            Decimal(value) for value in expected_cells
        ]
        assert _number(row["total"]) == sum(
            (Decimal(value) for value in expected_cells), Decimal(0)
        )

    assert isinstance(result["column_totals"], list)
    assert [_number(value) for value in result["column_totals"]] == [
        Decimal(value) for value in expected_column_totals
    ]
    assert _number(result["grand_total"]) == Decimal(grand_total)


def test_csv_crosstab_columns_and_count_preview(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        columns = client.post(
            "/api/csv-crosstab/columns",
            files=_csv_file(),
        )
        assert columns.status_code == 200, columns.text
        assert columns.json()["columns"] == ["区域", "渠道", "销售额"]

        response = client.post(
            "/api/csv-crosstab",
            data={
                "row_column": "区域",
                "column_column": "渠道",
                "aggregation": "count",
                "value_column": "销售额",
            },
            files=_csv_file(),
        )
        assert response.status_code == 200, response.text
        result = response.json()

    assert {
        "row_column",
        "column_column",
        "aggregation",
        "value_column",
        "column_values",
        "rows",
        "column_totals",
        "grand_total",
        "row_count",
        "skipped_rows",
    } <= set(result)
    assert result["row_column"] == "区域"
    assert result["column_column"] == "渠道"
    assert result["aggregation"] == "count"
    assert result["value_column"] == "销售额"
    assert result["column_values"] == ["直营", "代理"]
    assert result["row_count"] == 6
    assert result["skipped_rows"] == 0
    _assert_totals(
        result,
        {
            "华东": ["2", "1"],
            "华南": ["1", "2"],
        },
        ["3", "3"],
        "6",
    )


def test_csv_crosstab_sum_export_round_trip_and_chinese_validation_error(tmp_path):
    form = {
        "row_column": "区域",
        "column_column": "渠道",
        "aggregation": "sum",
        "value_column": "销售额",
    }

    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/csv-crosstab",
            data=form,
            files=_csv_file(CSV_WITH_INVALID_VALUE),
        )
        assert response.status_code == 200, response.text
        result = response.json()

        assert result["row_column"] == "区域"
        assert result["column_column"] == "渠道"
        assert result["aggregation"] == "sum"
        assert result["value_column"] == "销售额"
        assert result["column_values"] == ["直营", "代理"]
        assert result["row_count"] == 7
        assert result["skipped_rows"] == 1
        _assert_totals(
            result,
            {
                "华东": ["30", "5"],
                "华南": ["7", "10"],
            },
            ["37", "15"],
            "52",
        )

        exported = client.post(
            "/api/csv-crosstab/export",
            data=form,
            files=_csv_file(CSV_WITH_INVALID_VALUE),
        )
        assert exported.status_code == 200, exported.text
        exported_rows = list(
            csv.reader(io.StringIO(exported.content.decode("utf-8-sig")))
        )

    assert exported_rows == [
        ["区域", "直营", "代理", "合计"],
        ["华东", "30", "5", "35"],
        ["华南", "7", "10", "17"],
        ["合计", "37", "15", "52"],
    ]


@pytest.mark.parametrize(
    "endpoint",
    ["/api/csv-crosstab", "/api/csv-crosstab/export"],
    ids=["preview", "export"],
)
@pytest.mark.parametrize(
    ("data", "content"),
    [
        pytest.param({}, None, id="missing-file"),
        pytest.param({"row_column": "区域"}, CSV_CONTENT, id="missing-fields"),
        pytest.param(
            {"row_column": "区域", "column_column": "区域"},
            CSV_CONTENT,
            id="same-fields",
        ),
        pytest.param(
            {"row_column": "不存在的列", "column_column": "渠道"},
            CSV_CONTENT,
            id="unknown-field",
        ),
        pytest.param(
            {
                "row_column": "区域",
                "column_column": "渠道",
                "aggregation": "sum",
            },
            CSV_CONTENT,
            id="sum-without-value-field",
        ),
        pytest.param(
            {
                "row_column": "区域",
                "column_column": "渠道",
                "aggregation": "sum",
                "value_column": "不存在的列",
            },
            CSV_CONTENT,
            id="unknown-value-field",
        ),
        pytest.param(
            {
                "row_column": "区域",
                "column_column": "渠道",
                "aggregation": "sum",
                "value_column": "销售额",
            },
            CSV_WITHOUT_VALID_ROWS,
            id="no-valid-rows",
        ),
        pytest.param(
            {
                "row_column": "区域",
                "column_column": "渠道",
                "aggregation": "average",
            },
            CSV_CONTENT,
            id="invalid-aggregation",
        ),
        pytest.param(
            {"row_column": "区域", "column_column": "渠道"},
            MALFORMED_CSV,
            id="malformed-csv",
        ),
        pytest.param(
            {"row_column": "区域", "column_column": "渠道"},
            b"\xff\xfe",
            id="invalid-utf8",
        ),
    ],
)
def test_csv_crosstab_preview_and_export_reject_invalid_requests(
    tmp_path, endpoint, data, content
):
    request = {"data": data}
    if content is not None:
        request["files"] = _csv_file(content)

    with TestClient(create_app(tmp_path)) as client:
        response = client.post(endpoint, **request)

    _assert_chinese_error(response)
