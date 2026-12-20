#!/usr/bin/env python3
"""Verify the grouped CSV comparison workflow in Chromium and the local app."""
from __future__ import annotations

import hashlib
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from report_workbench_agent.cli_i18n import ChineseArgumentParser

PREVIOUS_CSV = (
    "分组,金额\n"
    "组甲,60\n"
    "组甲,40\n"
    "组乙,30\n"
    "组乙,50\n"
    "零基线,0\n"
    "零基线,0\n"
    "仅基期组,3\n"
    "仅基期组,4\n"
    "增幅更高组,15\n"
    "增幅更高组,25\n"
    "降幅更高组,120\n"
    "降幅更高组,80\n"
)
CURRENT_CSV = (
    "类别,收入\n"
    "组甲,70\n"
    "组甲,55\n"
    "组乙,25\n"
    "组乙,35\n"
    "零基线,4\n"
    "零基线,6\n"
    "仅对比期组,5\n"
    "仅对比期组,7\n"
    "增幅更高组,40\n"
    "增幅更高组,60\n"
    "降幅更高组,60\n"
    "降幅更高组,40\n"
)
REPORT_TITLE = "期间分组对比浏览器冒烟"


def available_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def start_server(data_dir: Path, port: int, log_path: Path) -> subprocess.Popen:
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith("REPORT_MODEL_")
    }
    environment["REPORT_DATA_DIR"] = str(data_dir)
    with log_path.open("w", encoding="utf-8") as log_file:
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
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 120
        with httpx.Client(timeout=1, trust_env=False) as client:
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("本地报告服务启动失败，请检查 uvicorn.log")
                try:
                    if client.get(base_url).status_code == 200:
                        return process
                except httpx.HTTPError:
                    time.sleep(0.2)
        raise RuntimeError("等待本地报告服务启动超时")
    except Exception:
        stop_server(process)
        raise


