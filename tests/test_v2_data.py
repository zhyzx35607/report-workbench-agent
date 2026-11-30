from __future__ import annotations

import base64
import csv
import io
import json
import sqlite3
from tempfile import NamedTemporaryFile
from decimal import Decimal

import pytest

from report_workbench.analytics import (
    analyze_table, correlation_matrix, describe, detect_outliers, linear_regression,
    moving_average, pareto, period_changes,
)
from report_workbench.connectors import (
    MAX_COLUMNS, MAX_ROWS, csv_table, json_table, load_tables, tables_for_source,
)
from report_workbench.sql_sandbox import run_readonly_query


def source(name, kind, content):
    return {"name": name, "kind": kind, "content": content}


def data_tables():
    return load_tables([
        source("records.csv", "csv", "customer,amount\na,9007199254740993.1\nb,0.2\na,0.2"),
        source("lookup.json", "json", '[{"customer":"a","segment":"x"},{"customer":"b","segment":"y"}]'),
    ])


def test_csv_preserves_header_order_and_line_indexes():
    table = csv_table("A Data", "source.csv", "id, amount\n1, 0.10\n\n2,3\n")
    assert table.columns == ("id", "amount")
    assert table.rows == (("1", "0.10"), ("2", "3"))
    assert table.line_numbers == (2, 4)


def test_csv_bom_and_nulls():
    table = csv_table("x", "x.csv", "\ufeffa,b\n1,\n2,word")
    assert table.rows == (("1", None), ("2", "word"))


@pytest.mark.parametrize("text", ["", "a,a\n1,2", ",b\n1,2", "a\n", "a\n1,2", "a\n1\n\""])
def test_csv_rejects_malformed_tables(text):
    with pytest.raises(ValueError):
        csv_table("bad", "bad.csv", text)


def test_csv_rejects_overwide_header():
    with pytest.raises(ValueError):
        csv_table("bad", "bad.csv", ",".join(f"c{i}" for i in range(MAX_COLUMNS + 1)) + "\n" + ",".join("x" for _ in range(MAX_COLUMNS + 1)))


def test_csv_rejects_too_many_rows():
    content = "a\n" + "1\n" * (MAX_ROWS + 1)
    with pytest.raises(ValueError, match="50000"):
        csv_table("bad", "bad.csv", content)


def test_json_array_unions_sparse_keys():
    table = json_table("rows", "data.json", '[{"a":1},{"b":2}]')
    assert table.columns == ("a", "b")
    assert table.rows == ((Decimal("1"), None), (None, Decimal("2")))


@pytest.mark.parametrize("text", ["1", "null", "[]", '[{"x":{"z":1}}]', '[{"a":1,"a":2}]', '[NaN]'])
def test_json_rejects_invalid_records(text):
    with pytest.raises(ValueError):
        json_table("rows", "data.json", text)


def test_jsonl_preserves_physical_source_lines():
    table = json_table("rows", "data.jsonl", '{"a":1}\n\n{"a":2}', lines=True)
    assert table.line_numbers == (1, 3)


def test_collection_loads_sheets_and_disambiguates_names():
    tables = load_tables([source("book.json", "sheets", '{"Revenue":"id,v\\na,1","revenue":"id,v\\nb,2"}')])
    assert [table.name for table in tables] == ["revenue", "revenue_2"]


def test_json_collection_rejects_non_text_sheet():
    with pytest.raises(ValueError):
        tables_for_source(source("book", "sheets", '{"one": 3}'))


def test_unknown_text_connector_is_ignored():
    assert tables_for_source(source("notes.md", "md", "# note")) == []


def test_load_tables_caps_aggregate_input_size():
    with pytest.raises(ValueError, match="4 MiB"):
        load_tables([source("notes", "txt", "x" * (4 * 1024 * 1024 + 1))])


def snapshot_sqlite(*, float_cell=False):
    with NamedTemporaryFile(suffix=".db") as target:
      with sqlite3.connect(target.name) as db:
          db.execute("create table ledger(id text, amount)")
          db.execute("insert into ledger values (?, ?)", ("a", 1.2 if float_cell else "9007199254740993.1"))
          db.execute("create table lookup(id text, tag text)")
          db.execute("insert into lookup values ('a', 'test')")
      target.seek(0)
      return base64.b64encode(target.read()).decode()


