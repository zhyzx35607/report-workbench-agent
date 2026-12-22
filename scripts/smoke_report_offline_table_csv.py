#!/usr/bin/env python3
"""通过正式 CLI 和断网 Chromium 验证离线报告表格 CSV 下载。"""

from __future__ import annotations

import argparse
import csv
import io
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = Path("examples/offline_table_csv/report.md")
DOWNLOAD_BUTTON_NAME = "下载此表 CSV"
TABLE_COUNT = 2
EXPECTED_FILENAMES = ["区域复核-表格1.csv", "渠道跟进-表格2.csv"]
EXPECTED_HEADERS = [
    ["区域", "复核说明", "状态"],
    ["渠道", "跟进记录", "负责人"],
]


def cached_chromium(preferred_path: str) -> Path:
    browser_root = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "~/.cache/ms-playwright")
    ).expanduser()
    candidates = [
        Path(preferred_path),
        *sorted(browser_root.glob("chromium-*/chrome-linux64/chrome"), reverse=True),
        *sorted(browser_root.glob("chromium-*/chrome-linux/chrome"), reverse=True),
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise RuntimeError(
        f"未找到已缓存的 Chromium：{browser_root}。脚本不会下载浏览器。"
    )


def export_report(html_path: Path) -> None:
    command = [
        sys.executable,
        "-m",
        "report_workbench",
        "export-report",
        REPORT_PATH.as_posix(),
        "--format",
        "offline-html",
        "--output",
        str(html_path),
    ]
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "utf-8"
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH")) if part
    )
    print(f"$ {shlex.join(command)}", flush=True)
    completed = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    if completed.stdout:
        print(completed.stdout.rstrip())
    if completed.stderr:
        print(completed.stderr.rstrip(), file=sys.stderr)
    if completed.returncode:
        raise RuntimeError(f"CLI 导出失败，退出码为 {completed.returncode}。")
    if not html_path.is_file():
        raise AssertionError(f"CLI 未生成离线 HTML：{html_path}")


def read_rendered_tables(page) -> list[list[list[str]]]:
    tables = page.locator("article table")
    expect(tables).to_have_count(TABLE_COUNT)
    expected: list[list[list[str]]] = []
    for table_index in range(TABLE_COUNT):
        rows = tables.nth(table_index).locator("tr").evaluate_all(
            "elements => elements.map(row => [...row.querySelectorAll('th, td')]"
            ".map(cell => cell.textContent.replace(/\\r\\n?/g, '\\n')))"
        )
        if len(rows) < 2:
            raise AssertionError(f"第 {table_index + 1} 张表没有表头和数据行：{rows!r}")
        column_count = len(rows[0])
        if not column_count or any(len(row) != column_count for row in rows):
            raise AssertionError(f"第 {table_index + 1} 张表列数不一致：{rows!r}")
        if rows[0] != EXPECTED_HEADERS[table_index]:
            raise AssertionError(
                f"第 {table_index + 1} 张表表头或列顺序错误：{rows[0]!r}"
            )
        expected.append(rows)
    return expected


