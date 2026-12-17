#!/usr/bin/env python3
"""通过真实 CLI 生成报告 HTML，并用本地 Chromium 打开验证。"""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
TITLE = "本地 HTML 报告冒烟验证"
SECTIONS = ["核心结论", "详细分析", "后续建议"]
MARKDOWN = f"""# {TITLE}

## {SECTIONS[0]}

这是用于验证真实命令行导出的**报告正文**，应当完整显示在本地页面中。

## {SECTIONS[1]}

| 指标 | 数值 |
| --- | ---: |
| 完成章节 | 3 |

正文还包含可浏览的章节与表格内容。

## {SECTIONS[2]}

- 使用浏览器打开导出文件
- 无需启动报告工作台
"""


def chromium_executable(playwright) -> str | None:
    default = Path(playwright.chromium.executable_path)
    if default.is_file():
        return str(default)
    browser_root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if not browser_root or browser_root == "0":
        return None
    candidates = sorted(
        [
            *Path(browser_root).glob("chromium-*/chrome-linux64/chrome"),
            *Path(browser_root).glob("chromium-*/chrome-linux/chrome"),
        ],
        key=lambda path: path.as_posix(),
        reverse=True,
    )
    return str(candidates[0]) if candidates else None


def export_report(markdown_path: Path, output_path: Path, output_format: str) -> None:
    command = [
        sys.executable,
        "-m",
        "report_workbench",
        "export-report",
        str(markdown_path),
        "--format",
        output_format,
        "--output",
        str(output_path),
    ]
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    print(f"$ {shlex.join(command)}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.returncode:
        raise RuntimeError(
            f"命令执行失败（退出码 {result.returncode}）：\n{result.stderr.rstrip()}"
        )
    if not output_path.is_file():
        raise AssertionError(f"CLI 未生成 HTML 文件：{output_path}")


def check_html_in_browser(browser, html_path: Path) -> None:
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "console",
        lambda message: errors.append(message.text) if message.type == "error" else None,
    )
    page.goto(html_path.as_uri(), wait_until="load")
    assert page.title() == TITLE, f"页面标题错误：{page.title()}"
    assert page.locator("article h1").all_text_contents() == [TITLE]
    assert page.locator("article h2").all_text_contents() == SECTIONS
    assert page.locator("article").get_by_text(
        "报告正文，应当完整显示在本地页面中。", exact=False
    ).count() == 1
    assert page.locator("article table tbody tr").count() == 1
    assert page.locator("article ul li").count() == 2
    assert page.evaluate("location.protocol") == "file:"
    assert not errors, f"浏览器错误：{errors}"
    page.close()


def main() -> None:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="report-html-preview-", dir=temporary_parent
    ) as temporary:
        temporary_path = Path(temporary)
        markdown_path = temporary_path / "本地 HTML 报告冒烟验证.md"
        markdown_path.write_text(MARKDOWN, encoding="utf-8")
        html_paths = {
            "html": temporary_path / "报告.html",
            "offline-html": temporary_path / "报告.offline.html",
        }
        for output_format, output_path in html_paths.items():
            export_report(markdown_path, output_path, output_format)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                executable_path=chromium_executable(playwright),
            )
            try:
                for output_path in html_paths.values():
                    check_html_in_browser(browser, output_path)
            finally:
                browser.close()

    print("通过：真实 CLI 生成普通 HTML 和单文件离线 HTML。")
    print("通过：Chromium 以 file:// 打开页面，并验证标题、章节、正文、表格和列表。")


if __name__ == "__main__":
    main()
