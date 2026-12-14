#!/usr/bin/env python3
"""Use the real app and Chromium to verify the report presentation outline."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
REPORT_TITLE = "章节提纲浏览器冒烟"
REPORT_MARKDOWN = """# 章节提纲浏览器冒烟

## 执行摘要
本季度营收增长 12%，覆盖三个区域。

### 关键发现
这里验证嵌套章节摘要和提纲中的章节跳转。

## 执行摘要
重复标题仍须使用单独的锚点，并导出对应章节摘要。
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


def _check_browser_flow(base_url: str, workspace: str, report_id: str,
                        output_dir: Path, browser_path: str | None) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=browser_path)
        try:
            context = browser.new_context(accept_downloads=True)
            context.grant_permissions(
                ["clipboard-read", "clipboard-write"], origin=base_url
            )
            context.set_extra_http_headers({"X-Workspace-Id": workspace})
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

            outline = page.locator("#report-outline")
            expect(outline).to_be_visible()
            expect(page.locator("#report-outline-status")).to_have_text("3 个章节")
            links = page.locator("#report-outline-list .report-outline-link")
            expect(links).to_have_count(3)
            expect(links.nth(0)).to_have_text("执行摘要")
            expect(links.nth(1)).to_have_text("关键发现")
            expect(links.nth(2)).to_have_text("执行摘要")
            expect(page.locator("#report-outline-list .report-outline-content")).to_have_text(
                [
                    "本季度营收增长 12%，覆盖三个区域。",
                    "这里验证嵌套章节摘要和提纲中的章节跳转。",
                    "重复标题仍须使用单独的锚点，并导出对应章节摘要。",
                ]
            )

            preview = page.locator("#preview")
            expect(preview).to_be_visible()
            duplicate_anchor = links.nth(2).get_attribute("href")
            assert unquote(urlsplit(duplicate_anchor or "").fragment) == "执行摘要-2", duplicate_anchor
            links.nth(2).click()
            expect(preview).to_have_attribute("src", re.compile(r"#.+$"))
            preview_url = urlsplit(preview.get_attribute("src") or "")
            assert unquote(preview_url.fragment) == "执行摘要-2", preview_url.geturl()

            copy_button = page.locator("#outline-copy-text")
            copy_button.click()
            expect(page.locator("#report-outline-status")).to_have_text(
                "纯文本大纲已复制到剪贴板。"
            )
            copied = page.evaluate("navigator.clipboard.readText()")
            assert "- 执行摘要 — 本季度营收增长 12%，覆盖三个区域。" in copied
            assert "  - 关键发现 — 这里验证嵌套章节摘要和提纲中的章节跳转。" in copied
            assert "- 执行摘要 — 重复标题仍须使用单独的锚点" in copied

            downloaded: dict[str, Path] = {}
            for file_format in ("md", "txt"):
                with page.expect_download() as download_info:
                    page.locator(f"#outline-export-{file_format}").click()
                download = download_info.value
                expected_name = f"大纲-{report_id[:8]}.{file_format}"
                assert download.suggested_filename == expected_name, download.suggested_filename
                saved_path = output_dir / expected_name
                download.save_as(saved_path)
                assert saved_path.is_file() and saved_path.stat().st_size > 0
                downloaded[file_format] = saved_path

            markdown = downloaded["md"].read_text(encoding="utf-8")
            plain_text = downloaded["txt"].read_text(encoding="utf-8")
            assert "# 章节大纲" in markdown
            assert "[执行摘要](#执行摘要-2)" in markdown
            assert "重复标题仍须使用单独的锚点" in markdown
            assert "  - 关键发现 — 这里验证嵌套章节摘要和提纲中的章节跳转。" in plain_text
            assert "[" not in plain_text
            context.close()
        finally:
            browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", help="指定 Chromium 可执行文件路径")
    args = parser.parse_args()

    temp_parent = os.environ.get("TMPDIR") or tempfile.gettempdir()
    with tempfile.TemporaryDirectory(
        prefix="presentation-outline-smoke-", dir=temp_parent
    ) as temporary:
        temporary_dir = Path(temporary)
        os.environ["TMPDIR"] = str(temporary_dir)
        tempfile.tempdir = str(temporary_dir)
        workspace_dir = temporary_dir / "workspace"
        data_dir = workspace_dir / "report-data"
        output_dir = temporary_dir / "output"
        workspace_dir.mkdir()
        output_dir.mkdir()

        workspace = str(uuid4())
        report_id = str(uuid4())
        from report_workbench.store import Store

        Store(data_dir).create_template_report(
            report_id, workspace, REPORT_TITLE, REPORT_MARKDOWN, "presentation-outline-smoke"
        )

        server = None
        try:
            server, base_url = _start_server(data_dir)
            _check_browser_flow(base_url, workspace, report_id, output_dir, args.browser_path)
        finally:
            if server is not None:
                _stop_server(server)

        print("浏览器验证通过，提纲预览、章节跳转、剪贴板复制及 Markdown/纯文本下载均正常。")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
