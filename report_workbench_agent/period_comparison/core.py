from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation
from typing import Any


def _read_csv(text: str, label: str) -> tuple[list[str], list[list[str]]]:
    if not isinstance(text, str):
        raise ValueError(f"{label} CSV must be text")
    try:
        reader = csv.reader(io.StringIO(text, newline=""), strict=True)
        headers = next(reader, None)
        if not headers or not any(cell.strip() for cell in headers):
            raise ValueError(f"{label} CSV must contain a header row")
        columns = [cell.strip() for cell in headers]
        if any(not column for column in columns) or len(set(columns)) != len(columns):
            raise ValueError(f"{label} CSV column names must be non-empty and unique")

        rows: list[list[str]] = []
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            if len(row) != len(columns):
                raise ValueError(
                    f"{label} CSV row {reader.line_num} has {len(row)} values; "
                    f"expected {len(columns)}"
                )
            rows.append(row)
    except csv.Error as exc:
        raise ValueError(f"{label} CSV format is invalid") from exc
    if not rows:
        raise ValueError(f"{label} CSV must contain at least one data row")
    return columns, rows


def inspect_csv(text: str) -> dict[str, Any]:
    """Validate a CSV and return its columns, row count, and a short preview."""
    columns, rows = _read_csv(text, "Input")
    return {
        "columns": columns,
        "preview": [[cell.strip() for cell in row] for row in rows[:8]],
        "row_count": len(rows),
    }


def _decimal_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _read_values(
    text: str,
    key_column: str,
    value_column: str,
    label: str,
) -> dict[str, Decimal | None]:
    columns, rows = _read_csv(text, label)
    if key_column not in columns:
        raise ValueError(f"{label} CSV is missing selected key column: {key_column!r}")
    if value_column not in columns:
        raise ValueError(f"{label} CSV is missing selected value column: {value_column!r}")
    if key_column == value_column:
        raise ValueError("key_column and value_column must be different columns")

    key_index = columns.index(key_column)
    value_index = columns.index(value_column)
    values: dict[str, Decimal | None] = {}
    first_lines: dict[str, int] = {}
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    next(reader, None)
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        line = reader.line_num
        key = row[key_index].strip()
        if not key:
            raise ValueError(f"{label} CSV row {line} needs a key in {key_column!r}")
        if key in values:
            raise ValueError(
                f"{label} CSV has duplicate key {key!r} on rows {first_lines[key]} and {line}"
            )

        raw_value = row[value_index].strip()
        if raw_value:
            try:
                value = Decimal(raw_value)
            except InvalidOperation as exc:
                raise ValueError(
                    f"{label} CSV row {line} has a non-numeric value: {raw_value!r}"
                ) from exc
            if not value.is_finite():
                raise ValueError(f"{label} CSV row {line} value must be finite")
        else:
            value = None
        values[key] = value
        first_lines[key] = line
    return values


def _metric_values(
    previous: Decimal | None,
    current: Decimal | None,
    previous_present: bool,
    current_present: bool,
) -> tuple[Decimal | None, Decimal | None, Decimal | None, str, str]:
    if not previous_present:
        return None, None, None, "addition", "missing_side"
    if not current_present:
        return None, None, None, "exit", "missing_side"
    if previous is None or current is None:
        return None, None, None, "missing_numeric_value", "missing_numeric_value"

    difference = current - previous
    absolute_difference = abs(difference)
    if previous == 0:
        return difference, absolute_difference, None, "comparable", "zero_previous_value"
    return difference, absolute_difference, difference / previous, "comparable", "available"


