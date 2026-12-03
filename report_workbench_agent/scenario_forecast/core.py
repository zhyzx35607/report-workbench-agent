from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from math import isfinite
from statistics import median
from typing import Any


_DATE_FORMATS = ("%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y", "%d/%m/%y")
_FREQUENCIES = {"day", "week", "month", "quarter", "year"}


def _read_csv(text: str) -> tuple[list[str], list[list[str]]]:
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        headers = next(reader, None)
        if not headers or not any(cell.strip() for cell in headers):
            raise ValueError("CSV must contain a header row")
        columns = [cell.strip() for cell in headers]
        if any(not column for column in columns) or len(set(columns)) != len(columns):
            raise ValueError("CSV column names must be non-empty and unique")
        rows = []
        for line, row in enumerate(reader, start=2):
            if not any(cell.strip() for cell in row):
                continue
            if len(row) != len(columns):
                raise ValueError(f"CSV row {line} has {len(row)} values; expected {len(columns)}")
            rows.append([cell.strip() for cell in row])
    except csv.Error as exc:
        raise ValueError("CSV format is invalid") from exc
    if not rows:
        raise ValueError("CSV must contain at least one data row")
    return columns, rows


def _parse_date(raw: str) -> date:
    value = raw.strip()
    if re.fullmatch(r"\d{4}-\d{2}", value):
        value += "-01"
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        pass
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"invalid date: {raw!r}")


def _parse_number(raw: str) -> Decimal:
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"not numeric: {raw!r}") from exc
    if not value.is_finite():
        raise ValueError("values must be finite numbers")
    return value


def _decimal_number(value: Decimal) -> float:
    result = float(value)
    if not isfinite(result):
        raise ValueError("numeric value is outside the supported range")
    return result


def detect_frequency(dates: list[date]) -> str:
    """Infer the likely period from the median gap between unique dates."""
    unique = sorted(set(dates))
    if len(unique) < 2:
        raise ValueError("at least two distinct dates are needed to detect the period")
    days = median([(right - left).days for left, right in zip(unique, unique[1:])])
    if days <= 4:
        return "day"
    if days <= 10:
        return "week"
    if days <= 45:
        return "month"
    if days <= 120:
        return "quarter"
    return "year"


def _period_label(value: date, frequency: str) -> str:
    if frequency == "day":
        return value.isoformat()
    if frequency == "week":
        year, week, _ = value.isocalendar()
        return f"{year}-W{week:02d}"
    if frequency == "month":
        return value.strftime("%Y-%m")
    if frequency == "quarter":
        return f"{value.year}-Q{(value.month - 1) // 3 + 1}"
    return str(value.year)


