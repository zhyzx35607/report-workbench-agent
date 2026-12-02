import json

import pytest

from src.query_planner import (
    Budget,
    ColumnSchema,
    Filter,
    Join,
    QueryRequest,
    Schema,
    TableSchema,
    build_plan,
)


@pytest.fixture
def schema():
    return Schema((
        TableSchema("orders", 10_000, (ColumnSchema("id", 10_000, False, 8),
                                          ColumnSchema("region", 8, False, 12),
                                          ColumnSchema("customer_id", 2_000, False, 8))),
        TableSchema("customers", 2_000, (ColumnSchema("id", 2_000, False, 8),
                                             ColumnSchema("tier", 4, False, 8))),
    ))


def test_normalization_is_deterministic_and_costs_use_stats(schema):
    left = QueryRequest("orders", (Filter("region", "eq", "west"),),
                        ("id", "region"), ("region",))
    right = QueryRequest("orders", (Filter("region", "eq", "west"),),
                         ("region", "id"), ("region",))
    first, second = build_plan(left, schema), build_plan(right, schema)
    assert first.cost.scanned_rows == 10_000
    assert first.cost.intermediate_rows == 1_250
    assert first.to_json() == second.to_json()


def test_invalid_fields_and_join_bounds(schema):
    with pytest.raises(ValueError, match="Unknown query column"):
        build_plan(QueryRequest("orders", projections=("password",)), schema)
    with pytest.raises(ValueError, match="Invalid join columns"):
        build_plan(QueryRequest("orders", joins=(Join("customers", "missing", "id"),)), schema)
    with pytest.raises(ValueError, match="At most three"):
        QueryRequest("orders", joins=tuple(Join(f"t{i}", "id", "id") for i in range(4)))


def test_budget_rejection_is_machine_readable(schema):
    plan = build_plan(QueryRequest("orders", group_by=("region",)), schema,
                      Budget(max_scanned_rows=999, max_aggregation_bytes=10))
    assert not plan.allowed
    assert {d.code for d in plan.diagnostics} == {"scan_budget_exceeded", "aggregation_memory_exceeded"}
    assert json.loads(plan.to_json())["allowed"] is False


def test_join_estimate_is_bounded_by_join_budget(schema):
    plan = build_plan(QueryRequest("orders", joins=(Join("customers", "customer_id", "id"),)),
                      schema, Budget(max_join_count=1))
    assert plan.cost.intermediate_rows == 10_000
    assert plan.allowed


def test_input_validation():
    with pytest.raises(ValueError, match="Invalid column"):
        ColumnSchema("x; DROP TABLE", 1)
    with pytest.raises(ValueError, match="distinct_count"):
        ColumnSchema("x", -1)
