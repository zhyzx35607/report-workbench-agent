#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

exec "${PYTHON:-python}" - "$@" <<'PY'
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


ROOT = Path.cwd()
REPORT_TITLE = "区域运营月报"
REPORT_MARKDOWN = """# 区域运营月报

开篇说明保持不变。

## 客户清单

第一张表前的说明保持原样。

表格一：客户清单

| 客户 | 状态 |
| --- | --- |
| 星河科技 | 跟进中 |
| 云杉数据 | 已签约 |

## 渠道表现

第二张表前的说明保持原样。

表格二：渠道表现

| 渠道 | 订单数 | 备注 |
| --- | ---: | --- |
| 线上 | 72 | 原始线上数据 |
| 门店 | 41 | 原始门店数据 |

报告结尾保持原样。
"""
CSV_TEXT = '渠道,订单数,备注\n线上,105,"包含 | 分隔符、**增长** 和 <核心> & A"\n门店,98,"[北区] #重点"\n'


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


def _read_json(context, url: str) -> dict:
    response = context.request.get(url)
    assert response.ok, f"GET {url} 返回 {response.status}: {response.text()}"
    return response.json()


def main() -> int:
    parser = argparse.ArgumentParser(description="用 Chromium 验证 CSV 更新报告表格的预览、取消、保存和导出。")
    parser.add_argument("--browser-path", help="指定 Chromium 可执行文件路径")
    args = parser.parse_args()
    expect.set_options(timeout=30_000)

    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir()))
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="csv-refresh-", dir=temporary_root) as temporary:
        temporary_dir = Path(temporary)
        data_dir = temporary_dir / "report-data"
        sys.path.insert(0, str(ROOT))
        from report_workbench.store import Store

        workspace = str(uuid4())
        report_id = str(uuid4())
        Store(data_dir).create_template_report(
            report_id, workspace, REPORT_TITLE, REPORT_MARKDOWN, "csv-table-refresh-smoke"
        )

        server = None
        try:
            server, base_url = _start_server(data_dir)
            page_errors: list[str] = []
            console_errors: list[str] = []
            api_errors: list[tuple[int, str]] = []
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True, executable_path=args.browser_path
                )
                try:
                    context = browser.new_context(
                        accept_downloads=True,
                        extra_http_headers={"X-Workspace-Id": workspace},
                    )
                    context.add_init_script(
                        "if (window === window.top && location.origin === "
                        + json.dumps(base_url)
                        + ") localStorage.setItem('report-workspace', "
                        + json.dumps(workspace)
                        + ");"
                    )
                    context.on(
                        "response",
                        lambda response: api_errors.append((response.status, response.url))
                        if "/api/" in response.url and response.status >= 500
                        else None,
                    )

                    page = context.new_page()
                    page.on("pageerror", lambda error: page_errors.append(error.stack or str(error)))
                    page.on(
                        "console",
                        lambda message: console_errors.append(message.text)
                        if message.type == "error"
                        else None,
                    )
                    page.set_default_timeout(30_000)
                    page.goto(base_url, wait_until="domcontentloaded")
                    expect(page.locator("#history .history-item")).to_have_count(1)
                    page.locator("#history .history-item").click()
                    expect(page.locator("#export-md")).to_be_enabled()
                    expect(page.locator("#report-table-workbook")).to_be_visible()

                    job_url = f"{base_url}/api/jobs/{report_id}"
                    before_job = _read_json(context, job_url)
                    before_tables = _read_json(context, job_url + "/tables")["tables"]
                    before_versions = _read_json(context, job_url + "/versions")["versions"]
                    assert len(before_tables) == 2, before_tables
                    assert len(before_versions) == 1, before_versions
                    assert before_job["markdown"] == REPORT_MARKDOWN

                    target = page.locator("#report-table-refresh-target")
                    expect(target.locator("option")).to_have_count(3)
                    selected_table = before_tables[1]
                    assert selected_table["caption"] == "渠道表现", selected_table

                    def select_csv_and_target() -> None:
                        target.select_option(selected_table["id"])
                        page.locator("#report-table-refresh-file").set_input_files(
                            {
                                "name": "渠道更新.csv",
                                "mimeType": "text/csv",
                                "buffer": CSV_TEXT.encode("utf-8"),
                            }
                        )
                        expect(page.locator("#report-table-refresh-preview-button")).to_be_enabled()

                    select_csv_and_target()
                    page.locator("#report-table-refresh-preview-button").click()
                    preview = page.locator("#report-table-refresh-preview")
                    expect(preview).to_be_visible()
                    expect(preview).to_contain_text("渠道表现")
                    expect(preview).to_contain_text("105")
                    expect(preview).to_contain_text("包含 | 分隔符、**增长** 和 <核心> & A")
                    expect(page.locator("#report-table-refresh-confirm")).to_be_enabled()
                    after_preview = _read_json(context, job_url)
                    assert after_preview["markdown"] == before_job["markdown"]
                    assert after_preview["updated_at"] == before_job["updated_at"]
                    assert _read_json(context, job_url + "/versions")["versions"] == before_versions

                    page.locator("#report-table-refresh-cancel").click()
                    expect(preview).to_be_hidden()
                    expect(page.locator("#report-table-refresh-status")).to_contain_text("已取消预览")
                    assert _read_json(context, job_url)["markdown"] == before_job["markdown"]
                    assert _read_json(context, job_url + "/versions")["versions"] == before_versions

                    select_csv_and_target()
                    page.locator("#report-table-refresh-preview-button").click()
                    expect(preview).to_be_visible()
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith("/tables/refresh")
                    ) as refresh_response:
                        page.locator("#report-table-refresh-confirm").click()
                    assert refresh_response.value.status == 200, refresh_response.value.text()
                    expect(page.locator("#report-table-refresh-status")).to_have_text(
                        "CSV 表格已保存为新报告版本。"
                    )

                    after_job = _read_json(context, job_url)
                    after_tables = _read_json(context, job_url + "/tables")["tables"]
                    after_versions = _read_json(context, job_url + "/versions")["versions"]
                    assert after_job["markdown"] != before_job["markdown"]
                    assert "开篇说明保持不变。" in after_job["markdown"]
                    assert "第一张表前的说明保持原样。" in after_job["markdown"]
                    assert "第二张表前的说明保持原样。" in after_job["markdown"]
                    assert "报告结尾保持原样。" in after_job["markdown"]
                    assert "原始线上数据" not in after_job["markdown"]
                    assert "原始门店数据" not in after_job["markdown"]
                    assert len(after_tables) == 2, after_tables
                    assert after_tables[0] == before_tables[0]
                    refreshed_table = next(
                        table for table in after_tables if table["caption"] == "渠道表现"
                    )
                    assert refreshed_table["headers"] == ["渠道", "订单数", "备注"]
                    assert refreshed_table["preview"] == [
                        ["线上", "105", "包含 | 分隔符、**增长** 和 <核心> & A"],
                        ["门店", "98", "[北区] #重点"],
                    ]
                    assert len(after_versions) == len(before_versions) + 1
                    assert after_versions[-1]["name"] == "CSV 更新：渠道更新.csv"

                    page.locator("#include-toc").uncheck()
                    export_url = f"{base_url}/api/jobs/{report_id}/export/md?include_toc=false"
                    expected_export_response = context.request.get(export_url)
                    assert expected_export_response.ok, (
                        expected_export_response.status,
                        expected_export_response.text(),
                    )
                    expected_export = expected_export_response.text()
                    with page.expect_download() as download:
                        with page.expect_response(
                            lambda response: response.request.method == "POST"
                            and response.url.endswith(f"/api/jobs/{report_id}/citation-check")
                        ) as citation_response:
                            page.locator("#export-md").click()
                        assert citation_response.value.status == 200, citation_response.value.text()
                        expect(page.locator("#citation-check-continue")).to_be_visible()
                        page.locator("#citation-check-continue").click()
                    markdown_path = temporary_dir / "报告.md"
                    download.value.save_as(markdown_path)
                    exported_markdown = markdown_path.read_text(encoding="utf-8")
                    assert exported_markdown == expected_export, (
                        "下载内容与 Markdown 导出接口响应不一致",
                        exported_markdown,
                        expected_export,
                    )
                    assert "开篇说明保持不变。" in exported_markdown
                    assert "第一张表前的说明保持原样。" in exported_markdown
                    assert "第二张表前的说明保持原样。" in exported_markdown
                    assert "报告结尾保持原样。" in exported_markdown
                    assert "| 线上 | 105 | 包含 \\| 分隔符、\\*\\*增长\\*\\* 和 &lt;核心&gt; &amp; A |" in exported_markdown
                    assert "| 门店 | 98 | \\[北区\\] \\#重点 |" in exported_markdown
                    assert "原始线上数据" not in exported_markdown
                    assert "原始门店数据" not in exported_markdown

                    assert not page_errors, page_errors
                    assert not console_errors, console_errors
                    assert not api_errors, api_errors
                    context.close()
                finally:
                    browser.close()
        finally:
            if server is not None:
                _stop_server(server)

    print("CSV 表格刷新浏览器冒烟通过：第二张表预览、取消无改动、确认生成新版本、保留其他内容、Markdown 导出一致；无页面或 console 错误、无 API 5xx。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
PY
