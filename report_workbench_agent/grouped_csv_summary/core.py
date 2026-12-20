from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation, localcontext
from html import escape
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter


def _read_csv_with_line_numbers(
    text: str,
    *,
    keep_empty_rows: bool = False,
) -> tuple[list[str], list[tuple[int, list[str]]]]:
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

        rows: list[tuple[int, list[str]]] = []
        while True:
            line_number = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            if not any(cell.strip() for cell in row) and (
                not keep_empty_rows or len(row) <= 1
            ):
                continue
            if len(row) != len(columns):
                raise ValueError(f"CSV第{line_number}行字段数量不正确")
            rows.append((line_number, [cell.strip() for cell in row]))
    except csv.Error as exc:
        raise ValueError("CSV格式无效") from exc
    if not rows:
        raise ValueError("CSV没有数据行")
    return columns, rows


def _read_csv(text: str) -> tuple[list[str], list[list[str]]]:
    columns, numbered_rows = _read_csv_with_line_numbers(text)
    return columns, [row for _, row in numbered_rows]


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
    group_column_2: str | None = None,
    *,
    strict_numeric: bool = True,
) -> dict[str, Any]:
    columns, rows = _read_csv_with_line_numbers(text, keep_empty_rows=strict_numeric)
    if not isinstance(group_column, str) or not group_column.strip():
        raise ValueError("分组字段名不能为空")
    if not isinstance(metric_column, str) or not metric_column.strip():
        raise ValueError("数值字段名不能为空")
    group_column = group_column.strip()
    metric_column = metric_column.strip()
    group_columns = [group_column]
    if group_column_2 is not None:
        if not isinstance(group_column_2, str):
            raise ValueError("分组字段名无效")
        group_column_2 = group_column_2.strip()
        if group_column_2:
            if group_column_2 == group_column:
                raise ValueError("两个分组字段不能相同")
            group_columns.append(group_column_2)
    for column in group_columns:
        if column not in columns:
            raise ValueError(f"CSV缺少分组字段：{column}")
    if metric_column not in columns:
        raise ValueError(f"CSV缺少数值字段：{metric_column}")

    group_indexes = [columns.index(column) for column in group_columns]
    metric_index = columns.index(metric_column)
    metric_location = f"第{metric_index + 1}列（数值字段“{metric_column}”）"
    grouped_values: dict[tuple[str, ...], list[Decimal]] = {}
    skipped_rows = 0
    for line_number, row in rows:
        group_values = tuple(row[index] for index in group_indexes)
        raw_metric = row[metric_index]
        if not strict_numeric and (any(not group for group in group_values) or not raw_metric):
            skipped_rows += 1
            continue
        if not raw_metric:
            raise ValueError(f"CSV第{line_number}行{metric_location}不能为空")
        try:
            metric = Decimal(raw_metric)
        except InvalidOperation as exc:
            if strict_numeric:
                raise ValueError(
                    f"CSV第{line_number}行{metric_location}必须为有效的有限数值，实际值为“{raw_metric}”"
                ) from exc
            skipped_rows += 1
            continue
        if not metric.is_finite():
            if strict_numeric:
                raise ValueError(
                    f"CSV第{line_number}行{metric_location}必须为有效的有限数值，实际值为“{raw_metric}”"
                )
            skipped_rows += 1
            continue
        grouped_values.setdefault(group_values, []).append(metric)

    if not grouped_values:
        raise ValueError("CSV中没有有效的数值可汇总")

    groups: list[dict[str, Any]] = []
    for group_values, values in grouped_values.items():
        total = _exact_sum(values)
        with localcontext() as context:
            context.prec = 28
            average = total / Decimal(len(values))
        group = {
            "group_values": list(group_values),
            "count": len(values),
            "total": _decimal_text(total),
            "average": _decimal_text(average),
        }
        if len(group_columns) == 1:
            group["group"] = group_values[0]
        groups.append(group)

    overall_values = [value for values in grouped_values.values() for value in values]
    overall_count = len(overall_values)
    overall_total = _exact_sum(overall_values)
    with localcontext() as context:
        context.prec = 28
        overall_average = overall_total / Decimal(overall_count)

    return {
        "group_column": group_column,
        "group_columns": group_columns,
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
    group_columns = summary.get("group_columns")
    if not isinstance(group_columns, list) or not group_columns or any(
        not isinstance(column, str) for column in group_columns
    ):
        group_column = summary.get("group_column")
        if not isinstance(group_column, str):
            raise ValueError("汇总结果格式无效")
        group_columns = [group_column]
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    headers = ["group"] if len(group_columns) == 1 else group_columns
    writer.writerow([*headers, "count", "total", "average"])
    for item in summary["groups"]:
        if not isinstance(item, dict) or any(
            key not in item for key in ("count", "total", "average")
        ):
            raise ValueError("汇总分组格式无效")
        group_values = item.get("group_values")
        if not isinstance(group_values, list):
            group_values = [item.get("group")]
        if len(group_values) != len(group_columns) or any(
            not isinstance(value, str) for value in group_values
        ):
            raise ValueError("汇总分组格式无效")
        writer.writerow([
            *(value if value else "（空白）" for value in group_values),
            item["count"],
            item["total"],
            item["average"],
        ])
    return output.getvalue()


def _markdown_cell(value: Any) -> str:
    text = escape(str(value), quote=False)
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return text.translate(str.maketrans({character: "\\" + character for character in "\\`*_[]|"}))


def render_markdown(summary: dict[str, Any], filename: str | None = None) -> str:
    if not isinstance(summary, dict) or not isinstance(summary.get("groups"), list):
        raise ValueError("汇总结果格式无效")
    group_columns = summary.get("group_columns")
    if not isinstance(group_columns, list) or not group_columns or any(
        not isinstance(column, str) for column in group_columns
    ):
        group_column = summary.get("group_column")
        if not isinstance(group_column, str):
            raise ValueError("汇总结果格式无效")
        group_columns = [group_column]
    totals = summary.get("totals")
    if not isinstance(summary.get("metric_column"), str) or not isinstance(totals, dict) or any(
        key not in totals for key in ("count", "total", "average")
    ):
        raise ValueError("汇总结果格式无效")

    lines = ["# CSV 分组汇总报告", ""]
    if filename is not None:
        lines.extend(["来源文件：" + _markdown_cell(filename), ""])
    lines.extend([
        "分组列：" + "、".join(_markdown_cell(column) for column in group_columns),
        "",
        "指标列：" + _markdown_cell(summary["metric_column"]),
        "",
        "数据行数：" + _markdown_cell(summary.get("row_count", totals["count"]))
        + "；分组数：" + str(len(summary["groups"]))
        + "；跳过行数：" + _markdown_cell(summary.get("skipped_rows", 0)) + "。",
        "",
        "| " + " | ".join(_markdown_cell(column) for column in group_columns)
        + " | 记录数 | 合计 | 平均值 |",
        "| " + " | ".join(["---"] * (len(group_columns) + 3)) + " |",
    ])
    for item in summary["groups"]:
        if not isinstance(item, dict) or any(
            key not in item for key in ("count", "total", "average")
        ):
            raise ValueError("汇总分组格式无效")
        group_values = item.get("group_values")
        if not isinstance(group_values, list):
            group_values = [item.get("group")]
        if len(group_values) != len(group_columns) or any(
            not isinstance(value, str) for value in group_values
        ):
            raise ValueError("汇总分组格式无效")
        values = [
            *(value if value else "（空白）" for value in group_values),
            item["count"], item["total"], item["average"],
        ]
        lines.append("| " + " | ".join(_markdown_cell(value) for value in values) + " |")
    total_values = [
        "总计", *([""] * (len(group_columns) - 1)),
        totals["count"], totals["total"], totals["average"],
    ]
    lines.extend([
        "| " + " | ".join(_markdown_cell(value) for value in total_values) + " |",
        "",
        "说明：空分组值保留为独立分组，并以“（空白）”显示；原始分组值仍为空字符串。",
    ])
    return "\n".join(lines) + "\n"


def render_xlsx(summary: dict[str, Any]) -> bytes:
    if not isinstance(summary, dict) or not isinstance(summary.get("groups"), list):
        raise ValueError("汇总结果格式无效")
    group_columns = summary.get("group_columns")
    if not isinstance(group_columns, list) or not group_columns or any(
        not isinstance(column, str) for column in group_columns
    ):
        group_column = summary.get("group_column")
        if not isinstance(group_column, str):
            raise ValueError("汇总结果格式无效")
        group_columns = [group_column]

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "分组汇总"
    workbook.properties.title = "CSV分组汇总"
    workbook.properties.subject = "CSV分组汇总结果"

    worksheet.cell(row=1, column=1, value="分组统计")
    column_count = len(group_columns) + 3
    worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=column_count)
    worksheet["A1"].font = Font(bold=True, size=14)
    headers = [*group_columns, "记录数", "合计", "平均值"]
    worksheet.append(headers)
    for cell in worksheet[2]:
        cell.font = Font(bold=True)
        cell.data_type = "s"

    for item in summary["groups"]:
        if not isinstance(item, dict) or any(
            key not in item for key in ("count", "total", "average")
        ):
            raise ValueError("汇总分组格式无效")
        group_values = item.get("group_values")
        if not isinstance(group_values, list):
            group_values = [item.get("group")]
        if len(group_values) != len(group_columns) or any(
            not isinstance(value, str) for value in group_values
        ):
            raise ValueError("汇总分组格式无效")
        try:
            count = int(item["count"])
            total = Decimal(str(item["total"]))
            average = Decimal(str(item["average"]))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("汇总数值格式无效") from exc
        if not total.is_finite() or not average.is_finite():
            raise ValueError("汇总数值格式无效")
        row_number = worksheet.max_row + 1
        for column, value in enumerate(group_values, start=1):
            worksheet.cell(row=row_number, column=column, value=value or "（空白）").data_type = "s"
        worksheet.cell(row=row_number, column=len(group_columns) + 1, value=count)
        worksheet.cell(row=row_number, column=len(group_columns) + 2, value=total)
        worksheet.cell(row=row_number, column=len(group_columns) + 3, value=average)

    worksheet.freeze_panes = "A3"
    worksheet.auto_filter.ref = f"A2:{get_column_letter(column_count)}{worksheet.max_row}"
    for column in range(1, column_count + 1):
        values = [str(worksheet.cell(row, column).value or "") for row in range(1, worksheet.max_row + 1)]
        worksheet.column_dimensions[get_column_letter(column)].width = min(
            42, max(12, max(map(len, values), default=0) + 2),
        )

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()
