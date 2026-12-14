#!/usr/bin/env python3
"""在真实浏览器中验证执行摘要生成、复制和 Markdown 导出。"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "weekly-sales.csv"


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _start_server(data_dir: Path, port: int) -> subprocess.Popen:
    environment = {**os.environ, "REPORT_DATA_DIR": str(data_dir)}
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
            "warning",
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _, stderr = process.communicate()
            raise RuntimeError(f"本地应用启动失败\n{stderr.strip() or '应用未输出错误信息'}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}", timeout=1) as response:
                if response.status == 200:
                    return process
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    process.terminate()
    try:
        _, stderr = process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        _, stderr = process.communicate(timeout=5)
    raise RuntimeError(
        f"等待本地应用启动超时\n{stderr.strip() or '应用未输出错误信息'}"
    )


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate(timeout=5)


def _summary_section(markdown: str, heading: str) -> str:
    match = re.search(
        rf"(?ms)^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", markdown,
    )
    assert match is not None, f"摘要缺少“{heading}”章节"
    return match.group(1).strip()


def main() -> int:
    expect.set_options(timeout=30_000)
    workspace = str(uuid4())

    # TemporaryDirectory uses the system TMPDIR setting when one is present.
    with tempfile.TemporaryDirectory(prefix="executive-summary-smoke-") as temporary:
        output_dir = Path(temporary)
        data_dir = output_dir / "data"
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        server = _start_server(data_dir, port)
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    context = browser.new_context(
                        accept_downloads=True,
                        extra_http_headers={"X-Workspace-Id": workspace},
                    )
                    context.grant_permissions(
                        ["clipboard-read", "clipboard-write"], origin=base_url,
                    )
                    context.add_init_script(
                        "if (window === window.top) localStorage.setItem(" 
                        "'report-workspace', "
                        + json.dumps(workspace)
                        + ");"
                    )

                    created = context.request.post(
                        f"{base_url}/api/jobs",
                        data={
                            "title": "每周销售决策报告",
                            "mode": "rules",
                            "sources": [
                                {
                                    "name": EXAMPLE.name,
                                    "kind": "csv",
                                    "content": EXAMPLE.read_text(encoding="utf-8"),
                                }
                            ],
                        },
                    )
                    assert created.status == 202, created.text()
                    report_id = created.json()["id"]

                    def get_report() -> dict:
                        response = context.request.get(f"{base_url}/api/jobs/{report_id}")
                        assert response.ok, response.text()
                        return response.json()

                    deadline = time.monotonic() + 120
                    report = get_report()
                    while report["status"] not in {"completed", "failed", "cancelled"}:
                        if time.monotonic() >= deadline:
                            raise RuntimeError("等待示例报告生成超时")
                        time.sleep(0.2)
                        report = get_report()
                    assert report["status"] == "completed", report

                    page = context.new_page()
                    page.set_default_timeout(30_000)
                    page.goto(base_url, wait_until="domcontentloaded")
                    expect(page.locator("#history .history-item")).to_have_count(1)
                    page.locator("#history .history-item").click()
                    expect(page.locator("#executive-summary-panel")).to_be_visible()
                    checkboxes = page.locator("#executive-summary-sections input[type=checkbox]")
                    expect(checkboxes).not_to_have_count(0)

                    editor = page.locator("#executive-summary-editor")
                    generate = page.locator("#executive-summary-generate")
                    expect(generate).to_be_enabled()
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith("/executive-summary/generate")
                    ) as generated_response:
                        generate.click()
                    assert generated_response.value.ok, generated_response.value.text()
                    expect(editor).not_to_have_value("")
                    summary = editor.input_value()
                    assert "每周销售决策报告" in summary, summary
                    conclusion = _summary_section(summary, "核心结论")
                    key_data = _summary_section(summary, "关键数据")
                    next_actions = _summary_section(summary, "下一步行动")
                    assert conclusion, "摘要结论为空"
                    assert any(line.startswith("- ") for line in key_data.splitlines()), (
                        "摘要没有关键数据内容"
                    )
                    assert any(line.startswith("- ") for line in next_actions.splitlines()), (
                        "摘要没有下一步行动内容"
                    )

                    copy_button = page.locator("#executive-summary-copy")
                    expect(copy_button).to_be_enabled()
                    copy_button.click()
                    expect(page.locator("#executive-summary-status")).to_contain_text(
                        "摘要已复制到剪贴板"
                    )
                    copied = page.evaluate("() => navigator.clipboard.readText()")
                    assert copied == summary, "剪贴板内容与摘要正文不一致"

                    edited_summary = summary + "\n\n冒烟校验标记：人工确认下周复核销售转化率。\n"
                    editor.fill(edited_summary)
                    save_button = page.locator("#executive-summary-save")
                    expect(save_button).to_be_enabled()
                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith("/executive-summary/versions")
                    ) as saved_response:
                        save_button.click()
                    assert saved_response.value.ok, saved_response.value.text()
                    expect(page.locator("#executive-summary-status")).to_contain_text(
                        "摘要版本已保存"
                    )
                    latest = context.request.get(
                        f"{base_url}/api/jobs/{report_id}/executive-summary",
                    )
                    assert latest.ok, latest.text()
                    saved_summary = latest.json()["latest"]["markdown"]
                    assert saved_summary == edited_summary, "报告详情接口未返回最新保存的摘要"

                    with page.expect_download() as downloaded:
                        page.locator("#executive-summary-export-md").click()
                    target = output_dir / "执行摘要.md"
                    downloaded.value.save_as(target)
                    exported = target.read_text(encoding="utf-8")
                    assert exported == edited_summary, "Markdown 导出内容与最新保存摘要不一致"
                    expect(page.locator("#executive-summary-status")).to_contain_text(
                        "摘要文件已下载"
                    )

                    with page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith("/citation-check")
                    ) as citation_response:
                        page.locator("#export-md").click()
                    assert citation_response.value.ok, citation_response.value.text()
                    expect(page.locator("#citation-check-continue")).to_be_visible()
                    with page.expect_download() as report_download:
                        page.locator("#citation-check-continue").click()
                    report_target = output_dir / "完整报告.md"
                    report_download.value.save_as(report_target)
                    report_exported = report_target.read_text(encoding="utf-8")
                    assert "冒烟校验标记：人工确认下周复核销售转化率。" in report_exported, (
                        "完整报告 Markdown 导出未包含最新保存的执行摘要"
                    )
                    assert all(
                        heading in report_exported
                        for heading in ("## 核心结论", "## 关键数据", "## 下一步行动")
                    ), "完整报告导出未保留摘要章节"
                    context.close()
                finally:
                    browser.close()
        finally:
            _stop_server(server)

    print(
        "真实报告执行摘要浏览器冒烟通过：生成并检查摘要内容、复制并校验剪贴板、"
        "保存版本、导出摘要 Markdown 并确认完整报告包含摘要。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
