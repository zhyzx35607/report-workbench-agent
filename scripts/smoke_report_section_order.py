#!/usr/bin/env python3
"""真实浏览器验证章节排序、预览取消、确认保存和重开；仅使用已缓存的 Chromium。"""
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
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright

from smoke_chapter_reorder import (
    EXPECTED_TOC,
    INITIAL_MARKDOWN,
    REPORT_TITLE,
    check_html_structure,
    open_editor,
)


ROOT = Path(__file__).resolve().parents[1]
BEFORE_TITLES = ["1. 经营表现", "2. 现金流质量", "2.1. 核心现金流", "3. 风险与建议"]
AFTER_TITLES = ["1. 经营表现", "2. 风险与建议", "3. 现金流质量", "3.1. 核心现金流"]


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def start_server(data_dir: Path, port: int, log) -> subprocess.Popen:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("REPORT_MODEL_")}
    environment["REPORT_DATA_DIR"] = str(data_dir)
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("本地报告服务启动失败")
            try:
                if httpx.get(f"http://127.0.0.1:{port}/api/config", timeout=1).is_success:
                    return process
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        raise RuntimeError("等待本地报告服务启动超时")
    except Exception:
        stop_server(process)
        log.flush()
        log.seek(0)
        print(log.read(), file=sys.stderr)
        raise


def cached_browser(playwright, override: str | None) -> str:
    if override:
        candidates = [Path(override).expanduser()]
    else:
        candidates = [Path(playwright.chromium.executable_path)]
        cache_roots = [Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ms-playwright"]
        if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            cache_roots.insert(0, Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]).expanduser())
        for cache_root in cache_roots:
            candidates.extend(sorted(cache_root.glob("chromium-*/chrome-linux*/chrome"), reverse=True))
            candidates.extend(sorted(cache_root.glob("chromium_headless_shell-*/chrome-linux*/headless_shell"),
                                     reverse=True))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise RuntimeError("未找到已缓存的 Chromium；请用 --browser 指定本地可执行文件，本脚本不会下载浏览器。")


def create_fixture(client: httpx.Client) -> str:
    created = client.post("/api/jobs", json={
        "title": REPORT_TITLE, "mode": "rules", "template": "overview",
        "sources": [{"name": "经营分析验证资料", "kind": "md", "content": INITIAL_MARKDOWN}],
    })
    assert created.status_code == 202, created.text
    report_id = created.json()["id"]
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{report_id}")
        response.raise_for_status()
        report = response.json()
        if report["status"] == "completed":
            break
        assert report["status"] not in {"failed", "cancelled"}, report
        time.sleep(0.2)
    else:
        raise RuntimeError("等待规则报告生成超时")
    saved = client.patch(f"/api/jobs/{report_id}", json={
        "title": REPORT_TITLE, "markdown": INITIAL_MARKDOWN, "version_name": "调整前结构",
    })
    saved.raise_for_status()
    assert saved.json()["markdown"] == INITIAL_MARKDOWN
    return report_id


def open_report(page, report_id: str) -> None:
    with page.expect_response(lambda response: response.request.method == "GET"
                              and response.url.endswith(f"/api/jobs/{report_id}") and response.ok):
        page.locator("#history .history-item").filter(has_text=REPORT_TITLE).click()
    open_editor(page)


def show_save_preview(page) -> tuple[str, str, str]:
    page.locator("#save-report-edits").click()
    visible = page.locator("#chapter-reorder-preview:visible, #chapter-structure-preview:visible")
    expect(visible).to_have_count(1)
    if visible.get_attribute("id") == "chapter-reorder-preview":
        expect(page.locator("#chapter-reorder-before-list > li")).to_have_text(BEFORE_TITLES)
        expect(page.locator("#chapter-reorder-after-list > li")).to_have_text(AFTER_TITLES)
        return "#chapter-reorder-preview", "#cancel-chapter-reorder-save", "#confirm-chapter-reorder-save"
    expect(page.locator("#chapter-structure-preview-list")).to_contain_text("风险与建议")
    expect(page.locator("#chapter-structure-preview-list")).to_contain_text("现金流质量")
    return "#chapter-structure-preview", "#chapter-structure-preview-cancel", "#chapter-structure-preview-save"


