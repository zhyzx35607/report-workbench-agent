from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation, localcontext
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from typing import Any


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
    return {
        "columns": columns,
        "row_count": len(rows),
        "preview": rows[:8],
    }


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


def summarize_csv(
    text: str,
    group_column: str,
    metric_column: str,
) -> dict[str, Any]:
    columns, rows = _read_csv(text)
    if not isinstance(group_column, str) or not group_column.strip():
        raise ValueError("分组字段名不能为空")
    if not isinstance(metric_column, str) or not metric_column.strip():
        raise ValueError("数值字段名不能为空")
    group_column = group_column.strip()
    metric_column = metric_column.strip()
    if group_column not in columns:
        raise ValueError(f"CSV缺少分组字段：{group_column}")
    if metric_column not in columns:
        raise ValueError(f"CSV缺少数值字段：{metric_column}")

    group_index = columns.index(group_column)
    metric_index = columns.index(metric_column)
    grouped_values: dict[str, list[Decimal]] = {}
    skipped_rows = 0
    for row in rows:
        group = row[group_index]
        raw_metric = row[metric_index]
        if not group or not raw_metric:
            skipped_rows += 1
            continue
        try:
            metric = Decimal(raw_metric)
        except InvalidOperation:
            skipped_rows += 1
            continue
        if not metric.is_finite():
            skipped_rows += 1
            continue
        grouped_values.setdefault(group, []).append(metric)

    if not grouped_values:
        raise ValueError("CSV中没有有效的数值可汇总")

    groups: list[dict[str, Any]] = []
    for group, values in grouped_values.items():
        total = _exact_sum(values)
        with localcontext() as context:
            context.prec = 28
            average = total / Decimal(len(values))
        groups.append({
            "group": group,
            "count": len(values),
            "total": _decimal_text(total),
            "average": _decimal_text(average),
        })

    overall_values = [value for values in grouped_values.values() for value in values]
    overall_count = len(overall_values)
    overall_total = _exact_sum(overall_values)
    with localcontext() as context:
        context.prec = 28
        overall_average = overall_total / Decimal(overall_count)

    return {
        "group_column": group_column,
        "metric_column": metric_column,
        "groups": groups,
        "totals": {
            "count": overall_count,
            "total": _decimal_text(overall_total),
            "average": _decimal_text(overall_average),
        },
        "row_count": len(rows),
        "skipped_rows": skipped_rows,
    }


def render_csv(summary: dict[str, Any]) -> str:
    if not isinstance(summary, dict) or not isinstance(summary.get("groups"), list):
        raise ValueError("汇总结果格式无效")
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["group", "count", "total", "average"])
    for item in summary["groups"]:
        if not isinstance(item, dict) or any(
            key not in item for key in ("group", "count", "total", "average")
        ):
            raise ValueError("汇总分组格式无效")
        writer.writerow([item["group"], item["count"], item["total"], item["average"]])
    return output.getvalue()


def render_xlsx(summary: dict[str, Any]) -> bytes:
    if (
        not isinstance(summary, dict)
        or not isinstance(summary.get("groups"), list)
        or not isinstance(summary.get("group_column"), str)
    ):
        raise ValueError("汇总结果格式无效")

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "分组汇总"
    workbook.properties.title = "CSV分组汇总"
    workbook.properties.subject = "CSV分组汇总结果"

    worksheet.cell(row=1, column=1, value="分组统计")
    worksheet.merge_cells("A1:D1")
    worksheet["A1"].font = Font(bold=True, size=14)
    headers = [summary["group_column"], "记录数", "合计", "平均值"]
    worksheet.append(headers)
    for cell in worksheet[2]:
        cell.font = Font(bold=True)
        cell.data_type = "s"

    for item in summary["groups"]:
        if not isinstance(item, dict) or any(
            key not in item for key in ("group", "count", "total", "average")
        ):
            raise ValueError("汇总分组格式无效")
        try:
            count = int(item["count"])
            total = Decimal(str(item["total"]))
            average = Decimal(str(item["average"]))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("汇总数值格式无效") from exc
        row_number = worksheet.max_row + 1
        worksheet.cell(row=row_number, column=1, value=str(item["group"])).data_type = "s"
        worksheet.cell(row=row_number, column=2, value=count)
        worksheet.cell(row=row_number, column=3, value=total)
        worksheet.cell(row=row_number, column=4, value=average)

    worksheet.freeze_panes = "A3"
    worksheet.auto_filter.ref = f"A2:D{worksheet.max_row}"
    for column in range(1, 5):
        values = [str(worksheet.cell(row, column).value or "") for row in range(1, worksheet.max_row + 1)]
        worksheet.column_dimensions[get_column_letter(column)].width = min(
            42, max(12, max(map(len, values), default=0) + 2),
        )

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()
