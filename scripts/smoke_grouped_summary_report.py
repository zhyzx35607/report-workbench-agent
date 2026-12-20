#!/usr/bin/env python3
"""通过真实 HTTP 验收 CSV 分组汇总报告、Markdown 下载及严格数值校验。"""

from __future__ import annotations

from decimal import Decimal
from hashlib import sha256
import os
from pathlib import Path
import re
import sys
import tempfile

import httpx

from smoke_grouped_csv_comparison import (
    _available_port,
    _start_server,
    _stop_server,
    _wait_for_server,
)


CSV_CONTENT = (
    "部门,渠道,金额,明细编号\n"
    "市场部,直营,120.50,M-001\n"
    "市场部,直营,-20.25,M-002\n"
    "市场部,代理,30.10,M-003\n"
    "运营部,直营,69.65,O-001\n"
    ",代理,5.00,B-001\n"
    "运营部,,-2.00,O-002\n"
)
EXPECTED_DOUBLE = {
    ("市场部", "直营"): (2, "100.25", "50.125"),
    ("市场部", "代理"): (1, "30.1", "30.1"),
    ("运营部", "直营"): (1, "69.65", "69.65"),
    ("", "代理"): (1, "5", "5"),
    ("运营部", ""): (1, "-2", "-2"),
}
EXPECTED_SINGLE = {
    ("市场部",): (3, "130.35", "43.45"),
    ("运营部",): (2, "67.65", "33.825"),
    ("",): (1, "5", "5"),
}
EXPECTED_TOTALS = (6, "203", "33.83333333333333333333333333")
INVALID_CASES = (
    (
        "非法金额.csv",
        "部门,渠道,金额,明细编号\n市场部,直营,1,A-001\n运营部,代理,无效,A-002\n",
        3,
        "无效",
    ),
    (
        "空金额含空行.csv",
        "部门,渠道,金额,明细编号\n\n市场部,直营,1,A-001\n\n运营部,代理,,A-002\n",
        5,
        "",
    ),
    (
        "NaN金额含多行引用.csv",
        '部门,渠道,金额,明细编号\n市场部,直营,1,"第一行\n第二行"\n\n运营部,代理,NaN,A-002\n',
        5,
        "NaN",
    ),
)


def _upload(
    client: httpx.Client,
    endpoint: str,
    csv_path: Path,
    fields: dict[str, str] | None = None,
) -> httpx.Response:
    with csv_path.open("rb") as source:
        return client.post(
            endpoint,
            data=fields,
            files={"file": (csv_path.name, source, "text/csv; charset=utf-8")},
        )


def _numeric_values(count: int, total: str, average: str) -> tuple[int, Decimal, Decimal]:
    return count, Decimal(total), Decimal(average)


def _check_markdown(
    markdown: str,
    filename: str,
    group_columns: list[str],
    expected_groups: dict[tuple[str, ...], tuple[int, str, str]],
) -> None:
    assert isinstance(markdown, str) and markdown.strip(), "API 未返回 Markdown 报告"
    for expected in ("CSV", "分组", "汇总", filename, "金额", "总计", "（空白）", *group_columns):
        assert expected in markdown, (expected, markdown)

    table_rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in markdown.splitlines()
        if line.strip().startswith("|")
    ]
    assert table_rows and table_rows[0][: len(group_columns)] == group_columns, markdown
    for group_values, expected_values in expected_groups.items():
        display_values = [value or "（空白）" for value in group_values]
        matching_rows = [row for row in table_rows if row[: len(group_columns)] == display_values]
        assert len(matching_rows) == 1, (display_values, markdown)
        row = matching_rows[0]
        assert len(row) == len(group_columns) + 3, row
        actual = _numeric_values(int(row[-3]), row[-2], row[-1])
        assert actual == _numeric_values(*expected_values), (row, expected_values)

    total_rows = [row for row in table_rows if row[0] == "总计"]
    assert len(total_rows) == 1, markdown
    total_row = total_rows[0]
    assert _numeric_values(int(total_row[-3]), total_row[-2], total_row[-1]) == _numeric_values(
        *EXPECTED_TOTALS
    ), total_row


def _check_summary(
    summary: dict,
    filename: str,
    group_columns: list[str],
    expected_groups: dict[tuple[str, ...], tuple[int, str, str]],
) -> None:
    assert summary["filename"] == filename, summary
    assert summary["group_columns"] == group_columns, summary
    assert summary["metric_column"] == "金额", summary
    assert summary["row_count"] == 6, summary
    assert summary["skipped_rows"] == 0, summary
    assert len(summary["groups"]) == len(expected_groups), summary
    actual_groups = {
        tuple(group["group_values"]): _numeric_values(
            group["count"], group["total"], group["average"]
        )
        for group in summary["groups"]
    }
    assert actual_groups == {
        group_values: _numeric_values(*values) for group_values, values in expected_groups.items()
    }, actual_groups
    totals = summary["totals"]
    assert _numeric_values(totals["count"], totals["total"], totals["average"]) == _numeric_values(
        *EXPECTED_TOTALS
    ), totals
    _check_markdown(summary["markdown"], filename, group_columns, expected_groups)


