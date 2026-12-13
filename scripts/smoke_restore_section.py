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
    "## 第二章：结论\n旧版结论保留原始依据。\n旧版结论的第二条内容。\n\n"
    "## 第三章：建议\n建议章节初稿内容。\n"
)
NEWER = (
    "# 章节恢复端到端验证\n\n"
    "## 第一章：背景\n背景章节保持不变。\n\n"
    "## 第二章：结论\n\n"
    "## 第三章：建议\n建议章节修订内容。\n新增一条后续行动。\n"
)
RESTORED = (
    "# 章节恢复端到端验证\n\n"
    "## 第一章：背景\n背景章节保持不变。\n\n"
    "## 第二章：结论\n旧版结论保留原始依据。\n旧版结论的第二条内容。\n\n"
    "## 第三章：建议\n建议章节修订内容。\n新增一条后续行动。\n"
)
DRAFT_MARKER = "编辑器专属草稿标记：取消后仍应保留。"
CANCELLED_DRAFT = NEWER.rstrip() + "\n" + DRAFT_MARKER + "\n"
RESTORED_WITH_DRAFT_MARKER = RESTORED.rstrip() + "\n" + DRAFT_MARKER + "\n"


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
    by_name = {version["name"]: version for version in versions}
    assert len(by_name) == len(versions), "保存版本名称重复，按名称索引会丢失快照"
    return by_name


def chapter_map(markdown: str) -> dict[str, str]:
    chapters: dict[str, str] = {}
    current_title: str | None = None
    current_lines: list[str] = []
    for line in markdown.splitlines():
        heading = re.match(r"^##\s+(.+?)\s*#*\s*$", line)
        if heading:
            if current_title is not None:
                chapters[current_title] = "\n".join(current_lines).strip()
            current_title = heading.group(1).strip()
            current_lines = []
        elif current_title is not None:
            current_lines.append(line)
    if current_title is not None:
        chapters[current_title] = "\n".join(current_lines).strip()
    return chapters


