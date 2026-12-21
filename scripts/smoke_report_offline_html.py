#!/usr/bin/env python3
"""通过正式 CLI 导出脱敏报告，并用离线 Chromium 验证阅读体验。"""

from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
import os
from pathlib import Path
import shlex
import subprocess
import sys
import traceback
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ARTIFACTS_DIR = ROOT / "examples" / "offline_report"
REPORT_PATH = Path("examples/offline_report/脱敏离线报告.md")
TITLE = "试点服务月报（脱敏示例）"
DUPLICATE_HEADING = "记录口径"
CODE = 'def build_summary():\n    return {"状态": "待复核"}'


class Tee:
    def __init__(self, console, log_file) -> None:
        self.console = console
        self.log_file = log_file

    def write(self, value: str) -> int:
        self.console.write(value)
        self.log_file.write(value)
        self.flush()
        return len(value)

    def flush(self) -> None:
        self.console.flush()
        self.log_file.flush()


def cached_chromium() -> Path:
    browser_root = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "~/.cache/ms-playwright")
    ).expanduser()
    candidates = [
        *browser_root.glob("chromium-*/chrome-linux64/chrome"),
        *browser_root.glob("chromium-*/chrome-linux/chrome"),
    ]
    candidates = sorted(candidates, key=lambda path: path.as_posix(), reverse=True)
    executable = next(
        (path for path in candidates if path.is_file() and os.access(path, os.X_OK)),
        None,
    )
    if executable is None:
        raise RuntimeError(
            f"未找到已缓存的 Chromium：{browser_root}。脚本不会下载浏览器。"
        )
    return executable


def export_report(markdown_path: Path, output_path: Path) -> None:
    output_argument = (
        output_path.relative_to(ROOT).as_posix()
        if output_path.is_relative_to(ROOT)
        else str(output_path)
    )
    command = [
        sys.executable,
        "-m",
        "report_workbench",
        "export-report",
        str(markdown_path),
        "--format",
        "offline-html",
        "--output",
        output_argument,
    ]
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    print(f"$ python -m report_workbench export-report {shlex.join(command[4:])}")
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode:
        raise RuntimeError(f"CLI 导出失败，退出码为 {result.returncode}。")
    if not output_path.is_file():
        raise AssertionError(f"CLI 未生成离线 HTML：{output_path}")


def verify_page(page, html_path: Path, screenshot_path: Path) -> None:
    page_errors: list[str] = []
    console_errors: list[str] = []
    network_attempts: list[str] = []

    def block_network(route) -> None:
        request_url = route.request.url
        if urlsplit(request_url).scheme.lower() in {"http", "https", "ws", "wss"}:
            network_attempts.append(request_url)
            route.abort()
        else:
            route.continue_()

    page.context.route("**/*", block_network)
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    page.on(
        "console",
        lambda message: console_errors.append(message.text)
        if message.type == "error"
        else None,
    )

    page.goto(html_path.as_uri(), wait_until="load")
    expect(page).to_have_title(TITLE)
    expect(page.locator("article h1")).to_have_text(TITLE)
    expect(page.locator("article")).to_contain_text("本示例只使用虚构主体、编号和数值")
    assert page.evaluate("document.documentElement.lang") == "zh-CN"

    headings = page.locator("article h2, article h3, article h4, article h5, article h6")
    heading_data = headings.evaluate_all(
        "elements => elements.map(element => ({"
        "id: element.id, text: element.textContent.trim(), level: Number(element.tagName.slice(1))}))"
    )
    heading_ids = [heading["id"] for heading in heading_data]
    assert all(heading_ids), f"存在没有锚点的章节标题：{heading_data}"
    assert len(heading_ids) == len(set(heading_ids)), f"章节锚点不唯一：{heading_data}"
    expect(page.locator("article h4")).to_have_text("复核口径")

    toc_links = page.locator("nav.report-toc a")
    toc_data = toc_links.evaluate_all(
        "elements => elements.map(element => ({"
        "id: decodeURIComponent(element.getAttribute('href').slice(1)), "
        "text: element.textContent.trim()}))"
    )
    expected_toc_data = [
        {"id": heading["id"], "text": heading["text"]}
        for heading in heading_data
        if heading["level"] <= 3
    ]
    assert toc_data == expected_toc_data, (
        f"目录标题或目标与三级以内章节不一致：目录={toc_data}，章节={expected_toc_data}"
    )

    duplicate_headings = [
        heading for heading in heading_data if heading["text"] == DUPLICATE_HEADING
    ]
    assert len(duplicate_headings) == 2, f"重复标题数量错误：{duplicate_headings}"
    first_duplicate, second_duplicate = duplicate_headings
    assert first_duplicate["id"] != second_duplicate["id"]
    second_toc_index = next(
        index
        for index, toc_heading in enumerate(toc_data)
        if toc_heading["id"] == second_duplicate["id"]
    )
    second_link = toc_links.nth(second_toc_index)
    expect(second_link).to_have_attribute("href", f"#{second_duplicate['id']}")
    second_link.click()
    assert unquote(urlsplit(page.url).fragment) == second_duplicate["id"]
    target = page.evaluate(
        "id => { const element = document.getElementById(id); "
        "return element && {tag: element.tagName, text: element.textContent.trim()}; }",
        second_duplicate["id"],
    )
    assert target == {"tag": "H3", "text": DUPLICATE_HEADING}, target
    assert first_duplicate["id"] != unquote(urlsplit(page.url).fragment)
    target_top = page.locator(f"#{second_duplicate['id']}").evaluate(
        "element => element.getBoundingClientRect().top"
    )
    assert 0 <= target_top < page.viewport_size["height"], target_top
    page.screenshot(path=str(screenshot_path), animations="disabled")

    tables = page.locator("article table")
    expect(tables).to_have_count(2)
    first_rows = tables.nth(0).locator("tbody tr").evaluate_all(
        "elements => elements.map(row => [...row.cells].map(cell => cell.textContent.trim()))"
    )
    assert first_rows == [
        ["活动场次", "3", "演示数据"],
        ["登记参与人次", "42", "未按个人去重"],
    ], first_rows
    second_rows = tables.nth(1).locator("tbody tr").evaluate_all(
        "elements => elements.map(row => [...row.cells].map(cell => cell.textContent.trim()))"
    )
    assert second_rows == [
        ["核对参与记录口径", "待完成"],
        ["补充下月活动安排", "待完成"],
    ], second_rows

    code = page.locator("article pre > code")
    expect(code).to_have_count(1)
    assert code.text_content().rstrip("\n") == CODE, repr(code.text_content())
    assert page.locator("article pre").evaluate(
        "element => ['pre', 'pre-wrap', 'break-spaces'].includes(getComputedStyle(element).whiteSpace)"
    ), "代码块没有保留空白的样式"
    image_placeholder = page.locator("article .offline-image-placeholder")
    expect(image_placeholder).to_contain_text("远程示意图（离线导出时不会打包）")
    expect(image_placeholder).to_contain_text(
        "https://example.org/offline-report-remote-image.png"
    )

    assert page.locator("style").count() > 0, "HTML 未内嵌阅读样式"
    csp = page.locator('meta[http-equiv="Content-Security-Policy"]').get_attribute("content")
    assert csp and "default-src 'none'" in csp and "style-src 'unsafe-inline'" in csp, csp
    external_resources = page.evaluate("""() => {
        const selectors = 'link[href], script[src], img[src], source[src], iframe[src], '
            + 'object[data], embed[src], video[src], audio[src]';
        return [...document.querySelectorAll(selectors)].flatMap(element =>
            [...element.attributes]
                .filter(attribute => ['href', 'src', 'data'].includes(attribute.name))
                .map(attribute => attribute.value)
                .filter(value => value && !value.startsWith('data:') && !value.startsWith('blob:'))
        );
    }""")
    assert not external_resources, f"HTML 依赖外部阅读资源：{external_resources}"
    stylesheet_urls = page.evaluate("() => [...document.styleSheets].map(sheet => sheet.href).filter(Boolean)")
    assert not stylesheet_urls, f"HTML 依赖外部样式表：{stylesheet_urls}"
    assert not network_attempts, f"页面尝试访问网络：{network_attempts}"
    assert not page_errors, f"浏览器 pageerror：{page_errors}"
    assert not console_errors, f"浏览器 console.error：{console_errors}"


