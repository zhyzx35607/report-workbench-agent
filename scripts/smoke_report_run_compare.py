#!/usr/bin/env python3
"""通过报告工作台正式界面生成、比较两份报告并验证 CSV 摘要导出。"""
from __future__ import annotations

import csv
import io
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
SOURCE_NAME = "字段变化合成.csv"
REPORTS = (
    ("字段变化基线报告", "销量,旧字段,稳定字段\n100,5,3\n200,7,4\n"),
    ("字段变化对照报告", "销量,新增字段,稳定字段\n120,11,3\n240,13,4\n"),
)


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
            if httpx.get(base_url, timeout=1).status_code == 200:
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
                raise RuntimeError(f"合成报告生成失败：{report.get('error') or report['status']}")
            return report
        time.sleep(0.2)
    raise RuntimeError("等待合成报告生成超时")


def run_browser_smoke(base_url: str, client: httpx.Client, workspace: str, output: Path) -> None:
    browser_root = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "~/.cache/ms-playwright")
    ).expanduser()
    cached = sorted(browser_root.glob("chromium-*/chrome-linux64/chrome"), reverse=True)
    cached += sorted(browser_root.glob("chromium-*/chrome-linux/chrome"), reverse=True)
    assert cached, f"未找到已缓存的 Chromium：{browser_root}；此脚本不会下载浏览器。"

    errors: list[str] = []
    report_ids: list[str] = []
    with sync_playwright() as playwright:
        temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
        temporary_parent.mkdir(parents=True, exist_ok=True)
        browser_tmp_context = tempfile.TemporaryDirectory(prefix="pw-", dir=temporary_parent)
        browser_environment = os.environ.copy()
        for variable in ("TMPDIR", "TMP", "TEMP"):
            browser_environment[variable] = browser_tmp_context.name
        browser = playwright.chromium.launch(
            headless=True,
            executable_path=str(cached[0]),
            env=browser_environment,
        )
        context = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1000})
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: errors.append(f"console.error: {message.text}")
            if message.type == "error"
            else None,
        )
        context.on(
            "response",
            lambda response: errors.append(f"HTTP {response.status} {response.url}")
            if response.status >= 500
            else None,
        )
        try:
            page.goto(base_url, wait_until="networkidle")
            for index, (title, content) in enumerate(REPORTS):
                if index:
                    page.locator("#new-report").click()
                page.locator("#title").fill(title)
                page.locator("#mode").select_option("rules")
                page.locator("#files").set_input_files(
                    {
                        "name": SOURCE_NAME,
                        "mimeType": "text/csv",
                        "buffer": content.encode("utf-8"),
                    }
                )
                expect(page.locator("#sources .source-chip")).to_have_count(1)
                with page.expect_response(
                    lambda response: response.request.method == "POST"
                    and response.url.endswith("/api/jobs")
                ) as created:
                    page.locator("#generate").click()
                assert created.value.status == 202, created.value.text()
                report_id = created.value.json()["id"]
                report_ids.append(report_id)
                saved_report = wait_for_report(client, report_id)
                assert saved_report["title"] == title
                assert saved_report["evidence"], f"报告缺少可比较的指标快照：{title}"

            left_id, right_id = report_ids
            page.locator("#refresh").click()
            expect(page.locator("#compare-left option").filter(has_text=REPORTS[0][0])).to_have_count(1)
            expect(page.locator("#compare-right option").filter(has_text=REPORTS[1][0])).to_have_count(1)
            page.locator("#compare-left").select_option(left_id)
            page.locator("#compare-right").select_option(right_id)
            page.locator("#compare").click()
            try:
                expect(page.locator("#comparison")).to_be_visible()
            except AssertionError as error:
                status = page.locator("#compare-status").inner_text()
                raise AssertionError(
                    f"正式界面未显示比较结果；界面状态：{status!r}；浏览器错误：{errors!r}"
                ) from error
            for status in ("added", "removed", "changed", "unchanged"):
                count = page.locator(
                    f'#comparison .metric-comparison-count[data-status="{status}"] strong'
                )
                expect(count).not_to_have_text("0")
            for status, column in (
                ("added", "新增字段"),
                ("removed", "旧字段"),
                ("changed", "销量"),
                ("unchanged", "稳定字段"),
            ):
                matching_rows = page.locator(f'#comparison tr[data-status="{status}"]').filter(
                    has_text=column
                )
                assert matching_rows.count() > 0, f"比较结果缺少{status}字段：{column}"

            with page.expect_download() as download_info:
                page.locator("#compare-export").click()
            download_info.value.save_as(str(output))
            with output.open(encoding="utf-8-sig", newline="") as exported:
                rows = list(csv.reader(exported))
            assert rows, "导出的字段变化摘要 CSV 为空"
            expected_header = [
                "record_type", "left_report_id", "left_report_title", "right_report_id",
                "right_report_title", "status", "count", "source", "table", "column",
                "metric", "left", "right", "delta",
            ]
            assert rows[0] == expected_header, f"导出 CSV 表头不符：{rows[0]!r}"

            summary_rows = [row for row in rows[1:] if row[0] == "summary"]
            summaries = {row[5]: row for row in summary_rows}
            assert len(summary_rows) == 4 and len(summaries) == 4, (
                f"CSV 汇总行应且仅应包含四类字段变化：{summary_rows!r}"
            )
            for status in ("added", "removed", "changed", "unchanged"):
                summary = summaries[status]
                assert summary[1:5] == [left_id, REPORTS[0][0], right_id, REPORTS[1][0]]
                assert int(summary[6]) > 0, f"CSV 摘要未记录{status}字段数量"

            field_rows = [row for row in rows[1:] if row[0] == "field"]
            assert all(row[1:5] == [left_id, REPORTS[0][0], right_id, REPORTS[1][0]] for row in field_rows), (
                "CSV 字段明细的报告标识或标题与所选报告不一致"
            )
            detail_keys = [(row[5], *row[7:11]) for row in field_rows]
            assert len(detail_keys) == len(set(detail_keys)), "CSV 字段明细包含重复记录"
            for status in ("added", "removed", "changed", "unchanged"):
                detail_count = sum(row[5] == status for row in field_rows)
                assert int(summaries[status][6]) == detail_count, (
                    f"CSV {status} 摘要数量与字段明细数量不一致："
                    f"{summaries[status][6]} != {detail_count}"
                )

            assert any(row[5] == "added" and row[9] == "新增字段" for row in field_rows)
            assert any(row[5] == "removed" and row[9] == "旧字段" for row in field_rows)
            assert any(row[5] == "changed" and row[9] == "销量" for row in field_rows)
            assert any(row[5] == "unchanged" and row[9] == "稳定字段" for row in field_rows)
            added_field = next(row for row in field_rows if row[5] == "added" and row[9] == "新增字段")
            removed_field = next(row for row in field_rows if row[5] == "removed" and row[9] == "旧字段")
            changed_field = next(row for row in field_rows if row[5] == "changed" and row[9] == "销量")
            unchanged_field = next(row for row in field_rows if row[5] == "unchanged" and row[9] == "稳定字段")
            assert added_field[11] == "" and added_field[12] != "", "新增字段左右值不符"
            assert removed_field[11] != "" and removed_field[12] == "", "减少字段左右值不符"
            assert changed_field[11] != changed_field[12] and changed_field[13] != "", "变化字段未导出左右值或差值"
            assert unchanged_field[11] == unchanged_field[12], "未变化字段左右值不一致"
            assert not errors, f"浏览器发生页面错误或服务端 5xx：{errors!r}"

            counts = {status: summaries[status][6] for status in summaries}
            print(f"正式界面生成并选择的报告：{left_id}（{REPORTS[0][0]}）→ {right_id}（{REPORTS[1][0]}）")
            print(f"导出文件：{output}")
            print(
                "导出 CSV 已核对报告标识、标题和字段摘要计数："
                + "、".join(f"{status}={counts[status]}" for status in (
                    "added", "removed", "changed", "unchanged"
                ))
            )
            csv_output = io.StringIO(newline="")
            csv.writer(csv_output, lineterminator="\n").writerows(rows)
            print("完整字段变化摘要 CSV（含表头、summary 和全部 field 明细）：")
            print(csv_output.getvalue().rstrip("\n"))
            print("实际下载文件：字段变化摘要 CSV；新增、减少、变化及未变化字段断言通过。")
        finally:
            context.close()
            browser.close()
            browser_tmp_context.cleanup()


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    workspace = str(uuid4())
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="report-run-compare-", dir=temporary_parent) as temporary:
        temporary_path = Path(temporary)
        server = start_server(temporary_path / "data", port)
        try:
            wait_for_server(server, base_url)
            with httpx.Client(
                base_url=base_url,
                headers={"X-Workspace-Id": workspace},
                timeout=httpx.Timeout(30, connect=5),
            ) as client:
                run_browser_smoke(base_url, client, workspace, temporary_path / "字段变化摘要.csv")
        finally:
            stop_server(server)
    print("报告字段变化与摘要导出冒烟通过；报告、下载文件和数据目录已自动清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
