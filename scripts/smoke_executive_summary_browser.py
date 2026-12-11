#!/usr/bin/env python3
"""通过真实浏览器验证执行摘要生成、编辑、版本恢复和三种导出。"""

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
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "weekly-sales.csv"
MARKER = "人工补充：财务负责人在 12 月 15 日前复核回款风险并跟进行动。"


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
    environment = {**os.environ, "REPORT_DATA_DIR": str(data_dir)}
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "report_workbench.app:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT, env=environment,
        stdout=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("本地应用启动失败")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}", timeout=1) as response:
                if response.status == 200:
                    return process
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    _stop_server(process)
    raise RuntimeError("等待本地应用启动超时")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", help="指定 Chromium 可执行文件路径")
    args = parser.parse_args()
    expect.set_options(timeout=30_000)

    with tempfile.TemporaryDirectory(prefix="es-smoke-", dir="/tmp") as temporary:
        output_dir = Path(temporary)
        os.environ["TMPDIR"] = temporary
        tempfile.tempdir = temporary
        workspace = str(uuid4())
        data_dir = output_dir / "data"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        base_url = f"http://127.0.0.1:{port}"
        server = _start_server(data_dir, port)
        try:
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
                        "try { if (window.top === window) localStorage.setItem('report-workspace', "
                        + json.dumps(workspace) + "); } catch {}"
                        + "window.print = () => { window.__executiveSummaryPrintCalled = true; };"
                    )
                    page_errors: list[str] = []
                    api_errors: list[int] = []
                    context.on("page", lambda page: page.on(
                        "pageerror", lambda error: page_errors.append(error.stack or str(error)),
                    ))
                    context.on(
                        "response",
                        lambda response: api_errors.append(response.status)
                        if "/api/" in response.url and response.status >= 400 else None,
                    )

                    # 让实际 worker 处理示例 CSV，摘要从完整生成报告开始。
                    created = context.request.post(f"{base_url}/api/jobs", data={
                        "title": "每周销售决策报告",
                        "mode": "rules",
                        "sources": [{
                            "name": EXAMPLE.name,
                            "kind": "csv",
                            "content": EXAMPLE.read_text(encoding="utf-8"),
                        }],
                    })
                    assert created.status == 202, created.text()
                    report_id = created.json()["id"]

                    def open_report():
                        page = context.new_page()
                        page.set_default_timeout(30_000)
                        page.set_default_expect_timeout(30_000)
                        page.goto(base_url, wait_until="domcontentloaded")
                        expect(page.locator("#history .history-item")).to_have_count(1)
                        page.locator("#history .history-item").click()
                        expect(page.locator("#executive-summary-panel")).to_be_visible()
                        return page

                    def api(suffix=""):
                        response = context.request.get(f"{base_url}/api/jobs/{report_id}{suffix}")
                        assert response.ok, response.text()
                        return response.json()

                    deadline = time.monotonic() + 120
                    report = api()
                    while report["status"] not in {"completed", "failed", "cancelled"} and time.monotonic() < deadline:
                        time.sleep(0.2)
                        report = api()
                    assert report["status"] == "completed", report
                    before = {suffix: api(suffix) for suffix in ("", "/tables", "/versions")}
                    assert EXAMPLE.name in report["markdown"] and "1650" in report["markdown"]
                    assert len(before["/tables"]["tables"]) >= 2
                    sections = api("/executive-summary")["sections"]
                    evidence = next(section for section in sections if "| 列 | 类型 |" in section["content"])
                    chart = next(section for section in sections if "| 行序 | 原始值 |" in section["content"])
                    page = open_report()
                    boxes = page.locator("#executive-summary-sections input[type=checkbox]")
                    expect(boxes).to_have_count(len(sections))
                    editor = page.locator("#executive-summary-editor")
                    generate = page.locator("#executive-summary-generate")

                    # 只选统计章节，检查表格数据进入摘要且未混入图表章节。
                    for box in boxes.all():
                        box.uncheck()
                    expect(generate).to_be_disabled()
                    evidence_box = page.locator(f'#executive-summary-sections input[value="{evidence["id"]}"]')
                    chart_box = page.locator(f'#executive-summary-sections input[value="{chart["id"]}"]')
                    evidence_box.check()
                    generate.click()
                    expect(editor).to_have_value(re.compile("date：11 个不同非空值"))
                    first_summary = editor.input_value()
                    assert report["title"] in first_summary and "｜date：11 个不同非空值" in first_summary
                    assert "原始值" not in first_summary
                    evidence_box.uncheck()
                    expect(page.locator("#executive-summary-save")).to_be_disabled()
                    expect(page.locator("#executive-summary-export-md")).to_be_disabled()
                    evidence_box.check()
                    expect(page.locator("#executive-summary-save")).to_be_enabled()
                    expect(page.locator("#executive-summary-export-md")).to_be_enabled()

                    # 加选真实图表数据并重新生成，检查新数据与已有统计同时保留。
                    chart_box.check()
                    selected_ids = page.locator("#executive-summary-sections input:checked").evaluate_all(
                        "inputs => inputs.map(input => input.value)"
                    )
                    assert evidence["id"] in selected_ids and chart["id"] in selected_ids, selected_ids
                    expect(page.locator("#executive-summary-save")).to_be_disabled()
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith("/executive-summary/generate")
                    ) as generated_response:
                        generate.click()
                    expect(editor).to_have_value(re.compile("原始值：100"))
                    generated = editor.input_value()
                    generated_result = generated_response.value.json()
                    generated_sources = generated_result["source_sections"]
                    assert {section["id"] for section in generated_sources} == set(selected_ids)
                    assert {section["title"] for section in generated_sources} >= {evidence["title"], chart["title"]}
                    assert "原始值：200" in generated and "数据行数：11" in generated
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith("/executive-summary/versions")
                        and response.status == 201
                    ):
                        page.locator("#executive-summary-save").click()
                    version_select = page.locator("#executive-summary-version")
                    expect(version_select.locator("option")).to_have_count(1)
                    generated_id = version_select.input_value()
                    assert generated_id, version_select.locator("option").evaluate_all(
                        "options => options.map(option => ({value: option.value, text: option.textContent}))"
                    )

                    edited = generated + "\n\n## 人工补充\n\n- " + MARKER + "\n"
                    editor.fill(edited)
                    expect(page.locator("#executive-summary-preview")).to_contain_text(MARKER)
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith("/executive-summary/versions")
                        and response.status == 201
                    ):
                        page.locator("#executive-summary-save").click()
                    expect(version_select.locator("option")).to_have_count(2)
                    edited_id = version_select.input_value()
                    assert edited_id != generated_id
                    option_ids = version_select.locator("option").evaluate_all(
                        "options => options.map(option => option.value)"
                    )
                    assert generated_id in option_ids and edited_id in option_ids, (generated_id, edited_id, option_ids)
                    version_select.select_option(generated_id)
                    page.locator("#executive-summary-load-version").click()
                    expect(editor).to_have_value(generated)
                    version_select.select_option(edited_id)
                    page.locator("#executive-summary-load-version").click()
                    expect(editor).to_have_value(edited)
                    page.close()

                    # 真实终止并重启应用，使用原数据库和全新页面验证恢复。
                    _stop_server(server)
                    server = _start_server(data_dir, port)
                    page = open_report()
                    expect(page.locator("#executive-summary-editor")).to_have_value(edited)
                    for extension in ("md", "html"):
                        with page.expect_download() as downloaded:
                            page.locator(f"#executive-summary-export-{extension}").click()
                        target = output_dir / f"执行摘要.{extension}"
                        downloaded.value.save_as(target)
                        exported = target.read_text(encoding="utf-8")
                        assert MARKER in exported and "原始值：100" in exported
                        assert "数据行数：11" in exported and EXAMPLE.name in exported
                        if extension == "md":
                            assert exported == edited
                        else:
                            assert '<html lang="zh-CN">' in exported
                    with page.expect_popup() as popup_info:
                        page.locator("#executive-summary-print").click()
                    print_page = popup_info.value
                    expect(print_page.locator("body")).to_contain_text(MARKER)
                    print_page.wait_for_function("window.__executiveSummaryPrintCalled === true")
                    pdf = print_page.pdf(print_background=True, prefer_css_page_size=True)
                    (output_dir / "执行摘要-打印.pdf").write_bytes(pdf)
                    assert pdf.startswith(b"%PDF-")
                    page_count = len(re.findall(rb"/Type\s*/Page\b", pdf))
                    assert page_count == 1, f"打印摘要共 {page_count} 页"
                    assert api("") == before[""]
                    assert api("/tables") == before["/tables"]
                    assert api("/versions") == before["/versions"]
                    assert not page_errors, page_errors
                    assert not api_errors, api_errors
                finally:
                    browser.close()
        finally:
            _stop_server(server)
    print("真实 CSV 报告执行摘要浏览器冒烟通过：worker 生成、章节选择、重新生成、人工编辑、两个版本、重启恢复、Markdown、HTML、单页打印；无页面异步错误，原报告及表格保持不变。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
