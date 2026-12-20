#!/usr/bin/env python3
"""Verify the target-attainment workflow in a real browser and local server."""
from __future__ import annotations

import argparse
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
ACTUAL_CSV = """项目,实际值
未达目标,7.5
超额完成,12.5
零目标,4
仅有实际,3.25
实际为空,
目标为空时实际,2.5
"""
TARGET_CSV = """目标项目,目标值
未达目标,10
超额完成,10
零目标,0
仅有目标,6.75
实际为空,8
目标为空时实际,
"""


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
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith("REPORT_MODEL_")}
    environment["REPORT_DATA_DIR"] = str(data_dir)
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "report_workbench.app:app",
         "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT,
        env=environment,
        stdout=log_path.open("w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 120
        with httpx.Client(timeout=1, trust_env=False) as client:
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("本地报告服务启动失败")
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
        candidates = [Path(playwright.chromium.executable_path)]
        cache_roots = [Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
                       / "ms-playwright"]
        if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            cache_roots.insert(0, Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]).expanduser())
        for cache_root in cache_roots:
            candidates.extend(sorted(cache_root.glob("chromium-*/chrome-linux*/chrome"), reverse=True))
            candidates.extend(sorted(cache_root.glob("chromium_headless_shell-*/chrome-linux*/headless_shell"),
                                     reverse=True))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise RuntimeError("未找到已缓存的 Chromium；请用 --browser 指定本地可执行文件。")


def read_table_rows(page) -> dict[str, list[str]]:
    rows = {}
    for row in page.locator("#target-attainment-rows tr").all():
        values = [" ".join(value.split()) for value in row.locator("td").all_text_contents()]
        assert len(values) == 6, values
        rows[values[0]] = values
    return rows


def assert_unavailable_pair(row: list[str], *, expected_present: str, missing_index: int,
                            forbidden_rate: str) -> None:
    assert row[missing_index] in {"未记录", "—", "-", "（未记录）"}, row
    assert row[3] != forbidden_rate, row
    assert row[4] not in {"0", "0.0"}, row
    assert "未记录" in " ".join(row) or "不完整" in " ".join(row) or "缺失" in " ".join(row), row
    assert expected_present in row, row


