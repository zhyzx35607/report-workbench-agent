#!/usr/bin/env python3
"""通过真实浏览器验证 KPI 差异简报所选分组 HTML 导出。"""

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


ROOT = Path(__file__).resolve().parents[1]
BASELINE_CSV = "region,revenue,order_id\nEast,100,east-baseline-secret\nSouth,80,south-baseline-1\nSouth,120,south-baseline-2\n"
CURRENT_CSV = "region,revenue,order_id\nSouth,90,south-current-1\nEast,110,east-current-secret\nSouth,130,south-current-2\n"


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


def _start_server(data_dir: Path, port: int) -> subprocess.Popen:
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
        env={**os.environ, "REPORT_DATA_DIR": str(data_dir)},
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
                    return process
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    _stop_server(process)
    raise RuntimeError("等待本地应用启动超时")


def _browser_executable(playwright, override: str | None) -> str:
    candidates = [Path(override).expanduser()] if override else [Path(playwright.chromium.executable_path)]
    browser_roots = [Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ms-playwright"]
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        browser_roots.insert(0, Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]).expanduser())
    for browser_root in browser_roots:
        candidates.extend(sorted(browser_root.glob("chromium-*/chrome-linux*/chrome"), reverse=True))
        candidates.extend(sorted(browser_root.glob("chromium_headless_shell-*/chrome-linux*/headless_shell"), reverse=True))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise RuntimeError("未找到已缓存的 Chromium；请用 --browser-path 指定本地可执行文件。")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", help="指定 Chromium 可执行文件路径")
    args = parser.parse_args()
    expect.set_options(timeout=30_000)

    with tempfile.TemporaryDirectory(prefix="variance-brief-html-smoke-") as temporary:
        output_dir = Path(temporary)
        baseline_path = output_dir / "baseline.csv"
        current_path = output_dir / "current.csv"
        baseline_path.write_text(BASELINE_CSV, encoding="utf-8", newline="")
        current_path.write_text(CURRENT_CSV, encoding="utf-8", newline="")
        data_dir = output_dir / "data"
        data_dir.mkdir()
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        server = _start_server(data_dir, port)
        try:
            workspace = str(uuid4())
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    executable_path=_browser_executable(playwright, args.browser_path),
                )
                try:
                    context = browser.new_context(
                        accept_downloads=True,
                        extra_http_headers={"X-Workspace-Id": workspace},
                    )
                    context.add_init_script(
                        f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
                        f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
                    )
                    page = context.new_page()
                    page.set_default_timeout(30_000)
                    page.goto(base_url, wait_until="domcontentloaded")

                    export_button = page.locator("#vb-export-selected-group-html")
                    expect(export_button).to_be_disabled()
                    page.locator("#vb-baseline-file").set_input_files(str(baseline_path))
                    page.locator("#vb-current-file").set_input_files(str(current_path))
                    page.locator("#vb-load-columns").click()
                    expect(page.locator("#vb-mapping")).to_be_visible()
                    for selector in (
                        "#vb-baseline-metric",
                        "#vb-current-metric",
                    ):
                        page.locator(selector).select_option(label="revenue")
                    for selector in ("#vb-baseline-group", "#vb-current-group"):
                        page.locator(selector).select_option(label="region")
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith("/api/variance-brief/compare")
                        and response.ok
                    ):
                        page.locator("#vb-compare").click()
                    expect(page.locator("#vb-result")).to_be_visible()
                    group_row = page.locator("#vb-segments tr").filter(has_text="South")
                    expect(group_row).to_have_count(1)
                    group_row.locator("button").click()
                    expect(export_button).to_be_enabled()
                    expect(page.locator("#vb-baseline-rows")).to_contain_text("south-baseline-1")
                    expect(page.locator("#vb-current-rows")).to_contain_text("south-current-2")

                    with page.expect_download() as download_info:
                        export_button.click()
                    download = download_info.value
                    assert download.suggested_filename.endswith(".html"), download.suggested_filename
                    export_path = output_dir / "selected-group.html"
                    download.save_as(str(export_path))
                    document = export_path.read_text(encoding="utf-8")
                    assert 'Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'' in document
                    assert "<style>" in document and "</style>" in document
                    assert '<html lang="zh-CN">' in document
                    assert "筛选分组：<strong>South</strong>" in document
                    assert "简报总体指标" in document
                    assert "基准期间 · baseline.csv</span><strong>300</strong>" in document
                    assert "当前期间 · current.csv</span><strong>330</strong>" in document
                    assert "总变化</span><strong>+30</strong><span>变化率：10%" in document
                    assert "所选分组汇总 · South" in document
                    assert "基准期间 · baseline.csv</span><strong>200</strong><span>2 条来源行" in document
                    assert "当前期间 · current.csv</span><strong>220</strong><span>2 条来源行" in document
                    assert "分组贡献</span><strong>+20</strong>" in document
                    assert "south-baseline-1" in document and "south-baseline-2" in document
                    assert "south-current-1" in document and "south-current-2" in document
                    assert "east-baseline-secret" not in document
                    assert "east-current-secret" not in document

                    report_id = page.evaluate("localStorage.getItem('variance-brief-report:' + localStorage.getItem('report-workspace'))")
                    missing = context.request.get(
                        f"{base_url}/api/variance-brief/{report_id}/export.html",
                        params={"group": "no-such-group"},
                    )
                    assert missing.ok, missing.text()
                    missing_document = missing.text()
                    assert "没有匹配结果" in missing_document
                    assert "no-such-group" in missing_document
                    assert "两期均没有匹配数据" in missing_document
                    assert "此期间没有该分组的来源行" in missing_document

                    _stop_server(server)
                    assert server.poll() is not None, "应用服务必须在离线打开文件前停止"
                    file_page = context.new_page()
                    page_errors = []
                    console_errors = []
                    resource_requests = []
                    file_page.on("pageerror", lambda error: page_errors.append(str(error)))
                    file_page.on(
                        "console",
                        lambda message: console_errors.append(message.text)
                        if message.type == "error" else None,
                    )
                    file_page.on("request", lambda request: resource_requests.append(request.url))
                    file_page.goto(export_path.as_uri(), wait_until="load")
                    expect(file_page.locator("body")).to_contain_text("简报总体指标")
                    expect(file_page.locator("body")).to_contain_text("筛选分组：South")
                    expect(file_page.locator("body")).to_contain_text("总变化+30")
                    expect(file_page.locator("body")).to_contain_text("分组贡献+20")
                    expect(file_page.locator("body")).to_contain_text("south-current-2")
                    assert not page_errors, page_errors
                    assert not console_errors, console_errors
                    assert all(url.startswith("file://") for url in resource_requests), resource_requests
                finally:
                    browser.close()
        finally:
            _stop_server(server)

    print("KPI 差异简报 HTML 导出冒烟成功：已验证浏览器下载、所选组明细和无匹配提示。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