def read_csv(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise AssertionError(f"下载的 CSV 不是 UTF-8：{path}") from error
    try:
        return list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as error:
        raise AssertionError(f"下载的 CSV 格式无效：{path}: {error}") from error


def download_tables(page, output_dir: Path, prefix: str) -> list[Path]:
    buttons = page.get_by_role("button", name=DOWNLOAD_BUTTON_NAME)
    expect(buttons).to_have_count(TABLE_COUNT)
    downloads: list[Path] = []
    for index in range(TABLE_COUNT):
        destination = output_dir / f"{prefix}-table-{index + 1}.csv"
        with page.expect_download() as download_event:
            buttons.nth(index).click()
        download = download_event.value
        if download.suggested_filename != EXPECTED_FILENAMES[index]:
            raise AssertionError(
                f"第 {index + 1} 张表文件名不可辨认：{download.suggested_filename}"
            )
        download.save_as(destination)
        if not destination.is_file():
            raise AssertionError(f"未保存第 {index + 1} 张表的 CSV 下载。")
        downloads.append(destination)
    return downloads


def verify_downloads(
    paths: list[Path], expected_tables: list[list[list[str]]], label: str
) -> list[list[list[str]]]:
    actual_tables = [read_csv(path) for path in paths]
    for index, (actual, expected) in enumerate(
        zip(actual_tables, expected_tables, strict=True), 1
    ):
        if actual != expected:
            raise AssertionError(
                f"{label}第 {index} 张 CSV 与报告表格不符。"
                f"\n期望：{expected!r}\n实际：{actual!r}"
            )
        if any(len(row) != len(expected[0]) for row in actual):
            raise AssertionError(f"{label}第 {index} 张 CSV 列数错误：{actual!r}")
    return actual_tables


def verify_special_cells(tables: list[list[list[str]]]) -> None:
    cells = [cell for table in tables for row in table for cell in row]
    required = {
        "中文逗号“，”": lambda value: "，" in value,
        "英文逗号": lambda value: "," in value,
        "双引号": lambda value: '"' in value,
        "多行单元格": lambda value: "\n" in value,
    }
    missing = [
        label
        for label, predicate in required.items()
        if not any(predicate(cell) for cell in cells)
    ]
    if missing:
        raise AssertionError(f"CSV 样例缺少特殊单元格内容：{', '.join(missing)}")


def verify_offline_downloads(html_path: Path, output_dir: Path) -> None:
    external_requests: list[str] = []
    page_errors: list[str] = []
    console_errors: list[str] = []

    with sync_playwright() as playwright:
        executable = cached_chromium(playwright.chromium.executable_path)
        print(f"使用已缓存 Chromium：{executable}")
        temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
        temporary_parent.mkdir(parents=True, exist_ok=True)
        browser_tmp_context = tempfile.TemporaryDirectory(prefix="pw-", dir=temporary_parent)
        browser_environment = os.environ.copy()
        for variable in ("TMPDIR", "TMP", "TEMP"):
            browser_environment[variable] = browser_tmp_context.name
        browser = playwright.chromium.launch(
            headless=True,
            executable_path=str(executable),
            env=browser_environment,
        )
        try:
            context = browser.new_context(
                viewport={"width": 1440, "height": 900},
                accept_downloads=True,
                offline=True,
            )

            def block_network(route) -> None:
                scheme = urlsplit(route.request.url).scheme.lower()
                if scheme in {"http", "https", "ws", "wss", "ftp"}:
                    external_requests.append(route.request.url)
                    route.abort()
                else:
                    route.continue_()

            context.route("**/*", block_network)
            page = context.new_page()
            page.set_default_timeout(10_000)
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on(
                "console",
                lambda message: console_errors.append(message.text)
                if message.type == "error"
                else None,
            )
            page.goto(html_path.as_uri(), wait_until="load")
            if page.evaluate("navigator.onLine") is not False:
                raise AssertionError("浏览器上下文没有处于断网状态。")
            if urlsplit(page.url).scheme != "file":
                raise AssertionError(f"离线报告不是通过 file:// 打开的：{page.url}")

            expected_tables = read_rendered_tables(page)
            baseline_paths = download_tables(page, output_dir, "before-search")
            baseline_data = verify_downloads(
                baseline_paths, expected_tables, "搜索前"
            )
            verify_special_cells(baseline_data)
            print("通过：断网打开离线 HTML，并用 csv.reader 核对两张表的表头、行列和特殊单元格。")

            search = page.locator("#report-search-input")
            expect(search).to_be_visible()
            search_term = expected_tables[0][1][0].strip()
            if not search_term:
                raise AssertionError("第一张表首个数据单元格为空，无法进行正文搜索。")
            search.fill(search_term)
            expect(page.locator("article mark.report-search-match")).not_to_have_count(0)

            searched_paths = download_tables(page, output_dir, "after-search")
            searched_data = verify_downloads(
                searched_paths, expected_tables, "搜索后"
            )
            if searched_data != baseline_data:
                raise AssertionError("正文搜索后下载的 CSV 与搜索前内容不同。")
            print("通过：正文搜索产生高亮后重新下载，两张 CSV 均未被高亮标记污染。")

            if external_requests:
                raise AssertionError(f"离线页面尝试访问网络：{external_requests}")
            if page_errors:
                raise AssertionError(f"浏览器 pageerror：{page_errors}")
            if console_errors:
                raise AssertionError(f"浏览器 console.error：{console_errors}")
            context.close()
        finally:
            browser.close()
            browser_tmp_context.cleanup()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="保存离线 HTML 和四份 CSV 下载的目录；默认在 $TMPDIR 下新建目录",
    )
    arguments = parser.parse_args()
    report = ROOT / REPORT_PATH
    if not report.is_file():
        parser.error(f"找不到验收报告样例：{REPORT_PATH}")

    output_dir = (
        arguments.output_dir.expanduser().resolve()
        if arguments.output_dir
        else Path(tempfile.mkdtemp(prefix="report-offline-table-csv-"))
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    html_path = output_dir / "offline-report.offline.html"
    original_report = report.read_bytes()
    print(f"验收材料目录：{output_dir}", flush=True)
    export_report(html_path)
    if report.read_bytes() != original_report:
        raise AssertionError("离线 HTML 导出过程修改了输入报告。")
    verify_offline_downloads(html_path, output_dir)
    print(f"离线报告表格 CSV 冒烟通过。CSV 和 HTML 保存在 {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
