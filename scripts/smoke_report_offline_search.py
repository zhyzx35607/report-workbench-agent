#!/usr/bin/env python3
"""通过正式 CLI 和断网 Chromium 验证离线报告正文搜索，保留截图与 JSON。"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import traceback
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = Path("examples/offline_report/report.md")
TITLE = "试点服务经营复盘报告（公开合成示例）"
MATCHES = "mark.report-search-match"
CURRENT = "mark.report-search-current"


def cached_chromium(preferred_path: str) -> Path:
    browser_root = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "~/.cache/ms-playwright")
    ).expanduser()
    candidates = [
        Path(preferred_path),
        *sorted(browser_root.glob("chromium-*/chrome-linux*/chrome"), reverse=True),
    ]
    for name in ("google-chrome", "chromium", "chromium-browser", "google-chrome-stable"):
        executable = shutil.which(name)
        if executable:
            candidates.append(Path(executable))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise RuntimeError("未找到已安装的 Chromium 或 Chrome；脚本不会下载浏览器。")


def export_report(markdown_path: Path, output_path: Path, result: dict) -> None:
    command = [
        sys.executable,
        "-m",
        "report_workbench",
        "export-report",
        str(markdown_path),
        "--format",
        "offline-html",
        "--output",
        str(output_path),
    ]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH")) if part
    )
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
    result["exports"].append({
        "command": command,
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    })
    assert completed.returncode == 0, f"CLI 导出失败：{completed.stderr}"
    assert output_path.is_file(), f"CLI 未生成离线 HTML：{output_path}"


def record_check(result: dict, name: str, **details) -> None:
    result["checks"].append({"name": name, "passed": True, **details})
    print(f"通过：{name}")


def screenshot(page, output_dir: Path, filename: str, result: dict) -> None:
    page.screenshot(path=str(output_dir / filename), animations="disabled")
    result["screenshots"].append(filename)


def remember_document(page) -> str:
    page.evaluate("""() => {
        const walker = document.createTreeWalker(document.querySelector('article'));
        window.__offlineSearchOriginalNodes = [walker.currentNode];
        while (walker.nextNode()) window.__offlineSearchOriginalNodes.push(walker.currentNode);
    }""")
    return page.locator("article").inner_html()


def assert_restored(page, original_html: str) -> None:
    expect(page.locator(MATCHES)).to_have_count(0)
    assert page.locator("article").inner_html() == original_html, "清空后正文 DOM 内容改变"
    assert page.evaluate(
        "window.__offlineSearchOriginalNodes.every(node => node.isConnected)"
    ), "清空后原始 DOM 节点未还原"
    expect(page.locator("#report-search-input")).to_have_value("")
    expect(page.locator("#report-search-status")).to_have_text("输入关键词搜索正文")
    for identifier in ("prev", "next", "clear"):
        expect(page.locator(f"#report-search-{identifier}")).to_be_disabled()


def assert_current(page, index: int, total: int) -> None:
    expect(page.locator("#report-search-status")).to_have_text(f"第 {index} / {total} 处")
    expect(page.locator(MATCHES)).to_have_count(total)
    expect(page.locator(CURRENT)).to_have_count(1)
    active_index = page.locator(MATCHES).evaluate_all(
        "elements => elements.findIndex(element => element.classList.contains('report-search-current'))"
    )
    assert active_index == index - 1, (active_index, index)
    expect(page.locator(CURRENT)).to_be_in_viewport()


def verify_search(page, html_path: Path, output_dir: Path, result: dict) -> None:
    page.goto(html_path.as_uri(), wait_until="load")
    expect(page).to_have_title(TITLE)
    assert page.evaluate("navigator.onLine") is False, "浏览器没有真正断网"
    original_html = remember_document(page)
    search = page.locator("#report-search-input")
    status = page.locator("#report-search-status")
    previous = page.locator("#report-search-prev")
    following = page.locator("#report-search-next")
    clear = page.locator("#report-search-clear")
    expect(search).to_be_visible()
    assert_restored(page, original_html)
    record_check(result, "file:// 打开且浏览器上下文断网", protocol=urlsplit(page.url).scheme)

    search.fill("营业收入")
    assert_current(page, 1, 3)
    expect(previous).to_be_enabled()
    expect(following).to_be_enabled()
    screenshot(page, output_dir, "search-matches.png", result)
    previous.click()
    assert_current(page, 3, 3)
    screenshot(page, output_dir, "search-wrap.png", result)
    following.click()
    assert_current(page, 1, 3)
    following.click()
    assert_current(page, 2, 3)
    previous.click()
    assert_current(page, 1, 3)
    record_check(result, "重复中文关键词与上一处下一处循环", keyword="营业收入", count=3)

    search.fill("")
    assert_restored(page, original_html)
    record_check(result, "清空输入框后恢复原始 DOM 与文本节点")

    search.fill("记录口径")
    assert_current(page, 1, 3)
    expect(page.locator(f"nav.report-toc {MATCHES}")).to_have_count(0)
    expect(page.locator(f"#report-search-tools {MATCHES}")).to_have_count(0)
    record_check(result, "只检索正文，不改动目录和工具栏", keyword="记录口径", count=3)

    search.fill("净利润")
    assert_current(page, 1, 1)
    expect(page.locator(f"article table {CURRENT}")).to_have_text("净利润")
    screenshot(page, output_dir, "search-table.png", result)
    record_check(result, "表格中文命中", keyword="净利润", count=1)

    search.fill("离线复核样例")
    assert_current(page, 1, 1)
    expect(page.locator(f"article pre code {CURRENT}")).to_have_text("离线复核样例")
    screenshot(page, output_dir, "search-code.png", result)
    record_check(result, "代码块中文命中", keyword="离线复核样例", count=1)

    search.fill("不存在的中文检索词")
    expect(page.locator(MATCHES)).to_have_count(0)
    expect(status).to_have_text("未找到匹配内容（0 处）")
    expect(previous).to_be_disabled()
    expect(following).to_be_disabled()
    expect(clear).to_be_enabled()
    screenshot(page, output_dir, "search-no-matches.png", result)
    record_check(result, "无匹配时显示中文提示且禁用导航", status=status.inner_text())

    search.fill("营业收入")
    assert_current(page, 1, 3)
    clear.click()
    assert_restored(page, original_html)
    record_check(result, "点击清空按钮后恢复原始 DOM 与文本节点")

    duplicate_links = page.locator("nav.report-toc a").filter(has_text="记录口径")
    expect(duplicate_links).to_have_count(2)
    first_href = duplicate_links.nth(0).get_attribute("href")
    second_href = duplicate_links.nth(1).get_attribute("href")
    assert first_href and second_href and first_href != second_href
    duplicate_links.nth(1).click()
    target_id = unquote(second_href.removeprefix("#"))
    assert unquote(urlsplit(page.url).fragment) == target_id
    target = page.locator("article h3").filter(has_text="记录口径").nth(1)
    expect(target).to_have_attribute("id", target_id)
    expect(target).to_be_in_viewport()
    assert_restored(page, original_html)
    screenshot(page, output_dir, "search-cleared-toc.png", result)
    record_check(result, "清空后重复标题目录仍跳转到正确章节", target=target_id)


def verify_inline_search(page, output_dir: Path, result: dict) -> None:
    with tempfile.TemporaryDirectory(prefix="report-search-inline-") as temporary:
        temporary_dir = Path(temporary)
        markdown_path = temporary_dir / "inline.md"
        html_path = temporary_dir / "inline.offline.html"
        markdown_path.write_text(
            "# 跨内联元素合成样例\n\n跨**内联**元素检索，保留 *排版* 与 `代码`。\n",
            encoding="utf-8",
        )
        export_report(markdown_path, html_path, result)
        page.goto(html_path.as_uri(), wait_until="load")
        original_html = remember_document(page)
        page.locator("#report-search-input").fill("跨内联元素检索")
        expect(page.locator("#report-search-status")).to_have_text("第 1 / 1 处")
        expect(page.locator(MATCHES)).to_have_count(3)
        expect(page.locator(CURRENT)).to_have_count(3)
        expect(page.locator(f"article strong {CURRENT}")).to_have_text("内联")
        matched_text = "".join(page.locator(MATCHES).all_text_contents())
        assert matched_text == "跨内联元素检索", matched_text
        page.locator("#report-search-next").click()
        expect(page.locator("#report-search-status")).to_have_text("第 1 / 1 处")
        screenshot(page, output_dir, "search-inline.png", result)
        page.locator("#report-search-clear").click()
        assert_restored(page, original_html)
        record_check(result, "跨内联元素连续短语计为一处且可完整还原", count=1, mark_fragments=3)


def run_smoke(output_dir: Path, result: dict) -> None:
    report_path = ROOT / REPORT_PATH
    original_report = report_path.read_bytes()
    html_path = output_dir / "offline-report.offline.html"
    export_report(REPORT_PATH, html_path, result)
    assert report_path.read_bytes() == original_report, "导出过程修改了输入报告"
    record_check(result, "正式 CLI 导出且不修改输入报告")

    with sync_playwright() as playwright:
        executable = cached_chromium(playwright.chromium.executable_path)
        browser = playwright.chromium.launch(headless=True, executable_path=str(executable))
        result["browser"] = {"version": browser.version, "executable": str(executable)}
        try:
            context = browser.new_context(viewport={"width": 1440, "height": 900}, offline=True)
            try:
                events = result["browser_events"]

                def external_request(request) -> None:
                    if urlsplit(request.url).scheme.lower() not in {"file", "data", "blob", "about"}:
                        events["external_requests"].append({
                            "url": request.url,
                            "method": request.method,
                            "resource_type": request.resource_type,
                        })

                def block_network(route) -> None:
                    if urlsplit(route.request.url).scheme.lower() in {"http", "https", "ws", "wss", "ftp"}:
                        route.abort()
                    else:
                        route.continue_()

                context.on("request", external_request)
                context.route("**/*", block_network)
                page = context.new_page()
                page.set_default_timeout(10_000)
                page.on("pageerror", lambda error: events["page_errors"].append(str(error)))
                page.on(
                    "console",
                    lambda message: events["console_errors"].append(message.text)
                    if message.type == "error" else None,
                )
                verify_search(page, html_path, output_dir, result)
                verify_inline_search(page, output_dir, result)
                for event_type, values in events.items():
                    assert not values, f"浏览器 {event_type}：{values}"
                record_check(result, "无 console.error、pageerror 或外部请求", **events)
            finally:
                context.close()
        finally:
            browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path,
        help="保留离线 HTML、脱敏截图和完整运行 JSON 的目录；默认在 $TMPDIR 下新建目录",
    )
    arguments = parser.parse_args()
    output_dir = (
        arguments.output_dir.expanduser().resolve()
        if arguments.output_dir else Path(tempfile.mkdtemp(prefix="report-offline-search-"))
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    result = {
        "passed": False,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "source": REPORT_PATH.as_posix(),
        "offline": True,
        "exports": [],
        "checks": [],
        "screenshots": [],
        "browser_events": {"console_errors": [], "page_errors": [], "external_requests": []},
    }
    try:
        run_smoke(output_dir, result)
        result["passed"] = True
    except Exception:
        result["error"] = traceback.format_exc()
        print(result["error"], file=sys.stderr)
    result["finished_at"] = datetime.now(timezone.utc).isoformat()
    serialized = json.dumps(result, ensure_ascii=False, indent=2)
    replacements = {
        str(output_dir): "$OUTPUT_DIR",
        str(ROOT): "$REPO",
        str(Path(sys.executable).parent.parent): "$PYTHON_ENV",
        tempfile.gettempdir(): "$TMPDIR",
        str(Path.home()): "$HOME",
    }
    for location in sorted(replacements, key=len, reverse=True):
        serialized = serialized.replace(location, replacements[location])
    result_path = output_dir / "search-smoke-result.json"
    result_path.write_text(serialized + "\n", encoding="utf-8")
    print(f"验收材料：{output_dir}")
    print(f"完整运行 JSON：{result_path}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
