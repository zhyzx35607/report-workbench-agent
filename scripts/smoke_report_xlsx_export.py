#!/usr/bin/env python3
"""通过真实本地 HTTP 服务验证分组 CSV 的 XLSX 导出。"""

from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from decimal import Decimal

import httpx
from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[1]
CSV_CONTENT = "区域,金额,订单号\n华东,120.50,SH-001\n华东,79.50,SH-002\n华南,40.25,SH-003\n华北,100,SH-004\n"
EXPECTED_ROWS = [
    ("华东", Decimal("2"), Decimal("200"), Decimal("100")),
    ("华南", Decimal("1"), Decimal("40.25"), Decimal("40.25")),
    ("华北", Decimal("1"), Decimal("100"), Decimal("100")),
]
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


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
    deadline = time.monotonic() + 90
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


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _upload_xlsx(client: httpx.Client, url: str, csv_path: Path) -> httpx.Response:
    with csv_path.open("rb") as source:
        response = client.post(
            url,
            data={"group_column": "区域", "metric_column": "金额"},
            files={"file": (csv_path.name, source, "text/csv")},
        )
    response.raise_for_status()
    return response


def _check_workbook(workbook_path: Path) -> None:
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        assert workbook.sheetnames == ["分组汇总"], workbook.sheetnames
        worksheet = workbook["分组汇总"]
        rows = list(worksheet.iter_rows(values_only=True))
        assert rows[0] == ("分组统计", None, None, None), rows[0]
        assert rows[1] == ("区域", "记录数", "合计", "平均值"), rows[1]
        assert len(rows) == len(EXPECTED_ROWS) + 2, rows

        actual_rows = []
        for row in rows[2:]:
            assert len(row) == 4, row
            actual_rows.append(
                (row[0], *(Decimal(str(value)) for value in row[1:]))
            )
        assert actual_rows == EXPECTED_ROWS, actual_rows
    finally:
        workbook.close()


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="report-xlsx-export-", dir=temporary_parent) as temporary:
        temporary_dir = Path(temporary)
        csv_path = temporary_dir / "分组汇总冒烟.csv"
        csv_path.write_text(CSV_CONTENT, encoding="utf-8", newline="")
        data_dir = temporary_dir / "report-data"
        data_dir.mkdir()
        process, base_url = _start_server(data_dir, temporary_dir / "uvicorn.log")
        try:
            with httpx.Client(timeout=30) as client:
                page = client.get(base_url)
                page.raise_for_status()
                assert 'id="grouped-summary-export-xlsx"' in page.text, "页面缺少 XLSX 导出控件"

                exported = _upload_xlsx(
                    client,
                    f"{base_url}/api/grouped-csv-summary/export.xlsx",
                    csv_path,
                )
                content_type = exported.headers.get("content-type", "").split(";", 1)[0]
                assert content_type == XLSX_MEDIA_TYPE, content_type
                workbook_path = temporary_dir / "分组汇总.xlsx"
                workbook_path.write_bytes(exported.content)
                _check_workbook(workbook_path)
        finally:
            _stop_server(process)

    print("分组 CSV XLSX 导出冒烟成功：已通过 HTTP 下载并回读中文工作簿。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