def run_browser(base_url: str, browser_path: str | None, output_dir: Path) -> dict:
    errors: list[str] = []
    bad_responses: list[str] = []
    workspace = str(uuid4())
    evidence: dict = {
        "结果": "失败",
        "报告": TITLE,
        "数据性质": "虚构数据，仅用于本地验证",
        "初始Markdown": INITIAL,
        "较新Markdown": NEWER,
        "预期恢复后Markdown": RESTORED_WITH_DRAFT_MARKER,
        "编辑器草稿标记": DRAFT_MARKER,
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
            assert set(initial_versions) == {"初始版本", "章节初稿", "删除章节并修订"}
            initial_version = initial_versions["章节初稿"]
            newer_version = initial_versions["删除章节并修订"]
            original_snapshots = {
                name: read_json(context, base_url, workspace, f"{report_path}/versions/{version['id']}")
                for name, version in initial_versions.items()
            }
            initial_snapshot = original_snapshots["章节初稿"]
            newer_snapshot = original_snapshots["删除章节并修订"]
            assert initial_snapshot["markdown"] == INITIAL
            assert newer_snapshot["markdown"] == NEWER
            evidence["旧版本快照"] = original_snapshots
            evidence["操作"].extend([
                {
                    "动作": "保存首版",
                    "版本名称": initial_version["name"],
                    "版本ID": initial_version["id"],
                    "正文": initial_snapshot["markdown"],
                },
                {
                    "动作": "保存新版",
                    "版本名称": newer_version["name"],
                    "版本ID": newer_version["id"],
                    "正文": newer_snapshot["markdown"],
                },
            ])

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
            assert changes["第二章：结论"]["status"] == "modified"
            assert changes["第三章：建议"]["status"] == "modified"
            evidence["操作"].append({
                "动作": "比较保存版本",
                "结果": "发现第二章正文被删除但标题保留、第三章已修改",
                "章节状态": {name: section["status"] for name, section in changes.items()},
            })
            results = page.locator("#report-version-results")
            restore_controls = results.get_by_role("button", name=re.compile(r"^恢复此段："))
            expect(restore_controls).to_have_count(2)

            second_chapter = results.locator(".report-version-section").filter(
                has=results.get_by_role("heading", name="第二章：结论")
            )
            second_chapter.get_by_role("button", name=re.compile(r"^恢复此段：")).click()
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
            page.locator("#report-markdown-editor").fill(CANCELLED_DRAFT)
            expect(page.locator("#report-markdown-editor")).to_have_value(CANCELLED_DRAFT)
            before_cancel_report = read_json(context, base_url, workspace, report_path)
            before_cancel_versions = version_map(context, base_url, workspace, report_id)
            assert before_cancel_report["markdown"] == NEWER, "草稿标记意外写入服务端正文"
            assert before_cancel_versions == initial_versions, "草稿标记意外新增保存版本"
            cancel = dialog.get_by_role("button", name=re.compile("取消"))
            assert cancel.get_attribute("id"), "取消按钮缺少稳定 ID"
            cancel.click()
            expect(dialog).not_to_be_visible()
            expect(page.locator("#report-markdown-editor")).to_have_value(CANCELLED_DRAFT)
            cancelled_report = read_json(context, base_url, workspace, report_path)
            cancelled_versions = version_map(context, base_url, workspace, report_id)
            assert cancelled_report["markdown"] == NEWER, "取消恢复操作改变了报告正文"
            assert cancelled_versions == initial_versions, "取消恢复操作改变了保存版本"
            evidence["操作"].append({
                "动作": "取消恢复第二章",
                "选择位置": third_position.inner_text(),
                "结果": "仅存在于编辑器的草稿标记保留，服务端正文及保存版本均未改变",
                "编辑器Markdown": page.locator("#report-markdown-editor").input_value(),
                "取消后Markdown": cancelled_report["markdown"],
                "取消后版本ID": sorted(version["id"] for version in cancelled_versions.values()),
            })

            second_chapter.get_by_role("button", name=re.compile(r"^恢复此段：")).click()
            expect(dialog).to_be_visible()
            position.select_option(selected_position)
            confirm = dialog.get_by_role("button", name=re.compile("确认|恢复章节|应用恢复"))
            assert confirm.get_attribute("id"), "确认按钮缺少稳定 ID"
            confirm.click()
            expect(dialog).not_to_be_visible()
            open_editor(page)
            expect(page.locator("#report-markdown-editor")).to_have_value(RESTORED_WITH_DRAFT_MARKER)
            confirmed_report = read_json(context, base_url, workspace, report_path)
            confirmed_versions = version_map(context, base_url, workspace, report_id)
            assert confirmed_report["markdown"] == NEWER, "确认恢复在显式保存前改变了服务端正文"
            assert confirmed_versions == initial_versions, "确认恢复在显式保存前新增或修改了保存版本"
            evidence["操作"].append({
                "动作": "确认恢复第二章",
                "选择位置": third_position.inner_text(),
                "结果": "章节恢复到第三章之前，草稿尚未保存",
                "确认后Markdown": page.locator("#report-markdown-editor").input_value(),
                "显式保存前服务端Markdown": confirmed_report["markdown"],
                "显式保存前版本ID": sorted(version["id"] for version in confirmed_versions.values()),
            })

            save_markdown(page, report_id, "恢复章节版", RESTORED_WITH_DRAFT_MARKER)
            restored_versions = version_map(context, base_url, workspace, report_id)
            restored_version = restored_versions["恢复章节版"]
            old_version_ids = {version["id"] for version in initial_versions.values()}
            assert restored_version["id"] not in old_version_ids, "恢复保存没有生成新的快照ID"
            assert len(restored_versions) == len(initial_versions) + 1
            assert set(restored_versions) == set(initial_versions) | {"恢复章节版"}
            restored_snapshot = read_json(
                context, base_url, workspace, f"{report_path}/versions/{restored_version['id']}"
            )
            assert restored_snapshot["markdown"] == RESTORED_WITH_DRAFT_MARKER
            assert read_json(context, base_url, workspace, f"{report_path}")["markdown"] == RESTORED_WITH_DRAFT_MARKER
            for name, original in initial_versions.items():
                assert restored_versions[name] == original, f"恢复操作修改了旧版本元数据：{name}"
                snapshot = read_json(context, base_url, workspace, f"{report_path}/versions/{original['id']}")
                assert snapshot == original_snapshots[name], f"恢复操作修改或截断了旧版本快照：{name}"
            evidence["操作"].append({
                "动作": "保存恢复章节版",
                "版本名称": restored_version["name"],
                "版本ID": restored_version["id"],
                "正文": restored_snapshot["markdown"],
                "旧快照ID均保留": sorted(old_version_ids),
                "旧版本仍未改变": True,
            })

            page.reload(wait_until="domcontentloaded")
            expect(page.locator("#history .history-item").filter(has_text=TITLE)).to_be_visible()
            page.locator("#history .history-item").filter(has_text=TITLE).click()
            expect(page.locator("#report-editor")).to_be_visible()
            open_editor(page)
            expect(page.locator("#report-markdown-editor")).to_have_value(RESTORED_WITH_DRAFT_MARKER)
            reopened_markdown = page.locator("#report-markdown-editor").input_value()
            reopened_chapters = chapter_map(reopened_markdown)
            expected_chapters = {
                "第一章：背景": "背景章节保持不变。",
                "第二章：结论": "旧版结论保留原始依据。\n旧版结论的第二条内容。",
                "第三章：建议": "建议章节修订内容。\n新增一条后续行动。\n" + DRAFT_MARKER,
            }
            assert list(reopened_chapters) == list(expected_chapters), "重开后的章节顺序或章节集合错误"
            assert reopened_chapters == expected_chapters, "重开后逐章内容与预期不符"
            evidence["操作"].append({
                "动作": "重开并验收报告",
                "章节顺序": list(reopened_chapters),
                "逐章正文": reopened_chapters,
                "正文": reopened_markdown,
            })
            evidence.update({
                "结果": "通过",
                "恢复后Markdown": reopened_markdown,
                "恢复版本快照": restored_snapshot,
                "旧版本仍未改变": True,
                "重开后章节顺序": list(reopened_chapters),
                "浏览器": browser.version,
                "页面异常": errors,
                "接口错误": bad_responses,
            })
            assert not errors, errors
            assert not bad_responses, bad_responses
            return evidence
        except Exception as error:
            evidence["失败原因"] = f"{type(error).__name__}: {error}"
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
