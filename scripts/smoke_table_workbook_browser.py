#!/usr/bin/env python3
"""Verify report table export through Chromium and open the workbook in LibreOffice."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from uuid import uuid4

from openpyxl import load_workbook
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
REPORT_TITLE = "合成表格导出验证"
REPORT_MARKDOWN = """# 合成表格导出验证

## 商机跟进
| 编号 | 客户 | 进度 |
| --- | --- | --- |
| 00123 | 星河科技 | 方案确认 |

## 销售表现
| 指标 | 金额 |
| --- | --- |
| 本月收入 | 1250.5 |
"""


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _start_server(data_dir: Path) -> tuple[subprocess.Popen, str]:
    port = _free_port()
    environment = os.environ.copy()
    environment["REPORT_DATA_DIR"] = str(data_dir)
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
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("本地应用启动失败")
        try:
            with urllib.request.urlopen(base_url, timeout=1) as response:
                if response.status == 200:
                    return process, base_url
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    _stop_server(process)
    raise RuntimeError("等待本地应用启动超时")


def _export_from_browser(base_url: str, workspace: str, browser_path: str | None,
                         workbook_path: Path) -> None:
    os.environ["TMPDIR"] = "/tmp"
    tempfile.tempdir = "/tmp"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=browser_path)
        try:
            context = browser.new_context(accept_downloads=True)
            context.add_init_script(
                "if (location.origin === "
                + json.dumps(base_url)
                + ") localStorage.setItem('report-workspace', "
                + json.dumps(workspace)
                + ");"
            )
            page = context.new_page()
            page.set_default_timeout(30_000)
            page.goto(base_url, wait_until="domcontentloaded")
            expect(page.locator("#history .history-item")).to_have_count(1)
            page.locator("#history .history-item").click()
            expect(page.locator("#report-table-workbook")).to_be_visible()
            checkboxes = page.locator("#report-tables-list input[type=checkbox]")
            expect(checkboxes).to_have_count(2)
            checkboxes.nth(0).check()
            checkboxes.nth(1).check()
            expect(page.locator("#report-tables-selection-status")).to_have_text("已选择 2 张表")

            with page.expect_download() as download:
                page.locator("#report-tables-download").click()
            download.value.save_as(workbook_path)
            context.close()
        finally:
            browser.close()


def _check_workbook(workbook_path: Path) -> int:
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        assert len(workbook.worksheets) == 2, workbook.sheetnames
        values = {
            value
            for sheet in workbook.worksheets
            for row in sheet.iter_rows(values_only=True)
            for value in row
            if value is not None
        }
        assert {"00123", "星河科技", "方案确认", "本月收入", "1250.5"} <= values, values
        return len(workbook.worksheets)
    finally:
        workbook.close()


def _open_with_libreoffice(workbook_path: Path, output_dir: Path) -> None:
    executable = shutil.which("libreoffice")
    if executable is None:
        raise RuntimeError("找不到 libreoffice，无法执行工作簿打开验证")

    profile = output_dir / "libreoffice-profile"
    profile.mkdir()
    result = subprocess.run(
        [
            executable,
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(output_dir),
            str(workbook_path),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=90,
    )
    pdf_path = output_dir / f"{workbook_path.stem}.pdf"
    if result.returncode != 0 or not pdf_path.is_file() or pdf_path.stat().st_size < 100:
        details = (result.stdout + result.stderr).strip()
        raise RuntimeError(f"LibreOffice 未能打开并转换工作簿：{details}")
    if not pdf_path.read_bytes().startswith(b"%PDF-"):
        raise RuntimeError("LibreOffice 输出不是有效 PDF")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", help="指定 Chromium 可执行文件路径")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix=".table-workbook-e2e-") as temporary:
        temporary_dir = Path(temporary)
        data_dir = temporary_dir / "report-data"
        from report_workbench.store import Store

        workspace = str(uuid4())
        report_id = str(uuid4())
        Store(data_dir).create_template_report(
            report_id, workspace, REPORT_TITLE, REPORT_MARKDOWN, "table-workbook-browser-smoke"
        )

        server = None
        try:
            server, base_url = _start_server(data_dir)
            workbook_path = temporary_dir / "browser-download.xlsx"
            _export_from_browser(base_url, workspace, args.browser_path, workbook_path)
            sheet_count = _check_workbook(workbook_path)
            _open_with_libreoffice(workbook_path, temporary_dir)
        finally:
            if server is not None:
                _stop_server(server)

    print(f"浏览器导出成功，已验证 {sheet_count} 张工作表及 LibreOffice 打开。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
