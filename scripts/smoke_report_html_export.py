#!/usr/bin/env python3
"""通过真实 CLI 导出中文报告，断网验证目录、安全文本和打印布局。"""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

from playwright.sync_api import Browser, Page, Playwright, Route, expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
TITLE = "中文离线 HTML 导出验证"
SECTIONS = ["核心结论", "执行明细", "分项记录", "核心结论", "安全文本"]
SCRIPT_SAMPLE = "<script>window.__report_html_smoke_executed = true;</script>"
SOURCE_URL = "https://example.invalid/reports/source"
CLI_NETWORK_GUARD = """\
import os
from pathlib import Path
import sys

network_log = Path(os.environ["REPORT_HTML_SMOKE_NETWORK_LOG"])

def forbid_network(event, arguments):
    if event not in {"socket.connect", "socket.sendto", "socket.getaddrinfo"}:
        return
    with network_log.open("a", encoding="utf-8") as output:
        output.write(f"{event}: {arguments!r}\\n")
    raise RuntimeError("CLI HTML export cannot access the network")

sys.addaudithook(forbid_network)
network_log.write_text("guard-ready\\n", encoding="utf-8")
"""
DETAILS = "\n\n".join(
    f"第 {index} 项执行记录：本月各项任务按计划推进，报告保留中文标点、"
    "具体结论与后续安排。离线阅读者无需登录或启动服务，即可核对正文与章节内容。"
    for index in range(1, 13)
)
MARKDOWN = f"""# {TITLE}

这是由真实 Markdown 文件导出的中文报告，离线阅读不依赖报告工作台。

## 核心结论

本期**中文报告正文**完整保留，列表、表格和重复章节标题应正确显示。

- 已完成中文资料整理
- 已核对报告关键数据
- 已安排后续复核任务

## 执行明细

| 指标 | 数值 |
| --- | ---: |
| 完成任务 | 12 |
| 待复核任务 | 2 |

{DETAILS}

### 分项记录

1. 核对原始 Markdown 文本不变
2. 验证重复章节目录分别定位

## 核心结论

这是第二个同名章节，必须使用独立锚点，不能跳转到第一个核心结论。

## 安全文本

以下脚本只是报告中的样例文本，不应执行：

{SCRIPT_SAMPLE}

```javascript
window.__report_html_smoke_executed = true;
```

![离线外部图片样例](https://example.invalid/reports/image.png)

[已有来源链接]({SOURCE_URL})，仅在读者主动访问时才需要联网。
"""


def chromium_executable(playwright: Playwright) -> str | None:
    default = Path(playwright.chromium.executable_path)
    if default.is_file():
        return str(default)
    browser_root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if not browser_root or browser_root == "0":
        return None
    candidates = sorted(
        Path(browser_root).glob("chromium-*/chrome-linux*/chrome"),
        key=lambda path: path.as_posix(),
        reverse=True,
    )
    return str(candidates[0]) if candidates else None


def export_report(markdown_path: Path, html_path: Path) -> None:
    guard_directory = markdown_path.parent / "cli-network-guard"
    guard_directory.mkdir()
    (guard_directory / "sitecustomize.py").write_text(CLI_NETWORK_GUARD, encoding="utf-8")
    network_log = guard_directory / "outbound-attempts.log"
    command = [
        sys.executable,
        "-m",
        "report_workbench",
        "export-report",
        str(markdown_path),
        "--format",
        "offline-html",
        "--output",
        str(html_path),
    ]
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith("REPORT_MODEL_")
    }
    environment["REPORT_DATA_DIR"] = str(markdown_path.parent / "data")
    environment["REPORT_HTML_SMOKE_NETWORK_LOG"] = str(network_log)
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(guard_directory), str(ROOT), environment.get("PYTHONPATH")) if part
    )
    print(f"隔离数据目录：{environment['REPORT_DATA_DIR']}", flush=True)
    print(f"$ {shlex.join(command)}", flush=True)
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    if result.stdout:
        print(result.stdout.rstrip(), flush=True)
    assert network_log.is_file(), "CLI 子进程未加载出站网络审计"
    network_events = network_log.read_text(encoding="utf-8").splitlines()
    assert network_events == ["guard-ready"], f"CLI 尝试出站联网：{network_events}"
    if result.returncode:
        raise RuntimeError(
            f"CLI 导出失败（退出码 {result.returncode}）：\n{result.stderr.rstrip()}"
        )
    assert html_path.is_file(), f"CLI 未生成 HTML 文件：{html_path}"