def run_browser(base_url: str, browser_path: str | None, output: Path, restart_server) -> dict:
    workspace = str(uuid4())
    errors = {"console.error": [], "pageerror": [], "http_5xx": []}
    with httpx.Client(base_url=base_url, headers={"X-Workspace-Id": workspace}, timeout=30) as client:
        report_id = create_fixture(client)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, executable_path=cached_browser(playwright, browser_path))
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            context.add_init_script(
                f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
                f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
            )
            page = context.new_page()
            page.set_default_timeout(30_000)
            page.on("console", lambda message: errors["console.error"].append(message.text)
                    if message.type == "error" else None)
            page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
            page.on("response", lambda response: errors["http_5xx"].append(f"{response.status} {response.url}")
                    if response.status >= 500 else None)
            mutations = []
            page.on("request", lambda request: mutations.append(request.url)
                    if request.method == "PATCH" and request.url.endswith(f"/api/jobs/{report_id}") else None)
            try:
                page.goto(base_url, wait_until="networkidle")
                open_report(page, report_id)
                editor = page.locator("#report-markdown-editor")
                expect(editor).to_have_value(INITIAL_MARKDOWN)
                tree = page.locator("#chapter-reorder-tree")
                expect(tree.locator('[role="treeitem"][data-anchor]')).to_have_count(4)
                source = tree.locator('[role="treeitem"][data-anchor="2-现金流质量"]')
                target = tree.locator('[role="treeitem"][data-anchor="3-风险与建议"]')
                with page.expect_response(lambda response: response.request.method == "POST"
                                          and response.url.endswith(f"/api/jobs/{report_id}/chapter-reorder")) as reordered:
                    source.drag_to(target)
                assert reordered.value.ok, reordered.value.text()
                draft = reordered.value.json()
                markdown = draft["markdown"]
                for text in ("## 2. 风险与建议", "## 3. 现金流质量", "### 3.1 核心现金流",
                             "[风险与建议](#2-风险与建议)"):
                    assert text in markdown, text
                assert "[风险与建议](#3-风险与建议)" not in markdown
                expect(editor).to_have_value(markdown)
                rendered_anchors = tree.locator('[role="treeitem"][data-anchor]').evaluate_all(
                    "rows => rows.map(row => row.getAttribute('data-anchor'))"
                )
                assert rendered_anchors == EXPECTED_TOC, rendered_anchors
                assert not mutations, "调整章节时不应直接保存"
                assert client.get(f"/api/jobs/{report_id}").json()["markdown"] == INITIAL_MARKDOWN

                page.locator("#report-version-name").fill("章节排序确认后")
                preview, cancel, _ = show_save_preview(page)
                assert not mutations, "打开结构预览时不应保存"
                assert client.get(f"/api/jobs/{report_id}").json()["markdown"] == INITIAL_MARKDOWN
                page.locator(cancel).click()
                expect(page.locator(preview)).to_be_hidden()
                expect(editor).to_have_value(markdown)
                assert not mutations, "取消结构预览时不应保存"
                assert client.get(f"/api/jobs/{report_id}").json()["markdown"] == INITIAL_MARKDOWN

                preview, _, confirm = show_save_preview(page)
                with page.expect_response(lambda response: response.request.method == "PATCH"
                                          and response.url.endswith(f"/api/jobs/{report_id}")) as saved:
                    page.locator(confirm).click()
                assert saved.value.ok, saved.value.text()
                assert saved.value.json()["markdown"] == markdown
                expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")
                expect(page.locator(preview)).to_be_hidden()
                assert len(mutations) == 1, mutations
                page.wait_for_load_state("networkidle")
                page.goto("about:blank")
                restart_server()
                page.goto(base_url, wait_until="networkidle")
                open_report(page, report_id)
                expect(editor).to_have_value(markdown)
                rendered_anchors = tree.locator('[role="treeitem"][data-anchor]').evaluate_all(
                    "rows => rows.map(row => row.getAttribute('data-anchor'))"
                )
                assert rendered_anchors == EXPECTED_TOC, rendered_anchors

                frame = page.frame_locator("#preview")
                toc = frame.locator('nav[aria-label="章节目录"] a')
                expect(toc).to_have_count(len(EXPECTED_TOC))
                assert toc.evaluate_all("links => links.map(link => link.getAttribute('href').slice(1))") == EXPECTED_TOC
                assert frame.locator("a[href^='#']").evaluate_all(
                    "links => links.every(link => link.ownerDocument.getElementById(decodeURIComponent(link.hash.slice(1))))"
                ), "报告预览存在无法跳转的片段链接"
                frame.locator('a[href="#2-风险与建议"]').first.click()
                expect(frame.locator('[id="2-风险与建议"]')).to_be_visible()

                for export_format in ("md", "html"):
                    with page.expect_download() as downloaded:
                        page.locator(f"#export-{export_format}").click()
                    download = downloaded.value
                    assert download.failure() is None, download.failure()
                    target_path = output / f"report.{export_format}"
                    download.save_as(target_path)
                    content = target_path.read_text(encoding="utf-8")
                    if export_format == "html":
                        check_html_structure(content, "HTML 导出")
                    else:
                        anchors = [line.split("](#", 1)[1].split(")", 1)[0]
                                   for line in content.splitlines() if line.lstrip().startswith("-") and "](#" in line]
                        assert anchors == EXPECTED_TOC, anchors
                        assert "[风险与建议](#2-风险与建议)" in content
                page.wait_for_load_state("networkidle")
                assert not any(errors.values()), json.dumps(errors, ensure_ascii=False)
                return {"result": "passed", "browser": browser.version,
                        "checks": ["reorder", "preview_cancel", "confirm_save", "restart_reopen", "preview_links", "exports"],
                        "save_requests": len(mutations), "errors": errors}
            except Exception:
                try:
                    page.screenshot(path=str(output / "failure.png"), full_page=True)
                except Exception:
                    pass
                print(json.dumps(errors, ensure_ascii=False), file=sys.stderr)
                raise
            finally:
                context.close()
                browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="本地 Chromium 可执行文件路径，默认自动查找 Playwright 缓存")
    args = parser.parse_args()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="report-section-order-") as temporary:
        output = Path(temporary)
        with (output / "server.log").open("w+", encoding="utf-8") as log:
            process = start_server(output / "data", port, log)

            def restart_server() -> None:
                nonlocal process
                stop_server(process)
                process = start_server(output / "data", port, log)

            try:
                result = run_browser(f"http://127.0.0.1:{port}", args.browser, output, restart_server)
            except Exception:
                log.flush()
                log.seek(0)
                print(log.read(), file=sys.stderr)
                raise
            finally:
                stop_server(process)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
