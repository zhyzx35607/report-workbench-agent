from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation
from typing import Any


MAX_CELLS = 100_000


def _read_csv(text: str) -> tuple[list[str], list[list[str]]]:
    if not isinstance(text, str):
        raise ValueError("CSV内容必须是文本")
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        raw_headers = next(reader, None)
        if not raw_headers or not any(cell.strip() for cell in raw_headers):
            raise ValueError("CSV缺少有效表头")
        columns = [
            cell.strip().lstrip("\ufeff") if index == 0 else cell.strip()
            for index, cell in enumerate(raw_headers)
        ]
        if any(not column for column in columns):
            raise ValueError("CSV字段名称不能为空")
        if len(set(columns)) != len(columns):
            raise ValueError("CSV字段名称不能重复")

        rows: list[list[str]] = []
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            if len(row) != len(columns):
                raise ValueError(f"CSV第{reader.line_num}行字段数量不正确")
            rows.append([cell.strip() for cell in row])
    except csv.Error as exc:
        raise ValueError("CSV格式无效") from exc
    if not rows:
        raise ValueError("CSV没有数据行")
    return columns, rows


def inspect_csv(text: str) -> dict[str, Any]:
    columns, rows = _read_csv(text)
    return {"columns": columns, "row_count": len(rows), "preview": rows[:8]}


def _exact_sum(values: list[Decimal]) -> Decimal:
    nonzero_values = [value for value in values if value]
    if not nonzero_values:
        return Decimal(0)

    exponent = min(value.as_tuple().exponent for value in nonzero_values)
    coefficient = 0
    for value in nonzero_values:
        parts = value.as_tuple()
        digits = int("".join(str(digit) for digit in parts.digits) or "0")
        if parts.sign:
            digits = -digits
        coefficient += digits * (10 ** (parts.exponent - exponent))

    if coefficient == 0:
        return Decimal(0)
    sign = 1 if coefficient < 0 else 0
    digits = tuple(int(digit) for digit in str(abs(coefficient)))
    return Decimal((sign, digits, exponent))


def _decimal_text(value: Decimal) -> str:
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def cross_tabulate(
    text: str,
    row_column: str,
    column_column: str,
    aggregation: str,
    value_column: str | None = None,
) -> dict[str, Any]:
    columns, source_rows = _read_csv(text)
    if aggregation not in ("count", "sum"):
        raise ValueError("aggregation必须是count或sum")
    for name, label in ((row_column, "行"), (column_column, "列")):
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"交叉汇总{label}字段名不能为空")
        if name.strip() not in columns:
            raise ValueError(f"CSV缺少交叉汇总{label}字段：{name.strip()}")
    row_column = row_column.strip()
    column_column = column_column.strip()
    if row_column == column_column:
        raise ValueError("行字段和列字段不能相同")

    metric_column: str | None = None
    selected_value_column = (
        value_column.strip()
        if isinstance(value_column, str) and value_column.strip()
        else None
    )
    if aggregation == "sum":
        if selected_value_column is None:
            raise ValueError("求和时必须选择数值字段")
        metric_column = selected_value_column
        if metric_column not in columns:
            raise ValueError(f"CSV缺少数值字段：{metric_column}")

    row_index = columns.index(row_column)
    column_index = columns.index(column_column)
    metric_index = columns.index(metric_column) if metric_column is not None else None
    row_values: list[str] = []
    row_value_set: set[str] = set()
    column_values: list[str] = []
    column_value_set: set[str] = set()
    counts: dict[tuple[str, str], int] = {}
    sums: dict[tuple[str, str], list[Decimal]] = {}
    accepted_values: list[Decimal] = []
    skipped_rows = 0

    for source_row in source_rows:
        row_value = source_row[row_index]
        column_value = source_row[column_index]
        if not row_value or not column_value:
            skipped_rows += 1
            continue

        metric: Decimal | None = None
        if metric_index is not None:
            raw_metric = source_row[metric_index]
            try:
                metric = Decimal(raw_metric)
            except InvalidOperation:
                skipped_rows += 1
                continue
            if not metric.is_finite():
                skipped_rows += 1
                continue

        if row_value not in row_value_set:
            row_values.append(row_value)
            row_value_set.add(row_value)
        if column_value not in column_value_set:
            column_values.append(column_value)
            column_value_set.add(column_value)
        key = (row_value, column_value)
        if aggregation == "count":
            counts[key] = counts.get(key, 0) + 1
        else:
            assert metric is not None
            sums.setdefault(key, []).append(metric)
            accepted_values.append(metric)

    if not row_values:
        raise ValueError("CSV中没有可交叉汇总的有效数据行")
    if len(row_values) * len(column_values) > MAX_CELLS:
        raise ValueError("交叉汇总单元格数量超过上限，请选择分类更少的字段")

    result_rows: list[dict[str, Any]] = []
    column_totals: list[int | str] = [0] * len(column_values)
    grand_total: int | Decimal = 0 if aggregation == "count" else Decimal(0)

    for row_value in row_values:
        row_cells: list[int | str] = []
        row_values_for_sum: list[Decimal] = []
        row_total: int | Decimal = 0 if aggregation == "count" else Decimal(0)
        for column_position, column_value in enumerate(column_values):
            key = (row_value, column_value)
            if aggregation == "count":
                cell: int | str = counts.get(key, 0)
                row_total += cell
                column_totals[column_position] += cell
            else:
                cell_decimal = _exact_sum(sums.get(key, []))
                cell = _decimal_text(cell_decimal)
                row_values_for_sum.append(cell_decimal)
                previous = Decimal(str(column_totals[column_position]))
                column_totals[column_position] = _decimal_text(
                    _exact_sum([previous, cell_decimal])
                )
            row_cells.append(cell)
        if aggregation == "sum":
            row_total = _decimal_text(_exact_sum(row_values_for_sum))
        else:
            grand_total += row_total
        result_rows.append({"row_value": row_value, "cells": row_cells, "total": row_total})

    if aggregation == "sum":
        column_totals = [str(total) for total in column_totals]
        grand_total = _decimal_text(_exact_sum(accepted_values))

    return {
        "row_column": row_column,
        "column_column": column_column,
        "aggregation": aggregation,
        "value_column": selected_value_column,
        "column_values": column_values,
        "rows": result_rows,
        "column_totals": column_totals,
        "grand_total": grand_total,
        "row_count": len(source_rows),
        "skipped_rows": skipped_rows,
    }


def render_csv(result: dict[str, Any]) -> str:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow([result["row_column"], *result["column_values"], "合计"])
    for item in result["rows"]:
        writer.writerow([item["row_value"], *item["cells"], item["total"]])
    writer.writerow(["合计", *result["column_totals"], result["grand_total"]])
    return output.getvalue()
