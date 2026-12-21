#!/usr/bin/env python3
"""通过已安装 CLI 导出节选，在断网 Chromium 中验证目录与正文搜索。"""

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
SOURCE = ROOT / "examples/selected_chapters/report.md"
SELECTION = ("4", "1.1", "1", "1")
SELECTED_HEADINGS = ["试点概况", "统计口径", "复核样例", "复盘记录"]
TOC_HEADINGS = ["试点概况", "统计口径", "复核样例", "复盘记录"]
EXCLUDED_MARKERS = ["首轮复盘发现纸质记录仍需补录", "旧版登记表已经归档"]
INLINE_IMAGE_ALT = "内嵌示例图"
REMOTE_IMAGE_ALT = "远程示例图"
REMOTE_IMAGE_URL = "https://example.invalid/selected-chapters.png"
MATCHES = "mark.report-search-match"
CURRENT = "mark.report-search-current"
LOCAL_SCHEMES = {"file", "data", "blob", "about"}
CLI_NETWORK_GUARD = '''\
import os
from pathlib import Path
import sys

network_log = Path(os.environ["SELECTED_CHAPTERS_NETWORK_LOG"])

def forbid_network(event, arguments):
    if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo"}:
        with network_log.open("a", encoding="utf-8") as output:
            output.write(f"{event}: {arguments!r}\\n")
        raise RuntimeError("Selected chapter export must not access the network")

sys.addaudithook(forbid_network)
network_log.write_text("guard-ready\\n", encoding="utf-8")
'''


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


def record_check(result: dict, name: str, **details) -> None:
    result["checks"].append({"name": name, "passed": True, **details})
    print(f"通过：{name}", flush=True)


def screenshot(page, output_dir: Path, filename: str, result: dict) -> None:
    page.screenshot(path=str(output_dir / filename), animations="disabled")
    result["screenshots"].append(filename)


def export_selected(output_dir: Path, result: dict) -> Path:
    executable = shutil.which("report-workbench")
    if not executable:
        raise RuntimeError("未找到已安装的 report-workbench CLI；请先安装项目。")
    source_bytes = SOURCE.read_bytes()
    source_path = output_dir / "source-report.md"
    source_path.write_bytes(source_bytes)
    html_path = output_dir / "selected-report.offline.html"
    guard_dir = output_dir / "cli-network-guard"
    guard_dir.mkdir()
    (guard_dir / "sitecustomize.py").write_text(CLI_NETWORK_GUARD, encoding="utf-8")
    network_log = guard_dir / "outbound-attempts.log"
    environment = os.environ.copy()
    # Keep the first invocation honest about using the installed entry point:
    # in some development images the global editable install points at a
    # workspace that has already been removed.  If that stale installation
    # cannot import the package, retry the same installed CLI with this
    # checkout available on ``PYTHONPATH`` so the smoke remains runnable.
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = os.pathsep.join(
        path for path in (str(guard_dir), str(ROOT), existing_pythonpath) if path
    )
    environment["REPORT_DATA_DIR"] = str(output_dir / "data")
    environment["SELECTED_CHAPTERS_NETWORK_LOG"] = str(network_log)
    command = [executable, "export-sections", source_path.name]
    for section in SELECTION:
        command.extend(["--section", section])
    command.extend(["--format", "offline-html", "--output", html_path.name])
    def run_cli(cli_environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            cwd=output_dir,
            env=cli_environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            check=False,
        )

    completed = run_cli(environment)
    used_checkout_fallback = False
    if completed.returncode and "No module named 'report_workbench'" in completed.stderr:
        environment["PYTHONPATH"] = os.pathsep.join((str(guard_dir), str(ROOT)))
        completed = run_cli(environment)
        used_checkout_fallback = True
    result["export"] = {
        "command": command,
        "cwd": str(output_dir),
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "checkout_import_fallback": used_checkout_fallback,
    }
    assert completed.returncode == 0, f"CLI 导出失败：{completed.stderr}"
    assert html_path.is_file(), f"CLI 未生成离线 HTML：{html_path}"
    assert source_path.read_bytes() == SOURCE.read_bytes() == source_bytes, "导出修改了源报告"
    assert network_log.is_file(), "已安装 CLI 未加载出站网络审计"
    network_events = network_log.read_text(encoding="utf-8").splitlines()
    assert network_events == ["guard-ready"], f"CLI 尝试联网：{network_events}"
    record_check(result, "临时目录运行已安装 CLI，源稿不变且导出不联网", sections=list(SELECTION))
    return html_path