def run_smoke(artifacts_dir: Path) -> None:
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    html_path = artifacts_dir / "offline-report.offline.html"
    screenshot_path = artifacts_dir / "toc-jump.png"
    try:
        artifacts_label = artifacts_dir.relative_to(ROOT).as_posix()
    except ValueError:
        artifacts_label = artifacts_dir.name
    print(f"验收材料目录：{artifacts_label}")

    report_path = ROOT / REPORT_PATH
    original_report = report_path.read_bytes()
    export_report(REPORT_PATH, html_path)
    assert report_path.read_bytes() == original_report, "导出过程修改了输入报告"

    browser_executable = cached_chromium()
    print("使用已缓存 Chromium（不下载浏览器）")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=str(browser_executable))
        try:
            context = browser.new_context(
                viewport={"width": 1440, "height": 600},
                offline=True,
            )
            try:
                page = context.new_page()
                verify_page(page, html_path, screenshot_path)
            finally:
                context.close()
        finally:
            browser.close()

    print("通过：真实 CLI 导出 offline-html，并由 Chromium 通过 file:// 打开。")
    print("通过：中文、标题层级、重复标题目录目标、表格与代码缩进均正确。")
    print("通过：远程图片未打包，断网阅读无外部资源请求或浏览器错误。")
    print(f"保留 HTML：{html_path.relative_to(ROOT) if html_path.is_relative_to(ROOT) else html_path.name}")
    print(
        "保留目录跳转截图："
        f"{screenshot_path.relative_to(ROOT) if screenshot_path.is_relative_to(ROOT) else screenshot_path.name}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifacts-dir",
        type=Path,
        default=DEFAULT_ARTIFACTS_DIR,
        help="保留 HTML、目录跳转截图和执行日志的目录",
    )
    arguments = parser.parse_args()
    artifacts_dir = arguments.artifacts_dir.expanduser().resolve()
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    log_path = artifacts_dir / "smoke-output.log"

    with log_path.open("w", encoding="utf-8") as log_file:
        stdout = Tee(sys.stdout, log_file)
        stderr = Tee(sys.stderr, log_file)
        with redirect_stdout(stdout), redirect_stderr(stderr):
            print("执行：python scripts/smoke_report_offline_html.py")
            try:
                run_smoke(artifacts_dir)
            except Exception:
                traceback.print_exc()
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
