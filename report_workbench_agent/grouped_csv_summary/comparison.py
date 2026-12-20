from __future__ import annotations

import csv
import io
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any

from .core import _read_csv, summarize_csv

_DIRECTION_LABELS = {
    "increased": "上升",
    "decreased": "下降",
    "unchanged": "持平",
    "not_comparable": "无法比较",
}
_STATUS_LABELS = {
    "added": "新增",
    "removed": "移除",
    "changed": "有变化",
    "unchanged": "无变化",
    "incomplete": "指标缺失（数据不完整）",
}


def _decimal_text(value: Decimal) -> str:
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _exact_difference(current: Decimal, previous: Decimal) -> Decimal:
    exponent = min(current.as_tuple().exponent, previous.as_tuple().exponent)

    def coefficient(value: Decimal) -> int:
        parts = value.as_tuple()
        digits = int("".join(str(digit) for digit in parts.digits) or "0")
        if parts.sign:
            digits = -digits
        return digits * (10 ** (parts.exponent - exponent))

    result = coefficient(current) - coefficient(previous)
    if result == 0:
        return Decimal(0)
    sign = 1 if result < 0 else 0
    digits = tuple(int(digit) for digit in str(abs(result)))
    return Decimal((sign, digits, exponent))


def _markdown_cell(value: Any) -> str:
    if value is None:
        return "—"
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _comparison_side(
    text: str,
    group_column: str,
    metric_column: str,
) -> tuple[dict[str, Any], set[str], Counter[str]]:
    no_values_error: ValueError | None = None
    try:
        summary = summarize_csv(text, group_column, metric_column, strict_numeric=False)
    except ValueError as exc:
        if str(exc) != "CSV中没有有效的数值可汇总":
            raise
        no_values_error = exc

    columns, raw_rows = _read_csv(text)
    normalized_group_column = group_column.strip()
    normalized_metric_column = metric_column.strip()
    group_index = columns.index(normalized_group_column)
    metric_index = columns.index(normalized_metric_column)
    present_groups: set[str] = set()
    skipped_by_group: Counter[str] = Counter()
    for raw_row in raw_rows:
        group = raw_row[group_index]
        if not group:
            continue
        present_groups.add(group)
        try:
            metric = Decimal(raw_row[metric_index])
        except InvalidOperation:
            skipped_by_group[group] += 1
            continue
        if not metric.is_finite():
            skipped_by_group[group] += 1

    if no_values_error is not None:
        if not present_groups:
            raise no_values_error
        summary = {
            "group_column": normalized_group_column,
            "metric_column": normalized_metric_column,
            "groups": [],
            "row_count": len(raw_rows),
            "skipped_rows": len(raw_rows),
        }

    return summary, present_groups, skipped_by_group


def render_markdown(result: dict[str, Any]) -> str:
    if not isinstance(result, dict) or not isinstance(result.get("rows"), list):
        raise ValueError("对比结果格式无效")

    previous_filename = _markdown_cell(result.get("previous_filename", "基期.csv"))
    current_filename = _markdown_cell(result.get("current_filename", "对比期.csv"))
    lines = [
        "| 分组 | 基期合计（" + previous_filename + "） | 对比期合计（" + current_filename + "） | 差异 | 方向 | 状态 | 基期组存在 | 对比期组存在 | 基期指标跳过行 | 对比期指标跳过行 |",
        "| --- | ---: | ---: | ---: | --- | --- | --- | --- | ---: | ---: |",
    ]
    for row in result["rows"]:
        if not isinstance(row, dict) or any(
            key not in row
            for key in (
                "group",
                "previous_total",
                "current_total",
                "difference",
                "status",
                "direction",
                "previous_group_present",
                "current_group_present",
                "previous_skipped_rows",
                "current_skipped_rows",
            )
        ):
            raise ValueError("对比分组格式无效")
        display_values = (
            row["group"],
            row["previous_total"],
            row["current_total"],
            row["difference"],
            _DIRECTION_LABELS.get(row["direction"], row["direction"]),
            _STATUS_LABELS.get(row["status"], row["status"]),
            "是" if row["previous_group_present"] else "否",
            "是" if row["current_group_present"] else "否",
            row["previous_skipped_rows"],
            row["current_skipped_rows"],
        )
        lines.append("| " + " | ".join(_markdown_cell(value) for value in display_values) + " |")
    lines.append("")
    lines.append(
        "> 跳过行：基期 "
        + str(result.get("previous_skipped_rows", 0))
        + " 行，对比期 "
        + str(result.get("current_skipped_rows", 0))
        + " 行（包括空分组及无效或非有限指标行）。"
    )
    return "\n".join(lines) + "\n"


