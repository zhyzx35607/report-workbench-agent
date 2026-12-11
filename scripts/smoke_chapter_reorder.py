#!/usr/bin/env python3
"""在报告工作台中拖拽真实章节树，并核对保存后的目录和锚点。"""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
REPORT_TITLE = "2026 年度经营分析报告"
INITIAL_MARKDOWN = """# 2026 年度经营分析报告

本报告用于核对章节调整后的自动编号、目录和章节跳转。

快速跳转：[风险与建议](#3-风险与建议)

## 1. 经营表现

收入同比增长 8%，利润率保持稳定。

## 2. 现金流质量

经营现金流覆盖日常投入，回款周期保持在计划范围内。

### 2.1 核心现金流

本季度经营现金流为 1,200 万元。

## 3. 风险与建议

建议继续跟踪重点客户回款，并按月复核库存变化。
"""
EXPECTED_TOC = [
    "1-经营表现",
    "2-风险与建议",
    "3-现金流质量",
    "3-1-核心现金流",
]


class ReportHtmlLinks(HTMLParser):
    """Collect report headings and local links from rendered preview/export HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.heading_ids: list[str] = []
        self.local_links: list[str] = []
        self.toc_links: list[str] = []
        self._toc_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "nav" and attributes.get("aria-label") == "章节目录":
            self._toc_depth += 1
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            anchor = attributes.get("id")
            if anchor:
                self.heading_ids.append(anchor)
        if tag == "a":
            href = attributes.get("href") or ""
            if href.startswith("#"):
                self.local_links.append(href[1:])
                if self._toc_depth:
                    self.toc_links.append(href[1:])

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self._toc_depth:
            self._toc_depth -= 1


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


def create_report(page) -> str:
    page.locator("#title").fill(REPORT_TITLE)
    page.locator("#mode").select_option("rules")
    page.locator("#template").select_option("overview")
    page.locator("#files").set_input_files({
        "name": "经营分析验证资料.md",
        "mimeType": "text/markdown",
        "buffer": "本地验证资料：收入同比增长 8%，本季度经营现金流为 1,200 万元。".encode(),
    })
    expect(page.locator("#sources .source-chip")).to_have_count(1)
    with page.expect_response(
        lambda response: response.request.method == "POST" and response.url.endswith("/api/jobs")
    ) as created:
        page.locator("#generate").click()
    assert created.value.status == 202, created.value.text()
    report_id = created.value.json()["id"]
    expect(page.locator("#report-editor")).to_be_visible()
    return report_id


def save_markdown(page, report_id: str, name: str, markdown: str) -> None:
    open_editor(page)
    page.locator("#report-markdown-editor").fill(markdown)
    page.locator("#report-version-name").fill(name)
    with page.expect_response(
        lambda response: response.request.method == "PATCH"
        and response.url.endswith(f"/api/jobs/{report_id}")
    ) as saved:
        page.locator("#save-report-edits").click()
    assert saved.value.ok, f"保存{name}失败：{saved.value.status} {saved.value.text()}"
    expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")


def check_html_structure(content: str, label: str) -> None:
    parsed = ReportHtmlLinks()
    parsed.feed(content)
    assert parsed.toc_links == EXPECTED_TOC, f"{label}目录顺序或编号错误：{parsed.toc_links}"
    heading_positions = [parsed.heading_ids.index(anchor) for anchor in EXPECTED_TOC]
    assert heading_positions == sorted(heading_positions), f"{label}正文顺序错误：{parsed.heading_ids}"
    heading_ids = set(parsed.heading_ids)
    broken = sorted({anchor for anchor in parsed.local_links if anchor not in heading_ids})
    assert not broken, f"{label}存在无法跳转的片段链接：{broken}"


def run_browser(base_url: str, browser_path: str | None) -> dict:
    workspace = str(uuid4())
    errors: list[str] = []
    bad_responses: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=browser_path)
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("response", lambda response: bad_responses.append(f"{response.status} {response.url}")
                if "/api/" in response.url and response.status >= 400 else None)
        try:
            with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok):
                page.goto(base_url, wait_until="domcontentloaded")

            report_id = create_report(page)
            save_markdown(page, report_id, "调整前结构", INITIAL_MARKDOWN)

            tree = page.locator("#chapter-reorder-tree")
            expect(tree.locator('[role="treeitem"][data-anchor]')).to_have_count(4)
            source = tree.locator('[role="treeitem"][data-anchor]').filter(has_text="现金流质量")
            target = tree.locator('[role="treeitem"][data-anchor]').filter(has_text="风险与建议")
            expect(source).to_have_count(1)
            expect(target).to_have_count(1)
            with page.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith(f"/api/jobs/{report_id}/chapter-reorder")
            ) as reordered:
                source.drag_to(target)
            assert reordered.value.ok, f"拖拽重排失败：{reordered.value.status} {reordered.value.text()}"
            reordered_body = reordered.value.json()
            assert "## 2. 风险与建议" in reordered_body["markdown"]
            assert "## 3. 现金流质量" in reordered_body["markdown"]
            assert "### 3.1 核心现金流" in reordered_body["markdown"]
            assert "[风险与建议](#2-风险与建议)" in reordered_body["markdown"]
            assert "[风险与建议](#3-风险与建议)" not in reordered_body["markdown"]

            editor = page.locator("#report-markdown-editor")
            expect(editor).to_have_value(reordered_body["markdown"])
            tree_rows = tree.locator('[role="treeitem"][data-anchor]')
            rendered_anchors = [tree_rows.nth(index).get_attribute("data-anchor")
                                for index in range(tree_rows.count())]
            assert rendered_anchors == EXPECTED_TOC, f"重排后的章节树错误：{rendered_anchors}"

            save_markdown(page, report_id, "章节重排后", reordered_body["markdown"])
            with page.expect_response(lambda response: response.request.method == "GET"
                                      and response.url.endswith(f"/api/jobs/{report_id}")
                                      and response.ok):
                page.locator("#history .history-item").filter(has_text=REPORT_TITLE).click()
            open_editor(page)
            expect(editor).to_have_value(reordered_body["markdown"])

            with page.expect_download() as markdown_download:
                page.locator("#export-md").click()
            markdown_path = markdown_download.value.path()
            exported_markdown = Path(markdown_path).read_text(encoding="utf-8")
            toc_links = []
            for line in exported_markdown.splitlines():
                if line.lstrip().startswith("-") and "](#" in line:
                    toc_links.append(line.split("](#", 1)[1].split(")", 1)[0])
            assert toc_links == EXPECTED_TOC, f"Markdown 导出目录错误：{toc_links}"
            assert "[风险与建议](#2-风险与建议)" in exported_markdown

            with page.expect_download() as html_download:
                page.locator("#export-html").click()
            html_path = html_download.value.path()
            check_html_structure(Path(html_path).read_text(encoding="utf-8"), "HTML 导出")

            preview = context.request.get(
                f"{base_url}/api/jobs/{report_id}/preview?workspace={quote(workspace)}&include_toc=true",
                headers={"X-Workspace-Id": workspace},
            )
            assert preview.is_success, f"预览失败：{preview.status_code} {preview.text[:300]}"
            check_html_structure(preview.text, "报告预览")

            report = context.request.get(
                f"{base_url}/api/jobs/{report_id}", headers={"X-Workspace-Id": workspace},
            )
            assert report.is_success, f"重新读取报告失败：{report.status_code}"
            assert report.json()["markdown"] == reordered_body["markdown"]
            assert not errors, errors
            assert not bad_responses, bad_responses
            return {
                "结果": "通过",
                "浏览器": browser.version,
                "报告": REPORT_TITLE,
                "操作": "在章节树中将“现金流质量”拖至“风险与建议”之后",
                "自动编号": ["2. 风险与建议", "3. 现金流质量", "3.1 核心现金流"],
                "保存与重新打开": "Markdown 正文一致",
                "目录与跳转": "预览、Markdown 导出和 HTML 导出中的目录顺序正确，所有片段链接均有目标",
                "页面异常数": len(errors),
                "接口错误数": len(bad_responses),
            }
        except Exception:
            failure_dir = ROOT / "scripts" / ".tmp"
            failure_dir.mkdir(exist_ok=True)
            page.screenshot(path=str(failure_dir / "chapter-reorder-failure.png"), full_page=True)
            raise
        finally:
            browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="可选 Chromium 可执行文件路径，默认使用 Playwright 安装的浏览器")
    args = parser.parse_args()
    temporary_root = ROOT / "scripts" / ".tmp"
    temporary_root.mkdir(exist_ok=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="chapter-reorder-", dir=temporary_root) as data_dir:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("REPORT_MODEL_")}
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
            deadline = time.monotonic() + 60
            while True:
                if process.poll() is not None:
                    raise RuntimeError("report-workbench-agent 应用启动失败")
                try:
                    if httpx.get(base_url + "/api/config", timeout=1).is_success:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("等待 report-workbench-agent 启动超时")
                time.sleep(0.2)
            result = run_browser(base_url, args.browser)
        finally:
            stop_server(process)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
