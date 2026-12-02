from decimal import Decimal
import json
from pathlib import Path

import pytest

from report_workbench.query import Batch, QueryError, execute


SCHEMA = [
    {"name": "region", "type": "string", "nullable": False},
    {"name": "sales", "type": "decimal"},
    {"name": "units", "type": "integer"},
]
ROWS = [
    {"region": "West", "sales": "12.50", "units": 2},
    {"region": "East", "sales": "8.00", "units": 1},
    {"region": "West", "sales": "7.50", "units": 3},
    {"region": "East", "sales": None, "units": 4},
]


def test_filter_projection_and_deterministic_group_aggregates():
    batch = Batch.from_rows(SCHEMA, ROWS)
    filtered = execute(batch, {"select": ["region", "units"],
                               "where": {"op": "gt", "column": "units", "value": 1}})
    assert filtered["rows"] == [
        {"region": "West", "units": 2}, {"region": "West", "units": 3},
        {"region": "East", "units": 4}]
    result = execute(batch, {"group_by": ["region"], "aggregates": [
        {"function": "count", "as": "rows"}, {"function": "sum", "column": "sales"},
        {"function": "min", "column": "sales"}, {"function": "max", "column": "sales"},
        {"function": "avg", "column": "sales"}]})
    assert result["rows"] == [
        {"region": "East", "rows": 2, "sum_sales": Decimal("8.00"),
         "min_sales": Decimal("8.00"), "max_sales": Decimal("8.00"), "avg_sales": Decimal("8.00")},
        {"region": "West", "rows": 2, "sum_sales": Decimal("20.00"),
         "min_sales": Decimal("7.50"), "max_sales": Decimal("12.50"), "avg_sales": Decimal("10.00")}]
    assert result["counters"] == {"rows_scanned": 4, "rows_matched": 4, "groups": 2, "input_rows": 4}


def test_schema_and_row_limit_errors_are_structured():
    with pytest.raises(QueryError) as mismatch:
        Batch.from_rows(SCHEMA, [{**ROWS[0], "units": True}])
    assert mismatch.value.as_dict()["code"] == "type_mismatch"
    with pytest.raises(QueryError) as limit:
        Batch.from_rows(SCHEMA, ROWS, max_rows=3)
    assert limit.value.as_dict() == {"code": "row_limit", "message": "Input exceeds configured row limit of 3"}
    with pytest.raises(QueryError) as malformed:
        Batch.from_rows([{"name": "x", "type": "float"}], [{"x": 1}])
    assert malformed.value.as_dict()["code"] == "invalid_schema"


def test_committed_synthetic_query_matches_hand_computed_example():
    example = json.loads((Path(__file__).parents[1] / "examples" / "query_engine.json").read_text())
    result = execute(Batch.from_rows(example["schema"], example["rows"]), example["query"])
    assert [{key: str(value) if isinstance(value, Decimal) else value
             for key, value in row.items()} for row in result["rows"]] == example["expected"]
