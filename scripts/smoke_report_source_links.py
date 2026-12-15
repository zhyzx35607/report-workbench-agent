#!/usr/bin/env python3
"""通过真实浏览器验证来源引用编辑和安全来源链接。"""

from __future__ import annotations

import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
UI_SOURCE_NAME = "synthetic-source-links.csv"
UI_SOURCE_CONTENT = "metric,value\nSynthetic Alpha,10\nSynthetic Beta,14\n"
API_SOURCE_NAME = "有链接的合成来源"
API_SOURCE_URL = "https://example.org/smoke-report-source-links"
API_SOURCE_CONTENT = "这份合成资料用于验证来源链接属性 [^source-1]。"


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _start_server(data_dir: Path, port: int) -> subprocess.Popen:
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
            "error",
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    return process


def _wait_for_server(process: subprocess.Popen, base_url: str) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _, stderr = process.communicate()
            raise RuntimeError(
                f"local application failed to start: {stderr.strip() or 'no error output'}"
            )
        try:
            response = httpx.get(base_url, timeout=1)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise RuntimeError("timed out waiting for local application")


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _wait_for_report(client: httpx.Client, report_id: str) -> dict:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{report_id}")
        response.raise_for_status()
        report = response.json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            if report["status"] != "completed":
                raise RuntimeError(
                    f"rules report generation failed: {report.get('error') or report['status']}"
                )
            return report
        time.sleep(0.2)
    raise RuntimeError("timed out waiting for rules report")


def _save_report_edits(page, report_id: str) -> None:
    with page.expect_response(
        lambda response: response.request.method == "PATCH"
        and response.url.endswith(f"/api/jobs/{report_id}")
    ) as saved:
        page.locator("#save-report-edits").click()
    assert saved.value.status == 200, saved.value.text()
    expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")


