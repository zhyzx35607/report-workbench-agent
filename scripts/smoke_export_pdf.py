#!/usr/bin/env python3
"""Exercise the report print-preview PDF workflow through the real browser UI."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
TITLE = "海岚市社区阅读服务评估（PDF打印合成报告）"
BODY_MARKER = "PDF正文核验标记：海风社区馆与松林社区馆的合成评估结果。"
DRAFT_MARKER = "仅留在编辑器的未保存PDF草稿-不应导出。"
MARKDOWN = f"""# {TITLE}

## 核心发现

{BODY_MARKER}

两处社区馆的到访量均有增长，建议优先补足热门时段的馆员排班。

## 后续建议

持续观察借阅服务的月度变化，并根据反馈调整试点服务时段。
"""


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def find_cached_chromium() -> list[str]:
    browser_root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "~/.cache/ms-playwright")).expanduser()
    candidates = sorted(browser_root.glob("chromium-*/chrome-linux64/chrome"), reverse=True)
    candidates += sorted(browser_root.glob("chromium-*/chrome-linux/chrome"), reverse=True)
    candidates += sorted(browser_root.glob("chromium_headless_shell-*/chrome-linux64/chrome-headless-shell"), reverse=True)
    return [str(path) for path in candidates if path.is_file()]


def launch_browser(playwright, browser_path: str | None):
    if browser_path:
        return playwright.chromium.launch(headless=True, executable_path=browser_path)
    try:
        return playwright.chromium.launch(headless=True)
    except Exception as first_error:
        for candidate in find_cached_chromium():
            try:
                return playwright.chromium.launch(headless=True, executable_path=candidate)
            except Exception:
                continue
        raise RuntimeError(
            "无法启动 Chromium；请安装 Playwright Python 依赖或提供 --browser。"
        ) from first_error


def read_json(context, base_url: str, workspace: str, path: str) -> dict:
    response = context.request.get(base_url + path, headers={"X-Workspace-Id": workspace})
    assert response.ok, f"读取 {path} 失败：HTTP {response.status}"
    return response.json()


def inspect_pdf(path: Path) -> dict:
    assert path.is_file(), "Chromium 未写入 PDF 文件"
    pdf_bytes = path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-"), "导出文件不是有效 PDF"

    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        raise RuntimeError("需要 pdftotext 检查 PDF 正文；请安装 Poppler 工具。")
    extraction = subprocess.run(
        [pdftotext, "-layout", str(path), "-"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if extraction.returncode:
        raise RuntimeError("无法读取 PDF 正文：" + extraction.stderr.strip())
    text = extraction.stdout
    assert TITLE in text, "PDF 正文缺少报告标题"
    assert BODY_MARKER in text, "PDF 正文缺少合成报告标记"
    assert DRAFT_MARKER not in text, "未保存的编辑器草稿泄漏到 PDF"

    page_count: int | None = None
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        info = subprocess.run(
            [pdfinfo, str(path)], capture_output=True, text=True, timeout=30,
        )
        if info.returncode:
            raise RuntimeError("无法读取 PDF 页面信息：" + info.stderr.strip())
        match = re.search(r"(?m)^Pages:\s+(\d+)\s*$", info.stdout)
        assert match, "pdfinfo 未返回页数"
        page_count = int(match.group(1))
    else:
        page_count = len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
    assert page_count and page_count > 0, f"PDF 页数无效：{page_count}"
    return {
        "文件字节数": len(pdf_bytes),
        "页数": page_count,
        "正文包含标题": True,
        "正文包含合成标记": True,
        "未保存草稿已排除": True,
        "提取文本": text,
    }


def run_browser(base_url: str, browser_path: str | None, output_dir: Path, evidence: dict) -> dict:
    workspace = str(uuid4())
    errors: list[str] = []
    server_errors: list[str] = []
    browser = context = page = preview = None
    playwright_controller = sync_playwright()
    playwright = playwright_controller.start()
    try:
        browser = launch_browser(playwright, browser_path)
        context = browser.new_context(viewport={"width": 1440, "height": 1050})
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )

        def observe_page(target) -> None:
            target.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
            target.on(
                "console",
                lambda message: errors.append(f"console.error: {message.text}")
                if message.type == "error" else None,
            )

        observe_page(context.new_page())
        page = context.pages[0]
        context.on(
            "response",
            lambda response: server_errors.append(f"HTTP {response.status} {response.url}")
            if response.status >= 500 else None,
        )
        context.on("page", observe_page)
        page.set_default_timeout(30_000)

        with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok):
            page.goto(base_url, wait_until="domcontentloaded")
        page.locator("#title").fill(TITLE)
        page.locator("#mode").select_option("rules")
        page.locator("#template").select_option("overview")
        page.locator("#files").set_input_files({
            "name": "社区阅读服务PDF合成资料.md",
            "mimeType": "text/markdown",
            "buffer": "海风社区馆和松林社区馆开展虚构阅读服务评估，数据只用于打印导出验证。".encode(),
        })
        expect(page.locator("#sources .source-chip")).to_have_count(1)
        with page.expect_response(
            lambda response: response.request.method == "POST" and response.url.endswith("/api/jobs")
        ) as created:
            page.locator("#generate").click()
        assert created.value.status == 202, f"创建报告失败：HTTP {created.value.status}"
        report_id = created.value.json()["id"]
        expect(page.locator("#report-editor")).to_be_visible()
        page.locator("#report-editor > summary").click()
        editor = page.locator("#report-markdown-editor")
        expect(editor).to_be_visible()
        editor.fill(MARKDOWN)
        page.locator("#report-version-name").fill("PDF打印验证版")
        with page.expect_response(
            lambda response: response.request.method == "PATCH"
            and response.url.endswith(f"/api/jobs/{report_id}")
        ) as saved:
            page.locator("#save-report-edits").click()
        assert saved.value.ok, f"保存合成报告失败：HTTP {saved.value.status}"
        expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")

        draft = MARKDOWN.rstrip() + "\n\n" + DRAFT_MARKER + "\n"
        editor.fill(draft)
        expect(page.locator("#report-editor-status")).to_have_text("有未保存编辑")
        before_report = read_json(context, base_url, workspace, f"/api/jobs/{report_id}")
        assert before_report["markdown"] == MARKDOWN

        page.locator("#print").click()
        expect(page.locator("#citation-check-results")).to_be_visible()
        expect(page.locator("#citation-check-continue")).to_be_visible()
        with page.expect_response(
            lambda response: response.request.method == "GET"
            and response.url.endswith(f"/api/jobs/{report_id}/print-layout")
            and response.ok
        ):
            page.locator("#citation-check-continue").click()
        expect(page.locator("#print-layout-dialog")).to_be_visible()

        page.locator("#print-layout-cover-title").fill("社区阅读服务评估打印版")
        page.locator("#print-layout-author").fill("本地合成验证")
        pdf_path = output_dir / "工作台打印版.pdf"
        preview_predicate = lambda response: response.request.method == "GET" and (
            f"/api/jobs/{report_id}/print-preview" in response.url
        )
        with page.expect_popup() as popup_info:
            with context.expect_event(
                "response", predicate=lambda response: preview_predicate(response) and response.ok
            ) as preview_response:
                page.locator("#print-layout-preview").click()
        preview = popup_info.value
        preview.wait_for_load_state("domcontentloaded")
        expect(preview.locator("body")).to_contain_text(BODY_MARKER)
        expect(preview.locator("body")).to_contain_text("社区阅读服务评估打印版")
        assert DRAFT_MARKER not in preview.locator("body").inner_text(), "未保存草稿出现在打印预览"
        assert BODY_MARKER in preview_response.value.text(), "打印预览响应缺少正文标记"

        preview.pdf(path=str(pdf_path), print_background=True, prefer_css_page_size=True)
        pdf_evidence = inspect_pdf(pdf_path)
        after_report = read_json(context, base_url, workspace, f"/api/jobs/{report_id}")
        assert after_report == before_report, "PDF 导出改变了已保存报告内容或元数据"
        assert editor.input_value() == draft, "PDF 导出改变了未保存的编辑器草稿"
        expect(page.locator("#report-editor-status")).to_have_text("有未保存编辑")
        assert not errors, errors
        assert not server_errors, server_errors

        page.screenshot(path=str(output_dir / "成功页面.png"), full_page=True)
        preview.screenshot(path=str(output_dir / "打印预览.png"), full_page=True)
        evidence.update({
            "结果": "通过",
            "报告ID": report_id,
            "报告": TITLE,
            "数据性质": "虚构数据，仅用于本地验证",
            "PDF文件": str(pdf_path),
            "PDF检查": pdf_evidence,
            "打印预览响应": preview_response.value.url,
            "API报告导出前后完全一致": True,
            "未保存编辑器草稿仍保留": True,
            "浏览器": browser.version,
            "页面异常": errors,
            "HTTP 5xx": server_errors,
        })
        return evidence
    except Exception as error:
        evidence.update({
            "失败原因": f"{type(error).__name__}: {error}",
            "页面异常": errors,
            "HTTP 5xx": server_errors,
        })
        if page is not None:
            try:
                page.screenshot(path=str(output_dir / "失败页面.png"), full_page=True, timeout=5_000)
            except Exception as screenshot_error:
                evidence["失败截图错误"] = str(screenshot_error)
        if preview is not None:
            try:
                preview.screenshot(path=str(output_dir / "失败打印预览.png"), full_page=True, timeout=5_000)
            except Exception as screenshot_error:
                evidence["失败预览截图错误"] = str(screenshot_error)
        raise
    finally:
        if context is not None:
            context.close()
        if browser is not None:
            browser.close()
        playwright.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    temporary_root = Path(tempfile.gettempdir()).resolve()
    parser.add_argument(
        "--output-dir", type=Path, default=temporary_root / "report-pdf-export-smoke",
        help="TMPDIR 下持久保存 PDF、截图和 JSON 证据",
    )
    parser.add_argument("--browser", help="可选 Chromium 可执行文件路径；默认使用 Playwright 浏览器缓存")
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    try:
        output_dir.relative_to(temporary_root)
    except ValueError:
        parser.error(f"--output-dir 必须位于临时目录 {temporary_root} 内")
    output_dir.mkdir(parents=True, exist_ok=True)
    evidence: dict = {"结果": "失败", "报告": TITLE, "数据性质": "虚构数据，仅用于本地验证"}
    result_code = 1
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="report-pdf-export-data-", dir=temporary_root) as data_dir:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("REPORT_MODEL_")}
        environment["REPORT_DATA_DIR"] = data_dir
        with (output_dir / "应用日志.txt").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host", "127.0.0.1",
                 "--port", str(port), "--log-level", "warning"],
                cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 45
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
                run_browser(base_url, args.browser, output_dir, evidence)
                result_code = 0
            except Exception as error:
                evidence.setdefault("失败原因", f"{type(error).__name__}: {error}")
                evidence.setdefault("页面异常", [])
                evidence.setdefault("HTTP 5xx", [])
            finally:
                stop_server(process)
    evidence["应用日志"] = str(output_dir / "应用日志.txt")
    evidence_path = output_dir / "验证结果.json"
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"证据": str(evidence_path), **evidence}, ensure_ascii=False, indent=2))
    return result_code


if __name__ == "__main__":
    raise SystemExit(main())
