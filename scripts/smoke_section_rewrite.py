#!/usr/bin/env python3
"""Exercise selected-section rewriting through the local app and Chromium.

The script uses the configured model service directly through the application.
When model settings are absent or the configured service cannot be reached, it
still saves, reopens, and exports a synthetic report, then records a blocked
result with the retained evidence directory.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
TITLE = "按章节改写本地验证报告"
SOURCE_NAME = "章节改写合成资料.md"
MANUAL_MARKER = "MANUAL-ONLY-THIRD-CHAPTER-20261215"
UNTOUCHED_MARKER = "UNCHANGED-SECOND-CHAPTER-20261215"
SELECTED_SECTION = "经营情况"
INSTRUCTIONS = "请用简洁中文改写本章节，保留事实数字和来源标记 [^source-1]，不要增加材料外事实。"
SOURCE_CONTENT = "合成验证资料。经营收入同比增长 12%，用于本地章节改写验证。"
DRAFT_MARKDOWN = f"""# {TITLE}

本报告用于在本地验证只改写所选章节。

## {SELECTED_SECTION}

经营收入同比增长 12%，依据合成验证资料 [^source-1]。

## 市场变化

{UNTOUCHED_MARKER} 行业需求保持稳定，本段应原样保留。

## 人工编辑保障

