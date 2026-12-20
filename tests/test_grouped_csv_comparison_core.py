from __future__ import annotations

import csv
import io

import pytest

from report_workbench_agent.grouped_csv_summary.comparison import (
    compare_grouped_csvs,
    render_csv,
    render_markdown,
)


def test_compare_grouped_csvs_aggregates_union_and_marks_missing_groups():
    previous = "区域,销售额\n华东,10\n华东,20\n华南,7\n持平,5\n"
    current = "地区,收入\n华东,35\n华北,3\n持平,5\n"

    result = compare_grouped_csvs(
        previous,
        current,
        "区域",
        "销售额",
        "地区",
        "收入",
    )

    assert result["rows"] == [
        {
            "group": "华东",
            "previous_total": "30",
            "current_total": "35",
            "difference": "5",
            "change_rate": "0.1666666666666666666666666667",
            "rate_status": "available",
            "status": "changed",
            "direction": "increased",
            "previous_group_present": True,
            "current_group_present": True,
            "previous_skipped_rows": 0,
            "current_skipped_rows": 0,
        },
        {
            "group": "华北",
            "previous_total": None,
            "current_total": "3",
            "difference": None,
            "change_rate": None,
            "rate_status": "missing_side",
            "status": "added",
            "direction": "not_comparable",
            "previous_group_present": False,
            "current_group_present": True,
            "previous_skipped_rows": 0,
            "current_skipped_rows": 0,
        },
        {
            "group": "华南",
            "previous_total": "7",
            "current_total": None,
            "difference": None,
            "change_rate": None,
            "rate_status": "missing_side",
            "status": "removed",
            "direction": "not_comparable",
            "previous_group_present": True,
            "current_group_present": False,
            "previous_skipped_rows": 0,
            "current_skipped_rows": 0,
        },
        {
            "group": "持平",
            "previous_total": "5",
            "current_total": "5",
            "difference": "0",
            "change_rate": "0",
            "rate_status": "available",
            "status": "unchanged",
            "direction": "unchanged",
            "previous_group_present": True,
            "current_group_present": True,
            "previous_skipped_rows": 0,
            "current_skipped_rows": 0,
        },
    ]
    assert [row["group"] for row in result["additions"]] == ["华北"]
    assert [row["group"] for row in result["exits"]] == ["华南"]
    assert "25%" in compare_grouped_csvs(
        "group,value\nA,100\n",
        "group,value\nA,125\n",
        "group",
        "value",
        "group",
        "value",
    )["markdown"]


def test_compare_grouped_csvs_calculates_difference_without_decimal_rounding():
    previous = "group,value\nA,10000000000000000000000000000000000000000000000000.00\n"
    current = "group,value\nA,10000000000000000000000000000000000000000000000000.01\n"

    result = compare_grouped_csvs(previous, current, "group", "value", "group", "value")

    assert result["rows"][0]["difference"] == "0.01"


@pytest.mark.parametrize(
    ("previous_total", "current_total", "expected_rate", "expected_percent"),
    [
        (
            "1",
            "123456789012345678901234567891",
            "123456789012345678901234567890",
            "12345678901234567890123456789000%",
        ),
        (
            "2",
            "2.24691357802469135780246913576",
            "0.12345678901234567890123456788",
            "12.345678901234567890123456788%",
        ),
        (
            "-2",
            "-1.75308642197530864219753086422",
            "-0.12345678901234567890123456789",
            "-12.345678901234567890123456789%",
        ),
        (
            "3",
            "3.37037036703703703670370370367",
            "0.12345678901234567890123456789",
            "12.345678901234567890123456789%",
        ),
        (
            "1125899906842624",
            "1125899906842625",
            "0.00000000000000088817841970012523233890533447265625",
            "0.000000000000088817841970012523233890533447265625%",
        ),
    ],
)
def test_compare_grouped_csvs_preserves_exact_terminating_change_rates(
    previous_total, current_total, expected_rate, expected_percent
):
    result = compare_grouped_csvs(
        f"group,value\nA,{previous_total}\n",
        f"group,value\nA,{current_total}\n",
        "group",
        "value",
        "group",
        "value",
    )

    assert result["rows"][0]["change_rate"] == expected_rate
    assert result["rows"][0]["rate_status"] == "available"
    exported = list(csv.DictReader(io.StringIO(result["csv"])))
    assert exported[0]["change_rate"] == expected_rate
    assert f"| {expected_percent} |" in result["markdown"]


