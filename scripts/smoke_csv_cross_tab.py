#!/usr/bin/env python3
"""通过真实本地 HTTP 服务验证 CSV 交叉汇总与导出。"""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx


ROOT = Path(__file__).resolve().parents[1]
CSV_CONTENT = "区域,渠道,金额\n华东,直营,10\n华东,代理,20\n华南,直营,30\n华南,代理,40\n"
EXPECTED_SUM_ROWS = {
    "华东": ("10", "20", "30"),
    "华南": ("30", "40", "70"),
}


def _available_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _start_server(data_dir: Path, log_path: Path) -> tuple[subprocess.Popen, str]:
    port = _available_port()
    environment = os.environ.copy()
    environment["REPORT_DATA_DIR"] = str(data_dir)
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "report_workbench.app:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 30
    with httpx.Client(timeout=1) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"本地应用启动失败：{log_path.read_text(encoding='utf-8')}")
            try:
                if client.get(base_url).status_code == 200:
                    return process, base_url
            except httpx.HTTPError:
                time.sleep(0.1)
    _stop_server(process)
    raise RuntimeError(f"等待本地应用启动超时：{log_path.read_text(encoding='utf-8')}")


def _upload(
    client: httpx.Client,
    url: str,
    csv_path: Path,
    **data: str,
) -> httpx.Response:
    with csv_path.open("rb") as source:
        response = client.post(
            url,
            data=data,
            files={"file": (csv_path.name, source, "text/csv")},
        )
    response.raise_for_status()
    return response


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="csv-cross-tab-", dir=temporary_parent) as temporary:
        temporary_dir = Path(temporary)
        csv_path = temporary_dir / "交叉汇总冒烟.csv"
        csv_path.write_text(CSV_CONTENT, encoding="utf-8", newline="")
        data_dir = temporary_dir / "report-data"
        data_dir.mkdir()
        process, base_url = _start_server(data_dir, temporary_dir / "uvicorn.log")
        try:
            with httpx.Client(timeout=30) as client:
                page = client.get(base_url)
                page.raise_for_status()
                for element_id in (
                    "csv-crosstab-file",
                    "csv-crosstab-row-column",
                    "csv-crosstab-column-column",
                    "csv-crosstab-aggregation",
                    "csv-crosstab-value-column",
                    "csv-crosstab-run",
                    "csv-crosstab-export",
                ):
                    assert f'id="{element_id}"' in page.text, f"页面缺少 {element_id} 控件"

                inspected = _upload(
                    client,
                    f"{base_url}/api/csv-crosstab/columns",
                    csv_path,
                ).json()
                assert inspected["columns"] == ["区域", "渠道", "金额"], inspected
                assert inspected["row_count"] == 4, inspected
                assert inspected["preview"] == [
                    ["华东", "直营", "10"],
                    ["华东", "代理", "20"],
                    ["华南", "直营", "30"],
                    ["华南", "代理", "40"],
                ], inspected

                fields = {"row_column": "区域", "column_column": "渠道"}
                count = _upload(
                    client,
                    f"{base_url}/api/csv-crosstab",
                    csv_path,
                    **fields,
                    aggregation="count",
                ).json()
                assert count["column_values"] == ["直营", "代理"], count
                assert count["rows"] == [
                    {"row_value": "华东", "cells": [1, 1], "total": 2},
                    {"row_value": "华南", "cells": [1, 1], "total": 2},
                ], count
                assert count["column_totals"] == [2, 2], count
                assert count["grand_total"] == 4, count
                assert count["row_count"] == 4 and count["skipped_rows"] == 0, count
                assert count["value_column"] is None, count

                sum_fields = {
                    **fields,
                    "aggregation": "sum",
                    "value_column": "金额",
                }
                summary = _upload(
                    client,
                    f"{base_url}/api/csv-crosstab",
                    csv_path,
                    **sum_fields,
                ).json()
                assert summary["column_values"] == ["直营", "代理"], summary
                actual_rows = {
                    row["row_value"]: (
                        row["cells"][0],
                        row["cells"][1],
                        row["total"],
                    )
                    for row in summary["rows"]
                }
                assert actual_rows == EXPECTED_SUM_ROWS, actual_rows
                assert summary["column_totals"] == ["40", "60"], summary
                assert summary["grand_total"] == "100", summary
                assert summary["row_count"] == 4 and summary["skipped_rows"] == 0, summary

                exported = _upload(
                    client,
                    f"{base_url}/api/csv-crosstab/export",
                    csv_path,
                    **sum_fields,
                )
                rows = list(
                    csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig")))
                )
                assert rows == [
                    {"区域": "华东", "直营": "10", "代理": "20", "合计": "30"},
                    {"区域": "华南", "直营": "30", "代理": "40", "合计": "70"},
                    {"区域": "合计", "直营": "40", "代理": "60", "合计": "100"},
                ], rows
        finally:
            _stop_server(process)

    print("CSV 交叉汇总冒烟成功：已验证页面入口、导入预览、数量/求和及 CSV 导出回读。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
