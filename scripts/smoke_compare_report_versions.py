#!/usr/bin/env python3
"""通过真实浏览器验证报告版本标题、正文和 Markdown 表格比较。"""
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
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
TITLE = "报告版本比较验证"
BEFORE = (
    "# 销售复盘（初稿）\n\n"
    "## 结论\n市场有所扩大，整体表现稳定。\n\n"
    "## 明细\n| 项目 | 数量 |\n| --- | ---: |\n| 订单 | 10 |\n"
)
AFTER = (
    "# 销售复盘（定稿）\n\n"
    "## 结论\n市场持续扩大，整体表现良好。\n\n"
    "## 明细\n| 项目 | 数量 |\n| --- | ---: |\n| 订单 | 12 |\n"
)


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def open_editor(page) -> None:
    editor = page.locator("#report-editor")
    expect(editor).to_be_visible()
    if not editor.evaluate("element => element.open"):
        editor.locator(":scope > summary").click()


def save_version(page, report_id: str, name: str, markdown: str) -> None:
    open_editor(page)
    page.locator("#report-markdown-editor").fill(markdown)
    page.locator("#report-version-name").fill(name)
    with page.expect_response(
        lambda response: response.request.method == "PATCH"
        and response.url.endswith(f"/api/jobs/{report_id}")
    ) as saved:
        page.locator("#save-report-edits").click()
    assert saved.value.ok, f"保存版本“{name}”失败：{saved.value.status}"
    expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")


def matches_comparison(response, report_id: str, left_id: str, right_id: str,
                       *, section: str | None = None) -> bool:
    parsed = urlsplit(response.url)
    query = parse_qs(parsed.query)
    if section is None:
        return (
            response.request.method == "GET"
            and parsed.path == f"/api/jobs/{report_id}/compare"
            and query.get("left") == [left_id]
            and query.get("right") == [right_id]
            and query.get("changes_only") == ["true"]
        )
    return (
        response.request.method == "GET"
        and parsed.path == f"/api/jobs/{report_id}/versions/compare-section"
        and query.get("left") == [left_id]
        and query.get("right") == [right_id]
        and query.get("section") == [section]
        and query.get("occurrence") == ["1"]
        and query.get("changes_only") == ["true"]
    )


def select_section(page, title: str) -> None:
    section_select = page.locator("#report-version-section")
    expect(section_select).to_be_enabled()
    matches = section_select.locator("option").filter(has_text=title)
    expect(matches).to_have_count(1)
    value = matches.get_attribute("value")
    assert value, f"章节“{title}”没有有效导航选项"
    section_select.select_option(value)
    expect(page.locator("#report-version-compare-section-button")).to_be_enabled()