def test_compare_grouped_csvs_preserves_repeating_change_rate_rounding():
    result = compare_grouped_csvs(
        "group,value\nA,6\n",
        "group,value\nA,7\n",
        "group",
        "value",
        "group",
        "value",
    )

    assert result["rows"][0]["change_rate"] == "0.1666666666666666666666666667"
    exported = list(csv.DictReader(io.StringIO(result["csv"])))
    assert exported[0]["change_rate"] == "0.1666666666666666666666666667"
    assert "| 16.66666666666666666666666667% |" in result["markdown"]


def test_compare_grouped_csvs_handles_zero_baseline_without_a_change_rate():
    result = compare_grouped_csvs(
        "group,value\nA,0\nB,-10\n",
        "group,value\nA,5\nB,-5\n",
        "group",
        "value",
        "group",
        "value",
    )
    rows = {row["group"]: row for row in result["rows"]}

    assert rows["A"]["difference"] == "5"
    assert rows["A"]["change_rate"] is None
    assert rows["A"]["rate_status"] == "zero_previous_value"
    assert rows["B"]["change_rate"] == "-0.5"
    assert rows["B"]["rate_status"] == "available"
    assert "不可计算（基期值为零）" in result["markdown"]


def test_compare_grouped_csvs_distinguishes_present_groups_with_missing_metrics():
    previous = "team,value\nA,10\nBoth,\nBoth,not-a-number\nOldOnly,5\nOldMissing,\n"
    current = "team,value\nA,\nBoth,\nNewOnly,3\nNewMissing,\n"

    result = compare_grouped_csvs(previous, current, "team", "value", "team", "value")
    rows = {row["group"]: row for row in result["rows"]}

    assert rows["A"]["status"] == "incomplete"
    assert rows["A"]["previous_total"] == "10"
    assert rows["A"]["current_total"] is None
    assert rows["A"]["difference"] is None
    assert rows["A"]["change_rate"] is None
    assert rows["A"]["rate_status"] == "missing_numeric_value"
    assert rows["A"]["direction"] == "not_comparable"
    assert rows["A"]["current_group_present"] is True
    assert rows["A"]["current_skipped_rows"] == 1

    assert rows["Both"]["status"] == "incomplete"
    assert rows["Both"]["previous_group_present"] is True
    assert rows["Both"]["current_group_present"] is True
    assert rows["Both"]["previous_skipped_rows"] == 2
    assert rows["OldOnly"]["status"] == "removed"
    assert rows["NewOnly"]["status"] == "added"
    assert rows["OldOnly"]["difference"] is None
    assert rows["OldOnly"]["change_rate"] is None
    assert rows["OldOnly"]["rate_status"] == "missing_side"
    assert rows["NewOnly"]["difference"] is None
    assert rows["NewOnly"]["change_rate"] is None
    assert rows["NewOnly"]["rate_status"] == "missing_side"
    assert rows["OldMissing"]["status"] == "incomplete"
    assert rows["OldMissing"]["difference"] is None
    assert rows["OldMissing"]["change_rate"] is None
    assert rows["OldMissing"]["rate_status"] == "missing_numeric_value"
    assert rows["OldMissing"]["direction"] == "not_comparable"
    assert rows["OldMissing"]["previous_group_present"] is True
    assert rows["OldMissing"]["current_group_present"] is False
    assert rows["OldMissing"]["previous_skipped_rows"] == 1
    assert rows["NewMissing"]["status"] == "incomplete"
    assert rows["NewMissing"]["difference"] is None
    assert rows["NewMissing"]["change_rate"] is None
    assert rows["NewMissing"]["rate_status"] == "missing_numeric_value"
    assert rows["NewMissing"]["direction"] == "not_comparable"
    assert rows["NewMissing"]["previous_group_present"] is False
    assert rows["NewMissing"]["current_group_present"] is True
    assert rows["NewMissing"]["current_skipped_rows"] == 1
    assert result["previous_skipped_rows"] == 3
    assert result["current_skipped_rows"] == 3
    assert "指标缺失（数据不完整）" in result["markdown"]
    assert [row["group"] for row in result["additions"]] == ["NewMissing", "NewOnly"]
    assert [row["group"] for row in result["exits"]] == ["OldMissing", "OldOnly"]
    assert "## 新增分组" in result["markdown"]
    assert "## 移除分组" in result["markdown"]
    assert "| NewMissing | — | — | 不可计算（指标缺失） |" in result["markdown"]
    assert "| OldMissing | — | — | 不可计算（指标缺失） |" in result["markdown"]
    assert "跳过行：基期 3 行，对比期 3 行" in result["markdown"]

    exported = {
        row["group"]: row for row in csv.DictReader(io.StringIO(result["csv"]))
    }
    assert exported["OldMissing"] == {
        "group": "OldMissing",
        "previous_filename": "基期.csv",
        "current_filename": "对比期.csv",
        "previous_group_column": "team",
        "previous_metric_column": "value",
        "current_group_column": "team",
        "current_metric_column": "value",
        "aggregation": "sum",
        "previous_total": "",
        "current_total": "",
        "difference": "",
        "change_rate": "",
        "rate_status": "missing_numeric_value",
        "status": "incomplete",
        "direction": "not_comparable",
        "previous_group_present": "True",
        "current_group_present": "False",
        "previous_skipped_rows": "1",
        "current_skipped_rows": "0",
    }
    assert exported["NewMissing"] == {
        "group": "NewMissing",
        "previous_filename": "基期.csv",
        "current_filename": "对比期.csv",
        "previous_group_column": "team",
        "previous_metric_column": "value",
        "current_group_column": "team",
        "current_metric_column": "value",
        "aggregation": "sum",
        "previous_total": "",
        "current_total": "",
        "difference": "",
        "change_rate": "",
        "rate_status": "missing_numeric_value",
        "status": "incomplete",
        "direction": "not_comparable",
        "previous_group_present": "False",
        "current_group_present": "True",
        "previous_skipped_rows": "0",
        "current_skipped_rows": "1",
    }


