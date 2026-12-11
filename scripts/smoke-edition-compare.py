#!/usr/bin/env python3
"""Create two saved report editions, compare them in the app, and open the HTML export."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples" / "edition_compare"
WORKSPACE_ID = "9d54f315-7c82-4ca1-a809-1f369d72a2bf"


def request(base_url: str, path: str, *, method: str = "GET", payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"X-Workspace-Id": WORKSPACE_ID}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base_url + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path} returned HTTP {error.code}: {detail}") from error


def wait_for_app(base_url: str, process: subprocess.Popen, log_path: Path):
    deadline = time.monotonic() + 45
    last_error = ""
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Application exited early.\n{log_path.read_text(encoding='utf-8')}")
        try:
            request(base_url, "/api/config")
            return
        except (OSError, RuntimeError) as error:
            last_error = str(error)
            time.sleep(0.2)
    raise RuntimeError(
        f"Application did not start. Last request error: {last_error}\n"
        f"{log_path.read_text(encoding='utf-8', errors='replace')}"
    )


def create_saved_edition(page, base_url: str, title: str, report_markdown: str) -> dict:
    """Create a report and save its edited Markdown through the workbench UI."""
    page.goto(base_url, wait_until="networkidle")
    page.locator("#title").fill(title)
    page.locator("#mode").select_option("rules")
    page.locator("#template").select_option("overview")
    page.locator("#paste-kind").select_option("md")
    page.locator("#paste-name").fill(title + ".md")
    page.locator("#paste").fill(report_markdown)
    page.locator("#add-paste").click()
    page.locator("#generate").click()

    page.locator("#result-meta").wait_for(state="visible", timeout=30000)
    page.locator("#report-editor").evaluate("element => element.open = true")
    editor = page.locator("#report-markdown-editor")
    editor.fill(report_markdown)
    page.locator("#report-version-name").fill("对比演示保存版")
    page.locator("#save-report-edits").click()
    page.wait_for_function(
        "document.querySelector('#report-editor-status')?.textContent === '报告已保存。'",
        timeout=15000,
    )

    _, _, jobs_body = request(base_url, "/api/jobs")
    jobs = json.loads(jobs_body)
    matching_job = next((job for job in jobs if job["title"] == title), None)
    if matching_job is None:
        raise RuntimeError(f"Saved report is missing from history: {title}")
    _, _, saved = request(base_url, f"/api/jobs/{matching_job['id']}")
    report = json.loads(saved)
    if report["markdown"] != report_markdown:
        raise RuntimeError(f"Saved edition did not retain its Markdown: {title}")
    return report


def get_title(section: dict | None) -> str:
    return (section or {}).get("title", "")


def inspect_comparison(comparison: dict, previous: dict, current: dict) -> dict[str, str]:
    old_only = {section["title"] for section in comparison["unmatched"]["previous"]}
    new_only = {section["title"] for section in comparison["unmatched"]["current"]}
    if "Distribution mix" not in old_only or "Channel performance" not in new_only:
        raise RuntimeError("Renamed headings were not left available for a manual match")
    if "Retired promotion" not in old_only or "New region" not in new_only:
        raise RuntimeError("The comparison did not mark the removed and added sections")

    sections = comparison["sections"]
    method = next(
        (
            section
            for section in sections
            if get_title(section.get("previous")) == "Method"
            and get_title(section.get("current")) == "Method"
        ),
        None,
    )
    if not method or method["status"] != "unchanged":
        raise RuntimeError("The reordered Method section was not preserved as unchanged")
    previous_method_position = previous["markdown"].splitlines().index("## Method")
    current_method_position = current["markdown"].splitlines().index("## Method")
    if previous_method_position == current_method_position:
        raise RuntimeError("The sample editions do not reorder the Method section")

    executive = next(
        section
        for section in sections
        if get_title(section.get("previous")) == "Executive summary"
    )
    repeated = [
        change
        for change in executive["numeric_changes"]
        if str(change["previous_value"]) == "120" and str(change["current_value"]) == "150"
    ]
    if len(repeated) < 2:
        raise RuntimeError(
            "Repeated 120→150 occurrences were collapsed instead of compared individually"
        )
    if any("98%" in str(value) for value in executive["numeric_changes"]):
        raise RuntimeError("The unchanged 98% passage was reported as a numeric change")
    if not all(
        "orders" in change["previous_sentence"].lower()
        and "orders" in change["current_sentence"].lower()
        for change in repeated
    ):
        raise RuntimeError("Numeric changes are missing their surrounding sentences")

    old_section = next(section for section in comparison["unmatched"]["previous"] if section["title"] == "Distribution mix")
    new_section = next(section for section in comparison["unmatched"]["current"] if section["title"] == "Channel performance")
    return {old_section["id"]: new_section["id"]}


class ExportInspector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.extend(value for name, value in attrs if name == "href" and value)

    def handle_data(self, data):
        self.text.append(data)


def open_export_through_http(
    base_url: str, reports: tuple[dict, dict], temp: Path, section_matches: dict[str, str]
) -> None:
    """Inspect the running app and exported file when a browser binary is unavailable."""
    previous, current = reports
    _, _, page = request(base_url, "/")
    _, _, app_js = request(base_url, "/static/app.js")
    page_text, script_text = page.decode("utf-8"), app_js.decode("utf-8")
    for selector in (
        'id="edition-compare-previous"', 'id="edition-compare-current"',
        'id="edition-compare-run"', 'id="edition-compare-correct"',
        'id="edition-compare-export"', 'href="#edition-compare"',
    ):
        if selector not in page_text:
            raise RuntimeError(f"The running app page is missing comparison control {selector}")
    if "/api/edition-compare" not in script_text or "edition-compare-correct" not in script_text:
        raise RuntimeError("The running app does not wire the edition comparison controls")

    payload = {
        "previous_id": previous["id"],
        "current_id": current["id"],
        "section_matches": section_matches,
    }
    _, _, body = request(base_url, "/api/edition-compare/export", method="POST", payload=payload)
    exported_path = temp / "edition-comparison.html"
    exported_path.write_bytes(body)
    with exported_path.open(encoding="utf-8") as source:
        inspector = ExportInspector()
        inspector.feed(source.read())
    exported_text = " ".join(inspector.text)
    for value in (
        "报告版本对照", "Executive summary", "Distribution mix", "Channel performance", "Retired promotion",
        "New region", "120 weekly orders", "150 weekly orders",
        "Late deliveries were 12 out of 120 shipments",
        "Late deliveries were 9 out of 150 shipments", "数值文本变化",
        "数值差异只表示报告文本变化，不代表业务结论。",
    ):
        if value not in exported_text:
            raise RuntimeError(f"Opened exported HTML is missing expected difference: {value}")
    for report in reports:
        if not any(report["id"] in href for href in inspector.links):
            raise RuntimeError(f"Exported HTML has no link to original report {report['title']}")
    print("Running app page and API inspected; the corrected heading pair is returned by comparison.")
    print("Standalone comparison HTML file opened and inspected: differences and original-report links present")


def open_in_app_and_export(
    base_url: str, reports: tuple[dict, dict], temp: Path, section_matches: dict[str, str]
) -> None:
    try:
        from playwright.sync_api import Error as PlaywrightError, sync_playwright
    except ImportError as error:
        print(f"Playwright is unavailable ({error}); using the running-app HTML inspection path.")
        open_export_through_http(base_url, reports, temp, section_matches)
        return

    previous, current = reports
    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).is_file():
            print("Chromium is unavailable; using the running-app HTML inspection path.")
            open_export_through_http(base_url, reports, temp, section_matches)
            return
        try:
            browser = playwright.chromium.launch(headless=True)
        except PlaywrightError as error:
            print(f"Chromium could not start ({error}); using the running-app HTML inspection path.")
            open_export_through_http(base_url, reports, temp, section_matches)
            return
        context = browser.new_context(accept_downloads=True)
        context.add_init_script(
            "if (location.protocol === 'http:' || location.protocol === 'https:') "
            f"localStorage.setItem('report-workspace', {json.dumps(WORKSPACE_ID)});"
        )
        page = context.new_page()
        page.goto(base_url, wait_until="networkidle")
        page.locator(f'#edition-compare-previous option[value="{previous["id"]}"]').wait_for(
            state="attached"
        )
        page.locator("#edition-compare-previous").select_option(previous["id"])
        page.locator("#edition-compare-current").select_option(current["id"])
        page.locator("#edition-compare-run").click()
        page.locator("#edition-compare-result").wait_for(state="visible")
        result = page.locator("#edition-compare-result")
        for value in (
            "Executive summary",
            "Distribution mix",
            "Channel performance",
            "Retired promotion",
            "New region",
            "120 weekly orders",
            "150 weekly orders",
            "Late deliveries were 12 out of 120 shipments",
            "Late deliveries were 9 out of 150 shipments",
            "98%",
            "数值文本变化",
            "文本中的数值变化（仅文本差异，不代表业务结论）",
        ):
            if value not in result.inner_text():
                raise RuntimeError(f"In-app comparison is missing expected difference: {value}")
        report_links = result.locator("a[href]").evaluate_all(
            "items => items.map(item => item.getAttribute('href'))"
        )
        for report in reports:
            if not any(report["id"] in (href or "") for href in report_links):
                raise RuntimeError(f"In-app differences have no original-report link for {report['title']}")

        corrections = page.locator("#edition-compare-corrections")
        corrections.wait_for(state="visible")
        page.locator("#edition-compare-old-section").select_option(label="Distribution mix")
        page.locator("#edition-compare-new-section").select_option(label="Channel performance")
        page.locator("#edition-compare-correct").click()
        result.get_by_text("章节标题：Distribution mix", exact=True).wait_for()
        if "Distribution mix" not in result.inner_text() or "Channel performance" not in result.inner_text():
            raise RuntimeError("The corrected section pair is not visible in the app")

        with page.expect_download() as download_info:
            page.locator("#edition-compare-export").click()
        download = download_info.value
        exported_path = temp / "edition-comparison.html"
        download.save_as(exported_path)
        page.goto(exported_path.as_uri(), wait_until="load")
        exported_text = page.locator("body").inner_text()
        for value in (
            "Executive summary",
            "Distribution mix",
            "Channel performance",
            "Retired promotion",
            "New region",
            "120 weekly orders",
            "150 weekly orders",
            "Late deliveries were 12 out of 120 shipments",
            "Late deliveries were 9 out of 150 shipments",
            "数值文本变化",
            "数值差异只表示报告文本变化，不代表业务结论。",
        ):
            if value not in exported_text:
                raise RuntimeError(f"Exported HTML is missing expected difference: {value}")
        anchors = page.locator("a[href]").evaluate_all(
            "items => items.map(item => item.getAttribute('href'))"
        )
        for report in reports:
            if not any(report["id"] in (href or "") for href in anchors):
                raise RuntimeError(f"Exported HTML has no link to original report {report['title']}")
        print("In-app comparison inspected: edits, additions, removals, contextual numeric changes, and corrected heading pair")
        print("Standalone comparison opened: original-report links and differences present")
        context.close()
        browser.close()


def main() -> int:
    previous_markdown = (FIXTURES / "edition-1.md").read_text(encoding="utf-8")
    current_markdown = (FIXTURES / "edition-2.md").read_text(encoding="utf-8")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="edition-compare-smoke-") as temporary:
        temp = Path(temporary)
        data_dir = temp / "data"
        data_dir.mkdir()
        log_path = temp / "application.log"
        with log_path.open("w", encoding="utf-8") as log_file:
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
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            try:
                wait_for_app(base_url, process, log_path)
                previous = create_saved_edition(
                    base_url, "Regional operations — edition 1", previous_markdown
                )
                current = create_saved_edition(
                    base_url, "Regional operations — edition 2", current_markdown
                )
                payload = {"previous_id": previous["id"], "current_id": current["id"]}
                _, _, response = request(
                    base_url, "/api/edition-compare", method="POST", payload=payload
                )
                comparison = json.loads(response)
                section_matches = inspect_comparison(comparison, previous, current)
                _, _, corrected = request(
                    base_url,
                    "/api/edition-compare",
                    method="POST",
                    payload={**payload, "section_matches": section_matches},
                )
                corrected_comparison = json.loads(corrected)
                matched_rename = next(
                    (
                        section
                        for section in corrected_comparison["sections"]
                        if get_title(section.get("previous")) == "Distribution mix"
                        and get_title(section.get("current")) == "Channel performance"
                    ),
                    None,
                )
                if not matched_rename or matched_rename["status"] != "edited":
                    raise RuntimeError("The manual heading correction did not produce an edited pair")
                if any(
                    section["title"] in {"Distribution mix", "Channel performance"}
                    for group in corrected_comparison["unmatched"].values()
                    for section in group
                ):
                    raise RuntimeError("The corrected heading pair remained unmatched")
                print("Focused checks passed: reordered sections, renamed heading correction, repeated numbers, and unchanged passage")
                open_in_app_and_export(base_url, (previous, current), temp, section_matches)
                print("Saved-report edition comparison smoke: PASS")
                return 0
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError, StopIteration) as error:
        print(f"Smoke failed: {error}", file=sys.stderr)
        raise SystemExit(1)
