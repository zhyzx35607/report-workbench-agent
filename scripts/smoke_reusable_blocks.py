#!/usr/bin/env python3
"""启动真实报告工作台，验证片段收藏、搜索插入、版本保存和打印预览。"""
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
BLOCK_NAME = "常用公司介绍"
BLOCK_CATEGORY = "公司介绍"
BLOCK_BODY = "本公司专注于本地化报告工具，持续为客户提供可靠的经营分析服务。"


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


def create_report(page, title: str, source: str) -> str:
    page.locator("#title").fill(title)
    page.locator("#mode").select_option("rules")
    page.locator("#template").select_option("overview")
    source_chips = page.locator("#sources .source-chip")
    while source_chips.count():
        source_chips.first.locator("button").click()
    page.locator("#files").set_input_files({
        "name": f"{title}合成资料.md",
        "mimeType": "text/markdown",
        "buffer": source.encode(),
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


def run_browser(base_url: str, browser_path: str | None) -> dict:
    workspace = str(uuid4())
    errors: list[str] = []
    bad_responses: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=browser_path)
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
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

            first_id = create_report(
                page, "常用片段来源报告", "本资料介绍报告编辑器的常见用法，仅供本地验证。",
            )
            first_markdown = (
                "# 常用片段来源报告\n\n"
                "## 公司介绍\n"
                f"{BLOCK_BODY}\n\n"
                "## 结论\n该段落用于验证常用片段收藏。\n"
            )
            save_markdown(page, first_id, "来源报告初稿", first_markdown)
            editor = page.locator("#report-markdown-editor")
            start = first_markdown.index(BLOCK_BODY)
            editor.evaluate("(el, range) => el.setSelectionRange(range.start, range.end)",
                            {"start": start, "end": start + len(BLOCK_BODY)})
            # 收藏入口只负责把所选正文带入编辑表单；保存表单时才调用片段 API。
            page.locator("#reusable-block-save-selection").click()
            form = page.locator("#reusable-block-form")
            expect(form).to_be_visible()
            expect(page.locator("#reusable-block-body")).to_have_value(BLOCK_BODY)
            page.locator("#reusable-block-name").fill(BLOCK_NAME)
            page.locator("#reusable-block-category").fill(BLOCK_CATEGORY)
            with page.expect_response(lambda response: response.request.method == "POST"
                                      and response.url.endswith("/api/reusable-blocks")) as created_block:
                page.locator("#reusable-block-form-save").click()
            assert created_block.value.status == 201, created_block.value.text()
            block = created_block.value.json()
            assert block["name"] == BLOCK_NAME and block["category"] == BLOCK_CATEGORY
            assert block["body"] == BLOCK_BODY

            block_card = page.locator("#reusable-block-list .report-reusable-block-item").filter(
                has_text=BLOCK_NAME,
            )
            expect(block_card).to_have_count(1)
            block_card.get_by_role("button", name=f"编辑片段“{BLOCK_NAME}”").click()
            expect(form).to_be_visible()
            expect(page.locator("#reusable-block-name")).to_have_value(BLOCK_NAME)
            dirty_body = BLOCK_BODY + " 临时未保存的修改。"
            page.locator("#reusable-block-body").fill(dirty_body)
            dialog_messages: list[str] = []

            def dismiss_unsaved_changes(dialog) -> None:
                dialog_messages.append(dialog.message)
                dialog.dismiss()

            page.once("dialog", dismiss_unsaved_changes)
            page.locator("#reusable-block-new").click()
            assert len(dialog_messages) == 1 and "未保存" in dialog_messages[0], dialog_messages
            expect(form).to_be_visible()
            expect(page.locator("#reusable-block-name")).to_have_value(BLOCK_NAME)
            expect(page.locator("#reusable-block-category")).to_have_value(BLOCK_CATEGORY)
            expect(page.locator("#reusable-block-body")).to_have_value(dirty_body)
            page.locator("#reusable-block-form-cancel").click()
            expect(form).to_be_hidden()
            expect(block_card).to_contain_text(BLOCK_BODY)
            assert dirty_body not in block_card.inner_text()

            second_id = create_report(
                page, "片段插入目标报告", "本资料用于验证片段可以进入另一份报告的章节。",
            )
            target = "待插入的公司介绍。"
            second_markdown = (
                "# 片段插入目标报告\n\n"
                "## 公司简介\n"
                f"{target}\n\n"
                "## 结论\n报告继续保持可编辑。\n"
            )
            save_markdown(page, second_id, "插入前版本", second_markdown)
            open_editor(page)
            page.locator("#reusable-block-search").fill("公司介绍")
            block_list = page.locator("#reusable-block-list")
            card = block_list.locator(":scope > *").filter(has_text=BLOCK_NAME)
            expect(card).to_have_count(1)
            expect(card).to_contain_text(BLOCK_BODY)
            textarea = page.locator("#report-markdown-editor")
            position = second_markdown.index(target)
            textarea.evaluate("(el, range) => el.setSelectionRange(range.start, range.end)",
                              {"start": position, "end": position + len(target)})
            card.get_by_role("button", name=f"插入片段“{BLOCK_NAME}”").click()
            inserted = second_markdown.replace(target, f"\n{BLOCK_BODY}", 1)
            expect(textarea).to_have_value(inserted)
            save_markdown(page, second_id, "插入公司介绍", inserted)

            # Leave the edited report, then reopen it through the visible history.
            # This verifies the saved body survives the same navigation a user makes.
            source_history_item = page.locator("#history .history-item").filter(
                has_text="常用片段来源报告",
            )
            with page.expect_response(lambda response: response.request.method == "GET"
                                      and response.url.endswith(f"/api/jobs/{first_id}")
                                      and response.ok):
                source_history_item.click()
            expect(page.locator("#report-markdown-editor")).to_have_value(first_markdown)
            target_history_item = page.locator("#history .history-item").filter(
                has_text="片段插入目标报告",
            )
            with page.expect_response(lambda response: response.request.method == "GET"
                                      and response.url.endswith(f"/api/jobs/{second_id}")
                                      and response.ok):
                target_history_item.click()
            expect(page.locator("#report-markdown-editor")).to_have_value(inserted)

            def read(path: str) -> dict:
                response = context.request.get(
                    base_url + path, headers={"X-Workspace-Id": workspace},
                )
                assert response.ok, f"读取失败：{path}（{response.status}）"
                return response.json()

            report = read(f"/api/jobs/{second_id}")
            assert report["markdown"] == inserted
            versions = read(f"/api/jobs/{second_id}/versions")["versions"]
            saved_version = next(version for version in versions if version["name"] == "插入公司介绍")
            snapshot = read(f"/api/jobs/{second_id}/versions/{saved_version['id']}")
            assert snapshot["markdown"] == inserted

            page.locator("#print").click()
            expect(page.locator("#citation-check-results")).to_be_visible()
            expect(page.locator("#citation-check-continue")).to_have_text("继续打印预览")
            with page.expect_response(lambda response: response.request.method == "GET"
                                      and response.url.endswith(f"/api/jobs/{second_id}/print-layout")
                                      and response.ok):
                page.locator("#citation-check-continue").click()
            expect(page.locator("#print-layout-dialog")).to_be_visible()
            with context.expect_event("response", predicate=lambda response:
                                      response.request.method == "GET"
                                      and f"/api/jobs/{second_id}/print-preview" in response.url
                                      and response.ok) as preview_response:
                with page.expect_popup() as preview_tab:
                    page.locator("#print-layout-preview").click()
            preview = preview_tab.value
            preview.wait_for_load_state("domcontentloaded")
            expect(preview.locator("body")).to_contain_text(BLOCK_BODY)
            assert BLOCK_BODY in preview_response.value.text()

            # Verify persisted UI editing and deletion after the report preview flow.
            edited_name = "已维护公司介绍段落"
            edited_category = "公司介绍维护"
            edited_body = BLOCK_BODY + "（已更新）"
            block_card.get_by_role("button", name=f"编辑片段“{BLOCK_NAME}”").click()
            expect(form).to_be_visible()
            page.locator("#reusable-block-name").fill(edited_name)
            page.locator("#reusable-block-category").fill(edited_category)
            page.locator("#reusable-block-body").fill(edited_body)
            with page.expect_response(lambda response: response.request.method == "PUT"
                                      and response.url.endswith(f"/api/reusable-blocks/{block['id']}")) as updated_block:
                page.locator("#reusable-block-form-save").click()
            assert updated_block.value.status == 200, updated_block.value.text()
            edited_card = page.locator("#reusable-block-list .report-reusable-block-item").filter(
                has_text=edited_name,
            )
            expect(edited_card).to_have_count(1)
            expect(edited_card).to_contain_text(edited_category)
            expect(edited_card).to_contain_text(edited_body)

            page.once("dialog", lambda dialog: dialog.accept())
            with page.expect_response(lambda response: response.request.method == "DELETE"
                                      and response.url.endswith(f"/api/reusable-blocks/{block['id']}")) as deleted_block:
                edited_card.get_by_role("button", name=f"删除片段“{edited_name}”").click()
            assert deleted_block.value.status == 204, deleted_block.value.text()
            expect(page.locator("#reusable-block-list .report-reusable-block-item")).to_have_count(0)
            expect(page.locator("#reusable-block-list")).to_contain_text("没有匹配的片段。")
            assert not errors, errors
            assert not bad_responses, bad_responses
            return {
                "结果": "通过",
                "浏览器": browser.version,
                "片段": {"名称": block["name"], "分类": block["category"], "正文": block["body"]},
                "报告": report["title"],
                "已保存版本": saved_version["name"],
                "历史记录重新打开": "正文与已保存内容一致",
                "打印预览": "已打开，包含插入后的片段正文",
                "片段编辑与删除": "编辑已保存，随后已删除",
                "页面异常数": len(errors),
                "接口错误数": len(bad_responses),
            }
        except Exception:
            failure_dir = ROOT / "scripts" / ".tmp"
            failure_dir.mkdir(exist_ok=True)
            page.screenshot(path=str(failure_dir / "reusable-blocks-failure.png"), full_page=True)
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
    with tempfile.TemporaryDirectory(prefix="reusable-blocks-", dir=temporary_root) as data_dir:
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