def compare_periods(
    previous_text: str,
    current_text: str,
    *,
    key_column: str | None = None,
    value_column: str | None = None,
    previous_key_column: str | None = None,
    previous_value_column: str | None = None,
    current_key_column: str | None = None,
    current_value_column: str | None = None,
    previous_filename: str = "previous.csv",
    current_filename: str = "current.csv",
) -> dict[str, Any]:
    """Compare one numeric value per key across two CSV periods.

    Blank numeric cells remain null. A recorded zero remains numeric zero.
    Duplicate keys are rejected independently in each source CSV.
    """
    selections = {
        "previous_key_column": previous_key_column if previous_key_column is not None else key_column,
        "previous_value_column": previous_value_column if previous_value_column is not None else value_column,
        "current_key_column": current_key_column if current_key_column is not None else key_column,
        "current_value_column": current_value_column if current_value_column is not None else value_column,
    }
    for field, selected in selections.items():
        if not isinstance(selected, str) or not selected.strip():
            raise ValueError(f"{field} must be a non-empty column name")
        selections[field] = selected.strip()
    if not isinstance(previous_filename, str) or not previous_filename:
        raise ValueError("previous_filename must be a non-empty string")
    if not isinstance(current_filename, str) or not current_filename:
        raise ValueError("current_filename must be a non-empty string")

    previous_values = _read_values(
        previous_text,
        selections["previous_key_column"],
        selections["previous_value_column"],
        "Previous",
    )
    current_values = _read_values(
        current_text,
        selections["current_key_column"],
        selections["current_value_column"],
        "Current",
    )
    all_keys = sorted(set(previous_values) | set(current_values))

    rows: list[dict[str, Any]] = []
    ranked_candidates: list[tuple[Decimal, str, dict[str, Any]]] = []
    additions: list[dict[str, Any]] = []
    exits: list[dict[str, Any]] = []
    for key in all_keys:
        previous_present = key in previous_values
        current_present = key in current_values
        previous = previous_values.get(key)
        current = current_values.get(key)
        difference, absolute_difference, rate, change_status, rate_status = _metric_values(
            previous, current, previous_present, current_present
        )
        row: dict[str, Any] = {
            "key": key,
            "previous_value": _decimal_text(previous),
            "current_value": _decimal_text(current),
            "previous_present": previous_present,
            "current_present": current_present,
            "difference": _decimal_text(difference),
            "absolute_difference": _decimal_text(absolute_difference),
            "rate": _decimal_text(rate),
            "rate_status": rate_status,
            "change_status": change_status,
            "rank": None,
        }
        rows.append(row)
        if change_status == "addition":
            additions.append(row.copy())
        elif change_status == "exit":
            exits.append(row.copy())
        elif absolute_difference is not None:
            ranked_candidates.append((absolute_difference, key, row))

    ranked_candidates.sort(key=lambda item: (-item[0], item[1]))
    ranked: list[dict[str, Any]] = []
    for rank, (_, _, row) in enumerate(ranked_candidates, start=1):
        row["rank"] = rank
        ranked.append(row.copy())

    return {
        "key_column": (
            selections["previous_key_column"]
            if selections["previous_key_column"] == selections["current_key_column"]
            else None
        ),
        "value_column": (
            selections["previous_value_column"]
            if selections["previous_value_column"] == selections["current_value_column"]
            else None
        ),
        **selections,
        "previous_filename": previous_filename,
        "current_filename": current_filename,
        "rows": rows,
        "additions": additions,
        "exits": exits,
        "ranked_changes": ranked,
        "summary": {
            "key_count": len(rows),
            "addition_count": len(additions),
            "exit_count": len(exits),
            "ranked_change_count": len(ranked),
        },
    }