def run_browser(base_url: str, browser_path: str | None) -> dict:
    page_errors: list[str] = []
    api_errors: list[str] = []
    workspace = str(uuid4())
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=browser_path)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on(
            "response",
            lambda response: api_errors.append(f"{response.status} {response.url}")
            if "/api/" in response.url and response.status >= 400 else None,
        )
        try:
            with page.expect_response(
                lambda response: response.url.endswith("/api/config") and response.ok
            ):
                page.goto(base_url, wait_until="domcontentloaded")
            expect(page.locator("#generate")).to_be_visible()
            page.locator("#title").fill(TITLE)
            page.locator("#mode").select_option("rules")
            page.locator("#template").select_option("overview")
            page.locator("#files").set_input_files({
                "name": "合成销售资料.md",
                "mimeType": "text/markdown",
                "buffer": "本资料仅用于报告版本比较验证，不含真实业务数据。".encode(),
            })
            expect(page.locator("#sources .source-chip")).to_have_count(1)
            with page.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith("/api/jobs")
            ) as created:
                page.locator("#generate").click()
            assert created.value.status == 202, f"创建报告失败：{created.value.status}"
            report_id = created.value.json()["id"]
            expect(page.locator("#report-editor")).to_be_visible()

            save_version(page, report_id, "初稿", BEFORE)
            save_version(page, report_id, "定稿", AFTER)

            history_item = page.locator("#history .history-item").filter(has_text=TITLE)
            expect(history_item).to_have_count(1)
            with page.expect_response(
                lambda response: response.request.method == "GET"
                and urlsplit(response.url).path == f"/api/jobs/{report_id}"
            ) as reopened, page.expect_response(
                lambda response: response.request.method == "GET"
                and urlsplit(response.url).path == f"/api/jobs/{report_id}/versions"
            ) as versions_response:
                history_item.click()
            assert reopened.value.ok, f"从历史打开报告失败：{reopened.value.status}"
            assert versions_response.value.ok, f"读取保存版本失败：{versions_response.value.status}"
            expect(page.locator("#report-version-left")).to_be_enabled()
            versions = versions_response.value.json()["versions"]
            versions_by_name = {version["name"]: version for version in versions}
            assert {"初稿", "定稿"} <= versions_by_name.keys(), "历史详情未显示通过 UI 保存的两个版本"
            left_id = versions_by_name["初稿"]["id"]
            right_id = versions_by_name["定稿"]["id"]
            page.locator("#report-version-left").select_option(left_id)
            page.locator("#report-version-right").select_option(right_id)

            section_select = page.locator("#report-version-section")
            expect(section_select).to_be_enabled()
            section_titles = section_select.locator("option").all_text_contents()
            assert "结论" in section_titles and "明细" in section_titles, (
                f"章节导航缺少预期章节：{section_titles}"
            )

            results = page.locator("#report-version-results")
            with page.expect_response(
                lambda response: matches_comparison(response, report_id, left_id, right_id)
            ) as full_comparison:
                page.locator("#report-version-compare-button").click()
            assert full_comparison.value.ok, f"整篇版本比较失败：{full_comparison.value.status}"
            expect(results.locator(".report-version-section h4")).to_have_text(
                ["销售复盘（初稿）", "结论", "明细", "销售复盘（定稿）"]
            )

            removed_title = results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="销售复盘（初稿）", exact=True)
            )
            added_title = results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="销售复盘（定稿）", exact=True)
            )
            expect(removed_title.locator(".report-version-badge")).to_have_text("删除")
            expect(added_title.locator(".report-version-badge")).to_have_text("新增")

            conclusion = results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="结论", exact=True)
            )
            expect(conclusion.locator(".is-before-changed pre")).to_contain_text("有所扩大")
            expect(conclusion.locator(".is-after-changed pre")).to_contain_text("持续扩大")
            expect(conclusion.locator(".is-removed")).to_have_text(["有所", "稳定"])
            expect(conclusion.locator(".is-added")).to_have_text(["持续", "良好"])

            detail = results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="明细", exact=True)
            )
            expect(detail.locator(".report-version-table-pair td.is-before-changed")).to_have_text("10")
            expect(detail.locator(".report-version-table-pair td.is-after-changed")).to_have_text("12")

            select_section(page, "结论")
            with page.expect_response(
                lambda response: matches_comparison(
                    response, report_id, left_id, right_id, section="结论"
                )
            ) as conclusion_comparison:
                page.locator("#report-version-compare-section-button").click()
            assert conclusion_comparison.value.ok, "导航到“结论”章节并比较失败"
            expect(results.locator(".report-version-section h4")).to_have_text(["结论"])
            expect(results.locator(".is-removed")).to_have_text(["有所", "稳定"])
            expect(results.locator(".is-added")).to_have_text(["持续", "良好"])

            select_section(page, "明细")
            with page.expect_response(
                lambda response: matches_comparison(
                    response, report_id, left_id, right_id, section="明细"
                )
            ) as table_comparison:
                page.locator("#report-version-compare-section-button").click()
            assert table_comparison.value.ok, "导航到“明细”章节并比较失败"
            expect(results.locator(".report-version-section h4")).to_have_text(["明细"])
            expect(results.locator(".report-version-table-pair td.is-before-changed")).to_have_text("10")
            expect(results.locator(".report-version-table-pair td.is-after-changed")).to_have_text("12")

            assert not page_errors, f"浏览器页面异常：{page_errors}"
            assert not api_errors, f"接口错误：{api_errors}"
            return {
                "结果": "通过",
                "浏览器": browser.version,
                "报告": TITLE,
                "版本": ["初稿", "定稿"],
                "标题变化": "销售复盘（初稿）→ 销售复盘（定稿）",
                "正文变化": "已验证文字新增、删除高亮",
                "表格变化": "订单数量 10 → 12，已验证单元格高亮",
                "章节导航": ["结论", "明细"],
                "页面异常数": len(page_errors),
                "接口错误数": len(api_errors),
            }
        finally:
            browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="可选 Chromium 可执行文件；默认使用 Playwright 缓存的浏览器")
    args = parser.parse_args()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="smoke-report-version-diff-") as data_dir:
        environment = {
            key: value for key, value in os.environ.items()
            if not key.startswith("REPORT_MODEL_")
        }
        environment["REPORT_DATA_DIR"] = data_dir
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host", "127.0.0.1",
             "--port", str(port), "--log-level", "warning"],
            cwd=ROOT,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 30
            while True:
                if process.poll() is not None:
                    raise RuntimeError("真实报告应用启动失败")
                try:
                    if httpx.get(base_url + "/api/config", timeout=1).is_success:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待真实报告应用启动超时")
                time.sleep(0.2)
            result = run_browser(base_url, args.browser)
        finally:
            stop_server(process)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