def cached_browser(playwright, override: str | None) -> str:
    if override:
        candidates = [Path(override).expanduser()]
    else:
        candidates = []
        cache_roots = [
            Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
            / "ms-playwright"
        ]
        if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            cache_roots.insert(
                0, Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]).expanduser()
            )
        for cache_root in cache_roots:
            candidates.extend(
                sorted(
                    cache_root.glob(
                        "chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"
                    ),
                    reverse=True,
                )
            )
            candidates.extend(
                sorted(cache_root.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            )
            candidates.extend(
                sorted(
                    cache_root.glob(
                        "chromium_headless_shell-*/chrome-linux*/headless_shell"
                    ),
                    reverse=True,
                )
            )
        candidates.append(Path(playwright.chromium.executable_path))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise RuntimeError("未找到已缓存的 Chromium；请用 --browser 指定本地可执行文件。")


def assert_markers(content: str, filename: str, markers: tuple[str, ...]) -> None:
    for marker in markers:
        assert marker in content, f"{filename} 缺少 {marker!r}"


def markdown_table_rows(markdown: str, section: str) -> list[str]:
    section_start = markdown.index(f"## {section}\n")
    section_lines = markdown[section_start:].splitlines()
    header_index = next(
        index for index, line in enumerate(section_lines) if line.startswith("| ")
    )
    rows = []
    for line in section_lines[header_index + 2 :]:
        if not line.startswith("| "):
            break
        rows.append(line)
    return rows


def html_table_rows(table) -> list[list[str]]:
    return [
        row.locator("th, td").all_text_contents()
        for row in table.locator("tr").all()
    ]


def run_browser(
    base_url: str,
    browser_path: str | None,
    output_dir: Path,
    previous_path: Path,
    current_path: Path,
) -> None:
    workspace = str(uuid4())
    browser_errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            executable_path=cached_browser(playwright, browser_path),
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 1050}, accept_downloads=True
        )
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        def monitor_page(monitored_page) -> None:
            monitored_page.set_default_timeout(30_000)
            monitored_page.on(
                "console",
                lambda message: browser_errors.append(
                    f"console.error on {monitored_page.url}: {message.text} "
                    f"({message.location})"
                )
                if message.type == "error"
                else None,
            )
            monitored_page.on("pageerror", lambda error: browser_errors.append(str(error)))
            monitored_page.on(
                "requestfailed",
                lambda request: browser_errors.append(
                    f"request failed: {request.url} ({request.failure})"
                ),
            )
            monitored_page.on(
                "response",
                lambda response: browser_errors.append(
                    f"HTTP {response.status} {response.url} "
                    f"(page {monitored_page.url})"
                )
                if response.status >= 400
                else None,
            )

        context.on("page", monitor_page)
        page = context.new_page()
        try:
            page.goto(base_url, wait_until="networkidle")
            page.locator("#grouped-csv-comparison-previous-file").set_input_files(previous_path)
            page.locator("#grouped-csv-comparison-current-file").set_input_files(current_path)
            load_columns = page.locator("#grouped-csv-comparison-load-columns")
            expect(load_columns).to_be_enabled()
            load_columns.click()

            mapping = page.locator("#grouped-csv-comparison-mapping")
            expect(mapping).to_be_visible()
            page.locator("#grouped-csv-comparison-previous-group").select_option(label="分组")
            page.locator("#grouped-csv-comparison-previous-metric").select_option(label="金额")
            page.locator("#grouped-csv-comparison-current-group").select_option(label="类别")
            page.locator("#grouped-csv-comparison-current-metric").select_option(label="收入")
            page.locator("#grouped-csv-comparison-title").fill(REPORT_TITLE)
            compare_button = page.locator("#grouped-csv-comparison-run")
            expect(compare_button).to_be_enabled()
            compare_button.click()

            result = page.locator("#grouped-csv-comparison-result")
            expect(result).to_be_visible()
            expect(page.locator("#grouped-csv-comparison-status")).to_contain_text(
                "分组对比已生成，报告已保存"
            )
            result_rows = page.locator("#grouped-csv-comparison-rows tr")
            expect(result_rows).to_have_count(7)
            rows_by_group = {}
            for row in result_rows.all():
                cells = row.locator("td").all_text_contents()
                rows_by_group[cells[0]] = cells
            expected_matched_rows = {
                "组甲": [
                    "组甲", "100", "125", "25", "25%", "上升", "有变化", "—", "0 / 0"
                ],
                "组乙": [
                    "组乙", "80", "60", "-20", "-25%", "下降", "有变化", "—", "0 / 0"
                ],
                "零基线": [
                    "零基线", "0", "10", "10", "无法计算（基期合计为零）", "上升",
                    "有变化", "—", "0 / 0"
                ],
                "增幅更高组": [
                    "增幅更高组", "40", "100", "60", "150%", "上升", "有变化", "—", "0 / 0"
                ],
                "降幅更高组": [
                    "降幅更高组", "200", "100", "-100", "-50%", "下降", "有变化", "—", "0 / 0"
                ],
            }
            expected_result_rows = {
                **expected_matched_rows,
                "仅对比期组": [
                    "仅对比期组", "未记录", "12", "无法比较", "不适用（新增分组）",
                    "无法比较", "新增", "基期", "0 / 0",
                ],
                "仅基期组": [
                    "仅基期组", "7", "未记录", "无法比较", "不适用（移除分组）",
                    "无法比较", "移除", "对比期", "0 / 0",
                ],
            }
            assert rows_by_group == expected_result_rows, rows_by_group

            def ranking(list_id: str) -> list[tuple[str, str]]:
                return [
                    (item.locator("span").inner_text(), item.locator("strong").inner_text())
                    for item in page.locator(f"#{list_id} li").all()
                ]

            assert ranking("grouped-csv-comparison-increases") == [
                ("增幅更高组", "+60"), ("组甲", "+25"), ("零基线", "+10")
            ]
            assert ranking("grouped-csv-comparison-decreases") == [
                ("降幅更高组", "-100"), ("组乙", "-20")
            ]
            assert ranking("grouped-csv-comparison-one-sided") == [
                ("仅对比期组", "对比期 12")
            ]
            assert ranking("grouped-csv-comparison-removals") == [
                ("仅基期组", "基期 7")
            ]
            result.screenshot(path=str(output_dir / "grouped-csv-comparison-result.png"))
            print("Chromium：多行分组汇总、逐行结果及增减排序校验通过。", flush=True)

            with page.expect_popup() as preview_info:
                page.locator("#grouped-csv-comparison-preview-report").click()
            report_preview = preview_info.value
            expect(report_preview.locator("body")).to_contain_text(REPORT_TITLE)
            preview_text = report_preview.locator("body").inner_text()
            assert_markers(
                preview_text,
                "报告预览",
                ("匹配分组", "组甲", "125", "零基线", "新增分组", "移除分组", "仅对比期组", "仅基期组"),
            )
            preview_tables = report_preview.locator("table")
            expect(preview_tables).to_have_count(3)
            preview_matched, preview_additions, preview_removals = preview_tables.all()
            expected_report_matched_rows = {
                group: expected[:7] + ["0", "0"]
                for group, expected in expected_matched_rows.items()
            }
            expected_report_matched_rows["零基线"][4] = "不可计算（基期值为零）"
            expected_preview_matched = [
                [
                    "分组", "基期合计（previous.csv）", "对比期合计（current.csv）", "差异",
                    "变化率", "方向", "状态", "基期指标跳过行", "对比期指标跳过行",
                ],
                *[
                    expected_report_matched_rows[group]
                    for group in sorted(expected_report_matched_rows)
                ],
            ]
            assert html_table_rows(preview_matched) == expected_preview_matched
            assert html_table_rows(preview_additions) == [
                ["分组", "对比期合计", "差值", "变化率"],
                ["仅对比期组", "12", "—", "不适用（新增或移除）"],
            ]
            assert html_table_rows(preview_removals) == [
                ["分组", "基期合计", "差值", "变化率"],
                ["仅基期组", "7", "—", "不适用（新增或移除）"],
            ]
            report_preview.close()

            with page.expect_download() as download_info:
                page.locator("#grouped-csv-comparison-export-md").click()
            download_info.value.save_as(str(output_dir / "grouped-csv-comparison-report.md"))

            markdown_path = output_dir / "grouped-csv-comparison-report.md"
            markdown = markdown_path.read_text(encoding="utf-8")
            assert_markers(
                markdown,
                markdown_path.name,
                (
                    "来源文件：previous.csv（基期，分组字段：分组，指标字段：金额）",
                    "current.csv（对比期，分组字段：类别，指标字段：收入）",
                ),
            )
            expected_markdown_rows = {
                "组甲": "| 组甲 | 100 | 125 | 25 | 25% | 上升 | 有变化 | 0 | 0 |",
                "组乙": "| 组乙 | 80 | 60 | -20 | -25% | 下降 | 有变化 | 0 | 0 |",
                "零基线": "| 零基线 | 0 | 10 | 10 | 不可计算（基期值为零） | 上升 | 有变化 | 0 | 0 |",
                "增幅更高组": "| 增幅更高组 | 40 | 100 | 60 | 150% | 上升 | 有变化 | 0 | 0 |",
                "降幅更高组": "| 降幅更高组 | 200 | 100 | -100 | -50% | 下降 | 有变化 | 0 | 0 |",
            }
            assert markdown_table_rows(markdown, "匹配分组") == [
                expected_markdown_rows[group] for group in sorted(expected_markdown_rows)
            ]
            assert markdown_table_rows(markdown, "新增分组") == [
                "| 仅对比期组 | 12 | — | 不适用（新增或移除） |"
            ]
            assert markdown_table_rows(markdown, "移除分组") == [
                "| 仅基期组 | 7 | — | 不适用（新增或移除） |"
            ]
            expect(page.locator("#grouped-csv-comparison-status")).to_contain_text(
                "Markdown 报告已下载"
            )
            print("Markdown 下载及全部匹配、新增、移除分组逐项校验通过。", flush=True)

            with page.expect_download() as download_info:
                page.locator("#grouped-csv-comparison-export-offline-html").click()
            download_info.value.save_as(
                str(output_dir / "grouped-csv-comparison-report.offline.html")
            )
            expect(page.locator("#grouped-csv-comparison-status")).to_contain_text(
                "独立 HTML 报告已下载"
            )

            offline_html_path = output_dir / "grouped-csv-comparison-report.offline.html"
            offline_html = offline_html_path.read_text(encoding="utf-8")
            assert_markers(
                offline_html.lower(),
                offline_html_path.name,
                ("<!doctype html", REPORT_TITLE.lower()),
            )
            assert_markers(
                offline_html,
                offline_html_path.name,
                ("组甲", "125", "零基线", "不可计算（基期值为零）", "新增分组", "移除分组", "仅对比期组", "仅基期组"),
            )
            offline_requests: list[str] = []
            offline_context = browser.new_context(
                viewport={"width": 1440, "height": 1050}, offline=True
            )
            try:
                offline_context.on("page", monitor_page)
                offline_context.on(
                    "request",
                    lambda request: offline_requests.append(request.url)
                    if request.url.startswith(("http://", "https://"))
                    else None,
                )
                offline_page = offline_context.new_page()
                offline_page.goto(offline_html_path.as_uri(), wait_until="networkidle")
                expect(offline_page.locator("body")).to_contain_text(REPORT_TITLE)
                offline_text = offline_page.locator("body").inner_text()
                assert_markers(
                    offline_text,
                    "离线打开的 HTML",
                    (
                        "匹配分组",
                        "来源文件：previous.csv（基期，分组字段：分组，指标字段：金额）；current.csv（对比期，分组字段：类别，指标字段：收入）。",
                        "汇总口径：分别按分组汇总指标字段之和后进行比较。",
                        "差值 = 对比期合计 − 基期合计；变化率 = 差值 ÷ 基期合计。基期合计为 0 时变化率不可计算；只在一个期间出现的分组不计算差值或变化率。",
                    ),
                )
                offline_tables = offline_page.locator("table")
                expect(offline_tables).to_have_count(3)
                matched_table, additions_table, removals_table = offline_tables.all()
                assert matched_table.locator("thead th").all_text_contents() == [
                    "分组",
                    "基期合计（previous.csv）",
                    "对比期合计（current.csv）",
                    "差异",
                    "变化率",
                    "方向",
                    "状态",
                    "基期指标跳过行",
                    "对比期指标跳过行",
                ]
                offline_rows = {}
                for row in matched_table.locator("tbody tr").all():
                    cells = row.locator("td").all_text_contents()
                    offline_rows[cells[0]] = cells
                expect(matched_table.locator("tbody tr")).to_have_count(5)
                assert offline_rows == expected_report_matched_rows, offline_rows
                assert additions_table.locator("thead th").all_text_contents() == [
                    "分组", "对比期合计", "差值", "变化率"
                ]
                assert [
                    row.locator("td").all_text_contents()
                    for row in additions_table.locator("tbody tr").all()
                ] == [["仅对比期组", "12", "—", "不适用（新增或移除）"]]
                assert removals_table.locator("thead th").all_text_contents() == [
                    "分组", "基期合计", "差值", "变化率"
                ]
                assert [
                    row.locator("td").all_text_contents()
                    for row in removals_table.locator("tbody tr").all()
                ] == [["仅基期组", "7", "—", "不适用（新增或移除）"]]
                assert offline_page.url.startswith("file://"), offline_page.url
                offline_page.screenshot(
                    path=str(output_dir / "grouped-csv-comparison-offline.png"), full_page=True
                )
            finally:
                offline_context.close()
            assert not offline_requests, offline_requests
            assert not browser_errors, browser_errors
            print("离线表格核验通过：组甲差值25、变化率25%；组乙差值-20、变化率-25%。", flush=True)
            print("Markdown 与独立 HTML 下载、断网打开均通过；离线 HTTP(S) 请求、浏览器错误、失败请求与 HTTP 5xx 均为 0。", flush=True)
        finally:
            context.close()
            browser.close()


