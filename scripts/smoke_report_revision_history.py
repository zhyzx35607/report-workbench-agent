#!/usr/bin/env python3
"""通过 HTTP 与真实浏览器验证修订历史；需 slide-smoke 依赖及已缓存的 Chromium。"""
from __future__ import annotations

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


ROOT = Path(__file__).resolve().parents[1]
SOURCE = {
    "name": "修订历史验证材料",
    "kind": "md",
    "content": "这是用于报告修订历史实跑验证的合成材料。",
}


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def start_server(data_dir: Path, port: int) -> subprocess.Popen:
    environment = os.environ.copy()
    environment["REPORT_DATA_DIR"] = str(data_dir)
    return subprocess.Popen(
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


def wait_for_server(process: subprocess.Popen, base_url: str) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _, stderr = process.communicate()
            raise RuntimeError(f"本地报告应用启动失败：{stderr.strip() or '未输出错误信息'}")
        try:
            response = httpx.get(base_url, timeout=1)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise RuntimeError("等待本地报告应用启动超时")


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def wait_for_report(client: httpx.Client, report_id: str) -> dict:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{report_id}")
        response.raise_for_status()
        report = response.json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            if report["status"] != "completed":
                raise RuntimeError(
                    f"规则报告生成失败：{report.get('error') or report['status']}"
                )
            return report
        time.sleep(0.2)
    raise RuntimeError("等待规则报告生成超时")


def report_fields(report: dict) -> dict:
    return {
        key: report[key]
        for key in ("title", "markdown", "chart_blocks", "section_checklists")
    }


def run_browser_smoke(base_url: str, client: httpx.Client, workspace: str, output: Path) -> None:
    browser_root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "~/.cache/ms-playwright")).expanduser()
    cached = sorted(browser_root.glob("chromium-*/chrome-linux64/chrome"), reverse=True)
    cached += sorted(browser_root.glob("chromium-*/chrome-linux/chrome"), reverse=True)
    assert cached, f"未找到已缓存的 Chromium：{browser_root}；此脚本不会下载浏览器。"
    errors = {"console_error": [], "pageerror": [], "http_5xx": []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(cached[0]))
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        # The main page and report previews share this browser context, while
        # previews intentionally run in sandboxed iframes without an origin.
        # Restrict the workspace bootstrap to the top-level app document so
        # those frames do not raise a localStorage SecurityError.
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("console", lambda message: errors["console_error"].append(message.text)
                if message.type == "error" else None)
        page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
        context.on("response", lambda response: errors["http_5xx"].append(
            f"{response.status} {response.url}") if response.status >= 500 else None)
        try:
            page.goto(base_url, wait_until="networkidle")
            page.locator("#title").fill("浏览器报告修订历史验证")
            page.locator("#mode").select_option("rules")
            page.locator("#template").select_option("study")
            page.locator("#files").set_input_files({
                "name": "修订历史合成资料.md", "mimeType": "text/markdown",
                "buffer": SOURCE["content"].encode(),
            })
            expect(page.locator("#sources .source-chip")).to_have_count(1)
            with page.expect_response(lambda response: response.request.method == "POST"
                                      and response.url.endswith("/api/jobs")) as created:
                page.locator("#generate").click()
            assert created.value.status == 202, created.value.text()
            report_id = created.value.json()["id"]
            original = wait_for_report(client, report_id)
            expect(page.locator("#report-editor")).to_be_visible()
            if not page.locator("#report-editor").evaluate("element => element.open"):
                page.locator("#report-editor > summary").click()
            initial_editor_markdown = page.locator("#report-markdown-editor").input_value()
            assert "修订历史合成资料.md" in initial_editor_markdown
            edited_markdown = "# 浏览器修订报告\n\n## 验证结论\n旧版恢复后仍应保留本次浏览器修订。\n"
            page.locator("#report-markdown-editor").fill(edited_markdown)
            page.locator("#report-version-name").fill("浏览器命名修订")
            with page.expect_response(lambda response: response.request.method == "PATCH"
                                      and response.url.endswith(f"/api/jobs/{report_id}")) as saved:
                page.locator("#save-report-edits").click()
            assert saved.value.ok, saved.value.text()
            edited = saved.value.json()
            expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")
            expect(page.locator("#save-report-edits")).to_be_enabled()
            versions_response = client.get(f"/api/jobs/{report_id}/versions")
            versions_response.raise_for_status()
            versions = {version["name"]: version for version in versions_response.json()["versions"]}
            items = page.locator("#report-version-history-list .report-version-history-item")
            expect(items).to_have_count(2)
            expect(items.first.locator("strong")).to_have_text("浏览器命名修订")
            for name in ("浏览器命名修订", "初始版本"):
                item = items.filter(has=page.locator("strong", has_text=name))
                expect(item).to_have_count(1)
                saved_at = page.evaluate(
                    "value => new Date(value).toLocaleString('zh-CN')", versions[name]["saved_at"]
                )
                expect(item.locator("span")).to_contain_text(saved_at)
                item.click()
                expect(item).to_have_attribute("aria-pressed", "true")
                content = edited_markdown if name == "浏览器命名修订" else original["markdown"]
                expect(page.locator("#report-version-history-preview")).to_have_text(content)
                assert page.locator("#report-version-history-preview").text_content() == content
            page.once("dialog", lambda dialog: dialog.accept())
            initial_id = versions["初始版本"]["id"]
            with page.expect_response(lambda response: response.request.method == "POST"
                                      and response.url.endswith(f"/versions/{initial_id}/restore")) as restored:
                page.locator("#report-version-history-restore").click()
            assert restored.value.ok, restored.value.text()
            assert report_fields(restored.value.json()) == report_fields(original)
            expect(page.locator("#report-editor-status")).to_have_text("已恢复到“初始版本”。")
            expect(page.locator("#report-markdown-editor")).to_have_value(initial_editor_markdown)
            expect(items).to_have_count(4)
            expect(page.locator("#report-version-history-restore")).to_be_enabled()
            history_response = client.get(f"/api/jobs/{report_id}/versions")
            history_response.raise_for_status()
            history = {version["name"]: version for version in history_response.json()["versions"]}
            assert {"初始版本", "浏览器命名修订", "恢复前快照", "恢复：初始版本"} == history.keys()
            for name in ("初始版本", "浏览器命名修订"):
                assert history[name]["id"] == versions[name]["id"]
            for name in ("浏览器命名修订", "恢复前快照"):
                snapshot = client.get(f"/api/jobs/{report_id}/versions/{history[name]['id']}")
                snapshot.raise_for_status()
                assert report_fields(snapshot.json()) == report_fields(edited)
                item = items.filter(has=page.locator("strong", has_text=name))
                item.click()
                expect(page.locator("#report-version-history-preview")).to_have_text(edited_markdown)
            current = client.get(f"/api/jobs/{report_id}")
            current.raise_for_status()
            assert report_fields(current.json()) == report_fields(original)
            page.wait_for_load_state("networkidle")
        finally:
            context.close()
            browser.close()
            (output / "browser-errors.json").write_text(
                json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    assert not any(errors.values()), json.dumps(errors, ensure_ascii=False)


def main() -> None:
    workspace = str(uuid4())
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="report-revision-history-smoke-") as temporary:
        data_dir = Path(temporary) / "data"
        server = start_server(data_dir, port)
        try:
            wait_for_server(server, base_url)
            with httpx.Client(
                base_url=base_url,
                headers={"X-Workspace-Id": workspace},
                timeout=httpx.Timeout(30, connect=5),
            ) as client:
                created = client.post(
                    "/api/jobs",
                    json={
                        "title": "报告修订历史实跑验证",
                        "mode": "rules",
                        "template": "study",
                        "sources": [SOURCE],
                    },
                )
                assert created.status_code == 202, created.text
                report_id = created.json()["id"]
                original = wait_for_report(client, report_id)

                initial_versions_response = client.get(f"/api/jobs/{report_id}/versions")
                initial_versions_response.raise_for_status()
                initial_versions = initial_versions_response.json()["versions"]
                initial_version = next(
                    version for version in initial_versions if version["name"] == "初始版本"
                )
                original_snapshot_response = client.get(
                    f"/api/jobs/{report_id}/versions/{initial_version['id']}"
                )
                original_snapshot_response.raise_for_status()
                original_snapshot = original_snapshot_response.json()
                assert report_fields(original_snapshot) == report_fields(original)

                edited_title = "报告修订历史实跑验证（已修订）"
                edited_markdown = "# 修订后的报告\n\n## 验证结论\n命名版本应保留并可恢复。\n"
                edited = client.patch(
                    f"/api/jobs/{report_id}",
                    json={
                        "title": edited_title,
                        "markdown": edited_markdown,
                        "chart_blocks": [
                            {
                                "chart_type": "bar",
                                "title": "修订历史趋势图",
                                "category_column": "阶段",
                                "value_column": "数量",
                                "aggregation": "sum",
                                "rows": [{"category": "修订", "value": "1", "count": 1}],
                            }
                        ],
                        "section_checklists": [
                            {
                                "section": "验证结论",
                                "items": [{"text": "命名版本已保存", "completed": True}],
                            }
                        ],
                        "version_name": "smoke 命名修订",
                    },
                )
                assert edited.status_code == 200, edited.text
                edited_report = edited.json()

                versions_response = client.get(f"/api/jobs/{report_id}/versions")
                versions_response.raise_for_status()
                versions = versions_response.json()["versions"]
                versions_by_name = {version["name"]: version for version in versions}
                assert "初始版本" in versions_by_name
                assert "smoke 命名修订" in versions_by_name

                revision_snapshot_response = client.get(
                    f"/api/jobs/{report_id}/versions/"
                    f"{versions_by_name['smoke 命名修订']['id']}"
                )
                revision_snapshot_response.raise_for_status()
                revision_snapshot = revision_snapshot_response.json()
                assert report_fields(revision_snapshot) == report_fields(edited_report)

                restored_response = client.post(
                    f"/api/jobs/{report_id}/versions/{initial_version['id']}/restore"
                )
                assert restored_response.status_code == 200, restored_response.text
                restored = restored_response.json()
                assert report_fields(restored) == report_fields(original_snapshot)

                current_response = client.get(f"/api/jobs/{report_id}")
                current_response.raise_for_status()
                assert report_fields(current_response.json()) == report_fields(original_snapshot)

                history_response = client.get(f"/api/jobs/{report_id}/versions")
                history_response.raise_for_status()
                history = history_response.json()["versions"]
                history_by_name = {version["name"]: version for version in history}
                assert {"初始版本", "smoke 命名修订", "恢复前快照", "恢复：初始版本"} <= set(
                    history_by_name
                )
                assert initial_version["id"] in {version["id"] for version in history}
                assert versions_by_name["smoke 命名修订"]["id"] in {
                    version["id"] for version in history
                }
                retained_revision_response = client.get(
                    f"/api/jobs/{report_id}/versions/"
                    f"{versions_by_name['smoke 命名修订']['id']}"
                )
                retained_revision_response.raise_for_status()
                assert report_fields(retained_revision_response.json()) == report_fields(
                    edited_report
                )
                run_browser_smoke(base_url, client, workspace, Path(temporary))
        finally:
            stop_server(server)

    print("命令：python scripts/smoke_report_revision_history.py")
    print("报告修订历史 HTTP + 浏览器冒烟通过：编辑、名称/时间/正文预览、恢复与历史保留正常。")
    print("浏览器 console.error=0，pageerror=0，HTTP 5xx=0；本地服务已停止。")


if __name__ == "__main__":
    main()