def render_csv(result: dict[str, Any]) -> str:
    if not isinstance(result, dict) or not isinstance(result.get("rows"), list):
        raise ValueError("对比结果格式无效")

    fields = [
        "group",
        "previous_total",
        "current_total",
        "difference",
        "status",
        "direction",
        "previous_group_present",
        "current_group_present",
        "previous_skipped_rows",
        "current_skipped_rows",
    ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in result["rows"]:
        if not isinstance(row, dict) or any(key not in row for key in fields):
            raise ValueError("对比分组格式无效")
        writer.writerow({key: row[key] for key in fields})
    return output.getvalue()


def compare_grouped_csvs(
    previous_text: str,
    current_text: str,
    previous_group_column: str,
    previous_metric_column: str,
    current_group_column: str,
    current_metric_column: str,
    previous_filename: str = "基期.csv",
    current_filename: str = "对比期.csv",
) -> dict[str, Any]:
    previous_summary, previous_present_groups, previous_skipped_by_group = _comparison_side(
        previous_text, previous_group_column, previous_metric_column
    )
    current_summary, current_present_groups, current_skipped_by_group = _comparison_side(
        current_text, current_group_column, current_metric_column
    )
    previous_groups = {item["group"]: item["total"] for item in previous_summary["groups"]}
    current_groups = {item["group"]: item["total"] for item in current_summary["groups"]}

    rows: list[dict[str, Any]] = []
    for group in sorted(previous_present_groups | current_present_groups):
        previous_present = group in previous_present_groups
        current_present = group in current_present_groups
        previous_total = Decimal(previous_groups[group]) if group in previous_groups else None
        current_total = Decimal(current_groups[group]) if group in current_groups else None
        previous_skipped = previous_skipped_by_group[group]
        current_skipped = current_skipped_by_group[group]
        has_incomplete_metrics = (
            previous_present and (previous_total is None or previous_skipped)
        ) or (current_present and (current_total is None or current_skipped))

        if has_incomplete_metrics:
            status = "incomplete"
        elif not previous_present:
            status = "added"
        elif not current_present:
            status = "removed"
        else:
            difference = _exact_difference(current_total, previous_total)
            status = "unchanged" if difference == 0 else "changed"

        if has_incomplete_metrics:
            difference_text = None
            direction = "not_comparable"
        else:
            difference = _exact_difference(
                current_total if current_present else Decimal(0),
                previous_total if previous_present else Decimal(0),
            )
            difference_text = _decimal_text(difference)
            direction = "increased" if difference > 0 else "decreased" if difference < 0 else "unchanged"

        rows.append({
            "group": group,
            "previous_total": _decimal_text(previous_total) if previous_total is not None else None,
            "current_total": _decimal_text(current_total) if current_total is not None else None,
            "difference": difference_text,
            "status": status,
            "direction": direction,
            "previous_group_present": previous_present,
            "current_group_present": current_present,
            "previous_skipped_rows": previous_skipped,
            "current_skipped_rows": current_skipped,
        })

    result: dict[str, Any] = {
        "previous_group_column": previous_summary["group_column"],
        "previous_metric_column": previous_summary["metric_column"],
        "current_group_column": current_summary["group_column"],
        "current_metric_column": current_summary["metric_column"],
        "previous_filename": previous_filename,
        "current_filename": current_filename,
        "previous_skipped_rows": previous_summary["skipped_rows"],
        "current_skipped_rows": current_summary["skipped_rows"],
        "rows": rows,
    }
    result["markdown"] = render_markdown(result)
    result["csv"] = render_csv(result)
    return result
