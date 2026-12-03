from __future__ import annotations

import csv
import io
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any


def inspect_csv(text: str) -> dict[str, Any]:
    """Return a small upload preview and validate the CSV's basic shape."""
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        columns = next(reader, None)
        if not columns or not any(column.strip() for column in columns):
            raise ValueError("CSV must contain a header row")
        normalized = [column.strip() for column in columns]
        if any(not column for column in normalized) or len(set(normalized)) != len(normalized):
            raise ValueError("CSV column names must be non-empty and unique")
        preview: list[list[str]] = []
        row_count = 0
        for line, row in enumerate(reader, start=2):
            if not any(value.strip() for value in row):
                continue
            if len(row) != len(columns):
                raise ValueError(f"CSV row {line} has {len(row)} values; expected {len(columns)}")
            row_count += 1
            if len(preview) < 8:
                preview.append(row)
    except csv.Error as exc:
        raise ValueError("CSV format is invalid") from exc
    if row_count == 0:
        raise ValueError("CSV must contain at least one data row")
    return {"columns": normalized, "preview": preview, "row_count": row_count}


def _decimal_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def _read_amounts(text: str, selected: dict[str, str], label: str) -> dict[tuple[str, str], Decimal]:
    preview = inspect_csv(text)
    columns = preview["columns"]
    indices: dict[str, int] = {}
    for field in ("period", "category", "amount"):
        column = selected.get(field)
        if column not in columns:
            raise ValueError(f"{label} CSV is missing selected {field} column: {column!r}")
        indices[field] = columns.index(column)

    values: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    next(reader)
    for line, row in enumerate(reader, start=2):
        if not any(value.strip() for value in row):
            continue
        period = row[indices["period"]].strip()
        category = row[indices["category"]].strip()
        raw_amount = row[indices["amount"]].strip()
        if not period or not category:
            raise ValueError(f"{label} CSV row {line} needs a period and category")
        if not raw_amount:
            raise ValueError(f"{label} CSV row {line} has a blank amount; use 0 for a recorded zero")
        try:
            amount = Decimal(raw_amount)
        except InvalidOperation as exc:
            raise ValueError(f"{label} CSV row {line} has a non-numeric amount: {raw_amount!r}") from exc
        if not amount.is_finite():
            raise ValueError(f"{label} CSV row {line} amount must be finite")
        values[(period, category)] += amount
    return dict(values)


def _metrics(budget: Decimal | None, actual: Decimal | None, direction: str) -> dict[str, Any]:
    if budget is None or actual is None:
        return {"amount_variance": None, "percent_variance": None, "percent_status": "missing_side", "favorable": None}
    variance = actual - budget
    percent = None if budget == 0 else variance / budget * Decimal(100)
    return {
        "amount_variance": _decimal_text(variance),
        "percent_variance": _decimal_text(percent),
        "percent_status": "zero_budget" if budget == 0 else "available",
        "favorable": variance <= 0 if direction == "lower" else variance >= 0,
    }


def _aggregate(
    keys: list[tuple[str, str]],
    budget_values: dict[tuple[str, str], Decimal],
    actual_values: dict[tuple[str, str], Decimal],
    direction: str,
    labels: dict[str, str],
) -> dict[str, Any]:
    budget_rows = [budget_values[key] for key in keys if key in budget_values]
    actual_rows = [actual_values[key] for key in keys if key in actual_values]
    budget = sum(budget_rows, Decimal(0)) if budget_rows else None
    actual = sum(actual_rows, Decimal(0)) if actual_rows else None
    missing_budget = sum(key not in budget_values for key in keys)
    missing_actual = sum(key not in actual_values for key in keys)
    metrics = _metrics(budget, actual, direction)
    if missing_budget or missing_actual:
        # Keep source totals visible but do not imply the difference is complete
        # when one side has an unrecorded combination.
        metrics = {"amount_variance": None, "percent_variance": None,
                   "percent_status": "missing_side", "favorable": None}
    return {
        **labels,
        "budget": _decimal_text(budget),
        "actual": _decimal_text(actual),
        "budget_record_count": len(budget_rows),
        "actual_record_count": len(actual_rows),
        "missing_budget_count": missing_budget,
        "missing_actual_count": missing_actual,
        "complete": missing_budget == 0 and missing_actual == 0,
        **metrics,
    }


def calculate_variance(
    budget_text: str,
    actual_text: str,
    columns: dict[str, dict[str, str]],
    direction: str = "lower",
) -> dict[str, Any]:
    """Join budget and actual CSVs and calculate exact, presentation-ready variances.

    ``columns`` maps ``budget`` and ``actual`` to their selected ``period``,
    ``category``, and ``amount`` headers. Missing source rows stay null; an
    explicit numeric zero remains a recorded value.
    """
    if direction not in {"lower", "higher"}:
        raise ValueError("direction must be 'lower' or 'higher'")
    if not isinstance(columns, dict) or set(columns) != {"budget", "actual"}:
        raise ValueError("columns must provide budget and actual mappings")
    budget_values = _read_amounts(budget_text, columns["budget"], "Budget")
    actual_values = _read_amounts(actual_text, columns["actual"], "Actual")
    keys = sorted(set(budget_values) | set(actual_values))

    rows: list[dict[str, Any]] = []
    for period, category in keys:
        key = (period, category)
        budget = budget_values.get(key)
        actual = actual_values.get(key)
        rows.append({
            "period": period,
            "category": category,
            "budget": _decimal_text(budget),
            "actual": _decimal_text(actual),
            "budget_present": budget is not None,
            "actual_present": actual is not None,
            **_metrics(budget, actual, direction),
        })

    categories: dict[str, list[tuple[str, str]]] = defaultdict(list)
    periods: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for key in keys:
        period, category = key
        categories[category].append(key)
        periods[period].append(key)
    category_totals = [
        _aggregate(group_keys, budget_values, actual_values, direction, {"category": category})
        for category, group_keys in sorted(categories.items())
    ]
    period_totals = [
        _aggregate(group_keys, budget_values, actual_values, direction, {"period": period})
        for period, group_keys in sorted(periods.items())
    ]
    totals = _aggregate(keys, budget_values, actual_values, direction, {})
    return {
        "direction": direction,
        "direction_label": "lower is favorable" if direction == "lower" else "higher is favorable",
        "rows": rows,
        "category_totals": category_totals,
        "period_totals": period_totals,
        "categories": category_totals,
        "periods": period_totals,
        "totals": totals,
    }
