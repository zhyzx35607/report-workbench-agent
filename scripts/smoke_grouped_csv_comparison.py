#!/usr/bin/env python3
"""Exercise grouped CSV comparison and saved-report exports over HTTP."""
from __future__ import annotations

from html.parser import HTMLParser
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4

import httpx


ROOT = Path(__file__).resolve().parents[1]
PREVIOUS_CSV = "区域,销售额\n增长组,15\n下降组,120\n基期独有,8\n指标缺失,4\n"
CURRENT_CSV = "地区,收入\n增长组,40\n下降组,90\n对比期新增,11\n指标缺失,\n"
TITLE = "分组对比冒烟报告"


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.parts.append(data.strip())


def _html_text(document: str) -> str:
    parser = _TextExtractor()
    parser.feed(document)
    return " ".join(parser.parts)


def _available_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _start_server(data_dir: Path, log_path: Path, port: int) -> subprocess.Popen:
    environment = os.environ.copy()
    environment["REPORT_DATA_DIR"] = str(data_dir)
    temporary_parent = Path(environment.get("TMPDIR") or tempfile.gettempdir())
    runtime_pythons = (
        temporary_parent / "venv" / "report-workbench-agent" / "bin" / "python",
        temporary_parent / "venv" / "bin" / "python",
    )
    python = next(
        (str(candidate) for candidate in runtime_pythons if candidate.is_file()),
        sys.executable,
    )
    with log_path.open("w", encoding="utf-8") as log:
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
            stdout=log,
            stderr=subprocess.STDOUT,
        )


def _wait_for_server(process: subprocess.Popen, base_url: str, log_path: Path) -> None:
    deadline = time.monotonic() + 120
    with httpx.Client(timeout=1, trust_env=False) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(
                    "本地报告应用启动失败："
                    + (log_path.read_text(encoding="utf-8").strip() or "无日志输出")
                )
            try:
                if client.get(base_url).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.2)
    raise RuntimeError(
        "等待本地报告应用启动超时："
        + (log_path.read_text(encoding="utf-8").strip() or "无日志输出")
    )


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _post_comparison_files(
    client: httpx.Client,
    path: str,
    previous_path: Path,
    current_path: Path,
    *,
    data: dict[str, str] | None = None,
) -> httpx.Response:
    with previous_path.open("rb") as previous, current_path.open("rb") as current:
        response = client.post(
            path,
            data=data,
            files={
                "previous_file": (previous_path.name, previous, "text/csv"),
                "current_file": (current_path.name, current, "text/csv"),
            },
        )
    response.raise_for_status()
    return response


