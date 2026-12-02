"""Typed planning for bounded report queries. Planning never executes SQL."""
from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_OPS = frozenset({"eq", "ne", "lt", "le", "gt", "ge", "in", "is_null", "not_null"})


def _name(value: str, label: str) -> None:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"Invalid {label}: {value!r}")


def _positive(value: int, label: str, *, zero: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < (0 if zero else 1):
        raise ValueError(f"{label} must be a {'nonnegative' if zero else 'positive'} integer")


@dataclass(frozen=True)
class ColumnSchema:
    name: str
    distinct_count: int
    nullable: bool = True
    bytes_per_value: int = 16

    def __post_init__(self):
        _name(self.name, "column")
        _positive(self.distinct_count, "distinct_count", zero=True)
        _positive(self.bytes_per_value, "bytes_per_value")


@dataclass(frozen=True)
class TableSchema:
    name: str
    row_count: int
    columns: tuple[ColumnSchema, ...]

    def __post_init__(self):
        _name(self.name, "table")
        _positive(self.row_count, "row_count", zero=True)
        if not self.columns or len({col.name for col in self.columns}) != len(self.columns):
            raise ValueError("Tables require uniquely named columns")
        if any(col.distinct_count > self.row_count for col in self.columns):
            raise ValueError("Column distinct_count cannot exceed table row_count")

    @property
    def column_map(self) -> dict[str, ColumnSchema]:
        return {column.name: column for column in self.columns}


@dataclass(frozen=True)
class Schema:
    tables: tuple[TableSchema, ...]

    def __post_init__(self):
        if not self.tables or len({table.name for table in self.tables}) != len(self.tables):
            raise ValueError("Schema requires uniquely named tables")

    @property
    def table_map(self) -> dict[str, TableSchema]:
        return {table.name: table for table in self.tables}


@dataclass(frozen=True)
class Filter:
    column: str
    op: str
    value: Any = None

    def __post_init__(self):
        _name(self.column, "filter column")
        if self.op not in _OPS:
            raise ValueError(f"Unsupported filter operator: {self.op}")
        if self.op == "in" and (not isinstance(self.value, (tuple, list)) or not self.value):
            raise ValueError("in filters require a nonempty list of values")
        if self.op in {"is_null", "not_null"} and self.value is not None:
            raise ValueError("Null-check filters do not accept values")


@dataclass(frozen=True)
class Join:
    table: str
    left_column: str
    right_column: str
    kind: str = "inner"

    def __post_init__(self):
        _name(self.table, "join table")
        _name(self.left_column, "join column")
        _name(self.right_column, "join column")
        if self.kind not in {"inner", "left"}:
            raise ValueError("Join kind must be inner or left")


@dataclass(frozen=True)
class QueryRequest:
    table: str
    filters: tuple[Filter, ...] = ()
    projections: tuple[str, ...] = ()
    group_by: tuple[str, ...] = ()
    joins: tuple[Join, ...] = ()

    def __post_init__(self):
        _name(self.table, "table")
        for column in self.projections + self.group_by:
            _name(column, "column")
        if len(set(self.projections)) != len(self.projections) or len(set(self.group_by)) != len(self.group_by):
            raise ValueError("Projection and grouping columns must be unique")
        if len(self.joins) > 3 or len({j.table for j in self.joins}) != len(self.joins):
            raise ValueError("At most three distinct joins are permitted")


@dataclass(frozen=True)
class Budget:
    max_scanned_rows: int = 1_000_000
    max_intermediate_rows: int = 2_000_000
    max_join_count: int = 3
    max_aggregation_bytes: int = 256 * 1024 * 1024

    def __post_init__(self):
        for label, value in asdict(self).items():
            _positive(value, label)
        if self.max_join_count > 3:
            raise ValueError("max_join_count cannot exceed the planner join limit")


@dataclass(frozen=True)
class CostEstimate:
    scanned_rows: int
    intermediate_rows: int
    aggregation_bytes: int


@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: str
    message: str
    observed: int
    limit: int


@dataclass(frozen=True)
class Plan:
    version: int
    table: str
    filters: tuple[Filter, ...]
    projections: tuple[str, ...]
    group_by: tuple[str, ...]
    joins: tuple[Join, ...]
    cost: CostEstimate
    diagnostics: tuple[Diagnostic, ...] = field(default_factory=tuple)

    @property
    def allowed(self) -> bool:
        return not any(item.severity == "error" for item in self.diagnostics)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"allowed": self.allowed}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))


