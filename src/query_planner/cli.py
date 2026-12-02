"""JSON stdin/stdout entry point for validating and enforcing query plans."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import fields

from .planner import (
    Budget,
    ColumnSchema,
    Filter,
    Join,
    QueryRequest,
    Schema,
    TableSchema,
    build_plan,
)


def _construct(model, value):
    allowed = {item.name for item in fields(model)}
    if not isinstance(value, dict) or value.keys() - allowed:
        raise ValueError(f"Invalid {model.__name__} fields")
    return model(**value)


def plan_from_payload(payload):
    tables = []
    for raw in payload["schema"]["tables"]:
        data = dict(raw)
        data["columns"] = tuple(_construct(ColumnSchema, col) for col in data["columns"])
        tables.append(_construct(TableSchema, data))
    schema = Schema(tuple(tables))
    raw = dict(payload["request"])
    raw["filters"] = tuple(_construct(Filter, item) for item in raw.get("filters", ()))
    raw["joins"] = tuple(_construct(Join, item) for item in raw.get("joins", ()))
    for key in ("projections", "group_by"):
        if key in raw:
            raw[key] = tuple(raw[key])
    request = _construct(QueryRequest, raw)
    budget = _construct(Budget, payload.get("budget", {}))
    return build_plan(request, schema, budget)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pretty", action="store_true", help="Indent JSON output")
    args = parser.parse_args(argv)
    try:
        plan = plan_from_payload(json.load(sys.stdin))
        print(json.dumps(plan.to_dict(), sort_keys=True, indent=2 if args.pretty else None,
                         separators=None if args.pretty else (",", ":")))
        return 0 if plan.allowed else 2
    except (KeyError, TypeError, ValueError) as exc:
        print(json.dumps({"error": str(exc), "allowed": False}, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
