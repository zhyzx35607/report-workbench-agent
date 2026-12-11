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
EXAMPLE = ROOT / "examples" / "table-workbook" / "示例销售报告.md"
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

    from report_workbench.store import Store

    with tempfile.TemporaryDirectory(prefix=".t", dir=ROOT) as temporary:
        output_dir = Path(temporary)
        os.environ["TMPDIR"] = temporary
        tempfile.tempdir = temporary
        workspace, report_id = str(uuid4()), str(uuid4())
        report_markdown = EXAMPLE.read_text(encoding="utf-8")
        data_dir = output_dir / "data"
        Store(data_dir).create_template_report(
            report_id, workspace, "华东区域销售与回款报告", report_markdown,
            "executive-summary-browser-smoke",
        )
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
                        "if (window.top === window) localStorage.setItem('report-workspace', "
                        + json.dumps(workspace) + ");"
                    )
                    page_errors: list[str] = []
                    api_errors: list[int] = []

                    def open_report():
                        page = context.new_page()
                        page.set_default_timeout(30_000)
                        page.on("pageerror", lambda error: page_errors.append(error.stack or str(error)))
                        page.on(
                            "response",
                            lambda response: api_errors.append(response.status)
                            if "/api/" in response.url and response.status >= 400 else None,
                        )
                        page.goto(base_url, wait_until="domcontentloaded")
                        expect(page.locator("#history .history-item")).to_have_count(1)
                        page.locator("#history .history-item").click()
                        expect(page.locator("#executive-summary-panel")).to_be_visible()
                        return page

                    def api(suffix=""):
                        response = context.request.get(f"{base_url}/api/jobs/{report_id}{suffix}")
                        assert response.ok, response.text()
                        return response.json()

                    before = {suffix: api(suffix) for suffix in ("", "/tables", "/versions")}
                    assert before[""]["markdown"] == report_markdown
                    assert len(before["/tables"]["tables"]) == 3
                    page = open_report()
                    boxes = page.locator("#executive-summary-sections input[type=checkbox]")
                    expect(boxes).to_have_count(4)
                    editor = page.locator("#executive-summary-editor")
                    generate = page.locator("#executive-summary-generate")

                    # 排除客户章节，检查选中区域和商品表格确实进入摘要。
                    page.locator('#executive-summary-sections input[value="section-2"]').uncheck()
                    generate.click()
                    expect(editor).to_have_value(re.compile("38450.75"))
                    first_summary = editor.input_value()
                    assert "华东区域销售与回款报告" in first_summary
                    assert "区域销售汇总" in first_summary and "竹纤维杯" in first_summary
                    assert "杭州青禾科技" not in first_summary
                    page.locator('#executive-summary-sections input[value="section-1"]').uncheck()
                    expect(page.locator("#executive-summary-save")).to_be_disabled()
                    expect(page.locator("#executive-summary-export-md")).to_be_disabled()
                    page.locator('#executive-summary-sections input[value="section-1"]').check()
                    expect(page.locator("#executive-summary-save")).to_be_enabled()
                    expect(page.locator("#executive-summary-export-md")).to_be_enabled()

                    # 重选章节并重新生成，再验证新内容及排除内容。
                    page.locator('#executive-summary-sections input[value="section-2"]').check()
                    page.locator('#executive-summary-sections input[value="section-4"]').uncheck()
                    generate.click()
                    expect(editor).to_have_value(re.compile("杭州青禾科技"))
                    generated = editor.input_value()
                    assert "1250.50" in generated and "38450.75" in generated
                    assert "客户回款明细" in generated and "竹纤维杯" not in generated
                    page.locator("#executive-summary-save").click()
                    version_select = page.locator("#executive-summary-version")
                    expect(version_select.locator("option")).to_have_count(1)
                    generated_id = version_select.input_value()

                    edited = generated + "\n\n## 人工补充\n\n- " + MARKER + "\n"
                    editor.fill(edited)
                    expect(page.locator("#executive-summary-preview")).to_contain_text(MARKER)
                    page.locator("#executive-summary-save").click()
                    expect(version_select.locator("option")).to_have_count(2)
                    edited_id = version_select.input_value()
                    assert edited_id != generated_id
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
                        assert MARKER in exported and "1250.50" in exported
                        assert "38450.75" in exported and "客户回款明细" in exported
                        if extension == "md":
                            assert exported == edited
                        else:
                            assert '<html lang="zh-CN">' in exported
                    with page.expect_popup() as popup_info:
                        page.locator("#executive-summary-print").click()
                    print_page = popup_info.value
                    expect(print_page.locator("body")).to_contain_text(MARKER)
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
    print("执行摘要浏览器冒烟通过，已验证章节选择、重新生成、人工编辑、两个版本、重启恢复、Markdown、HTML、单页打印和原报告三张表格保持不变。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