def _validate_columns(table: TableSchema, names: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(names) - table.column_map.keys())
    if unknown:
        raise ValueError(f"Unknown {label} on {table.name}: {', '.join(unknown)}")


def _filtered_rows(table: TableSchema, filters: tuple[Filter, ...]) -> int:
    result = float(table.row_count)
    for item in filters:
        distinct = max(1, table.column_map[item.column].distinct_count)
        if item.op in {"eq", "is_null"}:
            result *= 1 / distinct
        elif item.op == "in":
            result *= min(1.0, len(item.value) / distinct)
        elif item.op in {"lt", "le", "gt", "ge"}:
            result *= 1 / 3
        elif item.op == "ne":
            result *= max(0.0, 1 - 1 / distinct)
    return min(table.row_count, math.ceil(result))


def build_plan(request: QueryRequest, schema: Schema, budget: Budget | None = None) -> Plan:
    """Normalize a request and estimate conservative resource costs from schema statistics."""
    budget = budget or Budget()
    tables = schema.table_map
    if request.table not in tables:
        raise ValueError(f"Unknown table: {request.table}")
    base = tables[request.table]
    filters_by_table: dict[str, list[Filter]] = {base.name: []}
    _validate_columns(base, request.projections + request.group_by, "query column")
    for item in request.filters:
        _validate_columns(base, (item.column,), "filter column")
        filters_by_table[base.name].append(item)

    joined: list[tuple[TableSchema, Join]] = []
    available = {base.name: base}
    for join in sorted(request.joins, key=lambda entry: entry.table):
        target = tables.get(join.table)
        if target is None or join.table == base.name:
            raise ValueError(f"Unknown or repeated join table: {join.table}")
        # The left side must resolve against the already joined relation, and right against target.
        left = [table for table in available.values() if join.left_column in table.column_map]
        if not left or join.right_column not in target.column_map:
            raise ValueError(f"Invalid join columns for {join.table}")
        available[target.name] = target
        joined.append((target, join))

    scanned = base.row_count + sum(table.row_count for table, _ in joined)
    intermediate = _filtered_rows(base, tuple(filters_by_table[base.name]))
    for target, join in joined:
        left_stats = next((table.column_map[join.left_column] for table in available.values()
                           if table.name != target.name and join.left_column in table.column_map), None)
        right_stats = target.column_map[join.right_column]
        if left_stats is None:
            raise ValueError(f"Invalid left join column: {join.left_column}")
        # Equality join upper estimate under uniform distinct-value distributions.
        denominator = max(left_stats.distinct_count, right_stats.distinct_count, 1)
        intermediate = math.ceil(intermediate * target.row_count / denominator)
        if join.kind == "left":
            intermediate = max(intermediate, _filtered_rows(base, tuple(filters_by_table[base.name])))

    group_cardinality = 1
    for column in request.group_by:
        group_cardinality *= max(1, base.column_map[column].distinct_count)
    groups = min(intermediate, group_cardinality) if request.group_by else 0
    width = sum(base.column_map[name].bytes_per_value for name in request.group_by)
    aggregation_bytes = groups * (width + 32) if request.group_by else 0
    cost = CostEstimate(scanned, intermediate, aggregation_bytes)
    diagnostics = []
    for code, observed, limit, label in (
        ("scan_budget_exceeded", scanned, budget.max_scanned_rows, "scanned rows"),
        ("intermediate_budget_exceeded", intermediate, budget.max_intermediate_rows, "intermediate rows"),
        ("join_budget_exceeded", len(joined), budget.max_join_count, "joins"),
        ("aggregation_memory_exceeded", aggregation_bytes, budget.max_aggregation_bytes, "aggregation bytes"),
    ):
        if observed > limit:
            diagnostics.append(Diagnostic(code, "error", f"Estimated {label} exceed budget", observed, limit))
    normalized_filters = tuple(sorted(request.filters, key=lambda f: (f.column, f.op, repr(f.value))))
    return Plan(1, request.table, normalized_filters, tuple(sorted(request.projections)),
                tuple(sorted(request.group_by)), tuple(join for _, join in joined), cost, tuple(diagnostics))