def _assert_contains_comparison_content(content: str) -> None:
    for value in (
        "增长组",
        "25",
        "上升",
        "下降组",
        "-30",
        "下降",
        "基期独有",
        "-8",
        "移除",
        "对比期新增",
        "11",
        "新增",
        "基期组存在",
        "对比期组存在",
        "指标缺失（数据不完整）",
    ):
        assert value in content, f"报告内容缺少 {value!r}"


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="grouped-csv-comparison-smoke-", dir=temporary_parent
    ) as temporary:
        temporary_dir = Path(temporary)
        previous_path = temporary_dir / "基期.csv"
        current_path = temporary_dir / "对比期.csv"
        previous_path.write_text(PREVIOUS_CSV, encoding="utf-8", newline="")
        current_path.write_text(CURRENT_CSV, encoding="utf-8", newline="")
        data_dir = temporary_dir / "report-data"
        port = _available_port()
        base_url = f"http://127.0.0.1:{port}"
        log_path = temporary_dir / "uvicorn.log"
        workspace = str(uuid4())
        headers = {"X-Workspace-Id": workspace}
        process = _start_server(data_dir, log_path, port)
        try:
            _wait_for_server(process, base_url, log_path)
            with httpx.Client(
                base_url=base_url,
                headers=headers,
                timeout=httpx.Timeout(30, connect=5),
                trust_env=False,
            ) as client:
                columns = _post_comparison_files(
                    client,
                    "/api/grouped-csv-comparison/columns",
                    previous_path,
                    current_path,
                ).json()
                assert columns["columns"] == {
                    "previous": ["区域", "销售额"],
                    "current": ["地区", "收入"],
                }, columns
                assert columns["previous_preview"][0] == ["增长组", "15"]
                assert columns["current_preview"][0] == ["增长组", "40"]

                result = _post_comparison_files(
                    client,
                    "/api/grouped-csv-comparison",
                    previous_path,
                    current_path,
                    data={
                        "previous_group_column": "区域",
                        "previous_metric_column": "销售额",
                        "current_group_column": "地区",
                        "current_metric_column": "收入",
                        "title": TITLE,
                    },
                ).json()
                report_id = result["report_id"]
                assert UUID(report_id).version == 4, report_id
                assert result["title"] == TITLE

                rows = {row["group"]: row for row in result["rows"]}
                assert rows["增长组"] == {
                    "group": "增长组",
                    "previous_total": "15",
                    "current_total": "40",
                    "difference": "25",
                    "status": "changed",
                    "direction": "increased",
                    "previous_group_present": True,
                    "current_group_present": True,
                    "previous_skipped_rows": 0,
                    "current_skipped_rows": 0,
                }, rows["增长组"]
                assert rows["下降组"] == {
                    "group": "下降组",
                    "previous_total": "120",
                    "current_total": "90",
                    "difference": "-30",
                    "status": "changed",
                    "direction": "decreased",
                    "previous_group_present": True,
                    "current_group_present": True,
                    "previous_skipped_rows": 0,
                    "current_skipped_rows": 0,
                }, rows["下降组"]
                assert rows["基期独有"]["previous_total"] == "8"
                assert rows["基期独有"]["current_total"] is None
                assert rows["基期独有"]["difference"] == "-8"
                assert rows["基期独有"]["status"] == "removed"
                assert rows["基期独有"]["direction"] == "decreased"
                assert rows["基期独有"]["previous_group_present"] is True
                assert rows["基期独有"]["current_group_present"] is False
                assert rows["对比期新增"]["previous_total"] is None
                assert rows["对比期新增"]["current_total"] == "11"
                assert rows["对比期新增"]["difference"] == "11"
                assert rows["对比期新增"]["status"] == "added"
                assert rows["对比期新增"]["direction"] == "increased"
                assert rows["对比期新增"]["previous_group_present"] is False
                assert rows["对比期新增"]["current_group_present"] is True

                missing_metric = rows["指标缺失"]
                missing_status = str(missing_metric["status"]).lower()
                assert missing_status == "incomplete", missing_metric
                assert missing_metric["previous_total"] == "4", missing_metric
                assert missing_metric["current_total"] is None, missing_metric
                assert missing_metric["difference"] is None, missing_metric
                assert missing_metric["direction"] not in {"increased", "decreased"}, missing_metric
                assert missing_metric["previous_group_present"] is True, missing_metric
                assert missing_metric["current_group_present"] is True, missing_metric
                assert missing_metric["current_skipped_rows"] == 1, missing_metric

                report_response = client.get(f"/api/jobs/{report_id}")
                report_response.raise_for_status()
                report = report_response.json()
                assert report["status"] == "completed", report
                assert report["title"] == TITLE, report
                assert report["markdown"] == result["markdown"]
                _assert_contains_comparison_content(report["markdown"])

                preview = client.get(
                    f"/api/jobs/{report_id}/preview", params={"workspace": workspace}
                )
                preview.raise_for_status()
                _assert_contains_comparison_content(_html_text(preview.text))

                markdown_export = client.get(f"/api/jobs/{report_id}/export/md")
                markdown_export.raise_for_status()
                assert markdown_export.headers["content-type"].startswith("text/markdown")
                _assert_contains_comparison_content(markdown_export.text)

                html_export = client.get(f"/api/jobs/{report_id}/export/html")
                html_export.raise_for_status()
                assert html_export.headers["content-type"].startswith("text/html")
                _assert_contains_comparison_content(_html_text(html_export.text))
        finally:
            _stop_server(process)

    print(
        "分组 CSV 对比 HTTP 冒烟通过：真实上传、共同组增减、两期独有组、"
        "指标缺失及报告预览/Markdown/HTML 导出均符合预期。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