def run_browser(base_url: str, browser_path: str | None, output_dir: Path,
                actual_path: Path, target_path: Path, input_hashes: dict[str, str]) -> None:
    workspace = str(uuid4())
    browser_errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True, executable_path=cached_browser(playwright, browser_path)
        )
        context = browser.new_context(
            viewport={"width": 1440, "height": 1050}, accept_downloads=True
        )
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("console", lambda message: browser_errors.append(
            f"console.error: {message.text}"
        ) if message.type == "error" else None)
        page.on("pageerror", lambda error: browser_errors.append(str(error)))
        page.on("response", lambda response: browser_errors.append(
            f"HTTP {response.status} {response.url}"
        ) if response.status >= 500 else None)
        try:
            page.goto(base_url, wait_until="networkidle")
            page.locator("#target-attainment-actual-file").set_input_files(actual_path)
            page.locator("#target-attainment-target-file").set_input_files(target_path)
            load_columns = page.locator("#target-attainment-load-columns")
            expect(load_columns).to_be_enabled()
            load_columns.click()
            expect(page.locator("#target-attainment-mapping")).to_be_visible()
            source_previews = page.locator("#target-attainment-source-previews")
            expect(source_previews).to_contain_text("实际文件")
            expect(source_previews).to_contain_text("目标文件")
            expect(source_previews).to_contain_text("未达目标")
            expect(source_previews).to_contain_text("7.5")
            expect(source_previews).to_contain_text("10")

            page.locator("#target-attainment-actual-key").select_option(label="项目")
            page.locator("#target-attainment-actual-metric").select_option(label="实际值")
            page.locator("#target-attainment-target-key").select_option(label="目标项目")
            page.locator("#target-attainment-target-metric").select_option(label="目标值")
            run_button = page.locator("#target-attainment-run")
            expect(run_button).to_be_enabled()
            run_button.click()
            expect(page.locator("#target-attainment-result")).to_be_visible()
            expect(page.locator("#target-attainment-status")).to_contain_text("已生成")

            rows = read_table_rows(page)
            assert set(rows) == {
                "未达目标", "超额完成", "零目标", "仅有实际", "仅有目标", "实际为空", "目标为空时实际"
            }, rows
            assert rows["未达目标"][1:5] == ["7.5", "10", "75%", "2.5"], rows["未达目标"]
            assert rows["超额完成"][1:5] == ["12.5", "10", "125%", "-2.5"], rows["超额完成"]
            assert rows["零目标"][1] == "4" and rows["零目标"][2] == "0", rows["零目标"]
            assert rows["零目标"][3] in {"目标为 0，比例不可计算", "目标为0，比例不可计算", "不适用", "—"}, rows["零目标"]
            assert rows["零目标"][4] == "-4", rows["零目标"]
            assert_unavailable_pair(rows["仅有实际"], expected_present="3.25", missing_index=2,
                                    forbidden_rate="0%")
            assert_unavailable_pair(rows["仅有目标"], expected_present="6.75", missing_index=1,
                                    forbidden_rate="0%")
            assert_unavailable_pair(rows["实际为空"], expected_present="8", missing_index=1,
                                    forbidden_rate="0%")
            assert_unavailable_pair(rows["目标为空时实际"], expected_present="2.5", missing_index=2,
                                    forbidden_rate="目标为 0，比例不可计算")

            preview = page.locator("#target-attainment-markdown-preview").inner_text()
            for marker in ("未达目标", "75%", "超额完成", "125%", "零目标", "仅有实际", "仅有目标"):
                assert marker in preview, f"Markdown 预览缺少 {marker!r}"
            page.locator("#target-attainment").screenshot(
                path=str(output_dir / "target-attainment-result.png")
            )

            for button_id, filename, markers in (
                ("target-attainment-export-md", "target-attainment-report.md",
                 (
                     "| 未达目标 | 7.5 | 10 | 75% | 2.5 | 低于目标 |",
                     "| 超额完成 | 12.5 | 10 | 125% | -2.5 | 超额完成 |",
                     "| 零目标 | 4 | 0 | 不适用 | -4 | 目标为零，达成率不适用 |",
                     "| 仅有实际 | 3.25 | 未记录 | 不适用 | 未记录 | 缺少目标值 |",
                     "| 实际为空 | 未记录 | 8 | 不适用 | 未记录 | 数值缺失 |",
                     "| 目标为空时实际 | 2.5 | 未记录 | 不适用 | 未记录 | 数值缺失 |",
                     "| 仅有目标 | 未记录 | 6.75 | 不适用 | 未记录 | 缺少实际值 |",
                 )),
                ("target-attainment-export-html", "target-attainment-report.html",
                 (
                     "<!doctype html",
                     "7.5", "10", "75%", "2.5", "低于目标",
                     "12.5", "125%", "-2.5", "超额完成",
                     "4", "0", "不适用", "-4", "目标为零，达成率不适用",
                     "3.25", "6.75", "未记录", "缺少目标值", "缺少实际值", "数值缺失",
                 )),
            ):
                with page.expect_download() as download_info:
                    page.locator(f"#{button_id}").click()
                download_info.value.save_as(str(output_dir / filename))
                content = (output_dir / filename).read_text(encoding="utf-8")
                checked_content = content.lower() if filename.endswith(".html") else content
                for marker in markers:
                    assert marker.lower() in checked_content, f"{filename} 缺少 {marker!r}"

            assert not browser_errors, browser_errors
        finally:
            context.close()
            browser.close()

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="已安装的 Chromium 可执行文件路径")
    parser.add_argument("--output-dir", type=Path,
                        help="持久保存 CSV、截图、下载文件和服务日志的目录")
    args = parser.parse_args()

    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    output_dir = args.output_dir or temporary_parent / f"target-attainment-smoke-{uuid4()}"
    output_dir = output_dir.expanduser().resolve()
    if output_dir.exists() and (
        not output_dir.is_dir() or any(output_dir.iterdir())
    ):
        parser.error(f"输出目录已存在且非空，为保护现有文件已停止：{output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    actual_path = output_dir / "actual.csv"
    target_path = output_dir / "target.csv"
    actual_path.write_text(ACTUAL_CSV, encoding="utf-8", newline="")
    target_path.write_text(TARGET_CSV, encoding="utf-8", newline="")
    input_hashes = {
        actual_path.name: hashlib.sha256(actual_path.read_bytes()).hexdigest(),
        target_path.name: hashlib.sha256(target_path.read_bytes()).hexdigest(),
    }
    data_dir = output_dir / "report-data"
    port = available_port()
    base_url = f"http://127.0.0.1:{port}"
    process = None
    try:
        process = start_server(data_dir, port, output_dir / "uvicorn.log")
        run_browser(base_url, args.browser, output_dir, actual_path, target_path, input_hashes)
    finally:
        if process is not None:
            stop_server(process)
        after_hashes = {
            actual_path.name: hashlib.sha256(actual_path.read_bytes()).hexdigest(),
            target_path.name: hashlib.sha256(target_path.read_bytes()).hexdigest(),
        }
        assert after_hashes == input_hashes, {"before": input_hashes, "after": after_hashes}
        print(f"冒烟测试工件目录：{output_dir}")

    print("目标达成真实浏览器冒烟通过；已保存以下文件：")
    for filename in (
        "actual.csv",
        "target.csv",
        "target-attainment-result.png",
        "target-attainment-report.md",
        "target-attainment-report.html",
        "uvicorn.log",
    ):
        print(f"  {output_dir / filename}")
    print(f"CSV SHA-256：{json.dumps(input_hashes, ensure_ascii=False, sort_keys=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
