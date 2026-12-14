#!/usr/bin/env python3
"""Exercise named report-version DOCX export through the real browser UI."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from uuid import uuid4
from zipfile import ZipFile
import xml.etree.ElementTree as ET

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
TITLE = "海岚市社区阅读服务评估（合成报告）"
VERSION_ONE = "结构化内容正式版"
VERSION_TWO = "指标口径修订版"
DRAFT_MARKER = "仅留在编辑器的未保存草稿标记-不应导出。"
HYPERLINK = "https://example.org/synthetic-reading-study"
HYPERLINK_TEXT = "合成调研说明"
TABLE = [
    ["服务点", "本月到访", "借阅增长"],
    ["海风社区馆", "一千二百人", "百分之十二"],
    ["松林社区馆", "九百八十人", "百分之九"],
]
MARKDOWN_ONE = f"""# {TITLE}

## 调研范围与发现

本报告仅使用虚构的社区阅读服务数据。更多背景见[{HYPERLINK_TEXT}]({HYPERLINK})。

- 两处社区馆的到访量均有增长。
- 晚间开放时段仍有提升空间。

1. 优先补足热门时段的馆员排班。
2. 持续观察借阅服务的月度变化。

## 服务建议与指标

建议先延长试点服务时段，再根据反馈调整。

