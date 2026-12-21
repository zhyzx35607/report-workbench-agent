#!/usr/bin/env python3
"""下载真实报告的离线 HTML，停止应用后在断网浏览器中检查内容与安全性。"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4
import zlib

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from report_workbench_agent.cli_i18n import ChineseArgumentParser
from report_workbench_agent.offline_html._search import SEARCH_SCRIPT


TITLE = '离线验证报告 </title><script>window.__offline_attack=1</script>'
HEADING = "离线导出验证报告"
SOURCE_NAME = "合成来源<img src=x onerror=alert(1)>.md"
SOURCE_URL = "https://example.com/offline-export-source"
SECTIONS = ["结论", "图片", "参考链接", "安全文本"]


def png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data))
        )

    pixels = (b"\0" + bytes((36, 118, 94)) * 120) * 72
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 120, 72, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(pixels))
        + chunk(b"IEND", b"")
    )


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def chromium_executable(playwright) -> str | None:
    """Reuse an already-installed Chromium when the Python package revision differs."""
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


def wait_for_server(process: subprocess.Popen, base_url: str, log_path: Path) -> None:
    deadline = time.monotonic() + 30
    with httpx.Client(base_url=base_url, timeout=1, trust_env=False) as client:
        while time.monotonic() < deadline and process.poll() is None:
            try:
                if client.get("/").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
    raise RuntimeError(f"本地应用未能启动\n{log_path.read_text(encoding='utf-8')}")


def prepare_report(client: httpx.Client, image_bytes: bytes) -> str:
    created = client.post("/api/jobs", json={
        "title": TITLE,
        "mode": "rules",
        "instruction": "整理合成数据，验证离线导出。",
        "sources": [{
            "name": SOURCE_NAME,
            "kind": "md",
            "content": "# 合成来源\n\n所有数据均为本地冒烟验证夹具。",
        }],
    })
    created.raise_for_status()
    assert created.status_code == 202, created.text
    report_id = created.json()["id"]
    deadline = time.monotonic() + 30
    report = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{report_id}")
        response.raise_for_status()
        report = response.json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.1)
    assert report.get("status") == "completed", f"报告未能生成：{report}"

    uploaded = client.post(
        f"/api/jobs/{report_id}/resources",
        files={"file": ("合成图片.png", image_bytes, "image/png")},
    )
    uploaded.raise_for_status()
    assert uploaded.status_code == 201, uploaded.text
    markdown = (
        f"# {HEADING}\n\n## 结论\n\n报告依据合成来源编制。[^source-1]\n\n"
        f"## 图片\n\n{uploaded.json()['markdown']}\n\n"
        f"## 参考链接\n\n[已有来源链接]({SOURCE_URL})\n\n"
        "## 安全文本\n\n<script>window.__offline_attack=1</script>\n\n"
        '<img src=x onerror="window.__offline_attack=1">\n\n'
        "[危险链接](javascript:alert(1))\n"
    )
    saved = client.patch(f"/api/jobs/{report_id}", json={
        "title": TITLE, "markdown": markdown,
    })
    saved.raise_for_status()
    assert saved.json()["title"] == TITLE
    return report_id


def check_offline_page(page, image_bytes: bytes) -> None:
    expect(page).to_have_title(TITLE)
    expect(page.locator("article h1")).to_have_text(HEADING)
    expect(page.locator("article h2")).to_have_text(SECTIONS)
    headings = page.locator("article h1, article h2").evaluate_all(
        "elements => elements.map(element => ({id: element.id, text: element.textContent}))"
    )
    identifiers = [heading["id"] for heading in headings]
    assert all(identifiers) and len(identifiers) == len(set(identifiers)), headings
    toc = page.locator("nav.report-toc a")
    expect(toc).to_have_text(SECTIONS)
    for link in toc.all():
        target = unquote(link.get_attribute("href")[1:])
        assert target in identifiers, f"目录目标不存在：{target}"
        link.click()
        assert unquote(urlsplit(page.url).fragment) == target

    expect(page.locator("#source-1")).to_contain_text(SOURCE_NAME)
    citation = page.locator('a[href="#source-1"]')
    expect(citation).to_have_count(1)
    citation.click()
    assert urlsplit(page.url).fragment == "source-1"
    backlink = page.locator('#source-1 a[href="#source-1-ref"]')
    expect(backlink).to_have_count(1)
    backlink.click()
    assert urlsplit(page.url).fragment == "source-1-ref"
    expect(page.locator("#source-1-ref")).to_have_count(1)
    expect(page.get_by_role("link", name="已有来源链接", exact=True)).to_have_attribute(
        "href", SOURCE_URL,
    )

    image = page.locator("article img")
    expect(image).to_have_count(1)
    source = image.get_attribute("src")
    assert source and source.startswith("data:image/png;base64,"), source
    assert base64.b64decode(source.split(",", 1)[1], validate=True) == image_bytes
    expect(image).to_be_visible()
    assert image.evaluate("image => image.complete && image.naturalWidth === 120 && image.naturalHeight === 72")
    assert page.evaluate("typeof window.__offline_attack === 'undefined'")
    scripts = page.locator("script")
    expect(scripts).to_have_count(1)
    script_attributes = scripts.evaluate(
        "element => Object.fromEntries([...element.attributes].map(attribute => [attribute.name, attribute.value]))"
    )
    assert script_attributes == {"id": "report-search-script"}, script_attributes
    assert scripts.text_content() == SEARCH_SCRIPT
    script_hash = base64.b64encode(hashlib.sha256(SEARCH_SCRIPT.encode("utf-8")).digest()).decode("ascii")
    csp_policies = page.locator("meta").evaluate_all(
        """elements => elements
            .filter(element => element.httpEquiv.toLowerCase() === "content-security-policy")
            .map(element => element.content)"""
    )
    assert len(csp_policies) == 1, csp_policies
    directives = [directive.strip() for directive in csp_policies[0].split(";") if directive.strip()]
    parsed_csp = {}
    for directive in directives:
        name, *sources = directive.split()
        name = name.lower()
        assert name not in parsed_csp, f"CSP 指令重复：{name}"
        parsed_csp[name] = sources
    assert parsed_csp.get("script-src") == [f"'sha256-{script_hash}'"], parsed_csp
    assert "'unsafe-inline'" not in parsed_csp["script-src"], parsed_csp
    assert parsed_csp.get("script-src-attr") == ["'none'"], parsed_csp
    assert page.locator("iframe, object, embed").count() == 0
    unsafe_attributes = page.locator("*").evaluate_all("""elements => elements.flatMap(element =>
        [...element.attributes].filter(attribute => /^on/i.test(attribute.name)
            || /^\\s*javascript:/i.test(attribute.value)).map(attribute => attribute.name))""")
    assert not unsafe_attributes, f"发现可执行属性：{unsafe_attributes}"


def main() -> None:
    parser = ChineseArgumentParser(description="从真实详情页下载 HTML，关闭应用后验证离线查看与安全文本。")
    parser.parse_args()
    expect.set_options(timeout=15_000)
    with tempfile.TemporaryDirectory(prefix="offline-html-smoke-") as temporary:
        temporary_path = Path(temporary)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        base_url = f"http://127.0.0.1:{port}"
        workspace = str(uuid4())
        log_path = temporary_path / "server.log"
        exported_path = temporary_path / "报告.offline.html"
        environment = {**os.environ, "REPORT_DATA_DIR": str(temporary_path / "data")}
        image_bytes = png()
        errors: list[str] = []
        bad_responses: list[str] = []
        offline_requests: list[str] = []
        with log_path.open("w", encoding="utf-8") as log:
            server = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host",
                 "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                wait_for_server(server, base_url, log_path)
                with httpx.Client(base_url=base_url, headers={"X-Workspace-Id": workspace},
                                  timeout=30, trust_env=False) as client:
                    report_id = prepare_report(client, image_bytes)
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(
                        headless=True, executable_path=chromium_executable(playwright)
                    )
                    try:
                        online = browser.new_context(accept_downloads=True)
                        online.add_init_script(
                            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
                            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
                        )
                        page = online.new_page()
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        page.on("console", lambda message: errors.append(message.text)
                                if message.type == "error" else None)
                        online.on("response", lambda response: bad_responses.append(
                            f"{response.status} {response.url}") if response.status >= 500 else None)
                        page.goto(base_url, wait_until="networkidle")
                        page.locator("#history .history-item").filter(has_text=TITLE).click()
                        button = page.get_by_role("button", name="下载离线 HTML", exact=True)
                        expect(button).to_be_enabled()
                        page.locator("#include-toc").check()
                        button.click()
                        confirmation = page.locator("#citation-check-continue")
                        expect(confirmation).to_be_visible()
                        with page.expect_response(lambda response: urlsplit(response.url).path
                                                  == f"/api/jobs/{report_id}/export/offline-html") as exported, \
                                page.expect_download() as download:
                            confirmation.click()
                        assert exported.value.ok, exported.value.text()
                        assert parse_qs(urlsplit(exported.value.url).query)["include_toc"] == ["true"]
                        assert exported.value.headers["content-type"].startswith("text/html")
                        assert download.value.suggested_filename.endswith(".offline.html")
                        download.value.save_as(exported_path)
                        assert download.value.failure() is None
                        online.close()
                        stop_server(server)
                        assert server.poll() is not None, "离线验证前应用仍在运行"

                        offline = browser.new_context(offline=True)
                        page = offline.new_page()
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        page.on("console", lambda message: errors.append(message.text)
                                if message.type == "error" else None)
                        offline.on("request", lambda request: offline_requests.append(request.url)
                                   if urlsplit(request.url).scheme in {"http", "https"} else None)
                        offline.on("response", lambda response: bad_responses.append(
                            f"{response.status} {response.url}") if response.status >= 500 else None)
                        page.goto(exported_path.as_uri(), wait_until="load")
                        check_offline_page(page, image_bytes)
                        assert not offline_requests, f"离线页面发起了网络请求：{offline_requests}"
                        assert not bad_responses, f"出现服务端错误：{bad_responses}"
                        assert not errors, f"出现浏览器错误：{errors}"
                        offline.close()
                    finally:
                        browser.close()
            finally:
                stop_server(server)

    print("通过：真实详情页已下载离线 HTML，应用停止后在断网浏览器中正常打开。")
    print("通过：标题、章节目录、引用回链、已有来源链接与内嵌图片均已验证。")
    print("通过：安全攻击文本未执行，额外 HTTP 请求、pageerror、console.error 与 HTTP 5xx 均为 0。")


if __name__ == "__main__":
    main()
