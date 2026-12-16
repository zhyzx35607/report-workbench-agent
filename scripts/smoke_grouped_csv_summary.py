#!/usr/bin/env python3
"""通过真实本地 HTTP 服务验证单份 CSV 的分组汇总与导出。"""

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
CSV_CONTENT = "区域,金额,订单号\n华东,120.50,SH-001\n华东,79.50,SH-002\n华南,40.25,SH-003\n华北,100,SH-004\n"
EXPECTED = {
    "华东": (2, "200", "100"),
    "华南": (1, "40.25", "40.25"),
    "华北": (1, "100", "100"),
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
    process.terminate()
    process.wait(timeout=5)
    raise RuntimeError(f"等待本地应用启动超时：{log_path.read_text(encoding='utf-8')}")


def _upload(client: httpx.Client, url: str, csv_path: Path, **data: str) -> httpx.Response:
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
    with tempfile.TemporaryDirectory(prefix="grouped-csv-summary-", dir=temporary_parent) as temporary:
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
                for element_id in (
                    "grouped-summary-file",
                    "grouped-summary-group",
                    "grouped-summary-metric",
                    "grouped-summary-run",
                    "grouped-summary-export",
                ):
                    assert f'id="{element_id}"' in page.text, f"页面缺少 {element_id} 控件"

                columns = _upload(
                    client,
                    f"{base_url}/api/grouped-csv-summary/columns",
                    csv_path,
                ).json()["columns"]
                assert columns == ["区域", "金额", "订单号"], columns

                fields = {"group_column": "区域", "metric_column": "金额"}
                summary = _upload(
                    client,
                    f"{base_url}/api/grouped-csv-summary",
                    csv_path,
                    **fields,
                ).json()
                assert summary["row_count"] == 4, summary
                assert summary["skipped_rows"] == 0, summary
                actual = {
                    row["group"]: (row["count"], row["total"], row["average"])
                    for row in summary["groups"]
                }
                assert actual == EXPECTED, actual

                exported = _upload(
                    client,
                    f"{base_url}/api/grouped-csv-summary/export",
                    csv_path,
                    **fields,
                )
                rows = csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig")))
                round_trip = {
                    row["group"]: (int(row["count"]), row["total"], row["average"])
                    for row in rows
                }
                assert round_trip == EXPECTED, round_trip
        finally:
            _stop_server(process)

    print("分组 CSV 汇总冒烟成功：已验证页面入口、CSV 导入、3 组汇总及导出回读。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