def verify_navigation(page, result: dict) -> None:
    expect(page.locator("article h2, article h3, article h4")).to_have_text(SELECTED_HEADINGS)
    article_text = page.locator("article").inner_text()
    for marker in EXCLUDED_MARKERS:
        assert marker not in article_text, f"未选正文被导出：{marker}"
    assert article_text.count("本月完成 3 场公益服务活动") == 1, "父子章节选择导致正文重复"
    assert article_text.count("第二轮复盘确认登记表已核对完毕") == 1
    links = page.locator("nav.report-toc a")
    expect(links).to_have_text(TOC_HEADINGS)
    targets = []
    for index, title in enumerate(TOC_HEADINGS):
        link = links.nth(index)
        href = link.get_attribute("href")
        assert href and href.startswith("#"), f"目录链接不是页内锚点：{href}"
        identifier = unquote(href[1:])
        link.click()
        assert unquote(urlsplit(page.url).fragment) == identifier
        target = page.locator("article h2, article h3, article h4").filter(has_text=title)
        expect(target).to_have_count(1)
        expect(target).to_have_attribute("id", identifier)
        expect(target).to_be_in_viewport()
        targets.append(identifier)
    assert len(set(targets)) == len(targets), f"目录锚点重复：{targets}"
    record_check(result, "目录只含所选章节，父子去重且每个链接定位正确", targets=targets)


def verify_images(page, result: dict) -> None:
    """Check that data images survive and remote images become safe placeholders."""
    images = page.locator("article img")
    expect(images).to_have_count(1)
    image = images.first
    expect(image).to_have_attribute("alt", INLINE_IMAGE_ALT)
    source = image.get_attribute("src")
    assert source and source.startswith("data:image/png;base64,"), source
    assert image.evaluate(
        "element => element.complete && element.naturalWidth > 0 && element.naturalHeight > 0"
    ), "内嵌 data:image 未加载为有效图片"

    placeholders = page.locator("article .offline-image-placeholder")
    expect(placeholders).to_have_count(1)
    placeholder = placeholders.first
    expect(placeholder).to_contain_text(REMOTE_IMAGE_ALT)
    expect(placeholder).to_contain_text(REMOTE_IMAGE_URL)
    assert page.locator(f'article img[src="{REMOTE_IMAGE_URL}"]').count() == 0
    record_check(
        result,
        "离线 HTML 保留 data:image 并将远程图片替换为占位提示",
        inline_alt=INLINE_IMAGE_ALT,
        remote_alt=REMOTE_IMAGE_ALT,
        remote_url=REMOTE_IMAGE_URL,
    )


