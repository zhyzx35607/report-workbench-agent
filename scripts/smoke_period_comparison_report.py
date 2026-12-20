#!/usr/bin/env python3
"""Exercise period comparison through the CLI and running HTTP API."""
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
WORKSPACE_ID = "c01a3ae6-27e3-4ce2-bd5f-5346390eb148"
PREVIOUS_CSV = "分组,上期金额\n中文甲,100\n乙,200\n零基数,0\n缺失数值,9\n退出项,40\n"
CURRENT_CSV = "类别,本期金额\n中文甲,130\n乙,150\n零基数,10\n缺失数值,\n新增项,35\n"
CLI_PREVIOUS_CSV = PREVIOUS_CSV + "不变项,60\n"
CLI_CURRENT_CSV = CURRENT_CSV + "不变项,60\n"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def start_server(data_dir: Path, port: int) -> subprocess.Popen:
    environment = os.environ.copy()
    environment["REPORT_DATA_DIR"] = str(data_dir)
    temp_dir = Path(environment.get("TMPDIR", tempfile.gettempdir()))
    runtime_pythons = (
        temp_dir / "venv" / "report-workbench-agent" / "bin" / "python",
        temp_dir / "venv" / "bin" / "python",
    )
    python = next(
        (str(candidate) for candidate in runtime_pythons if candidate.is_file()),
        sys.executable,
    )
    return subprocess.Popen(
        [
            python,
            "-m",
            "uvicorn",
            "report_workbench.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "error",
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )


def wait_for_server(process: subprocess.Popen, base_url: str) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _, stderr = process.communicate()
            raise RuntimeError(
                f"Local report app failed to start: {stderr.strip() or 'no error output'}"
            )
        try:
            response = httpx.get(base_url, timeout=1)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise RuntimeError("Timed out waiting for local report app")


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def upload_files(previous_csv: bytes, current_csv: bytes) -> dict:
    return {
        "previous_file": ("previous.csv", previous_csv, "text/csv; charset=utf-8"),
        "current_file": ("current.csv", current_csv, "text/csv; charset=utf-8"),
    }


def run_csv_comparison(
    previous_path: Path,
    current_path: Path,
    output_path: Path,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench",
            "compare-csv",
            str(previous_path),
            str(current_path),
            "--previous-key-column",
            "分组",
            "--previous-value-column",
            "上期金额",
            "--current-key-column",
            "类别",
            "--current-value-column",
            "本期金额",
            "--output",
            str(output_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def smoke_cli(temporary: Path) -> None:
    previous_path = temporary / "cli-previous.csv"
    current_path = temporary / "cli-current.csv"
    output_path = temporary / "cli-comparison.md"
    previous_path.write_text(CLI_PREVIOUS_CSV, encoding="utf-8", newline="")
    current_path.write_text(CLI_CURRENT_CSV, encoding="utf-8", newline="")
    previous_bytes = previous_path.read_bytes()
    current_bytes = current_path.read_bytes()

    generated = run_csv_comparison(previous_path, current_path, output_path)
    assert generated.returncode == 0, generated.stderr or generated.stdout
    assert output_path.is_file(), generated.stdout
    markdown = output_path.read_text(encoding="utf-8")
    assert "# 两个期间的数据对比" in markdown
    assert "## 可比较指标" in markdown
    assert "| 中文甲 | 100 | 130 | 30 | 30 | 30% | 可比较 |" in markdown
    assert "| 乙 | 200 | 150 | -50 | 50 | -25% | 可比较 |" in markdown
    assert "| 不变项 | 60 | 60 | 0 | 0 | 0% | 可比较 |" in markdown
    assert "| 零基数 | 0 | 10 | 10 | 10 | 不可计算（上期值为零） | 可比较 |" in markdown
    assert "## 数值缺失" in markdown
    assert "| 缺失数值 | 9 | — | — | 不可计算（数值缺失） | 数值缺失 |" in markdown
    assert "## 新增项（新增指标）" in markdown
    assert "| 新增项 | 35 | 新增（无上期记录） |" in markdown
    assert "## 退出项（缺失指标：本期无记录）" in markdown
    assert "| 退出项 | 40 | 退出（无本期记录） |" in markdown

    duplicate_path = temporary / "cli-duplicate.csv"
    duplicate_path.write_text("分组,上期金额\n重复,10\n重复,11\n", encoding="utf-8", newline="")
    duplicate_output_path = temporary / "duplicate-comparison.md"
    rejected = run_csv_comparison(duplicate_path, current_path, duplicate_output_path)
    assert rejected.returncode != 0, rejected.stdout
    assert rejected.stderr.strip(), "duplicate-key failure did not explain the error"
    assert not duplicate_output_path.exists(), "duplicate input produced a report"
    assert previous_path.read_bytes() == previous_bytes
    assert current_path.read_bytes() == current_bytes


def main() -> None:
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"

    # TemporaryDirectory uses the system TMPDIR when it is configured.
    with tempfile.TemporaryDirectory(prefix="period-comparison-smoke-") as temporary:
        data_dir = Path(temporary) / "data"
        previous_path = Path(temporary) / "previous.csv"
        current_path = Path(temporary) / "current.csv"
        previous_path.write_text(PREVIOUS_CSV, encoding="utf-8", newline="")
        current_path.write_text(CURRENT_CSV, encoding="utf-8", newline="")
        previous_bytes = previous_path.read_bytes()
        current_bytes = current_path.read_bytes()
        smoke_cli(Path(temporary))
        server = start_server(data_dir, port)
        try:
            wait_for_server(server, base_url)
            with httpx.Client(
                base_url=base_url,
                headers={"X-Workspace-Id": WORKSPACE_ID},
                timeout=httpx.Timeout(30, connect=5),
            ) as client:
                columns_response = client.post(
                    "/api/period-comparison/columns",
                    files=upload_files(previous_bytes, current_bytes),
                )
                assert columns_response.status_code == 200, columns_response.text
                column_info = columns_response.json()
                assert column_info["columns"] == {
                    "previous": ["分组", "上期金额"],
                    "current": ["类别", "本期金额"],
                }, column_info
                assert column_info["previous_preview"][0] == ["中文甲", "100"]
                assert column_info["current_preview"][0] == ["中文甲", "130"]

                response = client.post(
                    "/api/period-comparison/compare",
                    files=upload_files(previous_bytes, current_bytes),
                    data={
                        "previous_key_column": "分组",
                        "previous_value_column": "上期金额",
                        "current_key_column": "类别",
                        "current_value_column": "本期金额",
                    },
                )
                assert response.status_code == 200, response.text
                comparison = response.json()
                assert comparison["previous_filename"] == "previous.csv"
                assert comparison["current_filename"] == "current.csv"

                rows = {row["key"]: row for row in comparison["rows"]}
                assert rows["中文甲"]["difference"] == "30", rows["中文甲"]
                assert rows["中文甲"]["rate"] == "0.3", rows["中文甲"]
                assert rows["乙"]["difference"] == "-50", rows["乙"]
                assert rows["乙"]["rate"] == "-0.25", rows["乙"]
                assert [row["key"] for row in comparison["ranked_changes"]] == [
                    "乙",
                    "中文甲",
                    "零基数",
                ]
                assert [row["rank"] for row in comparison["ranked_changes"]] == [1, 2, 3]

                zero_base = rows["零基数"]
                assert zero_base["previous_value"] == "0"
                assert zero_base["current_value"] == "10"
                assert zero_base["rate"] is None
                assert zero_base["rate_status"] == "zero_previous_value"

                missing_value = rows["缺失数值"]
                assert missing_value["previous_value"] == "9"
                assert missing_value["current_present"] is True
                assert missing_value["current_value"] is None
                assert missing_value["difference"] is None
                assert missing_value["rate_status"] == "missing_numeric_value"
                assert missing_value["change_status"] == "missing_numeric_value"
                assert missing_value["rank"] is None

                assert [row["key"] for row in comparison["additions"]] == ["新增项"]
                assert [row["key"] for row in comparison["exits"]] == ["退出项"]

                markdown = comparison["markdown"]
                assert "# 两个期间的数据对比" in markdown
                assert "## 变化排名" in markdown
                assert "## 新增项" in markdown and "## 退出项" in markdown
                assert "中文甲" in markdown and "零基数" in markdown
                assert "不可计算（上期值为零）" in markdown
                assert "不可计算（数值缺失）" in markdown
                assert "previous.csv" in markdown and "current.csv" in markdown

                review_rows = {
                    row["key"]: row
                    for row in csv.DictReader(io.StringIO(comparison["csv"]))
                }
                assert review_rows["乙"]["difference"] == "-50"
                assert review_rows["乙"]["rank"] == "1"
                assert review_rows["中文甲"]["previous_value"] == "100"
                assert review_rows["缺失数值"]["current_value"] == ""
                assert review_rows["缺失数值"]["difference"] == ""
                assert review_rows["零基数"]["rate"] == ""
                assert review_rows["零基数"]["previous_filename"] == "previous.csv"
                assert review_rows["零基数"]["current_filename"] == "current.csv"

                duplicate_previous = "分组,上期金额\n重复,10\n重复,11\n"
                rejected = client.post(
                    "/api/period-comparison/compare",
                    files=upload_files(duplicate_previous.encode("utf-8"), current_bytes),
                    data={
                        "previous_key_column": "分组",
                        "previous_value_column": "上期金额",
                        "current_key_column": "类别",
                        "current_value_column": "本期金额",
                    },
                )
                assert rejected.status_code == 422, rejected.text
                error = rejected.json()
                assert isinstance(error.get("detail"), str) and error["detail"], error
                assert set(error) == {"detail"}, error
        finally:
            stop_server(server)

    print(
        "期间 CSV 对比 CLI 与 HTTP 冒烟通过：报告结果、重复键拒绝、"
        "输入保留及中英文列映射均符合预期。"
    )


if __name__ == "__main__":
    main()
