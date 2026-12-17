#!/usr/bin/env python3
"""通过真实浏览器验证筛选简报的独立 HTML 导出。"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
BASELINE_CSV = "区域,收入,订单号\n华东,100,SH-001\n华南,80,SH-002\n华南,120,SH-003\n"
CURRENT_CSV = "区域,收入,订单号\n华南,90,SH-101\n华东,110,SH-102\n华南,130,SH-103\n"


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _start_server(data_dir: Path, temporary_dir: Path) -> tuple[subprocess.Popen, str]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    log_path = temporary_dir / "server.log"
    environment = {
        **os.environ,
        "REPORT_DATA_DIR": str(data_dir),
        "TMPDIR": str(temporary_dir),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "report_workbench.app:app",
             "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and process.poll() is None:
            try:
                with urlopen(base_url, timeout=1) as response:
                    if response.status == 200:
                        return process, base_url
            except OSError:
                time.sleep(0.1)
        raise RuntimeError(f"本地应用未能启动：\n{log_path.read_text(encoding='utf-8')}")
    except BaseException:
        _stop_server(process)
        raise


def _chromium_executable(playwright, override: str | None) -> str:
    candidates = [Path(override).expanduser()] if override else []
    candidates.append(Path(playwright.chromium.executable_path))
    browser_roots = [Path.home() / ".cache" / "ms-playwright"]
    browser_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if browser_path and browser_path != "0":
        browser_roots.insert(0, Path(browser_path).expanduser())
    for browser_root in browser_roots:
        candidates.extend(sorted(browser_root.glob("chromium-*/chrome-linux*/chrome"), reverse=True))
        candidates.extend(sorted(
            browser_root.glob("chromium_headless_shell-*/chrome-linux*/headless_shell"),
            reverse=True,
        ))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise RuntimeError("未找到已缓存的 Chromium；可使用 --browser-path 指定本地浏览器。")


def _check_standalone_html(page, path: Path, title: str) -> str:
    document = path.read_text(encoding="utf-8")
    assert document.lstrip().lower().startswith("<!doctype html>"), document[:200]
    page.goto(path.as_uri(), wait_until="load")
    expect(page).to_have_title(title)
    assert page.locator("style").count() > 0, "HTML 未内嵌样式"
    assert page.locator("script, link[rel], iframe, object, embed").count() == 0
    external_resources = page.locator("[src], [href], [srcset]").evaluate_all("""elements =>
        elements.flatMap(element => ['src', 'href', 'srcset'].flatMap(attribute => {
            const value = element.getAttribute(attribute);
            return value && !value.startsWith('data:') ? [value] : [];
        }))""")
    assert not external_resources, f"独立 HTML 依赖外部资源：{external_resources}"
    assert "default-src 'none'; style-src 'unsafe-inline'" in document
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", help="指定已安装的 Chromium 可执行文件")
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
        process, base_url = _start_server(temporary_dir / "data", temporary_dir)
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
                        accept_downloads=True,
                        extra_http_headers={"X-Workspace-Id": workspace},
                    )
                    context.add_init_script(
                        f"if (location.origin === {base_url!r}) "
                        f"localStorage.setItem('report-workspace', {workspace!r});"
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
                    for side in ("baseline", "current"):
                        page.locator(f"#vb-{side}-metric").select_option(label="收入")
                        page.locator(f"#vb-{side}-group").select_option(label="区域")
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
                    group_row = page.locator("#vb-segments tr").filter(has_text="华南")
                    expect(group_row).to_have_count(1)
                    group_row.get_by_role("button", name="查看来源行", exact=True).click()
                    expect(page.locator("#vb-drilldown-title")).to_have_text("来源行明细 · 华南")
                    for side in ("baseline", "current"):
                        expect(page.locator(f"#vb-{side}-rows tbody tr")).to_have_count(2)
                        expect(page.locator(f"#vb-{side}-rows")).not_to_contain_text("华东")
                    export_button = page.locator("#vb-export-selected-group-html")
                    expect(export_button).to_be_enabled()
                    expect(page.locator("#vb-source-export-status")).to_contain_text("可离线打开")
                    export_url = f"/api/variance-brief/{report_id}/export.html"
                    with page.expect_response(lambda response: urlsplit(response.url).path == export_url
                                              and parse_qs(urlsplit(response.url).query)
                                              == {"group": ["华南"]}) as exported, \
                            page.expect_download() as downloaded:
                        export_button.click()
                    response = exported.value
                    assert response.ok, response.text()
                    assert response.headers["content-type"].startswith("text/html"), response.headers
                    assert "attachment" in response.headers.get("content-disposition", "").lower()
                    download = downloaded.value
                    assert download.suggested_filename.endswith(".html"), download.suggested_filename
                    exported_path = temporary_dir / "所选分组.html"
                    download.save_as(exported_path)
                    assert download.failure() is None, download.failure()

                    document = exported_path.read_text(encoding="utf-8")
                    for text in (
                        "KPI 差异简报 · 华南", "简报总体指标", "所选分组汇总 · 华南",
                        "基准期间 · 基准期间.csv", "当前期间 · 当前期间.csv",
                        "200", "220", "+20", "SH-002", "SH-003", "SH-101", "SH-103",
                    ):
                        assert text in document, f"导出 HTML 缺少 {text!r}"
                    for excluded in ("华东", "SH-001", "SH-102"):
                        assert excluded not in document, f"导出 HTML 泄漏未筛选数据：{excluded}"

                    empty_response = context.request.get(
                        f"{base_url}{export_url}",
                        params={"group": "不存在的分组"},
                        headers={"X-Workspace-Id": workspace},
                    )
                    assert empty_response.ok, empty_response.text()
                    empty_path = temporary_dir / "无匹配结果.html"
                    empty_path.write_bytes(empty_response.body())
                    empty_document = empty_response.text()
                    for text in ("没有匹配结果", "不存在的分组", "两期均没有匹配数据"):
                        assert text in empty_document, f"无结果 HTML 缺少提示：{text}"

                    _stop_server(process)
                    assert process.poll() is not None, "离线打开导出文件前必须停止应用服务"
                    offline_page = context.new_page()
                    file_errors: list[str] = []
                    file_requests: list[str] = []
                    offline_page.on("pageerror", lambda error: file_errors.append(str(error)))
                    offline_page.on("request", lambda request: file_requests.append(request.url))
                    _check_standalone_html(
                        offline_page, exported_path, "KPI 差异简报 · 华南",
                    )
                    expect(offline_page.locator("body")).to_contain_text("SH-103")
                    _check_standalone_html(
                        offline_page, empty_path, "KPI 差异简报 · 不存在的分组",
                    )
                    expect(offline_page.get_by_text("没有匹配结果", exact=True)).to_be_visible()
                    assert not file_errors, file_errors
                    assert all(url.startswith("file://") for url in file_requests), file_requests
                    assert not page_errors, page_errors
                    assert not console_errors, console_errors
                    assert not server_errors, server_errors
                finally:
                    browser.close()
        finally:
            _stop_server(process)

    print("通过：真实页面已导入临时 CSV、筛选华南并下载独立 HTML。")
    print("通过：导出包含总体与分组指标、两期筛选明细、无结果提示，并可离线打开。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