def _markdown_cell(value: Any) -> str:
    if value is None:
        return "—"
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _markdown_table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    return [
        "| " + " | ".join(_markdown_cell(value) for value in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *("| " + " | ".join(_markdown_cell(value) for value in row) + " |" for row in rows),
    ]


def _rate_percent(value: str | None) -> str | None:
    if value is None:
        return None
    return _decimal_text(Decimal(value) * Decimal(100)) + "%"


def _rate_label(row: dict[str, Any]) -> str:
    if row["rate"] is not None:
        return _rate_percent(row["rate"])
    if row["rate_status"] == "zero_previous_value":
        return "不可计算（上期值为零）"
    if row["rate_status"] == "missing_numeric_value":
        return "不可计算（数值缺失）"
    return "不适用（新增或退出）"


def render_markdown(result: dict[str, Any]) -> str:
    """Render a comparison result as a Simplified Chinese Markdown report."""
    previous_filename = result["previous_filename"]
    current_filename = result["current_filename"]
    rows = result["rows"]
    comparable_rows = [row for row in rows if row["change_status"] == "comparable"]
    missing_numeric_rows = [
        row for row in rows if row["change_status"] == "missing_numeric_value"
    ]
    status_labels = {
        "comparable": "可比较",
        "missing_numeric_value": "数值缺失",
        "addition": "新增（无上期记录）",
        "exit": "退出（无本期记录）",
    }
    lines = [
        "# 两个期间的数据对比",
        "",
        f"来源文件为 {_markdown_cell(previous_filename)}（上期）和 {_markdown_cell(current_filename)}（本期）。",
        "",
        (
            f"共涉及 {len(rows)} 个键：可比较 {len(comparable_rows)} 个，"
            f"新增 {len(result['additions'])} 个，缺失 {len(result['exits'])} 个，"
            f"数值缺失 {len(missing_numeric_rows)} 个。"
        ),
        "",
        "变化值按本期值减去上期值计算，绝对变化值为其绝对值。变化率按变化值除以上期值计算。",
        "仅两期均有记录且数值齐全的指标列为可比较指标；任一侧数值缺失时不计算变化值和变化率。",
        "上期值为零时仍可比较变化值，但变化率不可计算；新增和缺失指标不参与变化排名。",
        "",
        "## 可比较指标",
        "",
    ]
    lines.extend(_markdown_table(
        [
            "键",
            f"上期值（{previous_filename}）",
            f"本期值（{current_filename}）",
            "变化值",
            "绝对变化值",
            "变化率",
            "状态",
        ],
        [
            [
                row["key"],
                row["previous_value"],
                row["current_value"],
                row["difference"],
                row["absolute_difference"],
                _rate_label(row),
                status_labels[row["change_status"]],
            ]
            for row in comparable_rows
        ],
    ))
    lines.extend([
        "",
        "## 变化排名",
        "",
        "仅列出变化值可计算的指标，按绝对变化值从大到小排列。",
        "",
    ])
    lines.extend(_markdown_table(
        ["排名", "键", "绝对变化值", "变化率"],
        [
            [row["rank"], row["key"], row["absolute_difference"], _rate_label(row)]
            for row in result["ranked_changes"]
        ],
    ))
    lines.extend(["", "## 数值缺失", "", "两期均有记录，但至少一侧数值缺失，因此不计算变化值或变化率，也不参与排名。", ""])
    lines.extend(_markdown_table(
        [
            "键",
            f"上期值（{previous_filename}）",
            f"本期值（{current_filename}）",
            "变化值",
            "变化率",
            "状态",
        ],
        [
            [
                row["key"],
                row["previous_value"],
                row["current_value"],
                row["difference"],
                _rate_label(row),
                status_labels[row["change_status"]],
            ]
            for row in missing_numeric_rows
        ],
    ))
    for title, key, value_field, value_label in (
        ("新增项（新增指标）", "additions", "current_value", "本期值"),
        ("退出项（缺失指标：本期无记录）", "exits", "previous_value", "上期值"),
    ):
        lines.extend(["", f"## {title}", ""])
        lines.extend(_markdown_table(
            ["键", value_label, "说明"],
            [
                [
                    row["key"],
                    row[value_field],
                    status_labels[row["change_status"]],
                ]
                for row in result[key]
            ],
        ))
    return "\n".join(lines) + "\n"


def render_review_csv(result: dict[str, Any]) -> str:
    """Render one review row per key, retaining the key and both source names."""
    output = io.StringIO(newline="")
    fields = [
        "key",
        "previous_filename",
        "current_filename",
        "previous_present",
        "current_present",
        "previous_value",
        "current_value",
        "difference",
        "absolute_difference",
        "rate",
        "rate_status",
        "change_status",
        "rank",
    ]
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in result["rows"]:
        writer.writerow({
            **row,
            "previous_filename": result["previous_filename"],
            "current_filename": result["current_filename"],
            "previous_value": row["previous_value"] or "",
            "current_value": row["current_value"] or "",
            "difference": row["difference"] or "",
            "absolute_difference": row["absolute_difference"] or "",
            "rate": row["rate"] or "",
            "rank": "" if row["rank"] is None else row["rank"],
        })
    return output.getvalue()