def check_contents_and_navigation(page: Page) -> None:
    assert page.evaluate("location.protocol") == "file:"
    expect(page).to_have_title(TITLE)
    expect(page.locator("article h1")).to_have_text(TITLE)
    expect(page.locator("article h2, article h3")).to_have_text(SECTIONS)
    expect(page.locator("article")).to_contain_text("中文报告正文完整保留")
    expect(page.locator("article ul li")).to_have_text([
        "已完成中文资料整理", "已核对报告关键数据", "已安排后续复核任务",
    ])
    expect(page.locator("article > ol li")).to_have_text([
        "核对原始 Markdown 文本不变", "验证重复章节目录分别定位",
    ])
    expect(page.locator("article table tbody tr")).to_have_count(2)

    headings = page.locator("article h1, article h2, article h3").evaluate_all(
        "elements => elements.map(element => ({id: element.id, text: element.textContent}))"
    )
    identifiers = [heading["id"] for heading in headings]
    assert all(identifiers) and len(identifiers) == len(set(identifiers)), headings
    duplicate_ids = [heading["id"] for heading in headings if heading["text"] == "核心结论"]
    assert len(duplicate_ids) == 2 and duplicate_ids[0] != duplicate_ids[1], headings

    navigation = page.locator("nav.report-toc")
    expect(navigation).to_have_count(1)
    expect(navigation).to_be_visible()
    links = navigation.locator("a")
    expect(links).to_have_text(SECTIONS)
    targets = []
    for index, link in enumerate(links.all()):
        href = link.get_attribute("href")
        assert href and href.startswith("#"), f"目录不是页内链接：{href}"
        target = unquote(href[1:])
        targets.append(target)
        assert target == identifiers[index + 1], f"目录目标与章节不一致：{target}"
        link.click()
        page.wait_for_function(
            "target => document.querySelector(':target') === document.getElementById(target)",
            arg=target,
        )
        assert unquote(urlsplit(page.url).fragment) == target
        expect(page.locator(":target")).to_be_in_viewport(ratio=0.95)
    assert len(targets) == len(set(targets)), f"重复标题共用了目录目标：{targets}"
    assert page.evaluate("window.scrollY > 0"), "点击目录后正文没有发生定位滚动"

    expect(page.get_by_text(SCRIPT_SAMPLE, exact=True)).to_have_count(1)
    expect(page.locator("article pre code")).to_contain_text(
        "window.__report_html_smoke_executed = true;"
    )
    assert page.evaluate("typeof window.__report_html_smoke_executed === 'undefined'"), (
        "报告中的脚本样例被执行"
    )
    expect(page.locator("script, iframe, object, embed")).to_have_count(0)
    expect(page.locator(".offline-image-placeholder")).to_contain_text("离线外部图片样例")
    expect(page.get_by_role("link", name="已有来源链接", exact=True)).to_have_attribute(
        "href", SOURCE_URL
    )