def main() -> int:
    parser = ChineseArgumentParser(description="用 Chromium 验证双期 CSV 对比、预览和离线导出。")
    parser.add_argument("--browser", help="已缓存或安装的 Chromium 可执行文件路径")
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="持久保存 CSV、截图、下载文件和服务日志的目录",
    )
    args = parser.parse_args()

    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    output_dir = args.output_dir or temporary_parent / f"grouped-csv-comparison-smoke-{uuid4()}"
    output_dir = output_dir.expanduser().resolve()
    if output_dir.exists() and (
        not output_dir.is_dir() or any(output_dir.iterdir())
    ):
        parser.error(f"输出目录已存在且非空，为保护现有文件已停止：{output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)

    previous_path = output_dir / "previous.csv"
    current_path = output_dir / "current.csv"
    previous_path.write_text(PREVIOUS_CSV, encoding="utf-8", newline="")
    current_path.write_text(CURRENT_CSV, encoding="utf-8", newline="")
    input_hashes = {
        previous_path.name: hashlib.sha256(previous_path.read_bytes()).hexdigest(),
        current_path.name: hashlib.sha256(current_path.read_bytes()).hexdigest(),
    }
    data_dir = output_dir / "report-data"
    data_dir.mkdir()
    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
    process = None
    try:
        process = start_server(data_dir, port, output_dir / "uvicorn.log")
        run_browser(
            base_url,
            args.browser,
            output_dir,
            previous_path,
            current_path,
        )
    finally:
        if process is not None:
            stop_server(process)
        after_hashes = {
            previous_path.name: hashlib.sha256(previous_path.read_bytes()).hexdigest(),
            current_path.name: hashlib.sha256(current_path.read_bytes()).hexdigest(),
        }
        assert after_hashes == input_hashes, {
            "before": input_hashes,
            "after": after_hashes,
        }
        print(f"冒烟测试工件目录：{output_dir}")

    print("分组 CSV 对比真实浏览器冒烟通过；已保存以下文件：")
    for filename in (
        "previous.csv",
        "current.csv",
        "grouped-csv-comparison-result.png",
        "grouped-csv-comparison-offline.png",
        "grouped-csv-comparison-report.md",
        "grouped-csv-comparison-report.offline.html",
        "uvicorn.log",
    ):
        print(f"  {output_dir / filename}")
    print(f"CSV SHA-256：{json.dumps(input_hashes, ensure_ascii=False, sort_keys=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