def _period_start(value: date, frequency: str) -> date:
    if frequency == "week":
        return value - timedelta(days=value.weekday())
    if frequency == "month":
        return date(value.year, value.month, 1)
    if frequency == "quarter":
        return date(value.year, ((value.month - 1) // 3) * 3 + 1, 1)
    if frequency == "year":
        return date(value.year, 1, 1)
    return value


def _period_key(value: date, frequency: str) -> str:
    return _period_label(_period_start(value, frequency), frequency)


def _next_period(value: date, frequency: str) -> date:
    current = _period_start(value, frequency)
    if frequency == "day":
        return current + timedelta(days=1)
    if frequency == "week":
        return current + timedelta(days=7)
    if frequency == "month":
        return date(current.year + (current.month == 12), current.month % 12 + 1, 1)
    if frequency == "quarter":
        month = current.month + 3
        return date(current.year + (month > 12), month - 12 if month > 12 else month, 1)
    return date(current.year + 1, 1, 1)


def _detect_columns(columns: list[str], rows: list[list[str]]) -> tuple[list[str], list[str], dict[str, str]]:
    date_columns: list[str] = []
    numeric_columns: list[str] = []
    detected_periods: dict[str, str] = {}
    for index, name in enumerate(columns):
        raw_values = [row[index] for row in rows]
        if all(raw_values):
            try:
                dates = [_parse_date(value) for value in raw_values]
                frequency = detect_frequency(dates)
                date_columns.append(name)
                detected_periods[name] = frequency
            except ValueError:
                pass
        if any(raw_values):
            try:
                for value in raw_values:
                    if value:
                        _parse_number(value)
                numeric_columns.append(name)
            except ValueError:
                pass
    return date_columns, numeric_columns, detected_periods


def inspect_timeseries_csv(text: str) -> dict[str, Any]:
    """Validate an uploaded CSV and identify date and numeric columns."""
    columns, rows = _read_csv(text)
    date_columns, numeric_columns, detected_periods = _detect_columns(columns, rows)
    return {
        "columns": columns,
        "date_columns": date_columns,
        "numeric_columns": numeric_columns,
        "detected_periods": detected_periods,
        "row_count": len(rows),
        "preview": rows[:8],
    }


def aggregate_timeseries_csv(
    text: str,
    date_column: str,
    value_column: str,
    period: str = "auto",
) -> dict[str, Any]:
    """Aggregate a selected numeric column by detected or selected calendar period."""
    columns, rows = _read_csv(text)
    if date_column not in columns or value_column not in columns:
        raise ValueError("selected date and numeric columns must exist in the CSV")
    if period != "auto" and period not in _FREQUENCIES:
        raise ValueError("period must be auto, day, week, month, quarter, or year")
    date_index, value_index = columns.index(date_column), columns.index(value_column)
    parsed: list[tuple[date, Decimal]] = []
    for line, row in enumerate(rows, start=2):
        if not row[date_index]:
            raise ValueError(f"CSV row {line} needs a date in {date_column!r}")
        if not row[value_index]:
            raise ValueError(f"CSV row {line} needs a number in {value_column!r}; use 0 for a recorded zero")
        try:
            parsed.append((_parse_date(row[date_index]), _parse_number(row[value_index])))
        except ValueError as exc:
            raise ValueError(f"CSV row {line}: {exc}") from exc
    frequency = period if period != "auto" else detect_frequency([item[0] for item in parsed])
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for observed_date, amount in parsed:
        totals[_period_key(observed_date, frequency)] += amount
    period_keys = sorted(totals)
    return {
        "frequency": frequency,
        "periods": period_keys,
        "values": [_decimal_number(totals[key]) for key in period_keys],
        "row_count": len(rows),
        "date_column": date_column,
        "value_column": value_column,
        "aggregation": "sum",
    }


def _seasonal_key(value: date, frequency: str) -> int | None:
    if frequency == "day":
        return value.weekday()
    if frequency == "week":
        return value.isocalendar().week
    if frequency == "month":
        return value.month
    if frequency == "quarter":
        return (value.month - 1) // 3 + 1
    return None


def _seasonal_cycle(value: date, frequency: str) -> tuple[int, int] | int:
    if frequency == "day":
        iso = value.isocalendar()
        return iso.year, iso.week
    if frequency == "week":
        return value.isocalendar().year
    return value.year


def _period_date(label: str, frequency: str) -> date:
    if frequency == "week":
        year, week = label.split("-W")
        return date.fromisocalendar(int(year), int(week), 1)
    if frequency == "quarter":
        year, quarter = label.split("-Q")
        return date(int(year), (int(quarter) - 1) * 3 + 1, 1)
    if frequency == "month":
        return date.fromisoformat(label + "-01")
    if frequency == "year":
        return date(int(label), 1, 1)
    return date.fromisoformat(label)


def build_forecast(
    text: str,
    date_column: str,
    value_column: str,
    horizon: int = 6,
    assumptions: dict[str, Any] | None = None,
    period: str = "auto",
) -> dict[str, Any]:
    """Build a carry-forward trend baseline and two assumption-driven scenarios.

    The transparent baseline extends the mean signed change from up to the last
    six observed periods. Scenario growth compounds on that baseline each step.
    """
    if not isinstance(horizon, int) or not 1 <= horizon <= 60:
        raise ValueError("horizon must be an integer from 1 to 60")
    assumptions = assumptions or {}
    try:
        growth_pct = Decimal(str(assumptions.get("growth_pct", 0)))
        cost_change_pct = Decimal(str(assumptions.get("cost_change_pct", 0)))
    except InvalidOperation as exc:
        raise ValueError("growth and cost assumptions must be finite numbers") from exc
    if not growth_pct.is_finite() or not cost_change_pct.is_finite():
        raise ValueError("growth and cost assumptions must be finite numbers")
    if growth_pct <= -100 or cost_change_pct <= -100:
        raise ValueError("growth and cost assumptions must be greater than -100%")
    use_seasonality = bool(assumptions.get("seasonality", False))

    series = aggregate_timeseries_csv(text, date_column, value_column, period)
    if len(series["values"]) < 2:
        raise ValueError("at least two aggregated periods are needed for a baseline forecast")
    observed_dates = [_period_date(label, series["frequency"]) for label in series["periods"]]
    values = [Decimal(str(value)) for value in series["values"]]
    tail = values[-7:]
    mean_change = sum((right - left for left, right in zip(tail, tail[1:])), Decimal(0)) / Decimal(len(tail) - 1)
    forecast_dates: list[date] = []
    next_date = _next_period(observed_dates[-1], series["frequency"])
    for _ in range(horizon):
        forecast_dates.append(next_date)
        next_date = _next_period(next_date, series["frequency"])
    forecast_periods = [_period_label(value, series["frequency"]) for value in forecast_dates]
    baseline_decimal = [values[-1] + mean_change * step for step in range(1, horizon + 1)]

    period_count = {"day": 7, "week": 53, "month": 12, "quarter": 4}.get(series["frequency"], 0)
    seasonal_ratios: dict[int, Decimal] = {}
    overall = sum(values, Decimal(0)) / Decimal(len(values))
    if use_seasonality and period_count and overall != 0:
        cycles: dict[tuple[int, int] | int, dict[int, list[Decimal]]] = defaultdict(lambda: defaultdict(list))
        for observed_date, amount in zip(observed_dates, values):
            key = _seasonal_key(observed_date, series["frequency"])
            cycles[_seasonal_cycle(observed_date, series["frequency"])][key].append(amount)
        ratios: dict[int, list[Decimal]] = defaultdict(list)
        for cycle in cycles.values():
            cycle_values = [amount for amounts in cycle.values() for amount in amounts]
            cycle_average = sum(cycle_values, Decimal(0)) / Decimal(len(cycle_values))
            if cycle_average == 0:
                continue
            for key, amounts in cycle.items():
                bucket_average = sum(amounts, Decimal(0)) / Decimal(len(amounts))
                ratios[key].append(bucket_average / cycle_average)
        if len(ratios) >= period_count:
            seasonal_ratios = {
                key: sum(cycle_ratios, Decimal(0)) / Decimal(len(cycle_ratios))
                for key, cycle_ratios in ratios.items()
            }
    seasonal_factors = [
        _decimal_number(seasonal_ratios.get(_seasonal_key(value, series["frequency"]), Decimal(1)))
        for value in forecast_dates
    ]
    optimistic = [base * (Decimal("1.05") ** step) for step, base in enumerate(baseline_decimal, start=1)]
    cost_factor = Decimal(1) + cost_change_pct / Decimal(100)
    custom = [
        base * ((Decimal(1) + growth_pct / Decimal(100)) ** step)
        * Decimal(str(seasonal_factors[step - 1])) * cost_factor
        for step, base in enumerate(baseline_decimal, start=1)
    ]
    return {
        "frequency": series["frequency"],
        "date_column": date_column,
        "value_column": value_column,
        "aggregation": series["aggregation"],
        "observed_periods": series["periods"],
        "observed_values": series["values"],
        "forecast_periods": forecast_periods,
        "baseline": [_decimal_number(value) for value in baseline_decimal],
        "optimistic": [_decimal_number(value) for value in optimistic],
        "custom": [_decimal_number(value) for value in custom],
        "seasonal_factors": seasonal_factors,
        "assumptions": {
            "growth_pct": _decimal_number(growth_pct),
            "seasonality": use_seasonality,
            "cost_change_pct": _decimal_number(cost_change_pct),
            "optimistic_growth_pct": 5,
        },
        "formula": "Baseline = last value + mean change over the last six observed periods; optimistic and custom apply per-period growth to baseline.",
    }
