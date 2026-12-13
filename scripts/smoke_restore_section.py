#!/usr/bin/env python3
"""Exercise section restoration in the real report editor and save JSON evidence."""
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
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
TITLE = "章节恢复端到端验证"
INITIAL = (
    "# 章节恢复端到端验证\n\n"
    "## 第一章：背景\n背景章节保持不变。\n\n"
    "## 结论\n旧版结论保留原始依据。\n旧版结论的第二条内容。\n\n"
    "## 第三章：建议\n建议章节初稿内容。\n"
)
NEWER = (
    "# 章节恢复端到端验证\n\n"
    "## 第一章：背景\n背景章节保持不变。\n\n"
    "## 第三章：建议\n建议章节修订内容。\n新增一条后续行动。\n"
)
RESTORED = (
    "# 章节恢复端到端验证\n\n"
    "## 第一章：背景\n背景章节保持不变。\n\n"
    "## 结论\n旧版结论保留原始依据。\n旧版结论的第二条内容。\n\n"
    "## 第三章：建议\n建议章节修订内容。\n新增一条后续行动。\n"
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


def read_json(context, base_url: str, workspace: str, path: str) -> dict:
    response = context.request.get(base_url + path, headers={"X-Workspace-Id": workspace})
    assert response.ok, f"读取失败：{path} ({response.status})"
    return response.json()


def version_map(context, base_url: str, workspace: str, report_id: str) -> dict:
    versions = read_json(context, base_url, workspace, f"/api/jobs/{report_id}/versions")["versions"]
    return {version["name"]: version for version in versions}


def run_browser(base_url: str, browser_path: str | None, output_dir: Path) -> dict:
    errors: list[str] = []
    bad_responses: list[str] = []
    workspace = str(uuid4())
    evidence: dict = {
        "结果": "失败",
        "报告": TITLE,
        "初始Markdown": INITIAL,
        "较新Markdown": NEWER,
        "预期恢复后Markdown": RESTORED,
        "操作": [],
    }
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
            page.locator("#title").fill(TITLE)
            page.locator("#mode").select_option("rules")
            page.locator("#template").select_option("overview")
            page.locator("#files").set_input_files({
                "name": "章节恢复合成资料.md",
                "mimeType": "text/markdown",
                "buffer": "只用于本地章节恢复验证的合成资料。".encode(),
            })
            expect(page.locator("#sources .source-chip")).to_have_count(1)
            with page.expect_response(
                lambda response: response.request.method == "POST" and response.url.endswith("/api/jobs")
            ) as created:
                page.locator("#generate").click()
            assert created.value.status == 202, created.value.text()
            report_id = created.value.json()["id"]
            evidence["报告ID"] = report_id
            expect(page.locator("#report-editor")).to_be_visible()

            save_markdown(page, report_id, "章节初稿", INITIAL)
            save_markdown(page, report_id, "删除章节并修订", NEWER)
            report_path = f"/api/jobs/{report_id}"
            initial_versions = version_map(context, base_url, workspace, report_id)
            assert {"章节初稿", "删除章节并修订"} <= initial_versions.keys()
            initial_version = initial_versions["章节初稿"]
            newer_version = initial_versions["删除章节并修订"]
            initial_snapshot = read_json(
                context, base_url, workspace, f"{report_path}/versions/{initial_version['id']}"
            )
            newer_snapshot = read_json(
                context, base_url, workspace, f"{report_path}/versions/{newer_version['id']}"
            )
            assert initial_snapshot["markdown"] == INITIAL
            assert newer_snapshot["markdown"] == NEWER
            evidence["旧版本快照"] = {
                "章节初稿": initial_snapshot,
                "删除章节并修订": newer_snapshot,
            }

            page.locator("#report-version-left").select_option(initial_version["id"])
            page.locator("#report-version-right").select_option(newer_version["id"])
            with page.expect_response(
                lambda response: response.request.method == "GET"
                and f"/api/jobs/{report_id}/compare?" in response.url
                and response.ok
            ) as compared:
                page.locator("#report-version-compare-button").click()
            comparison = compared.value.json()
            changes = {section["title"]: section for section in comparison["sections"]}
            assert changes["结论"]["status"] == "removed"
            assert changes["第三章：建议"]["status"] == "modified"
            results = page.locator("#report-version-results")
            restore_controls = results.get_by_role("button", name=re.compile(r"^恢复此段："))
            expect(restore_controls).to_have_count(2)
            evidence["操作"].append({
                "动作": "比较保存版本",
                "结果": "发现第二章被删除、第三章已修改",
                "章节状态": {name: section["status"] for name, section in changes.items()},
            })

            conclusion = results.locator(".report-version-section").filter(
                has=results.get_by_role("heading", name="结论")
            )
            conclusion.get_by_role("button", name=re.compile(r"^恢复此段：")).click()
            dialog = page.locator("#report-version-restore-dialog")
            expect(dialog).to_be_visible()
            expect(dialog.locator("#report-version-restore-preview")).to_contain_text("旧版结论保留原始依据。")
            position = dialog.locator("#report-version-restore-position")
            expect(position).to_be_enabled()
            third_position = position.locator("option").filter(has_text="第三章").first
            expect(third_position).to_have_count(1)
            selected_position = third_position.get_attribute("value")
            assert selected_position is not None, "缺少第三章之前的位置选项"
            position.select_option(selected_position)
            cancel = dialog.get_by_role("button", name=re.compile("取消"))
            assert cancel.get_attribute("id"), "取消按钮缺少稳定 ID"
            cancel.click()
            expect(dialog).not_to_be_visible()
            expect(page.locator("#report-markdown-editor")).to_have_value(NEWER)
            cancelled_report = read_json(context, base_url, workspace, report_path)
            cancelled_versions = version_map(context, base_url, workspace, report_id)
            assert cancelled_report["markdown"] == NEWER, "取消恢复操作改变了报告正文"
            assert cancelled_versions == initial_versions, "取消恢复操作改变了保存版本"
            evidence["操作"].append({
                "动作": "取消恢复第二章",
                "选择位置": third_position.inner_text(),
                "结果": "编辑器草稿和保存版本均未改变",
                "取消后Markdown": cancelled_report["markdown"],
            })

            conclusion.get_by_role("button", name=re.compile(r"^恢复此段：")).click()
            expect(dialog).to_be_visible()
            position.select_option(selected_position)
            confirm = dialog.get_by_role("button", name=re.compile("确认|恢复章节|应用恢复"))
            assert confirm.get_attribute("id"), "确认按钮缺少稳定 ID"
            confirm.click()
            expect(dialog).not_to_be_visible()
            open_editor(page)
            expect(page.locator("#report-markdown-editor")).to_have_value(RESTORED)
            evidence["操作"].append({
                "动作": "确认恢复第二章",
                "选择位置": third_position.inner_text(),
                "结果": "章节恢复到第三章之前，草稿尚未保存",
                "确认后Markdown": page.locator("#report-markdown-editor").input_value(),
            })

            save_markdown(page, report_id, "恢复章节版", RESTORED)
            restored_versions = version_map(context, base_url, workspace, report_id)
            restored_version = restored_versions["恢复章节版"]
            restored_snapshot = read_json(
                context, base_url, workspace, f"{report_path}/versions/{restored_version['id']}"
            )
            assert restored_snapshot["markdown"] == RESTORED
            assert read_json(context, base_url, workspace, f"{report_path}")["markdown"] == RESTORED
            for name, original in (("章节初稿", initial_version), ("删除章节并修订", newer_version)):
                assert restored_versions[name] == original, f"恢复操作修改了旧版本元数据：{name}"
                snapshot = read_json(context, base_url, workspace, f"{report_path}/versions/{original['id']}")
                expected = INITIAL if name == "章节初稿" else NEWER
                assert snapshot["markdown"] == expected, f"恢复操作修改了旧版本正文：{name}"

            page.reload(wait_until="domcontentloaded")
            expect(page.locator("#history .history-item").filter(has_text=TITLE)).to_be_visible()
            page.locator("#history .history-item").filter(has_text=TITLE).click()
            expect(page.locator("#report-editor")).to_be_visible()
            open_editor(page)
            expect(page.locator("#report-markdown-editor")).to_have_value(RESTORED)
            reopened_markdown = page.locator("#report-markdown-editor").input_value()
            assert reopened_markdown.index("## 第一章：背景") < reopened_markdown.index("## 结论")
            assert reopened_markdown.index("## 结论") < reopened_markdown.index("## 第三章：建议")
            assert "旧版结论的第二条内容。" in reopened_markdown
            assert "建议章节修订内容。" in reopened_markdown
            assert "新增一条后续行动。" in reopened_markdown
            evidence.update({
                "结果": "通过",
                "恢复后Markdown": reopened_markdown,
                "恢复版本快照": restored_snapshot,
                "旧版本仍未改变": True,
                "重开后章节顺序": ["第一章：背景", "结论", "第三章：建议"],
                "浏览器": browser.version,
                "页面异常": errors,
                "接口错误": bad_responses,
            })
            assert not errors, errors
            assert not bad_responses, bad_responses
            return evidence
        except Exception:
            evidence["页面异常"] = errors
            evidence["接口错误"] = bad_responses
            (output_dir / "失败页面.png").parent.mkdir(parents=True, exist_ok=True)
            try:
                page.screenshot(path=str(output_dir / "失败页面.png"), full_page=True, timeout=5_000)
            except Exception as screenshot_error:
                evidence["截图错误"] = str(screenshot_error)
            (output_dir / "验证结果.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            raise
        finally:
            browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    temporary_root = Path(tempfile.gettempdir()).resolve()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=temporary_root / "report-restore-section-smoke",
        help="证据输出目录（必须位于系统临时目录内）",
    )
    parser.add_argument("--browser", help="可选 Chromium 可执行文件路径，默认使用 Playwright 安装的浏览器")
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    try:
        output_dir.relative_to(temporary_root)
    except ValueError:
        parser.error(f"--output-dir 必须位于系统临时目录 {temporary_root} 下")
    output_dir.mkdir(parents=True, exist_ok=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="report-restore-section-data-", dir=temporary_root) as data_dir:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("REPORT_MODEL_")}
        environment["REPORT_DATA_DIR"] = data_dir
        with (output_dir / "应用日志.txt").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host", "127.0.0.1",
                 "--port", str(port), "--log-level", "warning"],
                cwd=ROOT,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 30
                while True:
                    if process.poll() is not None:
                        raise RuntimeError(f"应用启动失败，参见 {output_dir / '应用日志.txt'}")
                    try:
                        if httpx.get(base_url + "/api/config", timeout=1).is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    if time.monotonic() >= deadline:
                        raise RuntimeError("等待应用启动超时")
                    time.sleep(0.2)
                result = run_browser(base_url, args.browser, output_dir)
            finally:
                stop_server(process)
    evidence_path = output_dir / "验证结果.json"
    evidence_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"证据": str(evidence_path), **result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