def check_print_layout(page: Page, screenshot_path: Path) -> None:
    page.emulate_media(media="print")
    page.evaluate("window.scrollTo(0, 0)")
    page.screenshot(path=str(screenshot_path), full_page=True, animations="disabled")
    expect(page.locator("nav.report-toc")).to_have_css("display", "none")
    expect(page.locator("article")).to_be_visible()
    expect(page.locator("article h1")).to_be_in_viewport(ratio=1)
    fixed_elements = page.locator("body *").evaluate_all("""elements => elements.filter(element => {
        const style = getComputedStyle(element);
        return element.getClientRects().length && style.visibility !== 'hidden'
            && (style.position === 'fixed' || style.position === 'sticky');
    }).map(element => ({tag: element.tagName, className: element.className}))""")
    assert not fixed_elements, f"打印正文存在可能遮挡内容的固定元素：{fixed_elements}"
    assert page.locator("article h1").evaluate("""heading => {
        const bounds = heading.getBoundingClientRect();
        const hit = document.elementFromPoint(bounds.left + bounds.width / 2,
            bounds.top + bounds.height / 2);
        return hit === heading || heading.contains(hit);
    }"""), "打印报告标题被其他元素遮挡"


def check_offline_browser(browser: Browser, html_path: Path, artifact_directory: Path) -> None:
    errors: list[str] = []
    network_requests: list[str] = []
    dialogs: list[str] = []

    def block_network(route: Route) -> None:
        if urlsplit(route.request.url).scheme in {"http", "https"}:
            route.abort()
        else:
            route.continue_()

    context = browser.new_context(
        offline=True,
        viewport={"width": 1280, "height": 900},
        locale="zh-CN",
        service_workers="block",
    )
    try:
        context.route("**/*", block_network)
        context.on(
            "request",
            lambda request: network_requests.append(request.url)
            if urlsplit(request.url).scheme in {"http", "https"} else None,
        )
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: errors.append(message.text) if message.type == "error" else None,
        )
        page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
        page.goto(html_path.as_uri(), wait_until="load")
        check_contents_and_navigation(page)
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(
            path=str(artifact_directory / "report-reading.png"),
            full_page=True,
            animations="disabled",
        )
        check_print_layout(page, artifact_directory / "report-print.png")
        pdf = page.pdf(
            path=str(artifact_directory / "report-print.pdf"),
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
        )
        assert pdf.startswith(b"%PDF-"), "Chromium 未生成打印 PDF"
        assert not network_requests, f"离线 HTML 发起了 HTTP(S) 请求：{network_requests}"
        assert not errors, f"出现浏览器错误：{errors}"
        assert not dialogs, f"报告文本触发了浏览器对话框：{dialogs}"
    finally:
        context.close()


def main() -> None:
    expect.set_options(timeout=10_000)
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    artifact_directory = Path(tempfile.mkdtemp(
        prefix="report-html-export-", dir=temporary_parent
    )).resolve()
    markdown_path = artifact_directory / "中文离线报告.md"
    html_path = artifact_directory / "中文离线报告.offline.html"
    original_bytes = MARKDOWN.encode("utf-8")
    markdown_path.write_bytes(original_bytes)
    print(f"Markdown：{markdown_path}", flush=True)
    print(f"HTML：{html_path}", flush=True)
    print(f"阅读截图：{artifact_directory / 'report-reading.png'}", flush=True)
    print(f"打印截图：{artifact_directory / 'report-print.png'}", flush=True)
    print(f"分页 PDF：{artifact_directory / 'report-print.pdf'}", flush=True)
    try:
        export_report(markdown_path, html_path)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                executable_path=chromium_executable(playwright),
            )
            try:
                check_offline_browser(browser, html_path, artifact_directory)
            finally:
                browser.close()
    finally:
        assert markdown_path.read_bytes() == original_bytes, "导出修改了 Markdown 原文件字节"
        assert markdown_path.read_text(encoding="utf-8") == MARKDOWN, "导出修改了 Markdown 原文"

    print("通过：真实 CLI 导出后，原 Markdown 的字节和文本均保持不变。")
    print("通过：CLI 使用隔离数据目录、移除模型配置，出站网络审计为 0。")
    print("通过：断网 Chromium 通过 file:// 验证中文正文、列表、表格与重复章节目录跳转。")
    print("通过：脚本样例未执行，HTTP(S) 请求、浏览器错误与对话框均为 0。")
    print("通过：打印目录隐藏、正文无固定遮挡，HTML、两张截图和分页 PDF 已保留。")


if __name__ == "__main__":
    main()
