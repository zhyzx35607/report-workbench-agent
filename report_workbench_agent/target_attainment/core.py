from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any


def _read_rows(text: str, label: str) -> tuple[list[str], list[tuple[int, list[str]]]]:
    if not isinstance(text, str):
        raise ValueError(f"{label}CSV内容必须是文本")
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        raw_headers = next(reader, None)
        if not raw_headers or not any(value.strip() for value in raw_headers):
            raise ValueError(f"{label}CSV缺少有效表头")
        headers = [
            value.strip().lstrip("\ufeff") if index == 0 else value.strip()
            for index, value in enumerate(raw_headers)
        ]
        if any(not value for value in headers):
            raise ValueError(f"{label}CSV字段名称不能为空")
        if len(headers) != len(set(headers)):
            raise ValueError(f"{label}CSV字段名称不能重复")

        rows: list[tuple[int, list[str]]] = []
        while True:
            line_number = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            if not any(value.strip() for value in row):
                continue
            if len(row) != len(headers):
                raise ValueError(f"{label}CSV第{line_number}行字段数量不正确")
            rows.append((line_number, [value.strip() for value in row]))
    except csv.Error as exc:
        raise ValueError(f"{label}CSV格式无效") from exc
    if not rows:
        raise ValueError(f"{label}CSV没有数据行")
    return headers, rows


def _decimal_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _subtract_exact(left: Decimal, right: Decimal) -> Decimal:
    lowest_exponent = min(left.as_tuple().exponent, right.as_tuple().exponent)
    highest_adjusted = max(left.adjusted(), right.adjusted())
    with localcontext() as context:
        context.prec = max(28, highest_adjusted - lowest_exponent + 2)
        return left - right


def _rate(actual: Decimal, target: Decimal) -> Decimal | None:
    if target == 0:
        return None
    precision = max(
        28,
        len(actual.as_tuple().digits) + len(target.as_tuple().digits) + 12,
        actual.adjusted() - target.adjusted() + 12,
    )
    with localcontext() as context:
        context.prec = precision
        return (actual * Decimal(100) / target).quantize(Decimal("0.01"))


def _read_metrics(
    text: str,
    key_column: str,
    metric_column: str,
    label: str,
) -> dict[str, Decimal | None]:
    headers, rows = _read_rows(text, label)
    if not isinstance(key_column, str) or not key_column.strip():
        raise ValueError(f"{label}CSV关联键字段不能为空")
    if not isinstance(metric_column, str) or not metric_column.strip():
        raise ValueError(f"{label}CSV数值字段不能为空")
    key_column = key_column.strip()
    metric_column = metric_column.strip()
    if key_column == metric_column:
        raise ValueError(f"{label}CSV关联键字段和数值字段不能相同")
    if key_column not in headers:
        raise ValueError(f"{label}CSV缺少关联键字段：{key_column}")
    if metric_column not in headers:
        raise ValueError(f"{label}CSV缺少数值字段：{metric_column}")

    key_index = headers.index(key_column)
    metric_index = headers.index(metric_column)
    values: dict[str, Decimal | None] = {}
    for line_number, row in rows:
        key = row[key_index]
        if not key:
            raise ValueError(f"{label}CSV第{line_number}行关联键不能为空")
        if key in values:
            raise ValueError(f"{label}CSV第{line_number}行关联键“{key}”重复")
        raw_metric = row[metric_index]
        if not raw_metric:
            values[key] = None
            continue
        try:
            metric = Decimal(raw_metric)
        except InvalidOperation as exc:
            raise ValueError(
                f"{label}CSV第{line_number}行数值必须是有效的有限数字：{raw_metric}"
            ) from exc
        if not metric.is_finite():
            raise ValueError(
                f"{label}CSV第{line_number}行数值必须是有效的有限数字：{raw_metric}"
            )
        values[key] = metric
    return values


def calculate_target_attainment(
    actual_text: str,
    target_text: str,
    actual_key_column: str,
    actual_metric_column: str,
    target_key_column: str,
    target_metric_column: str,
) -> dict[str, Any]:
    actual_values = _read_metrics(
        actual_text, actual_key_column, actual_metric_column, "实际值"
    )
    target_values = _read_metrics(
        target_text, target_key_column, target_metric_column, "目标值"
    )
    keys = list(actual_values)
    keys.extend(key for key in target_values if key not in actual_values)

    rows: list[dict[str, Any]] = []
    for key in keys:
        actual_present = key in actual_values
        target_present = key in target_values
        actual = actual_values.get(key)
        target = target_values.get(key)
        gap = _subtract_exact(target, actual) if actual is not None and target is not None else None
        rate = _rate(actual, target) if actual is not None and target is not None else None
        if not actual_present:
            status = "target_only"
        elif not target_present:
            status = "actual_only"
        elif actual is None or target is None:
            status = "metric_missing"
        elif target == 0:
            status = "zero_target"
        elif actual < target:
            status = "below_target"
        elif actual == target:
            status = "met_target"
        else:
            status = "over_target"
        rows.append({
            "key": key,
            "actual": _decimal_text(actual),
            "target": _decimal_text(target),
            "actual_present": actual_present,
            "target_present": target_present,
            "rate": _decimal_text(rate),
            "gap": _decimal_text(gap),
            "status": status,
        })
    return {"rows": rows}


def _markdown_cell(value: Any) -> str:
    text = "未记录" if value is None else str(value)
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return text.translate(str.maketrans({character: "\\" + character for character in "\\`*_[]|"}))


def render_target_attainment_markdown(result: dict[str, Any]) -> str:
    if not isinstance(result, dict) or not isinstance(result.get("rows"), list):
        raise ValueError("目标达成结果格式无效")
    labels = {
        "actual_only": "缺少目标值",
        "target_only": "缺少实际值",
        "metric_missing": "数值缺失",
        "zero_target": "目标为零，达成率不适用",
        "below_target": "低于目标",
        "met_target": "达到目标",
        "over_target": "超额完成",
    }
    lines = [
        "# 目标达成分析",
        "",
        "差额 = 目标 − 实际；正数表示尚差，负数表示超额。目标为零时达成率不适用。",
        "",
        "| 配对键 | 实际值 | 目标值 | 达成率 | 差额（目标 − 实际） | 状态 |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in result["rows"]:
        if not isinstance(row, dict) or any(
            field not in row
            for field in ("key", "actual", "target", "rate", "gap", "status")
        ):
            raise ValueError("目标达成行格式无效")
        status = row["status"]
        if status not in labels:
            raise ValueError("目标达成状态无效")
        rate = "不适用" if row["rate"] is None else f"{row['rate']}%"
        lines.append(
            "| "
            + " | ".join(
                (
                    _markdown_cell(row["key"]),
                    _markdown_cell(row["actual"]),
                    _markdown_cell(row["target"]),
                    _markdown_cell(rate),
                    _markdown_cell(row["gap"]),
                    _markdown_cell(labels[status]),
                )
            )
            + " |"
        )
    return "\n".join(lines) + "\n"
