#!/usr/bin/env python3
"""Verify report sharing and author follow-up in two real browser contexts."""

from __future__ import annotations

import argparse
from contextlib import suppress
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "weekly-sales.csv"
TITLE = "合成审阅流程验证"
COMMENT = "请复核本章节的合成汇总。"
REPLY = "已核对示例数据，汇总正确。"


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _stop_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _start_server(data_dir: Path) -> tuple[subprocess.Popen, str]:
    port = _free_port()
    env = os.environ.copy()
    env["REPORT_DATA_DIR"] = str(data_dir)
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
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("local application failed to start")
        try:
            with urllib.request.urlopen(base_url, timeout=1) as response:
                if response.status == 200:
                    return process, base_url
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    _stop_server(process)
    raise RuntimeError("timed out waiting for local application")


def _run_browser(base_url: str, browser_path: str | None) -> dict:
    workspace = str(uuid4())
    page_errors: list[bool] = []
    api_errors: list[int] = []
    stage = "open author workspace"
    browser = None
    author_context = None
    guest_context = None
    try:
        # Chromium's Unix-domain socket limit is exceeded when its temporary
        # profile inherits this workspace's long TMPDIR path.
        os.environ["TMPDIR"] = "/tmp"
        tempfile.tempdir = "/tmp"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, executable_path=browser_path)
            author_context = browser.new_context(viewport={"width": 1440, "height": 1000})
            author_context.add_init_script(
                "if (window === window.top && location.origin === "
                + json.dumps(base_url)
                + ") "
                + "localStorage.setItem('report-workspace', "
                + json.dumps(workspace)
                + ");"
            )
            author = author_context.new_page()
            author.set_default_timeout(30_000)
            author.on("pageerror", lambda _error: page_errors.append(True))
            author.on(
                "response",
                lambda response: api_errors.append(response.status)
                if "/api/" in response.url and response.status >= 400
                else None,
            )

            stage = "generate synthetic report in author workspace"
            with author.expect_response(
                lambda response: response.url.endswith("/api/config") and response.ok
            ):
                author.goto(base_url, wait_until="domcontentloaded")
            expect(author.locator("#generate")).to_be_visible()
            author.locator("#title").fill(TITLE)
            author.locator("#mode").select_option("rules")
            author.locator("#template").select_option("overview")
            author.locator("#files").set_input_files(
                {
                    "name": EXAMPLE.name,
                    "mimeType": "text/csv",
                    "buffer": EXAMPLE.read_bytes(),
                }
            )
            expect(author.locator("#sources .source-chip")).to_have_count(1)
            with author.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith("/api/jobs")
            ) as created:
                author.locator("#generate").click()
            assert created.value.status == 202
            report_id = created.value.json()["id"]
            expect(author.locator("#review-share-panel")).to_be_visible(timeout=60_000)
            expect(author.locator("#review-comments")).to_be_visible()
            expect(author.locator("#review-comment-anchor option")).not_to_have_count(0)

            stage = "create review link from author page"
            with author.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith(f"/api/jobs/{report_id}/review-share")
            ) as created_share:
                author.locator("#review-share-create").click()
            assert created_share.value.status == 201
            share_url = created_share.value.json()["url"]
            parsed_share_url = urlsplit(share_url)
            assert parsed_share_url.netloc == urlsplit(base_url).netloc
            assert parsed_share_url.path.startswith("/review/")
            expect(author.locator("#review-share-link")).to_have_value(share_url)

            stage = "open read-only review page in isolated guest context"
            guest_context = browser.new_context(viewport={"width": 1200, "height": 900})
            assert guest_context is not author_context
            guest = guest_context.new_page()
            guest.set_default_timeout(30_000)
            guest.on("pageerror", lambda _error: page_errors.append(True))
            guest.on(
                "response",
                lambda response: api_errors.append(response.status)
                if "/api/" in response.url and response.status >= 400
                else None,
            )
            guest.goto(share_url, wait_until="domcontentloaded")
            expect(guest.locator("#shared-report-title")).to_have_text(TITLE)
            expect(guest.locator("#shared-review-status")).to_have_text("报告已载入。")
            frame = guest.locator("#shared-report-frame")
            expect(frame).to_be_visible()
            assert frame.get_attribute("sandbox") == ""
            assert guest.evaluate("() => localStorage.getItem('report-workspace')") is None
            expect(guest.locator("#report-markdown-editor")).to_have_count(0)
            frame_body = guest.frame_locator("#shared-report-frame").locator("body")
            expect(frame_body).to_be_visible()
            assert frame_body.locator(
                "form, input, textarea, button, [contenteditable='true']"
            ).count() == 0

            stage = "submit chapter comment from guest page"
            anchor = guest.locator("#shared-comment-anchor")
            expect(anchor.locator("option").nth(1)).to_be_attached(timeout=30_000)
            section_label = anchor.locator("option").nth(1).text_content().strip()
            assert section_label and section_label != "报告正文"
            anchor.select_option(index=1)
            guest.locator("#shared-comment-author").fill("同事审阅人")
            guest.locator("#shared-comment-body").fill(COMMENT)
            with guest.expect_response(
                lambda response: response.request.method == "POST"
                and "/api/review-shares/" in response.url
                and response.url.endswith("/comments")
            ) as submitted:
                guest.locator("#shared-comment-submit").click()
            assert submitted.value.status == 201
            comment_id = submitted.value.json()["id"]
            expect(guest.locator("#shared-review-status")).to_have_text(
                "意见已提交，感谢审阅。"
            )
            expect(guest.locator("#shared-comment-list")).to_contain_text(COMMENT)
            expect(guest.locator("#shared-comment-list")).to_contain_text(section_label)

            stage = "reply to guest comment from author page"
            author.locator("#review-comments-filter").select_option("all")
            card = author.locator(f"#review-comment-{comment_id}")
            expect(card).to_be_visible()
            expect(card.locator(".review-comment-body-text")).to_have_text(COMMENT)
            author.locator("#review-comment-author").fill("报告作者")
            reply_form = card.locator(".review-comment-reply-form")
            reply_form.locator("textarea").fill(REPLY)
            with author.expect_response(
                lambda response: response.request.method == "POST"
                and response.url.endswith(f"/review-comments/{comment_id}/replies")
            ) as replied:
                reply_form.get_by_role("button", name="回复", exact=True).click()
            stage = "verify author reply response"
            assert replied.value.status == 201
            stage = "verify author reply on comment card"
            expect(card.locator(".review-comment-replies")).to_contain_text(REPLY)

            stage = "mark comment handled from author page"
            with author.expect_response(
                lambda response: response.request.method == "PATCH"
                and response.url.endswith(f"/review-comments/{comment_id}")
            ) as resolved:
                card.get_by_role("button", name="标记已处理", exact=True).click()
            stage = "verify resolved API response"
            assert resolved.value.status == 200
            stage = "verify resolved state in author page"
            expect(card.locator(".review-comment-state")).to_have_text("已处理")
            stage = "verify resolved API state"
            assert resolved.value.json()["status"] == "resolved"

            assert not page_errors, "browser page errors occurred"
            assert not api_errors, "application API errors occurred"
            return {
                "scenario": "review-sharing-live-browser-e2e",
                "result": "passed",
                "report_created_in_author_ui": True,
                "share_link_created_in_author_ui": True,
                "guest_context_isolated": True,
                "guest_report_sandboxed_read_only": True,
                "section_comment_submitted_by_guest": True,
                "reply_added_by_author": True,
                "comment_marked_resolved_by_author": True,
                "browser_page_errors": 0,
                "application_api_errors": 0,
            }
    except Exception as error:
        raise RuntimeError(
            f"review-sharing browser smoke failed at step: {stage} ({type(error).__name__})"
        ) from None
    finally:
        if guest_context is not None:
            with suppress(Exception):
                guest_context.close()
        if author_context is not None:
            with suppress(Exception):
                author_context.close()
        if browser is not None:
            with suppress(Exception):
                browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser",
        help="optional Chromium executable path when the Playwright browser is elsewhere",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="optional file for a sanitized JSON result (contains no share token or report data)",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="review-sharing-browser-", dir=ROOT) as temporary:
        process, base_url = _start_server(Path(temporary) / "data")
        try:
            result = _run_browser(base_url, args.browser)
        finally:
            _stop_server(process)
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    print(serialized, end="")


if __name__ == "__main__":
    main()