| 服务点 | 本月到访 | 借阅增长 |
| --- | --- | --- |
| 海风社区馆 | 一千二百人 | 百分之十二 |
| 松林社区馆 | 九百八十人 | 百分之九 |
"""
MARKDOWN_TWO = MARKDOWN_ONE + "\n修订说明：本版统一了两处服务点的指标表述。\n"

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"w": W, "r": R, "rel": REL}
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def read_json(context, base_url: str, workspace: str, path: str) -> dict:
    response = context.request.get(base_url + path, headers={"X-Workspace-Id": workspace})
    assert response.ok, f"读取 {path} 失败：HTTP {response.status}"
    return response.json()


def strip_table_markers(markdown: str) -> str:
    return re.sub(
        r"(?m)^[ \t]*<!-- report-table:[A-Za-z0-9][A-Za-z0-9_-]{0,79} -->[ \t]*\r?\n",
        "",
        markdown,
    )


def version_map(context, base_url: str, workspace: str, report_id: str) -> dict:
    versions = read_json(context, base_url, workspace, f"/api/jobs/{report_id}/versions")["versions"]
    result = {version["name"]: version for version in versions}
    assert len(result) == len(versions), "保存版本名称重复"
    return result


def save_markdown(page, report_id: str, name: str, markdown: str) -> None:
    page.locator("#report-markdown-editor").fill(markdown)
    page.locator("#report-version-name").fill(name)
    with page.expect_response(
        lambda response: response.request.method == "PATCH"
        and response.url.endswith(f"/api/jobs/{report_id}")
    ) as saved:
        page.locator("#save-report-edits").click()
    assert saved.value.ok, f"保存 {name} 失败：HTTP {saved.value.status}"
    expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")


def find_cached_chromium() -> list[str]:
    browser_root = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "~/.cache/ms-playwright")).expanduser()
    candidates = sorted(browser_root.glob("chromium-*/chrome-linux64/chrome"), reverse=True)
    candidates += sorted(browser_root.glob("chromium-*/chrome-linux/chrome"), reverse=True)
    candidates += sorted(browser_root.glob("chromium_headless_shell-*/chrome-linux64/chrome-headless-shell"), reverse=True)
    return [str(path) for path in candidates if path.is_file()]


def launch_browser(playwright, browser_path: str | None):
    if browser_path:
        return playwright.chromium.launch(headless=True, executable_path=browser_path)
    try:
        return playwright.chromium.launch(headless=True)
    except Exception as first_error:
        for candidate in find_cached_chromium():
            try:
                return playwright.chromium.launch(headless=True, executable_path=candidate)
            except Exception:
                continue
        raise RuntimeError(
            "无法启动 Chromium；请安装 Playwright Python 依赖或提供 --browser。"
        ) from first_error


def xml_text(element: ET.Element) -> str:
    return "".join(node.text or "" for node in element.findall(".//w:t", NS))


def inspect_docx(path: Path, expected_version: dict) -> dict:
    with ZipFile(path) as archive:
        assert archive.testzip() is None, "DOCX ZIP 包损坏"
        required = {"word/document.xml", "word/styles.xml", "word/numbering.xml", "word/_rels/document.xml.rels"}
        assert required.issubset(archive.namelist()), "DOCX 缺少必要的 Word XML 部件"
        document = ET.fromstring(archive.read("word/document.xml"))
        styles = ET.fromstring(archive.read("word/styles.xml"))
        numbering = ET.fromstring(archive.read("word/numbering.xml"))
        relationships = ET.fromstring(archive.read("word/_rels/document.xml.rels"))

    body = document.find("w:body", NS)
    assert body is not None
    children = list(body)
    paragraphs = [child for child in children if child.tag == f"{{{W}}}p"]
    paragraph_styles = {
        paragraph.find("w:pPr/w:pStyle", NS).get(f"{{{W}}}val")
        for paragraph in paragraphs if paragraph.find("w:pPr/w:pStyle", NS) is not None
    }
    style_by_id = {
        style.get(f"{{{W}}}styleId"): style
        for style in styles.findall("w:style", NS)
    }
    heading_outlines = {}
    for style_id, level in (("Heading1", "0"), ("Heading2", "1")):
        style = style_by_id.get(style_id)
        assert style is not None, f"缺少 {style_id} 样式"
        outline = style.find("w:pPr/w:outlineLvl", NS)
        assert outline is not None and outline.get(f"{{{W}}}val") == level, f"{style_id} 缺少正确大纲级别"
        heading_outlines[style_id] = level
    assert {"Heading1", "Heading2"}.issubset(paragraph_styles), "正文未使用 Heading 1/2 段落样式"
    headings = [
        (paragraph.find("w:pPr/w:pStyle", NS).get(f"{{{W}}}val"), xml_text(paragraph))
        for paragraph in paragraphs if paragraph.find("w:pPr/w:pStyle", NS) is not None
        and paragraph.find("w:pPr/w:pStyle", NS).get(f"{{{W}}}val") in {"Heading1", "Heading2"}
    ]
    expected_headings = [("Heading1", TITLE), ("Heading2", "调研范围与发现"), ("Heading2", "服务建议与指标")]
    assert all(item in headings for item in expected_headings), f"标题层级或文本错误：{headings}"
    assert headings.count(("Heading1", TITLE)) == 1, "报告标题在 Word 正文中重复"

    assert "ListBullet" in paragraph_styles and "ListNumber" in paragraph_styles, "正文没有原生无序及有序列表样式"
    nums = {
        num.get(f"{{{W}}}numId"): num.find("w:abstractNumId", NS).get(f"{{{W}}}val")
        for num in numbering.findall("w:num", NS)
    }
    formats = {
        abstract.get(f"{{{W}}}abstractNumId"): abstract.find(".//w:numFmt", NS).get(f"{{{W}}}val")
        for abstract in numbering.findall("w:abstractNum", NS)
    }
    list_formats = {}
    for style_id, expected in (("ListBullet", "bullet"), ("ListNumber", "decimal")):
        style = style_by_id.get(style_id)
        num_id = style.find("w:pPr/w:numPr/w:numId", NS) if style is not None else None
        assert num_id is not None and formats.get(nums.get(num_id.get(f"{{{W}}}val"))) == expected, f"{style_id} 未绑定原生 {expected} 编号"
        list_formats[style_id] = expected
    list_entries = []
    for paragraph in paragraphs:
        style_node = paragraph.find("w:pPr/w:pStyle", NS)
        if style_node is None or style_node.get(f"{{{W}}}val") not in {"ListBullet", "ListNumber"}:
            continue
        style_id = style_node.get(f"{{{W}}}val")
        num_id_node = paragraph.find("w:pPr/w:numPr/w:numId", NS)
        assert num_id_node is not None, f"列表段落未使用 Word 原生编号：{xml_text(paragraph)}"
        num_id = num_id_node.get(f"{{{W}}}val")
        list_entries.append((style_id, xml_text(paragraph), formats.get(nums.get(num_id))))
    expected_metadata = [
        ("ListBullet", f"名称：{expected_version['name']}", "bullet"),
        ("ListBullet", f"保存时间：{expected_version['saved_at']}", "bullet"),
        ("ListBullet", f"版本编号：{expected_version['id']}", "bullet"),
    ]
    assert all(item in list_entries for item in expected_metadata), (
        f"保存版本名称、时间或编号未写入 DOCX：{list_entries}"
    )
    expected_list_entries = [
        ("ListBullet", "两处社区馆的到访量均有增长。", "bullet"),
        ("ListBullet", "晚间开放时段仍有提升空间。", "bullet"),
        ("ListNumber", "优先补足热门时段的馆员排班。", "decimal"),
        ("ListNumber", "持续观察借阅服务的月度变化。", "decimal"),
    ]
    content_list_entries = [entry for entry in list_entries if entry in expected_list_entries]
    assert content_list_entries == expected_list_entries, (
        f"原生正文列表结构、顺序或内容错误：{content_list_entries}"
    )

    tables = [child for child in children if child.tag == f"{{{W}}}tbl"]
    matching_tables = []
    for table in tables:
        rows = [[xml_text(cell) for cell in row.findall("w:tc", NS)] for row in table.findall("w:tr", NS)]
        if rows == TABLE:
            matching_tables.append(rows)
    assert len(matching_tables) == 1, "未找到顺序及内容完整的中文 3×3 原生表格"

    rels = {
        relation.get("Id"): relation
        for relation in relationships.findall("rel:Relationship", NS)
    }
    hyperlink_nodes = document.findall(".//w:hyperlink", NS)
    hyperlink_targets = []
    for node in hyperlink_nodes:
        relation = rels.get(node.get(f"{{{R}}}id"))
        if relation is not None and relation.get("Type", "").endswith("/hyperlink"):
            hyperlink_targets.append((xml_text(node), relation.get("Target"), relation.get("TargetMode")))
    assert (HYPERLINK_TEXT, HYPERLINK, "External") in hyperlink_targets, "超链接没有写入 DOCX relationship"

    all_text = "\n".join(xml_text(child) for child in children)
    assert DRAFT_MARKER not in all_text, "未保存草稿内容泄漏到 DOCX"
    source_order = [xml_text(child) for child in children if child.tag in {f"{{{W}}}p", f"{{{W}}}tbl"}]
    order_checks = [TITLE, "调研范围与发现", "两处社区馆的到访量均有增长。", "优先补足热门时段的馆员排班。", "服务建议与指标", TABLE[0][0]]
    positions = [next((index for index, text in enumerate(source_order) if marker in text), -1) for marker in order_checks]
    assert all(position >= 0 for position in positions) and positions == sorted(positions), f"DOCX 正文顺序错误：{positions}"
    return {
        "标题": headings,
        "大纲级别": heading_outlines,
        "列表编号格式": list_formats,
        "保存版本元数据列表": expected_metadata,
        "原生列表条目": list_entries,
        "正文原生列表条目": content_list_entries,
        "表格": matching_tables[0],
        "超链接": hyperlink_targets,
        "未保存草稿已排除": True,
        "文档块顺序": positions,
    }


def run_browser(base_url: str, browser_path: str | None, output_dir: Path, evidence: dict) -> dict:
    workspace = str(uuid4())
    errors: list[str] = []
    server_errors: list[str] = []
    evidence.update({
        "结果": "失败", "报告": TITLE, "数据性质": "虚构数据，仅用于本地验证",
        "正式版Markdown": MARKDOWN_ONE, "修订版Markdown": MARKDOWN_TWO,
        "未保存草稿标记": DRAFT_MARKER,
    })
    browser = context = page = None
    playwright_controller = sync_playwright()
    playwright = playwright_controller.start()
    try:
        try:
            browser = launch_browser(playwright, browser_path)
            context = browser.new_context(viewport={"width": 1440, "height": 1050}, accept_downloads=True)
            context.add_init_script(
                f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
                f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
            )
            page = context.new_page()
            page.set_default_timeout(30_000)
            page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
            page.on("console", lambda message: errors.append(f"console.error: {message.text}") if message.type == "error" else None)
            page.on("response", lambda response: server_errors.append(f"HTTP {response.status} {response.url}") if response.status >= 500 else None)

            with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok):
                page.goto(base_url, wait_until="domcontentloaded")
            page.locator("#title").fill(TITLE)
            page.locator("#mode").select_option("rules")
            page.locator("#template").select_option("overview")
            page.locator("#files").set_input_files({
                "name": "社区阅读服务合成资料.md", "mimeType": "text/markdown",
                "buffer": "海风社区馆和松林社区馆开展虚构阅读服务评估，数据只用于导出验证。".encode(),
            })
            expect(page.locator("#sources .source-chip")).to_have_count(1)
            with page.expect_response(
                lambda response: response.request.method == "POST" and response.url.endswith("/api/jobs")
            ) as created:
                page.locator("#generate").click()
            assert created.value.status == 202, f"创建报告失败：HTTP {created.value.status}"
            report_id = created.value.json()["id"]
            evidence["报告ID"] = report_id
            expect(page.locator("#report-editor")).to_be_visible()
            expect(page.locator("#report-version-compare")).to_be_visible()
            page.locator("#report-editor > summary").click()
            expect(page.locator("#report-markdown-editor")).to_be_visible()
            report_path = f"/api/jobs/{report_id}"

            save_markdown(page, report_id, VERSION_ONE, MARKDOWN_ONE)
            save_markdown(page, report_id, VERSION_TWO, MARKDOWN_TWO)
            before_report = read_json(context, base_url, workspace, report_path)
            before_versions = version_map(context, base_url, workspace, report_id)
            assert {VERSION_ONE, VERSION_TWO}.issubset(before_versions), "命名版本没有保存"
            before_snapshots = {
                name: read_json(context, base_url, workspace, f"{report_path}/versions/{version['id']}")
                for name, version in before_versions.items()
            }
            assert before_snapshots[VERSION_ONE]["markdown"] == MARKDOWN_ONE
            assert before_snapshots[VERSION_TWO]["markdown"] == MARKDOWN_TWO

            draft = MARKDOWN_TWO.rstrip() + "\n\n" + DRAFT_MARKER + "\n"
            page.locator("#report-markdown-editor").fill(draft)
            expect(page.locator("#report-editor-status")).to_have_text("有未保存编辑")
            assert strip_table_markers(page.locator("#report-markdown-editor").input_value()) == draft
            selected_version = before_versions[VERSION_ONE]
            selector = page.locator("#report-version-docx-version")
            selector.select_option(selected_version["id"])
            selected_label = selector.locator("option:checked").inner_text()
            assert VERSION_ONE in selected_label, f"Word 版本选择器未显示所选版本：{selected_label}"
            expect(page.locator("label").filter(has=selector)).to_be_visible()
            expect(page.locator("#report-version-export-docx")).to_be_enabled()
            evidence["页面所选Word版本"] = {"名称": VERSION_ONE, "选项提示": selected_label}

            docx_path = output_dir / "所选保存版本.docx"
            with page.expect_download(timeout=30_000) as download_info:
                with page.expect_response(
                    lambda response: response.request.method == "GET"
                    and response.url.endswith(f"/api/jobs/{report_id}/versions/{selected_version['id']}/export.docx"),
                    timeout=30_000,
                ) as response_info:
                    page.locator("#report-version-export-docx").click()
            response = response_info.value
            headers = response.all_headers()
            assert response.status == 200, f"Word 导出失败：HTTP {response.status}"
            assert headers.get("content-type", "").startswith(DOCX_MIME), "Word 导出 MIME 类型错误"
            assert "attachment" in headers.get("content-disposition", "").lower(), "Word 响应不是附件"
            download = download_info.value
            assert download.suggested_filename.endswith(".docx"), "浏览器下载文件名不是 .docx"
            download.save_as(docx_path)
            assert docx_path.is_file() and docx_path.read_bytes().startswith(b"PK"), "浏览器未保存有效 DOCX"
            assert headers.get("x-report-version-id") == selected_version["id"], "Word 响应版本编号不匹配"
            assert headers.get("x-report-version-saved-at") == selected_version["saved_at"], "Word 响应保存时间不匹配"
            docx_evidence = inspect_docx(docx_path, selected_version)

            after_report = read_json(context, base_url, workspace, report_path)
            after_versions = version_map(context, base_url, workspace, report_id)
            after_snapshots = {
                name: read_json(context, base_url, workspace, f"{report_path}/versions/{version['id']}")
                for name, version in after_versions.items()
            }
            assert after_report == before_report, "导出改变了 API 报告正文或元数据"
            assert after_versions == before_versions, "导出改变了保存版本列表"
            assert after_snapshots == before_snapshots, "导出改变了一个或多个完整版本快照"
            assert strip_table_markers(page.locator("#report-markdown-editor").input_value()) == draft
            expect(page.locator("#report-editor-status")).to_have_text("有未保存编辑")
            assert not errors, errors
            assert not server_errors, server_errors
            page.screenshot(path=str(output_dir / "成功页面.png"), full_page=True)
            evidence.update({
                "结果": "通过", "导出文件": str(docx_path), "浏览器建议文件名": download.suggested_filename,
                "下载响应版本标识": {
                    "X-Report-Version-Id": headers.get("x-report-version-id"),
                    "X-Report-Version-Saved-At": headers.get("x-report-version-saved-at"),
                },
                "API报告导出前后完全一致": True, "API版本列表导出前后完全一致": True,
                "全部版本快照导出前后完全一致": True, "未保存编辑器草稿仍保留": True,
                "版本数量": len(before_versions), "导出前后API报告": before_report,
                "导出前版本列表": before_versions, "导出前全部版本快照": before_snapshots,
                "DOCX结构检查": docx_evidence, "浏览器": browser.version,
                "页面异常": errors, "HTTP 5xx": server_errors,
            })
            return evidence
        except Exception as error:
            evidence.update({"失败原因": f"{type(error).__name__}: {error}", "页面异常": errors, "HTTP 5xx": server_errors})
            if page is not None:
                try:
                    page.screenshot(path=str(output_dir / "失败页面.png"), full_page=True, timeout=5_000)
                except Exception as screenshot_error:
                    evidence["失败截图错误"] = str(screenshot_error)
            raise
    finally:
        if context is not None:
            context.close()
        if browser is not None:
            browser.close()
        playwright.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    temporary_root = Path(tempfile.gettempdir()).resolve()
    parser.add_argument("--output-dir", type=Path, default=temporary_root / "report-docx-export-smoke", help="TMPDIR 下持久保存 DOCX、截图和 JSON 证据")
    parser.add_argument("--browser", help="可选 Chromium 可执行文件路径；默认使用 Playwright 浏览器缓存")
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    try:
        output_dir.relative_to(temporary_root)
    except ValueError:
        parser.error(f"--output-dir 必须位于临时目录 {temporary_root} 内")
    output_dir.mkdir(parents=True, exist_ok=True)
    evidence: dict = {"结果": "失败", "报告": TITLE, "数据性质": "虚构数据，仅用于本地验证"}
    result_code = 1
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="report-docx-export-data-", dir=temporary_root) as data_dir:
        environment = {key: value for key, value in os.environ.items() if not key.startswith("REPORT_MODEL_")}
        environment["REPORT_DATA_DIR"] = data_dir
        with (output_dir / "应用日志.txt").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
            )
            try:
                deadline = time.monotonic() + 45
                while True:
                    if process.poll() is not None:
                        raise RuntimeError(f"应用启动失败，参见 {output_dir / '应用日志.txt'}")
                    try:
                        if httpx.get(base_url + "/api/config", timeout=1).is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    if time.monotonic() >= deadline:
                        raise RuntimeError("等待应用启动超时")
                    time.sleep(0.2)
                run_browser(base_url, args.browser, output_dir, evidence)
                result_code = 0
            except Exception as error:
                evidence.setdefault("失败原因", f"{type(error).__name__}: {error}")
                evidence.setdefault("页面异常", [])
                evidence.setdefault("HTTP 5xx", [])
            finally:
                stop_server(process)
    evidence["应用日志"] = str(output_dir / "应用日志.txt")
    evidence_path = output_dir / "验证结果.json"
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"证据": str(evidence_path), **evidence}, ensure_ascii=False, indent=2))
    return result_code


if __name__ == "__main__":
    raise SystemExit(main())