def _run_browser(
    base_url: str,
    workspace: str,
    browser_path: str | None,
    screenshot_path: Path | None,
) -> dict:
    page_errors: list[str] = []
    console_errors: list[str] = []
    api_errors: list[str] = []
    stage = "open report workbench"
    browser = None
    context = None
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                executable_path=browser_path,
            )
            context = browser.new_context(viewport={"width": 1440, "height": 1000})
            context.route("**/favicon.ico", lambda route: route.fulfill(status=204))
            context.add_init_script(
                "if (window === window.top && location.origin === "
                + json.dumps(base_url)
                + ") localStorage.setItem('report-workspace', "
                + json.dumps(workspace)
                + ");"
            )

            def track_page(opened_page) -> None:
                opened_page.on("pageerror", lambda error: page_errors.append(str(error)))
                opened_page.on(
                    "console",
                    lambda message: console_errors.append(
                        f"{message.text} ({message.location.get('url', '')})"
                    )
                    if message.type == "error"
                    else None,
                )
                opened_page.on(
                    "response",
                    lambda response: api_errors.append(
                        f"{response.status} {response.url}"
                    )
                    if "/api/" in response.url and response.status >= 400
                    else None,
                )

            context.on("page", track_page)
            page = context.new_page()
            page.set_default_timeout(30_000)

            stage = "upload synthetic source and generate a rules report in the UI"
            with page.expect_response(
                lambda response: response.url.endswith("/api/config") and response.ok
            ):
                page.goto(base_url, wait_until="domcontentloaded")
            page.locator("#title").fill("报告来源链接 UI 编辑验证")
            page.locator("#mode").select_option("rules")
            page.locator("#template").select_option("overview")
            with page.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith("/api/uploads")
            ) as uploaded:
                page.locator("#files").set_input_files(
                    {
                        "name": UI_SOURCE_NAME,
                        "mimeType": "text/csv",
                        "buffer": UI_SOURCE_CONTENT.encode("utf-8"),
                    }
                )
            assert uploaded.value.status == 200, uploaded.value.text()
            expect(page.locator("#sources .source-chip")).to_have_count(1)
            with page.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith("/api/jobs")
            ) as created_in_ui:
                page.locator("#generate").click()
            assert created_in_ui.value.status == 202, created_in_ui.value.text()
            ui_report_id = created_in_ui.value.json()["id"]
            expect(page.locator("#report-editor")).to_be_visible(timeout=180_000)
            expect(page.locator("#report-source-index-status")).not_to_have_text(
                "正在读取报告来源清单…", timeout=60_000
            )
            page.locator("#report-editor").locator(":scope > summary").click()
            editor = page.locator("#report-markdown-editor")
            expect(editor).to_be_visible()

            stage = "save a no-citation baseline from the UI editor"
            baseline = re.sub(r"\[\^source-\d+\]", "", editor.input_value()).rstrip()
            baseline = f"{baseline}\n\n合成来源清单状态验证段落。"
            editor.fill(baseline)
            _save_report_edits(page, ui_report_id)
            expect(page.locator("#report-source-index-status")).to_have_text(
                "报告暂无有效的来源引用。", timeout=60_000
            )
            expect(page.locator("#report-source-index-sections")).to_contain_text(
                "本章节暂无有效来源引用。"
            )

            stage = "insert and save a citation using the source citation controls"
            page.locator("#report-source-citation-select").select_option("1")
            editor.evaluate(
                "element => { element.focus(); element.setSelectionRange(element.value.length, element.value.length); }"
            )
            page.locator("#insert-report-source-citation").click()
            expect(editor).to_have_value(re.compile(r"\[\^source-1\]$"))
            expect(page.locator("#report-cited-source-list")).to_contain_text(
                UI_SOURCE_NAME
            )
            _save_report_edits(page, ui_report_id)
            expect(page.locator("#report-source-index-status")).to_have_text(
                "1 个章节 · 1 条来源", timeout=60_000
            )
            expect(page.locator("#report-source-index-sections")).to_contain_text(
                "合成来源清单状态验证段落。"
            )
            stage = "open the saved original source from the report detail"
            saved_source_link = page.locator(
                "#report-source-index-sections a.report-source-index-content-link"
            )
            expect(saved_source_link).to_have_count(1)
            expect(saved_source_link).to_have_text("查看已保存原文")
            expected_source_href = f"{base_url}/api/jobs/{ui_report_id}/sources/1/content?workspace={workspace}"
            assert saved_source_link.get_attribute("href") == expected_source_href, (
                f"expected href {expected_source_href!r}, "
                f"got {saved_source_link.get_attribute('href')!r}"
            )
            assert saved_source_link.get_attribute("target") == "_blank", (
                f"unexpected target {saved_source_link.get_attribute('target')!r}"
            )
            assert saved_source_link.get_attribute("rel") == "noopener noreferrer", (
                f"unexpected rel {saved_source_link.get_attribute('rel')!r}"
            )
            with page.expect_popup() as original_page_info:
                saved_source_link.click()
            original_page = original_page_info.value
            expect(original_page.locator("body")).to_contain_text(
                "Synthetic Alpha,10", timeout=30_000
            )
            expect(original_page.locator("body")).to_contain_text("Synthetic Beta,14")
            original_page.close()

            stage = "remove the citation and save the empty-source state"
            editor.fill(editor.input_value().replace("[^source-1]", ""))
            _save_report_edits(page, ui_report_id)
            expect(page.locator("#report-source-index-status")).to_have_text(
                "报告暂无有效的来源引用。", timeout=60_000
            )
            expect(page.locator("#report-source-index-sections")).to_contain_text(
                "本章节暂无有效来源引用。"
            )

            stage = "create a second rules report with a URL-backed source"
            with httpx.Client(
                base_url=base_url,
                headers={"X-Workspace-Id": workspace},
                timeout=httpx.Timeout(30, connect=5),
            ) as client:
                created_via_api = client.post(
                    "/api/jobs",
                    json={
                        "title": "报告来源链接安全属性验证",
                        "mode": "rules",
                        "template": "study",
                        "sources": [
                            {
                                "name": API_SOURCE_NAME,
                                "url": API_SOURCE_URL,
                                "kind": "md",
                                "content": API_SOURCE_CONTENT,
                            }
                        ],
                    },
                )
                assert created_via_api.status_code == 202, created_via_api.text
                linked_report_id = created_via_api.json()["id"]
                linked_report = _wait_for_report(client, linked_report_id)
                assert "[^source-1]" in linked_report["markdown"]

            stage = "open the URL-backed report from browser history"
            page.locator("#refresh").click()
            history_item = page.locator("#history button.history-item").filter(
                has_text="报告来源链接安全属性验证"
            )
            expect(history_item).to_be_visible(timeout=60_000)
            history_item.click()
            expect(page.locator("#result-meta")).to_contain_text(
                "报告来源链接安全属性验证"
            )
            expect(page.locator("#report-source-index-status")).to_have_text(
                "1 个章节 · 1 条来源", timeout=60_000
            )
            expect(page.locator("#report-cited-source-list")).to_contain_text(
                API_SOURCE_NAME
            )
            source_link = page.locator(
                "#report-source-index-sections a.report-source-index-link"
            )
            expect(source_link).to_have_count(1)
            expect(source_link).to_have_text(f"来源 1：{API_SOURCE_NAME}")
            expect(page.locator("#report-source-index-sections")).to_contain_text(
                API_SOURCE_CONTENT
            )
            assert source_link.get_attribute("href") == API_SOURCE_URL
            assert source_link.get_attribute("target") == "_blank"
            assert source_link.get_attribute("rel") == "noopener noreferrer"

            assert not page_errors, f"browser page errors occurred: {page_errors}"
            assert not console_errors, f"browser console errors occurred: {console_errors}"
            assert not api_errors, f"application API errors occurred: {api_errors}"
            if screenshot_path is not None:
                screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(screenshot_path), full_page=True)
            return {
                "scenario": "report-source-links-live-browser-e2e",
                "result": "passed",
                "ui_source_uploaded": True,
                "citation_inserted_and_saved": True,
                "saved_original_opened_from_report_detail": True,
                "citation_removed_and_empty_state_saved": True,
                "url_source_opened_from_history": True,
                "external_link_has_safe_target_and_rel": True,
                "browser_page_errors": 0,
                "browser_console_errors": 0,
                "application_api_errors": 0,
            }
    except Exception as error:
        raise RuntimeError(
            f"report-source-links browser smoke failed at step: {stage} "
            f"({type(error).__name__}: {error})"
        ) from None
    finally:
        if context is not None:
            with suppress(Exception):
                context.close()
        if browser is not None:
            with suppress(Exception):
                browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser-path",
        help="Playwright 使用的 Chromium 可执行文件路径（可选）",
    )
    parser.add_argument(
        "--screenshot",
        type=Path,
        help="保存成功页面截图的路径（可选）",
    )
    arguments = parser.parse_args()

    workspace = str(uuid4())
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="report-source-links-smoke-") as temporary:
        server = _start_server(Path(temporary) / "data", port)
        try:
            _wait_for_server(server, base_url)
            result = _run_browser(
                base_url,
                workspace,
                arguments.browser_path,
                arguments.screenshot,
            )
        finally:
            _stop_server(server)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
