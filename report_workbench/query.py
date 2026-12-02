"""Bounded typed columnar batches and deterministic analytical queries."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any, Iterable, Mapping, Sequence

MAX_ROWS = 50_000
MAX_COLUMNS = 100
_TYPES = frozenset({"string", "integer", "decimal", "boolean"})


class QueryError(ValueError):
    """Stable, machine-readable query validation or execution failure."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


def _fail(code: str, message: str):
    raise QueryError(code, message)


def _validate_type(name: str, value: Any, nullable: bool, row: int) -> Any:
    if value is None:
        if nullable:
            return None
        _fail("null_value", f"Column {name!r} does not allow null at row {row}")
    if name == "string":
        if not isinstance(value, str):
            _fail("type_mismatch", f"Expected string in column {name!r} at row {row}")
        return value
    if name == "boolean":
        if type(value) is not bool:
            _fail("type_mismatch", f"Expected boolean in column {name!r} at row {row}")
        return value
    if name == "integer":
        if type(value) is not int:
            _fail("type_mismatch", f"Expected integer in column {name!r} at row {row}")
        return value
    if name == "decimal":
        if isinstance(value, bool) or isinstance(value, float) or not isinstance(value, (str, int, Decimal)):
            _fail("type_mismatch", f"Expected exact decimal in column {name!r} at row {row}")
        try:
            result = Decimal(value)
        except (InvalidOperation, ValueError):
            _fail("invalid_decimal", f"Invalid decimal in column {name!r} at row {row}")
        if not result.is_finite():
            _fail("invalid_decimal", f"Invalid decimal in column {name!r} at row {row}")
        return result
    _fail("invalid_schema", f"Unsupported type {name!r} in column schema")


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    nullable: bool = True


@dataclass(frozen=True)
class Batch:
    """Columnar immutable batch with validated values and bounded ingestion."""
    schema: tuple[Column, ...]
    columns: Mapping[str, tuple[Any, ...]]
    row_count: int

    @classmethod
    def from_rows(cls, schema: Sequence[Mapping[str, Any] | Column],
                  rows: Iterable[Mapping[str, Any]], *, max_rows: int = MAX_ROWS) -> "Batch":
        if not isinstance(max_rows, int) or isinstance(max_rows, bool) or max_rows < 0:
            _fail("invalid_limit", "max_rows must be a nonnegative integer")
        if not 1 <= len(schema) <= MAX_COLUMNS:
            _fail("invalid_schema", f"Schema must contain 1–{MAX_COLUMNS} columns")
        try:
            parsed = tuple(item if isinstance(item, Column) else Column(**item) for item in schema)
        except (TypeError, ValueError) as exc:
            raise QueryError("invalid_schema", "Each schema entry must define name, type, and optional nullable") from exc
        names = [column.name for column in parsed]
        if any(not isinstance(n, str) or not n.strip() for n in names) or len(set(names)) != len(names):
            _fail("invalid_schema", "Column names must be nonempty and unique")
        for column in parsed:
            if column.type not in _TYPES or type(column.nullable) is not bool:
                _fail("invalid_schema", f"Invalid type or nullability for column {column.name!r}")
        vectors = {column.name: [] for column in parsed}
        count = 0
        for row in rows:
            if count >= max_rows:
                _fail("row_limit", f"Input exceeds configured row limit of {max_rows}")
            if not isinstance(row, Mapping) or set(row) != set(names):
                _fail("malformed_row", f"Row {count + 1} must contain exactly the schema columns")
            for column in parsed:
                vectors[column.name].append(_validate_type(
                    column.type, row[column.name], column.nullable, count + 1))
            count += 1
        return cls(parsed, {name: tuple(values) for name, values in vectors.items()}, count)

    def value(self, name: str, index: int) -> Any:
        return self.columns[name][index]


_COMPARISONS = {"eq", "ne", "lt", "le", "gt", "ge"}


def _predicate(batch: Batch, expression: Mapping[str, Any] | None):
    if expression is None:
        return lambda _index: True
    if not isinstance(expression, Mapping):
        _fail("invalid_predicate", "Predicate must be an object")
    op = expression.get("op")
    if op in {"and", "or"}:
        children = expression.get("args")
        if not isinstance(children, list) or not children:
            _fail("invalid_predicate", f"{op} requires a nonempty args list")
        predicates = [_predicate(batch, child) for child in children]
        return lambda index: all(p(index) for p in predicates) if op == "and" else any(p(index) for p in predicates)
    if op == "not":
        child = _predicate(batch, expression.get("arg"))
        return lambda index: not child(index)
    if op not in _COMPARISONS:
        _fail("invalid_predicate", f"Unsupported predicate operation {op!r}")
    name = expression.get("column")
    columns = {column.name: column for column in batch.schema}
    if name not in columns:
        _fail("unknown_column", f"Unknown predicate column {name!r}")
    column = columns[name]
    if "value" not in expression:
        _fail("invalid_predicate", "Comparison predicate requires value")
    target = _validate_type(column.type, expression["value"], True, 0)
    operations = {"eq": lambda a, b: a == b, "ne": lambda a, b: a != b,
                  "lt": lambda a, b: a < b, "le": lambda a, b: a <= b,
                  "gt": lambda a, b: a > b, "ge": lambda a, b: a >= b}
    compare = operations[op]
    return lambda index: (batch.value(name, index) is not None and target is not None
                          and compare(batch.value(name, index), target))