def verify_search(page, output_dir: Path, result: dict) -> None:
    original_html = page.locator("article").inner_html()
    search = page.locator("#report-search-input")
    status = page.locator("#report-search-status")

    def assert_current(index: int, total: int) -> None:
        expect(status).to_have_text(f"第 {index} / {total} 处")
        expect(page.locator(MATCHES)).to_have_count(total)
        expect(page.locator(CURRENT)).to_have_count(1)
        active_index = page.locator(MATCHES).evaluate_all(
            "elements => elements.findIndex(element => element.classList.contains('report-search-current'))"
        )
        assert active_index == index - 1, (active_index, index)
        expect(page.locator(CURRENT)).to_be_in_viewport()

    expect(search).to_be_visible()
    search.fill("登记")
    assert_current(1, 4)
    expect(page.locator("#report-search-prev")).to_be_enabled()
    expect(page.locator("#report-search-next")).to_be_enabled()
    page.locator("#report-search-prev").click()
    assert_current(4, 4)
    page.locator("#report-search-next").click()
    assert_current(1, 4)
    page.locator("#report-search-next").click()
    assert_current(2, 4)
    page.locator("#report-search-prev").click()
    assert_current(1, 4)
    record_check(result, "正文搜索的上一处、下一处会循环定位", keyword="登记", count=4)

    cases = [
        ("本月完成 3 场公益服务活动", "article p", "search-body.png"),
        ("登记人次", "article table", "search-table.png"),
        ("待复核", "article pre code", "search-code.png"),
        ("复盘记录", "article h2", None),
    ]
    for keyword, container, filename in cases:
        search.fill(keyword)
        assert_current(1, 1)
        expect(page.locator(f"{container} {CURRENT}")).to_have_text(keyword)
        expect(page.locator(f"nav.report-toc {MATCHES}")).to_have_count(0)
        if filename:
            screenshot(page, output_dir, filename, result)
        record_check(result, "节选正文搜索命中", keyword=keyword, container=container)

    for keyword in EXCLUDED_MARKERS:
        search.fill(keyword)
        expect(status).to_have_text("未找到匹配内容（0 处）")
        expect(page.locator(MATCHES)).to_have_count(0)
        expect(page.locator("#report-search-prev")).to_be_disabled()
        expect(page.locator("#report-search-next")).to_be_disabled()
    record_check(result, "未选章节正文无法搜索命中", keywords=EXCLUDED_MARKERS)

    page.locator("#report-search-clear").click()
    expect(search).to_have_value("")
    expect(status).to_have_text("输入关键词搜索正文")
    expect(page.locator(MATCHES)).to_have_count(0)
    assert page.locator("article").inner_html() == original_html, "清空搜索后正文 DOM 改变"
    verify_navigation(page, result)
    screenshot(page, output_dir, "search-cleared-toc.png", result)
    record_check(result, "清空搜索后正文与目录跳转保持完整")


def run_smoke(output_dir: Path, result: dict) -> None:
    html_path = export_selected(output_dir, result)
    with sync_playwright() as playwright:
        executable = cached_chromium(playwright.chromium.executable_path)
        browser = playwright.chromium.launch(headless=True, executable_path=str(executable))
        result["browser"] = {"version": browser.version, "executable": str(executable)}
        try:
            context = browser.new_context(
                viewport={"width": 1440, "height": 900}, offline=True, service_workers="block",
            )
            try:
                events = result["browser_events"]

                def request_observed(request) -> None:
                    if urlsplit(request.url).scheme.lower() not in LOCAL_SCHEMES:
                        events["external_requests"].append({
                            "url": request.url, "method": request.method,
                            "resource_type": request.resource_type,
                        })

                def block_network(route) -> None:
                    if urlsplit(route.request.url).scheme.lower() not in LOCAL_SCHEMES:
                        route.abort()
                    else:
                        route.continue_()

                context.on("request", request_observed)
                context.route("**/*", block_network)
                page = context.new_page()
                page.set_default_timeout(10_000)
                page.on("pageerror", lambda error: events["page_errors"].append(str(error)))
                page.on(
                    "console", lambda message: events["console_errors"].append(message.text)
                    if message.type == "error" else None,
                )
                page.goto(html_path.as_uri(), wait_until="load")
                assert urlsplit(page.url).scheme == "file", "未通过 file:// 打开导出文件"
                assert page.evaluate("navigator.onLine") is False, "浏览器上下文没有断网"
                record_check(result, "file:// 直接打开单文件离线 HTML，navigator.onLine=false")
                verify_navigation(page, result)
                verify_images(page, result)
                page.locator("nav.report-toc").scroll_into_view_if_needed()
                screenshot(page, output_dir, "selected-toc.png", result)
                verify_search(page, output_dir, result)
                for name, values in events.items():
                    assert not values, f"浏览器 {name}：{values}"
                record_check(result, "无 console.error、pageerror 或外网请求", **events)
            finally:
                context.close()
        finally:
            browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path,
        help="验收材料父目录；默认在 $TMPDIR 下新建独立目录，保留 HTML、截图和 JSON",
    )
    arguments = parser.parse_args()
    output_parent = arguments.output_dir.expanduser().resolve() if arguments.output_dir else None
    if output_parent:
        output_parent.mkdir(parents=True, exist_ok=True)
    output_dir = Path(tempfile.mkdtemp(prefix="report-selected-chapters-browser-", dir=output_parent))
    result = {
        "passed": False,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "source": SOURCE.relative_to(ROOT).as_posix(),
        "offline": True,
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
    result_path = output_dir / "browser-smoke-result.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"验收材料：{output_dir}")
    print(f"完整运行 JSON：{result_path}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