人工核对后的内容必须保留。标记：{MANUAL_MARKER}
"""


class SmokeBlocked(RuntimeError):
    """The browser/export path ran, but a required model-backed step was unavailable."""


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def cached_browser(playwright, override: str | None) -> str:
    candidates = [Path(override).expanduser()] if override else [Path(playwright.chromium.executable_path)]
    if not override:
        cache_roots = [Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "ms-playwright"]
        if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            cache_roots.insert(0, Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]).expanduser())
        for cache_root in cache_roots:
            candidates.extend(sorted(cache_root.glob("chromium-*/chrome-linux*/chrome"), reverse=True))
            candidates.extend(sorted(cache_root.glob("chromium_headless_shell-*/chrome-linux*/headless_shell"), reverse=True))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise RuntimeError("未找到已缓存的 Chromium；请使用 --browser 指定本地可执行文件。")


def start_server(data_dir: Path, port: int, raw_log) -> subprocess.Popen:
    environment = os.environ.copy()
    environment["REPORT_DATA_DIR"] = str(data_dir)
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=ROOT,
        env=environment,
        stdout=raw_log,
        stderr=subprocess.STDOUT,
    )
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("本地报告应用启动失败。")
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/config", timeout=1).is_success:
                return process
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    stop_server(process)
    raise RuntimeError("等待本地报告应用启动超时。")


def stop_server(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def redact(text: str) -> str:
    secrets = [
        os.environ.get("REPORT_MODEL_API_KEY", ""),
        os.environ.get("OPENAI_API_KEY", ""),
    ]
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    text = re.sub(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+", r"\1[REDACTED]", text)
    text = re.sub(r"(?i)(api[_-]?key|token|password)(\s*[:=]\s*)[^\s,;]+", r"\1\2[REDACTED]", text)
    return text


def persist_redacted_log(raw_log_path: Path, final_log_path: Path) -> None:
    raw = raw_log_path.read_text(encoding="utf-8", errors="replace") if raw_log_path.exists() else ""
    final_log_path.write_text(redact(raw), encoding="utf-8")
    raw_log_path.unlink(missing_ok=True)


def wait_for_report(client: httpx.Client, report_id: str, timeout: int = 120) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{report_id}")
        response.raise_for_status()
        report = response.json()
        if report.get("status") in {"completed", "failed", "cancelled"}:
            if report["status"] != "completed":
                raise RuntimeError(f"规则报告生成未完成：{report.get('error') or report['status']}")
            return report
        time.sleep(0.2)
    raise RuntimeError("等待规则报告生成超时。")


def create_report(page) -> str:
    page.locator("#title").fill(TITLE)
    page.locator("#mode").select_option("rules")
    page.locator("#template").select_option("overview")
    page.locator("#files").set_input_files({
        "name": SOURCE_NAME,
        "mimeType": "text/markdown",
        "buffer": SOURCE_CONTENT.encode("utf-8"),
    })
    expect(page.locator("#sources .source-chip")).to_have_count(1)
    with page.expect_response(
        lambda response: response.request.method == "POST" and response.url.endswith("/api/jobs")
    ) as created:
        page.locator("#generate").click()
    assert created.value.status == 202, created.value.text()
    report_id = created.value.json()["id"]
    expect(page.locator("#report-editor")).to_be_visible()
    return report_id


def open_editor(page) -> None:
    editor = page.locator("#report-editor")
    expect(editor).to_be_visible()
    if not editor.evaluate("element => element.open"):
        editor.locator(":scope > summary").click()


def save_markdown(page, report_id: str) -> None:
    open_editor(page)
    page.locator("#report-markdown-editor").fill(DRAFT_MARKDOWN)
    page.locator("#report-version-name").fill("章节改写验证初稿")
    with page.expect_response(
        lambda response: response.request.method == "PATCH"
        and response.url.endswith(f"/api/jobs/{report_id}")
    ) as saved:
        page.locator("#save-report-edits").click()
    assert saved.value.ok, f"保存合成报告失败：{saved.value.status} {saved.value.text()}"
    expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")


def section_map(markdown: str) -> tuple[str, dict[str, str]]:
    intro: list[str] = []
    sections: dict[str, str] = {}
    current_title: str | None = None
    body: list[str] = []
    for line in markdown.splitlines():
        heading = re.match(r"^##\s+(.+?)\s*#*\s*$", line)
        if heading:
            if current_title is not None:
                sections[current_title] = "\n".join(body).strip()
            current_title = heading.group(1).strip()
            body = []
        elif current_title is None:
            intro.append(line)
        else:
            body.append(line)
    if current_title is not None:
        sections[current_title] = "\n".join(body).strip()
    return "\n".join(intro).strip(), sections


def selected_option_value(page) -> str:
    select = page.locator("#section-rewrite-section")
    expect(select).to_be_enabled()
    options = select.locator("option").all()
    for option in options:
        label = option.inner_text().strip()
        if label == SELECTED_SECTION or label.endswith(SELECTED_SECTION):
            value = option.get_attribute("value")
            if value:
                return value
    labels = [option.inner_text().strip() for option in options]
    raise RuntimeError(f"章节选择器中找不到目标章节 {SELECTED_SECTION}：{labels}")


def response_json(response) -> dict:
    try:
        return response.json()
    except Exception:
        return {"response_text": response.text()}


def generate_rewrite(page, report_id: str, index: int) -> tuple[dict, object]:
    option_value = selected_option_value(page)
    page.locator("#section-rewrite-section").select_option(option_value)
    page.locator("#section-rewrite-instructions").fill(INSTRUCTIONS)
    expect(page.locator("#section-rewrite-generate")).to_be_enabled()
    with page.expect_response(
        lambda response: response.request.method == "POST"
        and response.url.endswith(f"/api/jobs/{report_id}/section-rewrites")
    ) as generated:
        page.locator("#section-rewrite-generate").click()
    response = generated.value
    payload = response_json(response)
    if response.status in {404, 502, 503, 504}:
        raise SmokeBlocked(f"章节改写 API 或模型服务暂不可用，HTTP {response.status}。")
    assert response.status in {200, 201, 202}, f"生成改写建议失败：HTTP {response.status} {response.text()}"
    expect(page.locator("#section-rewrite-preview")).to_be_visible(timeout=180_000)
    expect(page.locator("#section-rewrite-apply")).to_be_enabled()
    expect(page.locator("#section-rewrite-discard")).to_be_enabled()
    rendered = {
        "原文": page.locator("#section-rewrite-original").inner_text(),
        "建议稿": page.locator("#section-rewrite-proposed").inner_text(),
        "来源列表": page.locator("#section-rewrite-sources").inner_text(),
    }
    assert rendered["建议稿"].strip(), "改写预览没有建议文本。"
    return {"api": payload, "预览": rendered, "序号": index}, response


def apply_or_discard(page, report_id: str, action: str) -> dict:
    button_id = "section-rewrite-discard" if action == "discard" else "section-rewrite-apply"
    suffix = f"/section-rewrites/"
    with page.expect_response(
        lambda response: response.request.method == "POST"
        and f"/api/jobs/{report_id}{suffix}" in response.url
        and response.url.endswith(f"/{action}")
    ) as completed:
        page.locator(f"#{button_id}").click()
    response = completed.value
    assert response.ok, f"{action} 请求失败：HTTP {response.status} {response.text()}"
    expect(page.locator("#section-rewrite-preview")).to_be_hidden()
    return {"status": response.status, "body": response_json(response)}


def read_report(client: httpx.Client, report_id: str) -> dict:
    response = client.get(f"/api/jobs/{report_id}")
    response.raise_for_status()
    return response.json()


def open_report(page, report_id: str, title: str) -> None:
    expect(page.locator("#history .history-item").filter(has_text=title)).to_be_visible()
    with page.expect_response(
        lambda response: response.request.method == "GET"
        and response.url.endswith(f"/api/jobs/{report_id}") and response.ok
    ):
        page.locator("#history .history-item").filter(has_text=title).click()
    expect(page.locator("#report-editor")).to_be_visible()


def run_browser(base_url: str, browser_path: str | None, output_dir: Path,
                client: httpx.Client, restart_server, workspace: str) -> dict:
    result: dict = {
        "status": "failed",
        "report_title": TITLE,
        "data_nature": "synthetic local verification data",
        "model_service_configured": False,
        "steps": [],
        "artifacts": {},
    }
    page_errors: list[str] = []
    api_errors: list[str] = []
    with sync_playwright() as playwright:
        executable = cached_browser(playwright, browser_path)
        browser = playwright.chromium.launch(headless=True, executable_path=executable)
        context = browser.new_context(
            viewport={"width": 1440, "height": 1100},
            accept_downloads=True,
            extra_http_headers={"X-Workspace-Id": workspace},
        )
        context.add_init_script(
            f"if (window === window.top && location.origin === {json.dumps(base_url)}) "
            f"localStorage.setItem('report-workspace', {json.dumps(workspace)});"
        )
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        page.on("response", lambda response: api_errors.append(f"{response.status} {response.url}")
                if "/api/" in response.url and response.status >= 400 else None)
        try:
            with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok) as config_event:
                page.goto(base_url, wait_until="domcontentloaded")
            config = response_json(config_event.value)
            result["model_service_configured"] = bool(config.get("model_available"))
            result["browser_version"] = browser.version

            report_id = create_report(page)
            result["report_id"] = report_id
            wait_for_report(client, report_id)
            result["steps"].append("created rules-mode synthetic report in Chromium")

            save_markdown(page, report_id)
            before = read_report(client, report_id)
            assert before["markdown"] == DRAFT_MARKDOWN, "通过浏览器保存的 Markdown 与合成草稿不一致。"
            result["steps"].append("saved three-section draft and manual edit marker through the report editor")
            before_screenshot = output_dir / "draft-saved.png"
            page.screenshot(path=str(before_screenshot), full_page=True)
            result["artifacts"]["draft_screenshot"] = str(before_screenshot)

            has_model_settings = bool(os.environ.get("REPORT_MODEL_BASE_URL") and os.environ.get("REPORT_MODEL_NAME"))
            if not has_model_settings:
                missing = [name for name in ("REPORT_MODEL_BASE_URL", "REPORT_MODEL_NAME") if not os.environ.get(name)]
                raise SmokeBlocked("缺少模型服务配置：" + ", ".join(missing) + "。")
            if not config.get("model_available"):
                raise SmokeBlocked("本地应用未报告模型服务可用，未发起模型请求。")

            rewrite_panel = page.locator("#section-rewrite-panel")
            expect(rewrite_panel).to_be_visible()
            first, _ = generate_rewrite(page, report_id, 1)
            result["first_rewrite"] = first
            preview_screenshot = output_dir / "rewrite-preview.png"
            page.screenshot(path=str(preview_screenshot), full_page=True)
            result["artifacts"]["rewrite_preview_screenshot"] = str(preview_screenshot)
            first_source_info = first["预览"]["来源列表"]
            if not first_source_info.strip():
                raise AssertionError("改写预览没有显示来源信息。")
            discarded = apply_or_discard(page, report_id, "discard")
            result["discard"] = discarded
            after_discard = read_report(client, report_id)
            assert after_discard["markdown"] == DRAFT_MARKDOWN, "放弃建议后报告正文发生了变化。"
            result["steps"].append("generated and discarded a real model suggestion without changing the report")

            second, _ = generate_rewrite(page, report_id, 2)
            result["second_rewrite"] = second
            second_source_info = second["预览"]["来源列表"]
            if not second_source_info.strip():
                raise AssertionError("再次生成的改写预览没有显示来源信息。")
            result["apply"] = apply_or_discard(page, report_id, "apply")
            after_apply = read_report(client, report_id)
            original_intro, original_sections = section_map(DRAFT_MARKDOWN)
            applied_intro, applied_sections = section_map(after_apply["markdown"])
            assert applied_intro == original_intro, "确认改写影响了章节外的前言。"
            for title in ("市场变化", "人工编辑保障"):
                assert applied_sections.get(title) == original_sections[title], f"未选择章节 {title} 发生了变化。"
            assert MANUAL_MARKER in applied_sections["人工编辑保障"], "第三章人工编辑标记丢失。"
            assert after_apply["markdown"] != DRAFT_MARKDOWN, "确认改写没有改变报告正文。"
            result["steps"].append("applied a second real model suggestion and verified untouched sections")

            result["applied_markdown"] = after_apply["markdown"]
            restart_server()
            result["steps"].append("restarted the local application against the same persisted database")
            persisted = read_report(client, report_id)
            assert persisted["markdown"] == after_apply["markdown"], "重启后报告 Markdown 不一致。"

            with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok):
                page.reload(wait_until="domcontentloaded")
            open_report(page, report_id, TITLE)
            reopened = read_report(client, report_id)
            assert reopened["markdown"] == after_apply["markdown"], "浏览器重新打开后报告正文不一致。"
            expect(page.locator("#report-markdown-editor")).to_have_value(after_apply["markdown"])
            reopened_screenshot = output_dir / "report-reopened.png"
            page.screenshot(path=str(reopened_screenshot), full_page=True)
            result["artifacts"]["reopened_screenshot"] = str(reopened_screenshot)
            result["steps"].append("reopened the persisted report in Chromium after restart")

            with page.expect_download() as download_event:
                page.locator("#export-md").click()
            download = download_event.value
            export_path = output_dir / "report-export.md"
            download.save_as(str(export_path))
            exported = export_path.read_text(encoding="utf-8")
            for marker in ("经营情况", "市场变化", "人工编辑保障", MANUAL_MARKER):
                assert marker in exported, f"Markdown 导出中缺少内容：{marker}"
            result["artifacts"]["markdown_export"] = str(export_path)
            result["steps"].append("downloaded Markdown through the page export button after restart")
            result["status"] = "passed"
        except SmokeBlocked as blocked:
            result["status"] = "blocked"
            result["blocked_reason"] = str(blocked)
            result["steps"].append("model-backed rewrite flow was blocked; browser edit/restart/export continued")
            finish_independent_steps(page, base_url, output_dir, client, restart_server, result, workspace)
        except Exception as error:
            result["status"] = "failed"
            result["error"] = redact(f"{type(error).__name__}: {error}")
            screenshot_path = output_dir / "failure.png"
            try:
                page.screenshot(path=str(screenshot_path), full_page=True)
                result["artifacts"]["failure_screenshot"] = str(screenshot_path)
            except Exception:
                pass
        finally:
            result["page_errors"] = [redact(error) for error in page_errors]
            result["api_errors"] = [redact(error) for error in api_errors]
            browser.close()
    return result


def finish_independent_steps(page, base_url: str, output_dir: Path, client: httpx.Client,
                             restart_server, result: dict, workspace: str) -> None:
    """Complete persistence and export evidence even when the model is unavailable."""
    report_id = result["report_id"]
    current = read_report(client, report_id)
    restart_server()
    persisted = read_report(client, report_id)
    assert persisted["markdown"] == current["markdown"], "重启后报告 Markdown 不一致。"
    with page.expect_response(lambda response: response.url.endswith("/api/config") and response.ok):
        page.reload(wait_until="domcontentloaded")
    open_report(page, report_id, TITLE)
    expect(page.locator("#report-markdown-editor")).to_have_value(persisted["markdown"])
    screenshot_path = output_dir / "report-reopened.png"
    page.screenshot(path=str(screenshot_path), full_page=True)
    result["artifacts"]["reopened_screenshot"] = str(screenshot_path)
    result["steps"].append("reopened the saved draft after restarting the local application")
    with page.expect_download() as download_event:
        page.locator("#export-md").click()
    export_path = output_dir / "report-export.md"
    download_event.value.save_as(str(export_path))
    exported = export_path.read_text(encoding="utf-8")
    for marker in ("经营情况", "市场变化", "人工编辑保障", MANUAL_MARKER):
        assert marker in exported, f"Markdown 导出中缺少内容：{marker}"
    result["artifacts"]["markdown_export"] = str(export_path)
    result["steps"].append("downloaded Markdown through the page export button after restart")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="可选 Chromium 可执行文件路径")
    parser.add_argument("--evidence-dir", type=Path, help="持久保存截图、日志、导出与结果 JSON 的目录")
    args = parser.parse_args()

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    evidence_dir = args.evidence_dir or Path(tempfile.gettempdir()) / f"smoke-section-rewrite-{timestamp}"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    raw_log_path = evidence_dir / ".application.log.raw"
    log_path = evidence_dir / "application.log"
    result_path = evidence_dir / "result.json"
    data_dir = evidence_dir / "application-data"
    data_dir.mkdir(exist_ok=True)
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    workspace = str(uuid4())
    result: dict = {"status": "failed", "artifacts": {}}
    server: subprocess.Popen | None = None

    try:
        with raw_log_path.open("w", encoding="utf-8") as raw_log:
            server = start_server(data_dir, port, raw_log)
            with httpx.Client(base_url=base_url, headers={"X-Workspace-Id": workspace}, timeout=30) as client:
                def restart() -> None:
                    nonlocal server
                    stop_server(server)
                    raw_log.flush()
                    server = start_server(data_dir, port, raw_log)

                result = run_browser(base_url, args.browser, evidence_dir, client, restart, workspace)
    except Exception as error:
        result["status"] = "failed"
        result["error"] = redact(f"{type(error).__name__}: {error}")
    finally:
        stop_server(server)
        persist_redacted_log(raw_log_path, log_path)
        result.setdefault("artifacts", {})
        result["artifacts"]["application_log"] = str(log_path)
        result["artifacts"]["result_json"] = str(result_path)
        result["evidence_directory"] = str(evidence_dir)
        result["synthetic_data_only"] = True
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "passed":
        return 0
    if result["status"] == "blocked":
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
