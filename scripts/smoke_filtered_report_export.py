#!/usr/bin/env python3
"""通过真实 HTTP 服务验证 KPI 差异简报的分组来源行 CSV 导出。"""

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
BASELINE_CSV = "区域,收入,订单号\n华东,100,SH-001\n华南,80,SH-002\n华南,120,SH-003\n"
CURRENT_CSV = "区域,收入,订单号\n华南,90,SH-101\n华东,110,SH-102\n华南,130,SH-103\n"
EXPECTED_ROWS = [
    ("基准期间", "3", "华南", "80", "华南", "80", "SH-002"),
    ("基准期间", "4", "华南", "120", "华南", "120", "SH-003"),
    ("当前期间", "2", "华南", "90", "华南", "90", "SH-101"),
    ("当前期间", "4", "华南", "130", "华南", "130", "SH-103"),
]
EXPECTED_COLUMNS = ["期间", "CSV 行", "分组", "指标原值", "区域", "收入", "订单号"]
WORKSPACE_HEADERS = {"X-Workspace-Id": "c01a3ae6-27e3-4ce2-bd5f-5346390eb148"}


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
    process.terminate()
    process.wait(timeout=5)
    raise RuntimeError(f"等待本地应用启动超时：{log_path.read_text(encoding='utf-8')}")


def _upload_pair(
    client: httpx.Client,
    url: str,
    baseline_path: Path,
    current_path: Path,
    headers: dict[str, str] | None = None,
    **data: str,
) -> httpx.Response:
    with baseline_path.open("rb") as baseline, current_path.open("rb") as current:
        response = client.post(
            url,
            data=data,
            files={
                "baseline_file": (baseline_path.name, baseline, "text/csv"),
                "current_file": (current_path.name, current, "text/csv"),
            },
            headers=headers,
        )
    if response.is_error:
        raise AssertionError(f"HTTP {response.status_code} {url}: {response.text}")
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
    with tempfile.TemporaryDirectory(prefix="filtered-report-export-", dir=temporary_parent) as temporary:
        temporary_dir = Path(temporary)
        baseline_path = temporary_dir / "基准期间.csv"
        current_path = temporary_dir / "当前期间.csv"
        baseline_path.write_text(BASELINE_CSV, encoding="utf-8", newline="")
        current_path.write_text(CURRENT_CSV, encoding="utf-8", newline="")
        data_dir = temporary_dir / "report-data"
        data_dir.mkdir()
        process, base_url = _start_server(data_dir, temporary_dir / "uvicorn.log")
        try:
            with httpx.Client(timeout=30) as client:
                columns = _upload_pair(
                    client,
                    f"{base_url}/api/variance-brief/columns",
                    baseline_path,
                    current_path,
                    headers=WORKSPACE_HEADERS,
                ).json()
                assert columns["columns"] == {
                    "baseline": ["区域", "收入", "订单号"],
                    "current": ["区域", "收入", "订单号"],
                }, columns
                assert columns["baseline_rows"] == columns["current_rows"] == 3, columns

                report = _upload_pair(
                    client,
                    f"{base_url}/api/variance-brief/compare",
                    baseline_path,
                    current_path,
                    headers=WORKSPACE_HEADERS,
                    baseline_metric="收入",
                    baseline_group="区域",
                    current_metric="收入",
                    current_group="区域",
                    aggregation="sum",
                ).json()
                report_id = report["id"]
                assert report["baseline"]["total"] == "300", report
                assert report["current"]["total"] == "330", report

                exported = client.get(
                    f"{base_url}/api/variance-brief/{report_id}/source-rows.csv",
                    params={"group": "华南"},
                    headers=WORKSPACE_HEADERS,
                )
                exported.raise_for_status()
                disposition = exported.headers.get("content-disposition", "")
                assert "attachment" in disposition.lower() and disposition.endswith(".csv\""), disposition
                assert exported.headers.get("content-type", "").startswith("text/csv"), exported.headers

                reader = csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig")))
                assert reader.fieldnames == EXPECTED_COLUMNS, reader.fieldnames
                rows = list(reader)
                actual_rows = [tuple(row[column] for column in EXPECTED_COLUMNS) for row in rows]
                assert actual_rows == EXPECTED_ROWS, actual_rows
                assert {row["分组"] for row in rows} == {"华南"}, rows
                assert {row["期间"] for row in rows} == {"基准期间", "当前期间"}, rows
        finally:
            _stop_server(process)

    print("KPI 差异简报导出冒烟成功：已验证所选分组的双期间来源行 CSV。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