def test_snapshot_import_is_read_only_and_preserves_text_amount():
    tables = tables_for_source(source("snapshot.sqlite", "sqlite", snapshot_sqlite()))
    result = run_readonly_query(tables, "select decimal_sum(amount) from ledger")
    assert result["rows"] == [["9007199254740993.1"]]


def test_snapshot_rejects_float_values():
    with pytest.raises(ValueError, match="REAL"):
        tables_for_source(source("snapshot.sqlite", "sqlite", snapshot_sqlite(float_cell=True)))


def test_snapshot_rejects_non_sqlite_bytes():
    with pytest.raises(ValueError):
        tables_for_source(source("snapshot", "sqlite", "aGVsbG8="))


def test_joined_readonly_query_exact_decimal_aggregation():
    result = run_readonly_query(data_tables(), """select lookup.segment,
        decimal_sum(records.amount) as amount from records join lookup using(customer)
        group by lookup.segment order by lookup.segment""")
    assert result["columns"] == ["segment", "amount"]
    assert result["rows"] == [["x", "9007199254740993.3"], ["y", "0.2"]]


def test_readonly_query_returns_metadata_and_caps_rows():
    result = run_readonly_query(data_tables(), "select * from records", limit=2)
    assert len(result["rows"]) == 2 and result["truncated"] is True
    assert "Decimal" in result["numeric_policy"]


@pytest.mark.parametrize("query", [
    "delete from records", "update records set amount='4'", "insert into records values(1,2)",
    "drop table records", "create table rogue(x)", "attach database 'x' as x",
    "pragma table_list", "select load_extension('x')", "select writefile('x','x')",
    "select * from sqlite_master", "select * from pragma_table_info('records')",
    "select 1; select 2", "with recursive x as(select 1 union all select 1 from x) select * from x",
    "select random() from records", "select 1.25 from records", "select 9223372036854775808",
])
def test_sql_sandbox_rejects_non_allowlisted_statements(query):
    with pytest.raises(ValueError):
        run_readonly_query(data_tables(), query)


def test_sql_sandbox_rejects_unknown_table():
    with pytest.raises(ValueError):
        run_readonly_query(data_tables(), "select * from other")


def test_sql_sandbox_rejects_limit_out_of_range():
    for value in (0, 201, True):
        with pytest.raises(ValueError):
            run_readonly_query(data_tables(), "select * from records", limit=value)


def test_sql_sandbox_rejects_timeout_out_of_range():
    for value in (0, 2.1, float("inf"), True):
        with pytest.raises(ValueError):
            run_readonly_query(data_tables(), "select * from records", timeout=value)


def test_sql_sandbox_cancellation_checked():
    with pytest.raises(ValueError, match="cancelled"):
        run_readonly_query(data_tables(), "select * from records", cancelled=lambda: True)


def test_decimal_functions_are_exact():
    result = run_readonly_query(data_tables(), """select decimal_add('0.1', '0.2'),
        decimal_div('1', '8'), decimal_cmp('0.10', '0.1')""")
    assert result["rows"] == [["0.3", "0.125", 0]]


def test_decimal_division_by_zero_is_null():
    result = run_readonly_query(data_tables(), "select decimal_div('5','0')")
    assert result["rows"] == [[None]]


@pytest.mark.parametrize("values,total,median", [
    ([1], "1", "1"), ([1, 2], "3", "1.5"), ([1, 2, 3], "6", "2"),
    ([0, 0, 0], "0", "0"), (["0.1", "0.2"], "0.3", "0.15"),
])
def test_describe_exact_core_statistics(values, total, median):
    result = describe(values)
    assert result["total"] == Decimal(total)
    assert result["median"] == Decimal(median)


def test_describe_percentiles_iqr_skew_and_kurtosis():
    result = describe([1, 2, 3, 4])
    assert result["quantiles"]["p25"] == Decimal("1.75")
    assert result["iqr"] == Decimal("1.5")
    assert result["skewness"] == 0
    assert result["excess_kurtosis"] == Decimal("-1.36")


def test_describe_rejects_empty_and_nonfinite_values():
    for values in ([], ["NaN"], [float("inf")], [True]):
        with pytest.raises(ValueError):
            describe(values)


@pytest.mark.parametrize("method", ["iqr", "modified_zscore"])
def test_outlier_finding_preserves_line_and_original_record(method):
    records = [{"x": value, "label": label} for value, label in
               zip([1, 1, 1, 1, 100], ["a", "b", "c", "d", "edge"])]
    found = detect_outliers(records, "x", method=method, line_numbers=[2, 3, 4, 5, 9])
    assert found[0]["line"] == 9
    assert found[0]["record"]["label"] == "edge"
    assert found[0]["value"] == 100


