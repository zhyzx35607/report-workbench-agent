#!/usr/bin/env python3
"""启动真实应用，在浏览器中保存、比较并继续编辑一个报告章节。"""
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
TITLE = "章节版本比较端到端验证"
BEFORE = (
    "# 章节版本比较端到端验证\n\n"
    "## 结论\n总体保持稳定。\n旧方案继续执行。\n待复核的指标保留。\n\n"
    "## 附录\n背景资料仅用于本地验证。\n"
)
AFTER = (
    "# 章节版本比较端到端验证\n\n"
    "## 结论\n总体趋于稳定。\n新版方案正式执行。\n新增完成了关键指标复核。\n\n"
    "## 附录\n背景资料仅用于本地验证。\n"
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


def wait_for_section_option(page, section_name: str) -> None:
    section_select = page.locator("#report-version-section")
    expect(section_select).to_be_enabled()
    expect(section_select.locator("option").filter(has_text=section_name)).to_have_count(1)


def run_browser(base_url: str, browser_path: str | None) -> dict:
    errors: list[str] = []
    bad_responses: list[str] = []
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
                "name": "章节版本比较合成资料.md",
                "mimeType": "text/markdown",
                "buffer": "本资料仅供本地功能验证，不包含真实客户信息。".encode(),
            })
            expect(page.locator("#sources .source-chip")).to_have_count(1)
            with page.expect_response(
                lambda response: response.request.method == "POST" and response.url.endswith("/api/jobs")
            ) as created:
                page.locator("#generate").click()
            assert created.value.status == 202, created.value.text()
            report_id = created.value.json()["id"]
            expect(page.locator("#report-editor")).to_be_visible()

            save_markdown(page, report_id, "章节初稿", BEFORE)
            save_markdown(page, report_id, "章节修订", AFTER)

            def read(path: str) -> dict:
                response = context.request.get(base_url + path, headers={"X-Workspace-Id": workspace})
                assert response.ok, f"读取失败：{path}"
                return response.json()

            report_path = f"/api/jobs/{report_id}"
            saved_report = read(report_path)
            version_list = read(report_path + "/versions")["versions"]
            versions = {version["name"]: version for version in version_list}
            assert {"章节初稿", "章节修订"} <= versions.keys()
            left = versions["章节初稿"]
            right = versions["章节修订"]
            assert left["saved_at"] and right["saved_at"]

            page.locator("#report-version-left").select_option(left["id"])
            page.locator("#report-version-right").select_option(right["id"])
            wait_for_section_option(page, "结论")
            section_select = page.locator("#report-version-section")
            section_value = section_select.locator("option").filter(has_text="结论").get_attribute("value")
            assert section_value, "未生成结论章节选项"
            section_select.select_option(section_value)

            def is_section_compare(response) -> bool:
                parsed = urlsplit(response.url)
                query = parse_qs(parsed.query)
                return (
                    response.request.method == "GET"
                    and parsed.path == f"/api/jobs/{report_id}/versions/compare-section"
                    and query.get("left") == [left["id"]]
                    and query.get("right") == [right["id"]]
                    and query.get("section") == ["结论"]
                    and query.get("occurrence", ["1"]) == ["1"]
                )

            with page.expect_response(lambda response: is_section_compare(response) and response.ok) as compared:
                page.locator("#report-version-compare-section-button").click()
            result = compared.value.json()
            assert result["left"]["name"] == "章节初稿"
            assert result["right"]["name"] == "章节修订"
            assert result["left"]["saved_at"] == left["saved_at"]
            assert result["right"]["saved_at"] == right["saved_at"]
            assert len(result["sections"]) == 1, "比较结果包含目标章节以外的内容"
            section = result["sections"][0]
            assert section["title"] == "结论"
            assert section["status"] == "modified"
            segments = [segment for change in section["changes"] for segment in change.get("segments", [])]
            removed = "".join(segment["text"] for segment in segments if segment["kind"] == "removed")
            added = "".join(segment["text"] for segment in segments if segment["kind"] == "added")
            for expected in ("保持", "旧", "继续", "待复核的指标保留"):
                assert expected in removed, f"对比结果缺少删除内容：{expected}"
            for expected in ("趋于", "新版方案正式执行", "新增完成了关键指标复核"):
                assert expected in added, f"对比结果缺少新增内容：{expected}"

            results = page.locator("#report-version-results")
            expect(results.locator(".report-version-section h4")).to_have_text(["结论"])
            expect(results.locator(".report-version-badge")).to_have_text("修改")
            pair_label = results.locator(".report-version-pair-label")
            expect(pair_label).to_contain_text("章节初稿")
            expect(pair_label).to_contain_text("章节修订")
            expect(pair_label).to_contain_text("（")
            removed_dom_text = "".join(results.locator(".is-removed").all_text_contents())
            assert "旧" in removed_dom_text and "继续" in removed_dom_text, removed_dom_text
            expect(results.locator(".is-added")).to_contain_text("新增完成了关键指标复核")

            current_report = read(report_path)
            current_versions = read(report_path + "/versions")["versions"]
            assert current_report == saved_report, "章节比较修改了报告内容"
            assert current_versions == version_list, "章节比较新增或修改了保存版本"

            page.locator("#report-version-edit-newer").click()
            open_editor(page)
            expect(page.locator("#report-markdown-editor")).to_have_value(AFTER)
            continued = AFTER.replace("新增完成了关键指标复核", "新增完成了核心指标复核")
            page.locator("#report-markdown-editor").fill(continued)
            page.locator("#report-version-name").fill("继续编辑")
            with page.expect_response(
                lambda response: response.request.method == "PATCH"
                and response.url.endswith(f"/api/jobs/{report_id}")
            ) as continued_save:
                page.locator("#save-report-edits").click()
            assert continued_save.value.ok, f"保存继续编辑的版本失败：{continued_save.value.text()}"
            expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")
            continued_versions = read(report_path + "/versions")["versions"]
            continued_version = next(version for version in continued_versions if version["name"] == "继续编辑")
            snapshot = read(report_path + f"/versions/{continued_version['id']}")
            assert snapshot["markdown"] == continued
            assert snapshot["saved_at"] == continued_version["saved_at"]
            assert not errors, errors
            assert not bad_responses, bad_responses
            return {
                "结果": "通过",
                "浏览器": browser.version,
                "报告": TITLE,
                "章节": section["title"],
                "版本": [
                    {"名称": version["name"], "保存时间": version["saved_at"]}
                    for version in (left, right, continued_version)
                ],
                "改动核验": {
                    "修改": "总体保持稳定 → 总体趋于稳定",
                    "删除": ["旧方案继续执行", "待复核的指标保留"],
                    "新增": ["新版方案正式执行", "新增完成了关键指标复核"],
                    "仅显示目标章节": len(result["sections"]) == 1,
                },
                "继续编辑": "从较新保存版本打开正文、修改并保存为新版本",
                "页面异常数": len(errors),
                "接口错误数": len(bad_responses),
            }
        except Exception:
            page.screenshot(path=str(ROOT / "scripts" / ".tmp" / "section-version-compare-failure.png"), full_page=True)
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
    with tempfile.TemporaryDirectory(prefix="section-version-compare-", dir=temporary_root) as data_dir:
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
            deadline = time.monotonic() + 30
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
