import csv
import io

import pytest

from report_workbench_agent.csv_crosstab import cross_tabulate, inspect_csv, render_csv
from report_workbench_agent.csv_crosstab import core


def test_inspect_csv_reports_columns_count_and_preview():
    inspected = inspect_csv("区域,渠道,金额\n华东,直营,10\n华南,代理,5\n")

    assert inspected == {
        "columns": ["区域", "渠道", "金额"],
        "row_count": 2,
        "preview": [["华东", "直营", "10"], ["华南", "代理", "5"]],
    }


def test_cross_tabulate_counts_rows_without_numeric_column():
    result = cross_tabulate(
        "区域,渠道\n华东,直营\n华东,直营\n华南,代理\n,直营\n",
        "区域",
        "渠道",
        "count",
    )

    assert result["column_values"] == ["直营", "代理"]
    assert result["rows"] == [
        {"row_value": "华东", "cells": [2, 0], "total": 2},
        {"row_value": "华南", "cells": [0, 1], "total": 1},
    ]
    assert result["column_totals"] == [2, 1]
    assert result["grand_total"] == 3
    assert result["row_count"] == 4
    assert result["skipped_rows"] == 1
    assert result["value_column"] is None


@pytest.mark.parametrize("column_column", ["区域", " 区域 "])
def test_cross_tabulate_rejects_identical_dimensions(column_column):
    with pytest.raises(ValueError, match="行字段和列字段不能相同"):
        cross_tabulate("区域,渠道\n华东,直营\n", "区域", column_column, "count")


@pytest.mark.parametrize("aggregation", ["count", "sum"])
def test_cross_tabulate_rejects_matrix_over_cell_limit(monkeypatch, aggregation):
    monkeypatch.setattr(core, "MAX_CELLS", 3)

    with pytest.raises(ValueError, match="请选择分类更少的字段"):
        cross_tabulate(
            "区域,渠道,金额\n华东,直营,10\n华南,代理,5\n",
            "区域",
            "渠道",
            aggregation,
            "金额",
        )


@pytest.mark.parametrize("aggregation", ["count", "sum"])
def test_cross_tabulate_accepts_matrix_at_cell_limit(monkeypatch, aggregation):
    monkeypatch.setattr(core, "MAX_CELLS", 4)

    result = cross_tabulate(
        "区域,渠道,金额\n华东,直营,10\n华南,代理,5\n",
        "区域",
        "渠道",
        aggregation,
        "金额",
    )

    assert len(result["rows"]) * len(result["column_values"]) == 4
    assert result["grand_total"] == (2 if aggregation == "count" else "15")


def test_cross_tabulate_sums_only_finite_decimals_exactly():
    result = cross_tabulate(
        "区域,渠道,金额\n"
        "华东,直营,0.1\n"
        "华东,直营,0.2\n"
        "华东,代理,1e2\n"
        "华南,直营,NaN\n"
        "华南,,4\n",
        "区域",
        "渠道",
        "sum",
        "金额",
    )

    assert result["column_values"] == ["直营", "代理"]
    assert result["rows"] == [
        {"row_value": "华东", "cells": ["0.3", "100"], "total": "100.3"},
    ]
    assert result["column_totals"] == ["0.3", "100"]
    assert result["grand_total"] == "100.3"
    assert result["row_count"] == 5
    assert result["skipped_rows"] == 2


def test_cross_tabulate_preserves_precision_across_cell_totals():
    result = cross_tabulate(
        "区域,渠道,金额\n华东,大额,10000000000000000000000000000\n华东,小额,1\n",
        "区域",
        "渠道",
        "sum",
        "金额",
    )

    assert result["rows"][0]["total"] == "10000000000000000000000000001"
    assert result["grand_total"] == "10000000000000000000000000001"


def test_render_csv_exports_categories_and_totals():
    result = cross_tabulate(
        "区域,渠道,金额\n华东,直营,10\n华东,代理,5\n",
        "区域",
        "渠道",
        "sum",
        "金额",
    )

    exported = list(csv.reader(io.StringIO(render_csv(result))))

    assert exported == [
        ["区域", "直营", "代理", "合计"],
        ["华东", "10", "5", "15"],
        ["合计", "10", "5", "15"],
    ]
