#!/usr/bin/env python3
"""Exercise grouped CSV PDF export through the real local workbench server."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

import httpx


ROOT = Path(__file__).resolve().parents[1]
CSV_CONTENT = (
    "区域,金额,订单号\n"
    "华东,120.50,SH-001\n"
    "华东,79.50,SH-002\n"
    "华南,40.25,SH-003\n"
    "华北,100,SH-004\n"
)
NO_DATA_CSV = "区域,金额,订单号\n华东,无效,SH-005\n"
FORM_FIELDS = {"group_column": "区域", "metric_column": "金额"}
EXPECTED_GROUPS = {
    "华东": {"count": 2, "total": "200", "average": "100"},
    "华南": {"count": 1, "total": "40.25", "average": "40.25"},
    "华北": {"count": 1, "total": "100", "average": "100"},
}
EXPECTED_TOTALS = {"count": 4, "total": "340.25", "average": "85.0625"}


def _available_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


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
    deadline = time.monotonic() + 60
    with httpx.Client(timeout=1) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"本地工作台启动失败：{log_path.read_text(encoding='utf-8')}")
            try:
                response = client.get(base_url)
                if response.status_code == 200:
                    return process, base_url
            except httpx.HTTPError:
                pass
            time.sleep(0.1)

    _stop_server(process)
    raise RuntimeError(f"等待本地工作台启动超时：{log_path.read_text(encoding='utf-8')}")


def _upload(
    client: httpx.Client,
    url: str,
    filename: str,
    content: str,
    **fields: str,
) -> httpx.Response:
    response = client.post(
        url,
        data=fields,
        files={"file": (filename, content.encode("utf-8"), "text/csv; charset=utf-8")},
    )
    return response


def _check_summary(summary: dict) -> None:
    assert summary["row_count"] == 4, summary
    assert summary["skipped_rows"] == 0, summary
    actual_groups = {
        item["group"]: {
            "count": item["count"],
            "total": item["total"],
            "average": item["average"],
        }
        for item in summary["groups"]
    }
    assert actual_groups == EXPECTED_GROUPS, actual_groups
    assert summary.get("totals") == EXPECTED_TOTALS, summary


def _check_pdf(pdf_path: Path, pdftotext: str) -> None:
    pdf_content = pdf_path.read_bytes()
    assert pdf_content.startswith(b"%PDF-"), "导出响应不是有效 PDF"

    extraction = subprocess.run(
        [pdftotext, "-layout", str(pdf_path), "-"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if extraction.returncode:
        raise RuntimeError("无法读取 PDF 正文：" + extraction.stderr.strip())

    text = extraction.stdout
    compact_text = re.sub(r"\s+", "", text)
    assert "CSV分组汇总报告" in compact_text, "PDF 正文缺少中文报告标题"
    expected_lines = (
        "华东 2 200 100",
        "华南 1 40.25 40.25",
        "华北 1 100 100",
        "总计 4 340.25 85.0625",
    )
    normalized_lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    for expected in expected_lines:
        assert expected in normalized_lines, f"PDF 正文缺少分组或总计行 {expected!r}: {text}"


def _check_no_data_prompt(client: httpx.Client, base_url: str) -> None:
    for endpoint in ("/api/grouped-csv-summary", "/api/grouped-csv-summary/export.pdf"):
        response = _upload(
            client,
            base_url + endpoint,
            "无有效数据.csv",
            NO_DATA_CSV,
            **FORM_FIELDS,
        )
        assert response.status_code == 400, (endpoint, response.status_code, response.text)
        detail = response.json().get("detail", "")
        assert re.search(r"第\s*2\s*行", detail), (endpoint, detail)
        assert re.search(r"第\s*2\s*列", detail), (endpoint, detail)
        assert "金额" in detail and "无效" in detail, (endpoint, detail)


def main() -> int:
    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        raise RuntimeError(
            "此冒烟测试需要 Poppler 的 pdftotext 命令来回读 PDF 正文；请安装 Poppler，"
            "并确保项目 Python 依赖（包括 uvicorn 和 WeasyPrint）已安装。"
        )

    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="report-pdf-export-", dir=temporary_parent) as temporary:
        temporary_dir = Path(temporary)
        data_dir = temporary_dir / "report-data"
        data_dir.mkdir()
        csv_path = temporary_dir / "分组汇总冒烟.csv"
        csv_path.write_text(CSV_CONTENT, encoding="utf-8", newline="")
        process, base_url = _start_server(data_dir, temporary_dir / "uvicorn.log")
        try:
            with httpx.Client(timeout=60) as client:
                page = client.get(base_url)
                page.raise_for_status()
                assert 'id="grouped-summary-export-pdf"' in page.text, "页面缺少分组汇总 PDF 导出入口"
                assert "下载 PDF" in page.text, "页面缺少 PDF 下载提示"

                columns = _upload(
                    client,
                    base_url + "/api/grouped-csv-summary/columns",
                    csv_path.name,
                    csv_path.read_text(encoding="utf-8"),
                )
                columns.raise_for_status()
                assert columns.json()["columns"] == ["区域", "金额", "订单号"], columns.json()

                summary_response = _upload(
                    client,
                    base_url + "/api/grouped-csv-summary",
                    csv_path.name,
                    csv_path.read_text(encoding="utf-8"),
                    **FORM_FIELDS,
                )
                summary_response.raise_for_status()
                _check_summary(summary_response.json())

                pdf_response = _upload(
                    client,
                    base_url + "/api/grouped-csv-summary/export.pdf",
                    csv_path.name,
                    csv_path.read_text(encoding="utf-8"),
                    **FORM_FIELDS,
                )
                pdf_response.raise_for_status()
                assert pdf_response.headers.get("content-type", "").startswith("application/pdf"), (
                    pdf_response.headers.get("content-type")
                )
                assert "attachment" in pdf_response.headers.get("content-disposition", "").lower(), (
                    pdf_response.headers.get("content-disposition")
                )
                pdf_path = temporary_dir / "分组汇总实际下载.pdf"
                pdf_path.write_bytes(pdf_response.content)
                _check_pdf(pdf_path, pdftotext)

                _check_no_data_prompt(client, base_url)
        finally:
            _stop_server(process)

    print("分组 CSV PDF 导出冒烟成功：已验证真实页面、CSV 汇总、PDF 下载回读与无有效数据提示。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"PDF 导出冒烟失败：{exc}", file=sys.stderr)
        raise