def test_compare_grouped_csvs_includes_rendered_markdown_and_csv():
    result = compare_grouped_csvs(
        "team,amount\nA|B,1\n",
        "team,amount\nA|B,2\n",
        "team",
        "amount",
        "team",
        "amount",
        "基期|数据.csv",
        "对比期.csv",
    )

    assert result["markdown"] == render_markdown(result)
    assert "A\\|B" in result["markdown"]
    assert "基期\\|数据.csv" in result["markdown"]
    assert "来源文件：" in result["markdown"]
    assert "分组字段：team，指标字段：amount" in result["markdown"]
    assert "汇总口径：分别按分组汇总指标字段之和后进行比较。" in result["markdown"]
    assert "100%" in result["markdown"]
    assert "有变化" in result["markdown"]
    exported = list(csv.DictReader(io.StringIO(result["csv"])))
    assert exported == [
        {
            "group": "A|B",
            "previous_filename": "基期|数据.csv",
            "current_filename": "对比期.csv",
            "previous_group_column": "team",
            "previous_metric_column": "amount",
            "current_group_column": "team",
            "current_metric_column": "amount",
            "aggregation": "sum",
            "previous_total": "1",
            "current_total": "2",
            "difference": "1",
            "change_rate": "1",
            "rate_status": "available",
            "status": "changed",
            "direction": "increased",
            "previous_group_present": "True",
            "current_group_present": "True",
            "previous_skipped_rows": "0",
            "current_skipped_rows": "0",
        }
    ]
    assert result["csv"] == render_csv(result)


def test_compare_grouped_csvs_keeps_summarizer_validation():
    with pytest.raises(ValueError, match="缺少分组字段"):
        compare_grouped_csvs(
            "area,value\nA,1\n",
            "area,value\nA,2\n",
            "missing",
            "value",
            "area",
            "value",
        )
