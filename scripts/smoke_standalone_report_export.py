#!/usr/bin/env python3
<<<<<<< HEAD
"""通过真实浏览器验证 CSV 导入、分组筛选和独立 HTML 报告下载。"""
=======
"""通过真实浏览器验证 KPI 差异简报所选分组 HTML 导出。"""
>>>>>>> origin/ai/auto-20280216-report-workbench-html-share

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
<<<<<<< HEAD
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
=======
import urllib.error
import urllib.request
from uuid import uuid4

>>>>>>> origin/ai/auto-20280216-report-workbench-html-share
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
<<<<<<< HEAD
BASELINE_CSV = "区域,收入,订单号\n华东,100,SH-001\n华南,80,SH-002\n华南,120,SH-003\n"
CURRENT_CSV = "区域,收入,订单号\n华南,90,SH-101\n华东,110,SH-102\n华南,130,SH-103\n"
SOURCE_COLUMNS = ["期间", "CSV 行", "分组", "指标原值", "区域", "收入", "订单号"]
EXPECTED_SOURCE_TABLES = [
    [
        ("基准期间", "3", "华南", "80", "华南", "80", "SH-002"),
        ("基准期间", "4", "华南", "120", "华南", "120", "SH-003"),
    ],
    [
        ("当前期间", "2", "华南", "90", "华南", "90", "SH-101"),
        ("当前期间", "4", "华南", "130", "华南", "130", "SH-103"),
    ],
]


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _start_server(data_dir: Path, log_path: Path, python_path: str) -> tuple[subprocess.Popen, str]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    environment = {
        **os.environ,
        "REPORT_DATA_DIR": str(data_dir),
        "TMPDIR": str(log_path.parent),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [python_path, "-m", "uvicorn", "report_workbench.app:app",
             "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
        )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 90
    try:
        with httpx.Client(base_url=base_url, timeout=1, trust_env=False) as client:
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    if client.get("/").status_code == 200:
                        return process, base_url
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
        raise RuntimeError(f"本地应用未能启动：\n{log_path.read_text(encoding='utf-8')}")
    except BaseException:
        _stop_server(process)
        raise


def _chromium_executable(playwright, browser_path: str | None) -> str | None:
    if browser_path:
        return browser_path
    default = Path(playwright.chromium.executable_path)
    if default.is_file():
        return str(default)
    browser_root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if not browser_root or browser_root == "0":
        return None
    candidates = sorted(
        Path(browser_root).glob("chromium-*/chrome-linux*/chrome"), reverse=True,
    )
    return str(candidates[0]) if candidates else None


def _check_document(page, exported_path: Path, expected_title: str) -> str:
    document = exported_path.read_text(encoding="utf-8")
    assert document.lstrip().lower().startswith("<!doctype html>"), document[:200]
    page.goto(exported_path.as_uri(), wait_until="load")
    expect(page).to_have_title(expected_title)
    expect(page.locator("h1")).to_have_text("KPI 差异简报")
    assert page.locator("style").count() > 0, "独立 HTML 未内嵌样式"
    assert page.locator("script, link, iframe, object, embed").count() == 0
    external_assets = page.locator("[src], [srcset]").evaluate_all("""elements =>
        elements.flatMap(element => ['src', 'srcset'].flatMap(attribute => {
            const value = element.getAttribute(attribute);
            return value && !value.startsWith('data:') ? [value] : [];
        }))""")
    assert not external_assets, f"独立 HTML 仍依赖外部资源：{external_assets}"
    return document


def _check_filtered_report(page, exported_path: Path) -> None:
    document = _check_document(page, exported_path, "KPI 差异简报 · 华南")
    for text in ["华南", "收入", "基准期间来源行", "当前期间来源行",
                 "基准值", "当前值", "对总体变化的贡献", "200", "220", "20"]:
        expect(page.get_by_text(text, exact=True).first).to_be_visible()
    assert all(value not in document for value in ["华东", "SH-001", "SH-102"]), document
    tables = page.locator("table").evaluate_all("""tables => tables.map(table => ({
        headers: [...table.querySelectorAll('thead th')].map(cell => cell.textContent.trim()),
        rows: [...table.querySelectorAll('tbody tr')].map(row =>
            [...row.querySelectorAll('td')].map(cell => cell.textContent.trim()))
    }))""")
    source_tables = [table for table in tables if "CSV 行" in table["headers"]]
    assert len(source_tables) == 2, f"来源行明细表数量不正确：{tables}"
    actual_source_tables = [
        (table["headers"], [tuple(row) for row in table["rows"]])
        for table in source_tables
    ]
    expected_source_tables = [
        (SOURCE_COLUMNS, expected_rows) for expected_rows in EXPECTED_SOURCE_TABLES
    ]
    assert actual_source_tables == expected_source_tables, (
        f"导出的来源明细不完整或未正确筛选：{actual_source_tables}"
    )
=======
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
>>>>>>> origin/ai/auto-20280216-report-workbench-html-share


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", help="指定 Chromium 可执行文件路径")
<<<<<<< HEAD
    parser.add_argument("--server-python", default=sys.executable, help="运行本地 API 服务的 Python 解释器")
    arguments = parser.parse_args()
    expect.set_options(timeout=20_000)
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="standalone-report-export-", dir=temporary_parent) as temporary:
        temporary_dir = Path(temporary)
        baseline_path = temporary_dir / "基准期间.csv"
        current_path = temporary_dir / "当前期间.csv"
        baseline_path.write_text(BASELINE_CSV, encoding="utf-8", newline="")
        current_path.write_text(CURRENT_CSV, encoding="utf-8", newline="")
        workspace = str(uuid4())
        process, base_url = _start_server(
            temporary_dir / "data", temporary_dir / "server.log", arguments.server_python,
        )
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    executable_path=_chromium_executable(playwright, arguments.browser_path),
                    downloads_path=str(temporary_dir / "downloads"),
                    env={**os.environ, "TMPDIR": str(temporary_parent)},
                )
                try:
                    context = browser.new_context(
                        accept_downloads=True, extra_http_headers={"X-Workspace-Id": workspace},
                    )
                    context.add_init_script(
                        f"if (location.origin === {json.dumps(base_url)}) "
                        f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
                    )
                    page_errors: list[str] = []
                    console_errors: list[str] = []
                    server_errors: list[str] = []

                    def watch_page(page) -> None:
                        page.on("pageerror", lambda error: page_errors.append(str(error)))
                        page.on("console", lambda message: console_errors.append(message.text)
                                if message.type == "error" else None)
                        page.on("response", lambda response: server_errors.append(
                            f"{response.status} {response.url}"
                        ) if response.status >= 500 else None)

                    context.on("page", watch_page)
                    page = context.new_page()
                    page.goto(base_url, wait_until="networkidle")
                    page.locator("#vb-baseline-file").set_input_files(baseline_path)
                    page.locator("#vb-current-file").set_input_files(current_path)
                    with page.expect_response(lambda response: urlsplit(response.url).path
                                              == "/api/variance-brief/columns") as inspected:
                        page.locator("#vb-load-columns").click()
                    assert inspected.value.ok, inspected.value.text()
                    assert inspected.value.json()["baseline_rows"] == 3
                    assert inspected.value.json()["current_rows"] == 3
                    for side in ["baseline", "current"]:
                        page.locator(f"#vb-{side}-metric").select_option("收入")
                        page.locator(f"#vb-{side}-group").select_option("区域")
                    page.locator("#vb-aggregation").select_option("sum")
                    with page.expect_response(lambda response: urlsplit(response.url).path
                                              == "/api/variance-brief/compare") as generated:
                        page.locator("#vb-compare").click()
                    assert generated.value.ok, generated.value.text()
                    report = generated.value.json()
                    report_id = report["id"]
                    assert report["baseline"]["total"] == "300", report
                    assert report["current"]["total"] == "330", report
                    expect(page.locator("#vb-result")).to_be_visible()
                    group_row = page.locator("#vb-segments tr").filter(
                        has=page.get_by_role("cell", name="华南", exact=True),
                    )
                    group_row.get_by_role("button", name="查看来源行", exact=True).click()
                    expect(page.locator("#vb-drilldown-title")).to_have_text("来源行明细 · 华南")
                    for side in ["baseline", "current"]:
                        expect(page.locator(f"#vb-{side}-rows tbody tr")).to_have_count(2)
                        expect(page.locator(f"#vb-{side}-rows")).not_to_contain_text("华东")
                    button = page.locator("#vb-export-source-html")
                    expect(button).to_have_text("下载该分组独立 HTML")
                    expect(button).to_be_enabled()
                    export_path = f"/api/variance-brief/{report_id}/source-rows.html"
                    with page.expect_response(lambda response: urlsplit(response.url).path
                                              == export_path) as exported, page.expect_download() as downloaded:
                        button.click()
                    response = exported.value
                    assert response.ok, response.text()
                    assert parse_qs(urlsplit(response.url).query) == {"group": ["华南"]}, response.url
                    assert response.headers["content-type"].startswith("text/html"), response.headers
                    disposition = response.headers.get("content-disposition", "")
                    assert "attachment" in disposition.lower() and ".html" in disposition, disposition
                    download = downloaded.value
                    assert download.suggested_filename.endswith(".html"), download.suggested_filename
                    assert report_id[:8] in download.suggested_filename, download.suggested_filename
                    exported_path = temporary_dir / "筛选报告.html"
                    download.save_as(exported_path)
                    assert download.failure() is None, download.failure()
                    document_page = context.new_page()
                    _check_filtered_report(document_page, exported_path)

                    empty = context.request.get(
                        f"{base_url}{export_path}", params={"group": "不存在的分组"},
                    )
                    assert empty.status == 200, empty.text()
                    assert empty.headers["content-type"].startswith("text/html"), empty.headers
                    empty_path = temporary_dir / "空筛选报告.html"
                    empty_path.write_bytes(empty.body())
                    empty_document = _check_document(
                        document_page, empty_path, "KPI 差异简报 · 不存在的分组",
                    )
                    expect(document_page.get_by_text(
                        "当前筛选无结果，请选择其他分组后重新导出。", exact=True,
                    )).to_be_visible()
                    assert all(value not in empty_document for value in [
                        "华东", "华南", "SH-001", "SH-002", "SH-003", "SH-101", "SH-102", "SH-103",
                    ]), empty_document
                    assert not console_errors, f"浏览器出现控制台错误：{console_errors}"
                    assert not page_errors, f"浏览器出现脚本错误：{page_errors}"
                    assert not server_errors, f"本地应用返回 HTTP 5xx：{server_errors}"
                    context.close()
                finally:
                    browser.close()
        finally:
            _stop_server(process)

    print("通过：真实浏览器已完成双期间 CSV 导入、KPI 简报生成、华南分组筛选与独立 HTML 下载。")
    print("通过：报告标题、所选分组 KPI、双期间全部来源明细、无其他分组泄漏及空结果提示均已验证。")
=======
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
>>>>>>> origin/ai/auto-20280216-report-workbench-html-share
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
