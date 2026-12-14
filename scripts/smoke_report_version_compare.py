#!/usr/bin/env python3
"""在真实浏览器中编辑、保存、比较同一报告，并离线打开下载的改动清单。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
import zlib

import httpx
from playwright.sync_api import expect, sync_playwright
from report_workbench_agent.chart_blocks import inspect_report_tables


ROOT = Path(__file__).resolve().parents[1]
TITLE = "合成销售复盘验证"
DRAFT = "未保存草稿：仅用于验证比较不会覆盖编辑内容。"


def png(color: tuple[int, int, int]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    pixels = (b"\0" + bytes(color) * 120) * 72
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 120, 72, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


def markdown(sentence: str, count: int, image: str, *, legacy_section: bool = False,
             added_section: bool = False) -> str:
    content = (f"# 销售复盘\n\n## 结论\n{sentence}\n\n## 明细\n"
               f"| 项目 | 数量 |\n| --- | ---: |\n| 订单 | {count} |\n\n"
               f"## 图片\n{image}\n")
    if legacy_section:
        content += "\n## 旧版范围\n仅初稿保留的范围说明\n\n| 范围 | 说明 |\n| --- | --- |\n| 销售区域 | 旧版范围 |\n"
    content += "\n## 附录\n保留内容\n"
    if added_section:
        content += f"\n## 新增风险\n新版新增的风险提示\n\n{image}\n"
    return content


def digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def without_table_markers(markdown_text: str) -> str:
    return re.sub(r"(?m)^<!-- report-table:[^\n]+\n", "", markdown_text)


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


def save_version(page, report_id: str, name: str, sentence: str, count: int, color: tuple,
                 *, legacy_section: bool = False, added_section: bool = False) -> str:
    open_editor(page)
    with page.expect_response(lambda response: response.request.method == "POST"
                              and response.url.endswith(f"/api/jobs/{report_id}/resources")) as upload:
        page.locator("#report-image-file").set_input_files({
            "name": f"{name}合成色块.png", "mimeType": "image/png", "buffer": png(color),
        })
    assert upload.value.ok, "图片上传失败"
    image = upload.value.json()["markdown"]
    expect(page.locator("#report-editor-status")).to_have_text("图片已插入，保存报告后生效。")
    content = markdown(sentence, count, image, legacy_section=legacy_section, added_section=added_section)
    page.locator("#report-markdown-editor").fill(content)
    page.locator("#report-version-name").fill(name)
    with page.expect_response(lambda response: response.request.method == "PATCH"
                              and response.url.endswith(f"/api/jobs/{report_id}")) as saved:
        page.locator("#save-report-edits").click()
    assert saved.value.ok, f"保存{name}失败"
    expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")
    expect(page.locator("#save-report-edits")).to_be_enabled()
    assert saved.value.json()["markdown"] == content
    return content


def check_images(page, selector: str, expected_colors: list[list[int]]) -> None:
    images = page.locator(selector)
    expect(images).to_have_count(len(expected_colors))
    for index in range(images.count()):
        images.nth(index).scroll_into_view_if_needed()
    page.wait_for_function("selector => [...document.querySelectorAll(selector)].every("
                           "image => image.complete && image.naturalWidth === 120 && image.naturalHeight === 72)",
                           arg=selector)
    colors = images.evaluate_all("""images => images.map(image => {
        const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
        const context = canvas.getContext('2d'); context.drawImage(image, 0, 0);
        return [...context.getImageData(0, 0, 1, 1).data];
    })""")
    assert colors == expected_colors, colors


def run_browser(base_url: str, browser_path: str | None, output: Path, restart_server) -> dict:
    errors, bad_responses, mutations = [], [], []
    workspace = str(uuid4())
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=browser_path)
        context = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1000})
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("response", lambda response: bad_responses.append(f"{response.status} {response.url}")
                if "/api/" in response.url and response.status >= 400 else None)
        page.on("request", lambda request: mutations.append(f"{request.method} {request.url}")
                if "/api/" in request.url and request.method not in {"GET", "HEAD", "OPTIONS"} else None)
        try:
            with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok):
                page.goto(base_url, wait_until="domcontentloaded")
            expect(page.locator("#generate")).to_be_visible()
            page.locator("#title").fill(TITLE)
            page.locator("#mode").select_option("rules")
            page.locator("#template").select_option("overview")
            page.locator("#files").set_input_files({
                "name": "合成销售资料.md", "mimeType": "text/markdown",
                "buffer": "# 合成销售资料\n\n市场有所扩大，订单数量为 10。此资料仅用于本地验证。".encode(),
            })
            expect(page.locator("#sources .source-chip")).to_have_count(1)
            with page.expect_response(lambda response: response.request.method == "POST"
                                      and response.url.endswith("/api/jobs")) as created:
                page.locator("#generate").click()
            assert created.value.status == 202
            report_id = created.value.json()["id"]
            expect(page.locator("#report-editor")).to_be_visible()

            save_version(page, report_id, "初稿", "市场有所扩大", 10, (255, 0, 0), legacy_section=True)
            save_version(
                page, report_id, "定稿", "市场持续扩大", 12, (0, 0, 255), added_section=True,
            )
            expect(page.locator("#report-tables-status")).to_have_text(
                "共找到 1 张表格，可查看已勾选表格的表头和内容预览。"
            )

            def read(path: str) -> dict:
                response = httpx.get(
                    base_url + path,
                    headers={"X-Workspace-Id": workspace},
                    timeout=10,
                )
                assert response.is_success, f"读取失败：{path}"
                return response.json()

            report_path = f"/api/jobs/{report_id}"
            before_restart = {"报告": read(report_path), "版本列表": read(report_path + "/versions")}
            versions = {version["name"]: version for version in before_restart["版本列表"]["versions"]}
            assert {"初稿", "定稿"} <= versions.keys()
            assert len(versions) == 3, "报告初始快照及两次命名保存应共生成三个版本"

            restart_server()
            after_restart = {"报告": read(report_path), "版本列表": read(report_path + "/versions")}
            assert after_restart == before_restart, "重启后报告正文或保存版本列表发生变化"
            versions = {version["name"]: version for version in after_restart["版本列表"]["versions"]}

            comparison_response = httpx.get(
                base_url + f"/api/jobs/{report_id}/compare",
                params={
                    "left": versions["初稿"]["id"],
                    "right": versions["定稿"]["id"],
                    "changes_only": "true",
                },
                headers={"X-Workspace-Id": workspace},
                timeout=10,
            )
            assert comparison_response.is_success, (
                f"重启后版本比较失败：{comparison_response.status_code} {comparison_response.text}"
            )
            api_sections = {section["title"]: section for section in comparison_response.json()["sections"]}
            expected_statuses = {
                "结论": "modified",
                "明细": "modified",
                "图片": "modified",
                "旧版范围": "removed",
                "新增风险": "added",
            }
            assert {title: section["status"] for title, section in api_sections.items()} == expected_statuses
            assert "市场有所扩大" in api_sections["结论"]["before_markdown"]
            assert "市场持续扩大" in api_sections["结论"]["after_markdown"]
            newer_version = read(report_path + f"/versions/{versions['定稿']['id']}")
            assert newer_version["name"] == "定稿"

            with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok):
                page.goto(base_url, wait_until="domcontentloaded")
            expect(page.locator("#generate")).to_be_visible()
            history_item = page.locator("#history .history-item").filter(has_text=TITLE)
            expect(history_item).to_have_count(1)
            with page.expect_response(
                lambda response: response.request.method == "GET"
                and urlsplit(response.url).path == report_path
            ) as reopened, page.expect_response(
                lambda response: response.request.method == "GET"
                and urlsplit(response.url).path == report_path + "/versions"
            ) as reopened_versions:
                history_item.click()
            assert reopened.value.ok, f"重启后从历史打开报告失败：{reopened.value.status}"
            assert reopened_versions.value.ok, (
                f"重启后读取保存版本失败：{reopened_versions.value.status}"
            )
            expect(page.locator("#report-editor")).to_be_visible()
            current_markdown = page.locator("#report-markdown-editor").input_value()
            page.locator("#report-version-left").select_option(versions["初稿"]["id"])
            page.locator("#report-version-right").select_option(versions["定稿"]["id"])
            assert page.locator("#report-version-left").input_value() == versions["初稿"]["id"]
            assert page.locator("#report-version-right").input_value() == versions["定稿"]["id"]
            open_editor(page)
            draft = current_markdown + "\n" + DRAFT
            with page.expect_response(
                lambda response: response.request.method == "POST"
                and urlsplit(response.url).path == f"/api/jobs/{report_id}/chart-tables"
            ) as draft_tables:
                page.locator("#report-markdown-editor").fill(draft)
            assert draft_tables.value.ok, f"编辑草稿后刷新表格目录失败：{draft_tables.value.status}"
            editor_markdown_before_compare = page.locator("#report-markdown-editor").input_value()
            assert editor_markdown_before_compare == draft, "保存后编辑器正文与未保存草稿基线不符"
            page.locator("#report-editor > summary").click()
            assert not page.locator("#report-editor").evaluate("element => element.open"), "比较前编辑区应处于收起状态"
            mutation_count = len(mutations)

            results = page.locator("#report-version-results")

            def compare_response(response, changes_only: bool) -> bool:
                parsed = urlsplit(response.url)
                query = parse_qs(parsed.query)
                return (response.request.method == "GET" and parsed.path == f"/api/jobs/{report_id}/compare"
                        and query.get("left") == [versions["初稿"]["id"]]
                        and query.get("right") == [versions["定稿"]["id"]]
                        and query.get("changes_only") == [str(changes_only).lower()])

            with page.expect_response(
                lambda response: response.request.method == "GET"
                and urlsplit(response.url).path == f"/api/jobs/{report_id}/compare"
            ) as compared:
                page.locator("#report-version-compare-button").click()
            assert compare_response(compared.value, True), (
                f"版本比较参数错误：{compared.value.url}；预期 left={versions['初稿']['id']} "
                f"right={versions['定稿']['id']}"
            )
            assert compared.value.ok, f"版本比较接口失败：{compared.value.status} {compared.value.text()}"
            expect(results.locator(".report-version-section h4")).to_have_text(
                ["结论", "明细", "图片", "旧版范围", "新增风险"]
            )
            expect(results.locator(".report-version-pair-label")).to_contain_text("初稿")
            expect(results.locator(".report-version-pair-label")).to_contain_text("定稿")
            conclusion = results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="结论", exact=True)
            )
            expect(conclusion.locator(".report-version-badge")).to_have_text("修改")
            expect(conclusion.locator(".is-before-changed pre")).to_have_text("市场有所扩大")
            expect(conclusion.locator(".is-after-changed pre")).to_have_text("市场持续扩大")
            expect(conclusion.locator(".report-version-text-pair .is-removed")).to_have_text("有所")
            expect(conclusion.locator(".report-version-text-pair .is-added")).to_have_text("持续")
            assert page.locator("#report-markdown-editor").input_value() == editor_markdown_before_compare, (
                "比较后编辑器正文发生变化"
            )
            detail_section = results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="明细", exact=True)
            )
            expect(detail_section.locator(".report-version-table-pair td.is-before-changed")).to_have_text("10")
            expect(detail_section.locator(".report-version-table-pair td.is-after-changed")).to_have_text("12")
            removed_section = results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="旧版范围", exact=True)
            )
            expect(removed_section.locator(".report-version-badge")).to_have_text("删除")
            expect(removed_section.locator(".report-version-text-pair pre")).to_have_text(
                ["仅初稿保留的范围说明", "（空）"]
            )
            expect(removed_section.locator(".report-version-table-pair table")).to_have_count(1)
            expect(removed_section.locator(".report-version-table-pair .report-version-empty-side")).to_have_text("（空）")
            expect(removed_section.locator(".report-version-table-pair table td")).to_have_text(
                ["销售区域", "旧版范围"]
            )
            added_section = results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="新增风险", exact=True)
            )
            expect(added_section.locator(".report-version-badge")).to_have_text("新增")
            expect(added_section.locator(".report-version-text-pair pre")).to_have_text(
                ["（空）", "新版新增的风险提示"]
            )
            expect(added_section.locator(".report-version-image-pair img")).to_have_count(1)
            expect(added_section.locator(".report-version-image-pair figure p")).to_have_text("（无图片）")
            image_colors = [[255, 0, 0, 255], [0, 0, 255, 255], [0, 0, 255, 255]]
            check_images(page, ".report-version-image-pair img", image_colors)
            with page.expect_response(lambda response: compare_response(response, False)) as all_sections:
                page.locator("#report-version-changes-only").uncheck()
            assert all_sections.value.ok, f"完整章节比较接口失败：{all_sections.value.status} {all_sections.value.text()}"
            expect(results.locator(".report-version-section h4")).to_have_text(
                ["销售复盘", "结论", "明细", "图片", "旧版范围", "附录", "新增风险"]
            )
            expect(results.locator(".report-version-section").filter(
                has=page.get_by_role("heading", name="附录", exact=True)
            ).locator(".report-version-badge")).to_have_text("未变化")
            results.screenshot(path=str(output / "全部章节.png"))

            with page.expect_response(lambda response: compare_response(response, True)) as changed_sections:
                page.locator("#report-version-changes-only").check()
            assert changed_sections.value.ok, (
                f"变化章节比较接口失败：{changed_sections.value.status} {changed_sections.value.text()}"
            )
            expect(results.locator(".report-version-section h4")).to_have_text(
                ["结论", "明细", "图片", "旧版范围", "新增风险"]
            )
            check_images(page, ".report-version-image-pair img", image_colors)
            results.screenshot(path=str(output / "只看变化.png"))
            with page.expect_download() as downloaded:
                page.locator("#report-version-export").click()
            export_path = output / "报告改动清单.html"
            downloaded.value.save_as(export_path)
            assert downloaded.value.failure() is None
            with page.expect_download() as markdown_downloaded:
                page.locator("#report-version-export-md").click()
            markdown_filename = f"报告改动摘要-{report_id[:8]}.md"
            assert markdown_downloaded.value.suggested_filename == markdown_filename
            markdown_export_path = output / markdown_filename
            markdown_downloaded.value.save_as(markdown_export_path)
            assert markdown_downloaded.value.failure() is None
            markdown_summary = markdown_export_path.read_bytes().decode("utf-8")
            assert "较早版本：`初稿`" in markdown_summary
            assert "较新版本：`定稿`" in markdown_summary
            assert "删除文字：" in markdown_summary and "有所" in markdown_summary
            assert "新增文字：" in markdown_summary and "持续" in markdown_summary
            assert "旧值：`10`" in markdown_summary and "新值：`12`" in markdown_summary
            assert "附录" not in markdown_summary
            editor_markdown = page.locator("#report-markdown-editor").input_value()
            assert editor_markdown == editor_markdown_before_compare, (
                "比较及下载后编辑器正文发生变化"
            )
            editor_tables = inspect_report_tables(editor_markdown)
            assert len(editor_tables) == 1, f"编辑器表格数量变化：{editor_tables}"
            assert editor_tables[0]["columns"] == ["项目", "数量"]
            assert editor_tables[0]["preview"] == [{"项目": "订单", "数量": "12"}]
            table_id = editor_tables[0]["id"]
            if "<!-- report-table:" in editor_markdown:
                assert not table_id.startswith("table-"), "表格关联标记未关联到实际表格"
                assert f"<!-- report-table:{table_id} -->" in editor_markdown
            assert len(mutations) == mutation_count, (
                f"比较、筛选或下载触发了写请求：{mutations[mutation_count:]}"
            )

            page.locator("#report-version-editor").click()
            page.wait_for_function(
                "selector => { const {top} = document.querySelector(selector).getBoundingClientRect(); "
                "return top >= 0 && top < window.innerHeight; }",
                arg="#report-editor",
            )
            assert page.locator("#report-editor").evaluate("element => element.open"), "返回编辑器未展开编辑区"
            assert page.locator("#report-markdown-editor").evaluate(
                "element => element === document.activeElement"), "返回编辑器未聚焦正文编辑框"
            expect(page.locator("#report-markdown-editor")).to_have_value(editor_markdown_before_compare)

            dialogs = []

            def accept_draft_replacement(dialog) -> None:
                dialogs.append(dialog.message)
                dialog.accept()

            page.once("dialog", accept_draft_replacement)
            page.locator("#report-version-edit-newer").click()
            expect(page.locator("#report-version-status")).to_contain_text("已将“定稿”")
            assert dialogs == ["加载保存版本会替换当前未保存的报告内容。是否继续？"]
            page.wait_for_function(
                "selector => { const {top} = document.querySelector(selector).getBoundingClientRect(); "
                "return top >= 0 && top < window.innerHeight; }",
                arg="#report-editor",
            )
            assert page.locator("#report-editor").evaluate("element => element.open"), "载入较新版本未展开编辑区"
            assert page.locator("#report-markdown-editor").evaluate(
                "element => element === document.activeElement"), "载入较新版本未定位到正文编辑框"
            loaded_markdown = page.locator("#report-markdown-editor").input_value()
            assert without_table_markers(loaded_markdown) == without_table_markers(newer_version["markdown"]), (
                "载入较新版本后的正文与保存版本不符"
            )
            after = {"报告": read(report_path), "版本列表": read(report_path + "/versions")}
            assert after == before_restart, "载入版本改变了已保存报告或版本列表"

            page.locator("#history .history-item").filter(has_text=TITLE).click()
            open_editor(page)
            reopened_markdown = page.locator("#report-markdown-editor").input_value()
            assert without_table_markers(reopened_markdown) == without_table_markers(current_markdown), (
                "重开报告后的正文与已保存内容不符"
            )
            assert DRAFT not in read(report_path)["markdown"]

            offline = browser.new_context(offline=True, viewport={"width": 1200, "height": 1000})
            exported = offline.new_page()
            exported.on("pageerror", lambda error: errors.append(str(error)))
            network_requests = []
            exported.on("request", lambda request: network_requests.append(request.url)
                        if request.url.startswith(("http:", "https:")) else None)
            exported.goto(export_path.as_uri(), wait_until="load")
            expect(exported.locator("h1")).to_have_text("初稿 与 定稿 的报告改动清单")
            expect(exported.locator("section h2")).to_have_text(["结论", "明细", "图片", "旧版范围", "新增风险"])
            for name in ("初稿", "定稿"):
                expect(exported.locator("main")).to_contain_text(versions[name]["saved_at"])
            expect(exported.locator("section").nth(0).locator("del")).to_have_text("有所")
            expect(exported.locator("section").nth(0).locator("ins")).to_have_text("持续")
            detail_export = exported.locator("section").filter(
                has=exported.get_by_role("heading", name="明细", exact=True)
            )
            expect(detail_export.locator(".changed-cell")).to_have_text(["10", "12"])
            check_images(exported, "img", image_colors)
            assert exported.locator("img").evaluate_all("images => images.every(image => image.src.startsWith('data:image/png;base64,'))")
            assert not network_requests, network_requests
            exported.locator("main").screenshot(path=str(output / "离线清单.png"))
            assert not errors, errors
            assert not bad_responses, bad_responses
            return {
                "结果": "通过", "浏览器": browser.version,
                "操作": "页面上传资料、规则生成同一报告、编辑并保存初稿和定稿两个版本、重启应用、选择版本、比较、往返切换只看变化、下载 HTML 与 Markdown、跳回编辑器、离线浏览、重开当前报告",
                "版本": [{"名称": name, "保存时间": versions[name]["saved_at"]} for name in ("初稿", "定稿")],
                "核对": {"文字": "有所 → 持续", "表格": "订单 10 → 12，前后单元格均高亮",
                         "图片": "120×72 红色 → 蓝色，新增风险章节含蓝色图片，页面与离线清单像素一致",
                         "章节": "初稿中的旧版范围及表格已删除；定稿新增风险文字和图片，均显示并排内容",
                         "筛选": "全部 7 节；只看变化 5 节，附录未变化且被隐藏",
                         "草稿": "比较及下载后仍保留；重开后恢复已保存正文，草稿未落库"},
                "编辑器往返": {"返回编辑器": "编辑区已展开、正文已聚焦，未保存正文逐字保留",
                               "载入较新版本": "独立确认替换提示后载入定稿，编辑区已展开且正文已聚焦"},
                "只读证明": {"重启后比较前完整报告及版本列表摘要": digest(before_restart), "比较后完整报告及版本列表摘要": digest(after),
                             "内容及版本列表完全相等": before_restart == after, "比较筛选下载写请求数": len(mutations) - mutation_count},
                "离线清单": {"文件": export_path.name, "断网浏览": True, "外部网络请求数": len(network_requests),
                             "摘要": hashlib.sha256(export_path.read_bytes()).hexdigest()},
                "Markdown摘要": {"文件": markdown_export_path.name, "UTF-8": True,
                                 "改动核验": "初稿 → 定稿；有所 → 持续；10 → 12；未包含未变化的附录",
                                 "摘要": hashlib.sha256(markdown_export_path.read_bytes()).hexdigest()},
                "页面异常数": len(errors), "接口错误数": len(bad_responses),
            }
        except Exception:
            try:
                page.screenshot(path=str(output / "失败页面.png"), full_page=True, timeout=5_000)
            except Exception as screenshot_error:
                print(f"失败页面截图不可用：{screenshot_error}", file=sys.stderr)
            raise
        finally:
            browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    temporary_root = Path(tempfile.gettempdir()).resolve()
    parser.add_argument("--output", type=Path, default=temporary_root / "report-version-compare")
    parser.add_argument("--browser", help="可选的 Chromium 可执行文件路径；默认使用 Playwright 安装的浏览器")
    args = parser.parse_args()
    output = args.output.resolve()
    try:
        output.relative_to(temporary_root)
    except ValueError:
        parser.error(f"--output 必须位于临时目录 {temporary_root} 下")
    output.mkdir(parents=True, exist_ok=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="report-version-compare-") as temporary:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("REPORT_MODEL_")}
        environment["REPORT_DATA_DIR"] = temporary
        with (output / "应用日志.txt").open("w", encoding="utf-8") as log:
            command = [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host", "127.0.0.1",
                       "--port", str(port), "--log-level", "warning"]

            def wait_for_server(process: subprocess.Popen) -> None:
                deadline = time.monotonic() + 30
                while True:
                    if process.poll() is not None:
                        raise RuntimeError(f"应用启动失败，参见 {output / '应用日志.txt'}")
                    try:
                        if httpx.get(base_url + "/api/config", timeout=1).is_success:
                            return
                    except httpx.HTTPError:
                        pass
                    if time.monotonic() >= deadline:
                        raise RuntimeError("等待应用启动超时")
                    time.sleep(0.2)

            def start_server() -> subprocess.Popen:
                return subprocess.Popen(command, cwd=ROOT, env=environment,
                                        stdout=log, stderr=subprocess.STDOUT)

            process = start_server()

            def restart_server() -> None:
                nonlocal process
                stop_server(process)
                process = start_server()
                wait_for_server(process)

            try:
                wait_for_server(process)
                result = run_browser(base_url, args.browser, output, restart_server)
            finally:
                stop_server(process)
    (output / "验证结果.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