def execute(batch: Batch, specification: Mapping[str, Any]) -> dict[str, Any]:
    """Execute projection, filtering and optional grouping without copying rows."""
    if not isinstance(specification, Mapping):
        _fail("invalid_query", "Query specification must be an object")
    schema = {column.name: column for column in batch.schema}
    projection = specification.get("select", [column.name for column in batch.schema])
    if not isinstance(projection, list) or any(name not in schema for name in projection):
        _fail("unknown_column", "Projection must list known columns")
    if len(set(projection)) != len(projection):
        _fail("invalid_query", "Projection columns must be unique")
    predicate = _predicate(batch, specification.get("where"))
    groups = specification.get("group_by", [])
    aggregates = specification.get("aggregates", [])
    if not isinstance(groups, list) or any(name not in schema for name in groups):
        _fail("unknown_column", "group_by must list known columns")
    if len(set(groups)) != len(groups):
        _fail("invalid_query", "Group columns must be unique")
    if not isinstance(aggregates, list):
        _fail("invalid_aggregate", "aggregates must be a list")
    if groups and not aggregates:
        _fail("invalid_aggregate", "Grouped query requires at least one aggregate")
    specs = []
    for item in aggregates:
        if not isinstance(item, Mapping) or item.get("function") not in {"count", "sum", "min", "max", "avg"}:
            _fail("invalid_aggregate", "Aggregate function must be count, sum, min, max, or avg")
        function, name = item["function"], item.get("column")
        alias = item.get("as", f"{function}_{name or 'all'}")
        if function == "count" and name is None:
            pass
        elif name not in schema:
            _fail("unknown_column", f"Unknown aggregate column {name!r}")
        elif function in {"sum", "avg"} and schema[name].type not in {"integer", "decimal"}:
            _fail("invalid_aggregate", f"{function} requires a numeric column")
        if not isinstance(alias, str) or not alias or alias in groups or alias in [s[2] for s in specs]:
            _fail("invalid_aggregate", "Aggregate result names must be nonempty and unique")
        specs.append((function, name, alias))
    if groups:
        state = {}
        scanned = 0
        matched = 0
        for index in range(batch.row_count):
            scanned += 1
            if not predicate(index):
                continue
            matched += 1
            key = tuple(batch.value(name, index) for name in groups)
            if key not in state:
                state[key] = [[0, None, None] for _ in specs]
            for slot, (function, name, _) in zip(state[key], specs):
                value = 1 if function == "count" and name is None else (batch.value(name, index) if name else None)
                if function == "count":
                    slot[0] += int(name is None or value is not None)
                elif value is not None:
                    slot[0] += 1
                    slot[1] = value if slot[1] is None else slot[1] + value if function in {"sum", "avg"} else slot[1]
                    if function == "min":
                        slot[2] = value if slot[2] is None else min(slot[2], value)
                    if function == "max":
                        slot[2] = value if slot[2] is None else max(slot[2], value)
        rows = []
        for key in sorted(state, key=lambda values: tuple((v is not None, v) for v in values)):
            row = dict(zip(groups, key))
            for slot, (function, _name, alias) in zip(state[key], specs):
                count, total, extreme = slot
                if function == "sum":
                    result = total
                elif function == "avg":
                    if not count:
                        result = None
                    else:
                        with localcontext() as context:
                            context.prec = 96
                            result = Decimal(total) / count
                elif function in {"min", "max"}:
                    result = extreme
                else:
                    result = count
                row[alias] = result
            rows.append(row)
        return {"rows": rows, "counters": {"rows_scanned": scanned, "rows_matched": matched,
                "groups": len(rows), "input_rows": batch.row_count}}
    indexes = [index for index in range(batch.row_count) if predicate(index)]
    return {"rows": [{name: batch.value(name, index) for name in projection} for index in indexes],
            "counters": {"rows_scanned": batch.row_count, "rows_matched": len(indexes),
                         "groups": 0, "input_rows": batch.row_count}}