def _check_invalid_csv(client: httpx.Client, csv_path: Path, row_number: int, value: str) -> None:
    fields = {"group_column": "部门", "group_column_2": "渠道", "metric_column": "金额"}
    for endpoint in ("/api/grouped-csv-summary", "/api/grouped-csv-summary/export.md"):
        response = _upload(client, endpoint, csv_path, fields)
        assert response.status_code == 400, (endpoint, csv_path.name, response.status_code, response.text)
        detail = response.json().get("detail", "")
        assert isinstance(detail, str), (endpoint, detail)
        assert re.search(rf"第\s*{row_number}\s*行", detail), (csv_path.name, detail)
        assert re.search(r"第\s*3\s*列", detail), (csv_path.name, detail)
        assert "金额" in detail, (csv_path.name, detail)
        if value:
            assert value in detail, (csv_path.name, detail)
        else:
            assert "空" in detail, (csv_path.name, detail)


def _check_inputs_unchanged(snapshots: dict[Path, tuple[bytes, str]]) -> None:
    for csv_path, (original_bytes, original_hash) in snapshots.items():
        current_bytes = csv_path.read_bytes()
        assert current_bytes == original_bytes, f"输入 CSV 被修改：{csv_path.name}"
        assert sha256(current_bytes).hexdigest() == original_hash, f"输入 CSV 校验失败：{csv_path.name}"


def main() -> int:
    configured_tmpdir = os.environ.get("TMPDIR")
    if not configured_tmpdir:
        raise RuntimeError("请设置 TMPDIR；临时 CSV、导出文件、报告数据和日志必须写入该目录。")
    temporary_parent = Path(configured_tmpdir).resolve()
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="grouped-summary-report-", dir=temporary_parent) as temporary:
        temporary_dir = Path(temporary)
        csv_path = temporary_dir / "部门渠道金额明细.csv"
        csv_path.write_bytes(CSV_CONTENT.encode("utf-8"))
        invalid_paths = []
        for filename, content, row_number, value in INVALID_CASES:
            invalid_path = temporary_dir / filename
            invalid_path.write_bytes(content.encode("utf-8"))
            invalid_paths.append((invalid_path, row_number, value))
        snapshots = {}
        for input_path in (csv_path, *(item[0] for item in invalid_paths)):
            content = input_path.read_bytes()
            snapshots[input_path] = (content, sha256(content).hexdigest())

        port = _available_port()
        base_url = f"http://127.0.0.1:{port}"
        log_path = temporary_dir / "uvicorn.log"
        process = _start_server(temporary_dir / "report-data", log_path, port)
        try:
            _wait_for_server(process, base_url, log_path)
            with httpx.Client(base_url=base_url, timeout=60, trust_env=False) as client:
                page = client.get("/")
                page.raise_for_status()
                for element_id in (
                    "grouped-summary-file",
                    "grouped-summary-group",
                    "grouped-summary-group-2",
                    "grouped-summary-metric",
                    "grouped-summary-run",
                    "grouped-summary-export-markdown",
                ):
                    assert f'id="{element_id}"' in page.text, f"页面缺少 {element_id} 控件"

                columns_response = _upload(client, "/api/grouped-csv-summary/columns", csv_path)
                columns_response.raise_for_status()
                columns = columns_response.json()
                assert columns["filename"] == csv_path.name, columns
                assert columns["columns"] == ["部门", "渠道", "金额", "明细编号"], columns

                for group_columns, expected_groups in (
                    (["部门", "渠道"], EXPECTED_DOUBLE),
                    (["部门"], EXPECTED_SINGLE),
                ):
                    fields = {"group_column": "部门", "metric_column": "金额"}
                    if len(group_columns) == 2:
                        fields["group_column_2"] = "渠道"
                    response = _upload(client, "/api/grouped-csv-summary", csv_path, fields)
                    response.raise_for_status()
                    summary = response.json()
                    _check_summary(summary, csv_path.name, group_columns, expected_groups)

                    exported = _upload(client, "/api/grouped-csv-summary/export.md", csv_path, fields)
                    exported.raise_for_status()
                    assert exported.headers.get("content-type", "").startswith("text/markdown"), exported.headers
                    disposition = exported.headers.get("content-disposition", "").lower()
                    assert "attachment" in disposition and ".md" in disposition, disposition
                    export_path = temporary_dir / f"{len(group_columns)}维分组汇总实际下载.md"
                    export_path.write_bytes(exported.content)
                    assert export_path.read_bytes() == exported.content, export_path
                    markdown = export_path.read_text(encoding="utf-8")
                    assert markdown == summary["markdown"], "下载内容与生成 API 返回的 Markdown 不一致"
                    _check_markdown(markdown, csv_path.name, group_columns, expected_groups)

                for invalid_path, row_number, value in invalid_paths:
                    _check_invalid_csv(client, invalid_path, row_number, value)
        finally:
            _stop_server(process)
            _check_inputs_unchanged(snapshots)

    print(
        "分组汇总报告冒烟成功：6 条明细、金额总计 203；双维 5 组、单维 3 组；"
        "已验证空白分组、Markdown 下载回读、非法数值真实行列及所有输入 CSV 字节和 SHA256 不变。"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"分组汇总报告冒烟失败：{exc}", file=sys.stderr)
        raise
