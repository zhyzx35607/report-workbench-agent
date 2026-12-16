#!/usr/bin/env python3
"""用真实浏览器验收报告编辑器中的未填写字段导航。"""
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


ROOT = Path(__file__).resolve().parents[1]
REPORT_TITLE = "未填写占位符导航合成验收报告"
SECTION_TITLE = "主要发现"
PLACEHOLDER = "{{field:client}}"
REPLACEMENT = "星河阅读计划"
ADD_PLACEHOLDER = "[Add the next action, owner, and target date.]"
ADD_REPLACEMENT = "下一步由虚构项目负责人在 2026 年 12 月 31 日前完成。"
MARKDOWN = f"""# {REPORT_TITLE}

## {SECTION_TITLE}

测试偏移前缀：😀

本轮服务对象：{PLACEHOLDER}

{ADD_PLACEHOLDER}

行内代码 `{{{{field:inline_code}}}}` 和转义文本 \\{{{{field:escaped}}}} 不应计入未填写字段。

```text
{{{{field:code_block}}}}
```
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
    candidates += sorted(
        browser_root.glob("chromium_headless_shell-*/chrome-linux64/chrome-headless-shell"),
        reverse=True,
    )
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
        raise RuntimeError("无法启动 Chromium；请安装 Playwright Python 依赖或提供 --browser。") from first_error


def open_editor(page) -> None:
    editor_details = page.locator("#report-editor")
    expect(editor_details).to_be_visible()
    if not editor_details.evaluate("element => element.open"):
        editor_details.locator(":scope > summary").click()


def save_markdown(page, report_id: str, markdown: str, version_name: str) -> None:
    page.locator("#report-markdown-editor").fill(markdown)
    page.locator("#report-version-name").fill(version_name)
    with page.expect_response(
        lambda response: response.request.method == "PATCH"
        and response.url.endswith(f"/api/jobs/{report_id}")
    ) as saved:
        page.locator("#save-report-edits").click()
    assert saved.value.ok, f"保存报告失败：HTTP {saved.value.status} {saved.value.text()}"
    expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")


def run_browser(
    base_url: str,
    browser_path: str | None,
    output_dir: Path,
    evidence: dict,
    generated_artifacts: list[str],
) -> dict:
    workspace = str(uuid4())
    page_errors: list[str] = []
    console_errors: list[str] = []
    api_errors: list[str] = []
    browser = context = page = None
    stage = "打开报告工作台"
    controller = sync_playwright()
    playwright = controller.start()
    try:
        browser = launch_browser(playwright, browser_path)
        evidence["浏览器"] = browser.version
        context = browser.new_context(
            viewport={"width": 1440, "height": 1050},
            accept_downloads=True,
        )
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on(
            "console",
            lambda message: console_errors.append(message.text) if message.type == "error" else None,
        )
        page.on(
            "response",
            lambda response: api_errors.append(f"HTTP {response.status} {response.url}")
            if "/api/" in response.url and response.status >= 400
            else None,
        )

        with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok):
            page.goto(base_url, wait_until="domcontentloaded")

        stage = "通过真实界面创建仅含虚构资料的规则报告"
        page.locator("#title").fill(REPORT_TITLE)
        page.locator("#mode").select_option("rules")
        page.locator("#template").select_option("overview")
        page.locator("#files").set_input_files(
            {
                "name": "未填写占位符导航合成资料.md",
                "mimeType": "text/markdown",
                "buffer": "本地浏览器验收用虚构资料，不含真实客户信息。".encode("utf-8"),
            }
        )
        expect(page.locator("#sources .source-chip")).to_have_count(1)
        with page.expect_response(
            lambda response: response.request.method == "POST" and response.url.endswith("/api/jobs")
        ) as created:
            page.locator("#generate").click()
        assert created.value.status == 202, f"创建报告失败：HTTP {created.value.status} {created.value.text()}"
        report_id = created.value.json()["id"]
        expect(page.locator("#report-editor")).to_be_visible(timeout=180_000)
        open_editor(page)

        stage = "保存含字段、内置模板风格占位符及误报样例的合成 Markdown"
        save_markdown(page, report_id, MARKDOWN, "未填写字段导航验证版")

        stage = "核对未填写字段条目与章节定位信息"
        panel = page.locator("#unfilled-placeholders")
        expect(panel).to_be_visible()
        summary = page.locator("#unfilled-placeholder-summary")
        expect(summary).to_be_visible()
        expect(summary).to_contain_text("2")
        placeholder_buttons = page.locator(
            "#unfilled-placeholder-list [data-placeholder-start][data-placeholder-end]"
        )
        expect(placeholder_buttons).to_have_count(2)
        placeholder_button = placeholder_buttons.nth(0)
        expect(placeholder_button).to_contain_text(SECTION_TITLE)
        expect(placeholder_buttons.nth(1)).to_contain_text("Add the next action")
        evidence.update(
            {
                "未填写条目数": 2,
                "章节定位": SECTION_TITLE,
                "误报排除": ["行内代码字段标记", "反斜杠转义字段标记", "代码块字段标记"],
            }
        )
        unfilled_screenshot = output_dir / "未填写占位符导航.png"
        page.screenshot(path=str(unfilled_screenshot), full_page=True)
        generated_artifacts.append(unfilled_screenshot.name)

        stage = "点击每条导航并核对编辑器选择区间及 UTF-16 偏移"
        editor = page.locator("#report-markdown-editor")
        navigation_evidence = []
        for button, token in zip(placeholder_buttons.all(), (PLACEHOLDER, ADD_PLACEHOLDER)):
            expected_range = editor.evaluate(
                "(element, token) => { const start = element.value.indexOf(token); "
                "return {start, end: start + token.length}; }",
                token,
            )
            assert expected_range["start"] >= 0, f"验收占位内容未出现在编辑器 Markdown 中：{token}"
            data_start = int(button.get_attribute("data-placeholder-start"))
            data_end = int(button.get_attribute("data-placeholder-end"))
            assert (data_start, data_end) == (expected_range["start"], expected_range["end"]), (
                f"导航偏移错误：按钮 {(data_start, data_end)}，预期 "
                f"{(expected_range['start'], expected_range['end'])}"
            )
            button.click()
            actual_range = editor.evaluate(
                "element => ({start: element.selectionStart, end: element.selectionEnd, "
                "text: element.value.slice(element.selectionStart, element.selectionEnd)})"
            )
            assert (actual_range["start"], actual_range["end"]) == (
                expected_range["start"], expected_range["end"]
            ), f"点击后编辑器选区不匹配：{actual_range}"
            assert actual_range["text"] == token, f"选区文本错误：{actual_range['text']!r}"
            navigation_evidence.append(
                {"占位内容": token, "起点": data_start, "终点": data_end, "选区文本": actual_range["text"]}
            )
        evidence["导航偏移"] = {
            "包含非 BMP 字符的双条目导航": navigation_evidence,
        }

        stage = "核对未填写项导出警告并继续下载"
        export_warning = page.locator("#unfilled-export-warning")
        export_warning_count = page.locator("#unfilled-export-warning-count")
        with page.expect_response(
            lambda response: response.request.method == "POST"
            and response.url.endswith(f"/api/jobs/{report_id}/citation-check"),
            timeout=30_000,
        ) as unfilled_citation_check:
            page.locator("#export-md").click()
        assert unfilled_citation_check.value.ok, (
            f"导出前引用检查失败：HTTP {unfilled_citation_check.value.status} "
            f"{unfilled_citation_check.value.text()}"
        )
        expect(page.locator("#citation-check-continue")).to_be_visible()
        with page.expect_download(timeout=30_000) as unfilled_markdown_download:
            with page.expect_response(
                lambda response: response.request.method == "GET"
                and f"/api/jobs/{report_id}/export/md" in response.url
                and response.ok,
                timeout=30_000,
            ):
                page.locator("#citation-check-continue").click()
        unfilled_download_path = output_dir / "含未填写项的报告.md"
        unfilled_markdown_download.value.save_as(unfilled_download_path)
        generated_artifacts.append(unfilled_download_path.name)
        expect(export_warning).to_be_visible()
        expect(export_warning_count).to_have_text("2")
        unfilled_exported_markdown = unfilled_download_path.read_text(encoding="utf-8")
        assert PLACEHOLDER in unfilled_exported_markdown, "未填写项警告后仍可导出，且导出保留待填写字段标记"
        assert ADD_PLACEHOLDER in unfilled_exported_markdown, "未填写项警告后仍可导出，且导出保留模板风格占位符"
        evidence["未填写项导出警告"] = "显示数量 2；警告后仍成功下载并保留两种占位符"

        stage = "填写两种占位符并保存"
        filled_markdown = MARKDOWN.replace(PLACEHOLDER, REPLACEMENT, 1).replace(
            ADD_PLACEHOLDER, ADD_REPLACEMENT, 1
        )
        save_markdown(page, report_id, filled_markdown, "已填写字段验证版")
        expect(placeholder_buttons).to_have_count(0)
        evidence["填写后未完成条目数"] = 0
        filled_screenshot = output_dir / "已填写后无未完成字段.png"
        page.screenshot(path=str(filled_screenshot), full_page=True)
        generated_artifacts.append(filled_screenshot.name)

        stage = "确认保存内容、预览及 Markdown 导出同步保留字段值"
        saved_report_response = context.request.get(
            f"{base_url}/api/jobs/{report_id}", headers={"X-Workspace-Id": workspace}
        )
        assert saved_report_response.ok, (
            f"重新读取报告失败：HTTP {saved_report_response.status}"
        )
        saved_report = saved_report_response.json()
        assert saved_report["markdown"] == filled_markdown, "保存后的报告 Markdown 与预期不一致"
        evidence["保存与重新读取"] = "Markdown 完全一致"

        preview_response = context.request.get(
            f"{base_url}/api/jobs/{report_id}/preview?workspace={workspace}",
            headers={"X-Workspace-Id": workspace},
        )
        assert preview_response.ok, f"预览失败：HTTP {preview_response.status}"
        assert REPLACEMENT in preview_response.text(), "报告预览没有显示已填写的虚构客户名称"

        with page.expect_response(
            lambda response: response.request.method == "POST"
            and response.url.endswith(f"/api/jobs/{report_id}/citation-check"),
            timeout=30_000,
        ) as filled_citation_check:
            page.locator("#export-md").click()
        assert filled_citation_check.value.ok, (
            f"导出前引用检查失败：HTTP {filled_citation_check.value.status} "
            f"{filled_citation_check.value.text()}"
        )
        expect(page.locator("#citation-check-continue")).to_be_visible()
        with page.expect_download(timeout=30_000) as markdown_download:
            with page.expect_response(
                lambda response: response.request.method == "GET"
                and f"/api/jobs/{report_id}/export/md" in response.url
                and response.ok,
                timeout=30_000,
            ):
                page.locator("#citation-check-continue").click()
        download_path = output_dir / "已填写报告.md"
        markdown_download.value.save_as(download_path)
        generated_artifacts.append(download_path.name)
        exported_markdown = download_path.read_text(encoding="utf-8")
        assert REPLACEMENT in exported_markdown, "Markdown 导出没有保留已填写的虚构客户名称"
        assert PLACEHOLDER not in exported_markdown, "Markdown 导出仍含待填写的目标字段标记"
        assert ADD_PLACEHOLDER not in exported_markdown, "Markdown 导出仍含待填写的模板风格占位符"
        evidence["预览及 Markdown 导出"] = (
            "预览和导出包含填写值，Markdown 导出不含两种目标占位符"
        )
        assert not page_errors, page_errors
        assert not console_errors, console_errors
        assert not api_errors, api_errors

        result = {
            "结果": "通过",
            "浏览器": browser.version,
            "报告": REPORT_TITLE,
            "数据性质": "虚构资料，仅用于本地浏览器验收",
            "未填写条目数": 2,
            "章节定位": SECTION_TITLE,
            "导航偏移": evidence["导航偏移"],
            "误报排除": ["行内代码字段标记", "反斜杠转义字段标记", "代码块字段标记"],
            "未填写项导出警告": "显示数量 2；警告后仍成功下载并保留两种占位符",
            "填写后未完成条目数": 0,
            "保存与重新读取": "Markdown 完全一致",
            "预览及 Markdown 导出": "预览和导出包含填写值，Markdown 导出不含两种目标占位符",
            "页面异常": page_errors,
            "控制台错误": console_errors,
            "接口错误": api_errors,
        }
        evidence.update(result)
        return result
    except Exception as error:
        evidence.update(
            {
                "失败阶段": stage,
                "失败原因": f"{type(error).__name__}: {error}",
                "页面异常": page_errors,
                "控制台错误": console_errors,
                "接口错误": api_errors,
            }
        )
        if page is not None:
            try:
                failure_screenshot = output_dir / "失败页面.png"
                page.screenshot(path=str(failure_screenshot), full_page=True, timeout=5_000)
                generated_artifacts.append(failure_screenshot.name)
            except Exception as screenshot_error:
                evidence["失败截图错误"] = str(screenshot_error)
        raise
    finally:
        if context is not None:
            context.close()
        if browser is not None:
            browser.close()
        playwright.stop()


def render_acceptance_record(evidence: dict) -> str:
    result = evidence.get("结果", "失败")
    lines = [
        "# 未填写占位符导航浏览器验收记录",
        "",
        f"- **结果：** {result}",
        f"- **报告：** {REPORT_TITLE}",
        "- **数据：** 全部为脚本临时生成的虚构资料；应用数据目录位于系统临时目录。",
        "- **执行方式：** 启动本地 FastAPI 服务，并通过 Playwright 驱动 Chromium 完成真实页面交互。",
        f"- **浏览器：** {evidence.get('浏览器', '未完成')}",
        "",
        "## 验收项",
        "",
        "| 项目 | 预期 | 结果 |",
        "| --- | --- | --- |",
        f"| 未填写字段识别 | 正文内 1 个 `{{{{field:client}}}}` 和 1 个 `[Add ...]`，代码、代码块和转义标记不计入 | {evidence.get('未填写条目数', '未完成')} |",
        f"| 误报排除 | 行内代码、转义文本和代码块中的标记不计入 | {json.dumps(evidence.get('误报排除', '未完成'), ensure_ascii=False)} |",
        f"| 章节定位 | 导航条目显示“{SECTION_TITLE}” | {evidence.get('章节定位', '未完成')} |",
        f"| 精确选区 | 点击每个条目后选中完整占位内容，非 BMP 字符前缀下起止偏移一致 | {json.dumps(evidence.get('导航偏移', '未完成'), ensure_ascii=False)} |",
        f"| 未填写项导出 | 显示 2 项警告且仍可下载；下载内容保留占位符 | {evidence.get('未填写项导出警告', '未完成')} |",
        f"| 填写并保存 | 替换为“{REPLACEMENT}”并保存后未完成条目清零 | {evidence.get('填写后未完成条目数', '未完成')} |",
        f"| 保存与重新读取 | 读取回来的 Markdown 与预期完全一致 | {evidence.get('保存与重新读取', '未完成')} |",
        f"| 预览及 Markdown 导出 | 预览显示填写值，Markdown 导出显示填写值且不含两种目标占位符 | {evidence.get('预览及 Markdown 导出', '未完成')} |",
        f"| 浏览器控制台 | 页面流程不产生 `console.error` | {json.dumps(evidence.get('控制台错误', '未完成'), ensure_ascii=False)} |",
        "",
        "## 页面、控制台与接口错误记录",
        "",
        "```json",
        json.dumps(
            {
                "页面异常": evidence.get("页面异常", "未完成"),
                "控制台错误": evidence.get("控制台错误", "未完成"),
                "接口错误": evidence.get("接口错误", "未完成"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        "```",
        "",
        "## 证据",
        "",
    ]
    generated_artifacts = evidence.get("生成产物", [])
    if generated_artifacts:
        lines.extend(f"- `{artifact}`" for artifact in generated_artifacts)
    else:
        lines.append("- 本次运行未生成截图、下载文件或应用日志。")
    if evidence.get("失败原因"):
        lines.extend(["", "## 失败详情", "", f"- 阶段：{evidence.get('失败阶段', '启动或初始化')}",
                      f"- 原因：{evidence['失败原因']}"])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    temporary_root = Path(tempfile.gettempdir()).resolve()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=temporary_root / "report-unfilled-placeholder-navigation-smoke",
        help="TMPDIR 下持久保存截图、下载文件与验收记录",
    )
    parser.add_argument("--browser", help="可选 Chromium 可执行文件路径；默认使用 Playwright 浏览器缓存")
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    try:
        output_dir.relative_to(temporary_root)
    except ValueError:
        parser.error(f"--output-dir 必须位于临时目录 {temporary_root} 内")
    output_dir.mkdir(parents=True, exist_ok=True)

    evidence: dict = {
        "结果": "失败",
        "报告": REPORT_TITLE,
        "数据性质": "虚构资料，仅用于本地浏览器验收",
    }
    generated_artifacts: list[str] = []
    result_code = 1
    try:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        base_url = f"http://127.0.0.1:{port}"
        with tempfile.TemporaryDirectory(
            prefix="report-unfilled-placeholder-data-", dir=temporary_root
        ) as data_dir:
            environment = {
                key: value for key, value in os.environ.items() if not key.startswith("REPORT_MODEL_")
            }
            environment["REPORT_DATA_DIR"] = data_dir
            log_path = output_dir / "应用日志.txt"
            with log_path.open("w", encoding="utf-8") as log:
                generated_artifacts.append(log_path.name)
                evidence["应用日志"] = str(log_path)
                process = None
                try:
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
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                    deadline = time.monotonic() + 60
                    while True:
                        if process.poll() is not None:
                            raise RuntimeError(f"应用启动失败，参见 {log_path}")
                        try:
                            if httpx.get(base_url + "/api/config", timeout=1).is_success:
                                break
                        except httpx.HTTPError:
                            pass
                        if time.monotonic() >= deadline:
                            raise RuntimeError("等待应用启动超时")
                        time.sleep(0.2)
                    run_browser(base_url, args.browser, output_dir, evidence, generated_artifacts)
                    evidence["结果"] = "通过"
                    result_code = 0
                except Exception as error:
                    evidence.setdefault("失败阶段", "启动本地应用或执行浏览器流程")
                    evidence.setdefault("失败原因", f"{type(error).__name__}: {error}")
                finally:
                    if process is not None:
                        stop_server(process)
    except Exception as error:
        evidence.setdefault("失败阶段", "启动本地应用或执行浏览器流程")
        evidence.setdefault("失败原因", f"{type(error).__name__}: {error}")

    evidence["生成产物"] = list(generated_artifacts)
    evidence_path = output_dir / "验证结果.json"
    record_path = output_dir / "验收记录.md"
    record_write_errors = []
    try:
        evidence_path.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except OSError as error:
        record_write_errors.append(f"{evidence_path.name}: {error}")
    try:
        record_path.write_text(render_acceptance_record(evidence), encoding="utf-8")
    except OSError as error:
        record_write_errors.append(f"{record_path.name}: {error}")
    if record_write_errors:
        result_code = 1
        print("无法写入验收记录：" + "; ".join(record_write_errors), file=sys.stderr)
    print(json.dumps({"证据目录": str(output_dir), **evidence}, ensure_ascii=False, indent=2))
    return result_code


if __name__ == "__main__":
    raise SystemExit(main())