def test_zscore_identifies_deviation_when_threshold_is_met():
    records = [{"x": value, "label": str(i)} for i, value in enumerate([0, 1, 1, 2, 100])]
    found = detect_outliers(records, "x", method="zscore", threshold=Decimal("1.7"))
    assert found[0]["record"]["label"] == "4"


def test_outlier_empty_series_and_no_outlier():
    assert detect_outliers([], "x") == []
    assert detect_outliers([{"x": 1}, {"x": 1}], "x") == []


@pytest.mark.parametrize("method", ["pearson", "spearman"])
def test_correlation_perfect_and_pairwise_missing(method):
    matrix = correlation_matrix({"a": [1, 2, 3], "b": [2, 4, None]}, method=method)
    assert matrix["a"]["b"] == 1


def test_correlation_tied_spearman_ranks():
    assert correlation_matrix({"a": [1, 1, 2], "b": [1, 2, 2]}, method="spearman")["a"]["b"] == Decimal("0.5")


def test_correlation_constant_or_too_short_is_undefined():
    assert correlation_matrix({"a": [1], "b": [1]})["a"]["b"] is None
    assert correlation_matrix({"a": [1, 1], "b": [2, 3]})["a"]["b"] is None


def test_correlation_checks_aligned_lengths_and_method():
    with pytest.raises(ValueError):
        correlation_matrix({"a": [1], "b": [1, 2]})
    with pytest.raises(ValueError):
        correlation_matrix({"a": [1]}, method="kendall")


def test_period_changes_exact_mom_yoy_and_missing_baselines():
    rows = period_changes({"2024-01": "10.00", "2024-02": "12", "2025-01": "15"})
    assert rows[1]["mom"]["delta"] == Decimal(2)
    assert rows[2]["yoy"]["rate"] == Decimal(".5")
    assert rows[0]["mom"]["baseline"] is None


@pytest.mark.parametrize("period", ["2024-13", "24-01", "0000-01"])
def test_period_changes_rejects_bad_calendar(period):
    with pytest.raises(ValueError):
        period_changes({period: 1})


def test_period_changes_zero_base_has_no_rate():
    assert period_changes({"2024-01": 0, "2024-02": 1})[1]["mom"]["rate"] is None


def test_pareto_sort_and_classify():
    rows = pareto({"a": 60, "b": 30, "c": 10})
    assert [row["label"] for row in rows] == ["a", "b", "c"]
    assert [row["class"] for row in rows] == ["A", "A", "B"]
    assert rows[-1]["cumulative"] == 1


def test_pareto_zero_and_tie_are_deterministic():
    assert pareto({"x": 0, "y": 0}) == []
    assert [row["label"] for row in pareto({"y": 1, "x": 1})] == ["x", "y"]


def test_pareto_rejects_invalid_weights_and_thresholds():
    for values, a, b in [({"x": -1}, ".8", ".95"), ({"x": 1}, ".95", ".8")]:
        with pytest.raises(ValueError):
            pareto(values, a=a, b=b)


def test_linear_regression_line_and_residual_evidence():
    result = linear_regression([1, 2, 3], [3, 5, 7])
    assert result["slope"] == 2
    assert result["intercept"] == 1
    assert result["r_squared"] == 1
    assert [r["residual"] for r in result["residuals"]] == [0, 0, 0]


def test_linear_regression_rejects_invalid_predictors():
    for xs, ys in [([1], [1]), ([1, 1], [2, 3]), ([1, 2], [1])]:
        with pytest.raises(ValueError):
            linear_regression(xs, ys)


def test_moving_average_complete_windows_and_missing_data():
    assert moving_average([1, 2, 3, 4], 3) == [None, None, Decimal(2), Decimal(3)]
    assert moving_average([1, None, 3, 4], 2) == [None, None, None, Decimal("3.5")]


def test_moving_average_rejects_invalid_window():
    for window in (0, -1, 1.2, True):
        with pytest.raises(ValueError):
            moving_average([1, 2], window)


def test_table_summary_preserves_decimal_totals_and_bounds_samples():
    table = data_tables()[0]
    result = analyze_table(table)
    amount = next(col for col in result["columns"] if col["name"] == "amount")
    assert amount["total"] == "9007199254740993.5"
    assert result["rows"] == 3
    assert len(result["charts"][0]["points"]) <= 24
    assert "analytics" in result
