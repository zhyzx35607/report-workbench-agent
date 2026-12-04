#!/usr/bin/env python3
"""Exercise saved-report presentation export through the running FastAPI app."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "9d54f315-7c82-4ca1-a809-1f369d72a2bf"
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
}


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
    def application_log():
        return log_path.read_text(encoding="utf-8", errors="replace").strip()

    deadline = time.monotonic() + 45
    last_error = ""
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Application exited early.\n{application_log()}")
        try:
            request(base_url, "/api/config")
            return
        except (OSError, RuntimeError) as error:
            last_error = str(error)
            time.sleep(0.2)
    raise RuntimeError(
        f"Application did not start. Last request error: {last_error}\n{application_log()}"
    )


def pick_chart(charts, native: bool):
    chart = next((item for item in charts if item.get("native") is native), None)
    if chart is None:
        kind = "native" if native else "image"
        raise RuntimeError(f"The sample report did not provide a {kind}-export chart")
    return chart


def inspect_deck(deck_path: Path, expected: dict) -> int:
    with ZipFile(deck_path) as archive:
        names = archive.namelist()
        slide_names = sorted(
            (name for name in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)),
            key=lambda name: int(re.search(r"slide(\d+)", name).group(1)),
        )
        slides = [ET.fromstring(archive.read(name)) for name in slide_names]
        slide_text = [
            " ".join(node.text or "" for node in slide.findall(".//a:t", NS)) for slide in slides
        ]
        text = " ".join(slide_text)
        chart_names = [
            name for name in names if name.startswith("ppt/charts/chart") and name.endswith(".xml")
        ]
        chart_series_count = sum(
            len(ET.fromstring(archive.read(name)).findall(".//c:ser", NS)) for name in chart_names
        )
        tables = [table for slide in slides for table in slide.findall(".//a:tbl", NS)]
        table_count = len(tables)
        table_text = " ".join(
            node.text or "" for table in tables for node in table.findall(".//a:t", NS)
        )
        slide_run_sizes = [
            {
                int(size)
                for node in slide.findall(".//a:rPr", NS) + slide.findall(".//a:defRPr", NS)
                if (size := node.get("sz", "")).isdigit()
            }
            for slide in slides
        ]
        media_names = [name for name in names if name.startswith("ppt/media/")]
        notes_names = [
            name
            for name in names
            if name.startswith("ppt/notesSlides/notesSlide") and name.endswith(".xml")
        ]
        notes_text = " ".join(
            node.text or ""
            for name in notes_names
            for node in ET.fromstring(archive.read(name)).findall(".//a:t", NS)
        )
        native_count = sum(
            1
            for slide in slides
            for graphic in slide.findall(".//a:graphicData", NS)
            if graphic.get("uri") == NS["c"]
        )

    required = [
        expected["deck_title"],
        expected["edited_section_title"],
        "Chart exported as an image",
        "Editable native chart",
    ]
    for value in required:
        if value not in text:
            raise RuntimeError(f"Downloaded deck is missing expected slide text: {value}")
    if len(slide_text) != len(expected["ordered_titles"]):
        raise RuntimeError(
            f"Deck contains {len(slide_text)} slides; {len(expected['ordered_titles'])} selected slides were expected"
        )
    for index, title in enumerate(expected["ordered_titles"]):
        if title not in slide_text[index]:
            raise RuntimeError(
                f"Slide {index + 1} is out of order or missing its expected title: {title}"
            )
    for title in expected.get("excluded_titles", []):
        if any(title in value for value in slide_text):
            raise RuntimeError(f"An excluded slide was exported: {title}")
    for value in (expected["report_date"], expected["filters"], expected["source_name"]):
        if value not in notes_text:
            raise RuntimeError(f"Speaker notes are missing expected report context: {value}")
    if not chart_names or native_count == 0 or chart_series_count == 0:
        raise RuntimeError("The downloaded deck contains no editable native chart structure")
    if table_count == 0:
        raise RuntimeError("The downloaded deck contains no editable PowerPoint table")
    for value in expected.get("table_values", []):
        if value not in table_text:
            raise RuntimeError(f"Editable PowerPoint table is missing report data: {value}")
    for layout in expected.get("layouts", []):
        title = layout["title"]
        index = next((i for i, value in enumerate(slide_text) if title in value), None)
        if index is None or layout["font_size"] not in slide_run_sizes[index]:
            raise RuntimeError(
                f"Selected {layout['layout']} layout was not reflected in the exported slide: {title}"
            )
    if not media_names:
        raise RuntimeError("The image-fallback chart did not embed a picture")
    if not notes_names:
        raise RuntimeError("The downloaded deck contains no speaker notes")

    print(f"PPTX slides: {len(slides)}")
    print(f"Editable slide text items: {sum(len(slide.findall('.//a:t', NS)) for slide in slides)}")
    print(f"Native PowerPoint charts: {len(chart_names)}")
    print(f"Native chart data series: {chart_series_count}")
    print(f"Editable PowerPoint tables: {table_count}")
    print(f"Editable table content inspected: {', '.join(expected.get('table_values', []))}")
    print(
        f"Selected layouts inspected: {', '.join(item['layout'] for item in expected.get('layouts', []))}"
    )
    print(f"Speaker-note slides: {len(notes_names)}")
    print(f"Embedded chart fallback images: {len(media_names)}")
    print("Image-export chart label: present")
    return len(slides)


def pdf_page_count(pdf_path: Path) -> int:
    # LibreOffice emits ordinary page dictionaries, so page count can be checked
    # without adding a PDF parsing dependency to the project.
    contents = pdf_path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page\b", contents))


def export_through_browser(base_url: str, metadata: dict, temp: Path) -> tuple[Path, dict]:
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise RuntimeError(
            "Playwright is required for the real browser workflow. Install the slide-smoke extra "
            "and run `python -m playwright install chromium`."
        ) from error

    sections = metadata.get("sections", [])
    charts = metadata.get("charts", [])
    if len(sections) < 4:
        raise RuntimeError("The saved-report sample needs four sections for selection checks")
    selected_sections = [sections[1], sections[3]]
    selected_ids = {section["id"] for section in selected_sections}
    native_chart = pick_chart(charts, True)
    image_chart = pick_chart(charts, False)
    chart_ids = {native_chart["id"], image_chart["id"]}
    filters = "Week starting 2027-03-15"
    deck_title = "Weekly Sales Meeting"
    edited_section_title = "Meeting: " + selected_sections[0]["title"]
    chart_titles = {
        native_chart["id"]: "Revenue trend (editable)",
        image_chart["id"]: "Revenue trend (image)",
    }
    selected_charts = [chart for chart in charts if chart["id"] in chart_ids]
    expected_preview_titles = [
        "关键发现",
        deck_title,
        edited_section_title,
        selected_sections[1]["title"],
        *(chart_titles[chart["id"]] for chart in selected_charts),
    ]
    workspace_script = f"localStorage.setItem('report-workspace', {json.dumps(WORKSPACE_ID)});"

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(accept_downloads=True)
            page.add_init_script(workspace_script)
            page.goto(base_url, wait_until="domcontentloaded", timeout=30_000)
            history_report = page.locator("#history button").filter(has_text=metadata["title"])
            history_report.first.wait_for(timeout=30_000)
            history_report.first.click()
            page.wait_for_function(
                "document.getElementById('export-pptx').disabled === false", timeout=30_000
            )
            page.locator("#export-pptx").click()
            page.locator("#presentation-dialog[open]").wait_for(timeout=20_000)

            items = page.locator("#presentation-items .presentation-item")
            if items.count() != 2 + len(sections) + len(charts):
                raise RuntimeError("The presentation dialog did not load every saved-report item")
            for section in sections:
                item = page.locator(
                    f"#presentation-items .presentation-item[data-kind='section'][data-id='{section['id']}']"
                )
                checkbox = item.locator("input[type='checkbox']")
                if section["id"] in selected_ids:
                    checkbox.check()
                    layout = (
                        "standard" if section["id"] == selected_sections[0]["id"] else "compact"
                    )
                    item.locator(".presentation-item-layout").select_option(layout)
                    if section["id"] == selected_sections[0]["id"]:
                        item.locator(".presentation-item-title").fill(edited_section_title)
                else:
                    checkbox.uncheck()
            for chart in charts:
                item = page.locator(
                    f"#presentation-items .presentation-item[data-kind='chart'][data-id='{chart['id']}']"
                )
                checkbox = item.locator("input[type='checkbox']")
                if chart["id"] in chart_ids:
                    checkbox.check()
                    item.locator(".presentation-item-title").fill(chart_titles[chart["id"]])
                else:
                    checkbox.uncheck()
            page.locator("#presentation-title").fill(deck_title)
            page.locator("#presentation-filters").fill(filters)

            # Move the findings slide ahead of the cover using the actual UI control.
            page.locator(
                "#presentation-items .presentation-item[data-kind='findings'] .presentation-move[aria-label^='上移']"
            ).click()
            cards = page.locator(
                "#presentation-preview-list .presentation-preview-slide"
            ).evaluate_all(
                "cards => cards.map(card => ({title: card.querySelector('strong')?.textContent || '', text: card.innerText}))"
            )
            preview_titles = [card["title"] for card in cards]
            if preview_titles != expected_preview_titles:
                raise RuntimeError(f"Browser preview order/titles are incorrect: {preview_titles}")
            if page.locator("#presentation-slide-count").inner_text().strip() != f"{len(cards)} 张":
                raise RuntimeError("Browser preview slide count does not match its selected cards")
            if metadata["report_date"] not in cards[1]["text"]:
                raise RuntimeError("Browser cover preview is missing the saved report date")
            for section, layout in zip(selected_sections, ("标准", "紧凑")):
                card = next(
                    card
                    for card in cards
                    if card["title"] in {edited_section_title, selected_sections[1]["title"]}
                    and ("版式 · " + layout) in card["text"]
                )
                if not section.get("preview") or section["preview"] not in card["text"]:
                    raise RuntimeError(
                        "Browser section preview is missing saved-report summary content"
                    )
            for chart in selected_charts:
                card = next(card for card in cards if card["title"] == chart_titles[chart["id"]])
                label = "可编辑图表" if chart["native"] else "图表以图片呈现"
                if label not in card["text"]:
                    raise RuntimeError(
                        f"Browser chart preview is missing its export label: {label}"
                    )

            deck_path = temp / "weekly-sales-meeting.pptx"
            with page.expect_download(timeout=30_000) as download_info:
                with page.expect_response(
                    lambda response: response.url.endswith(
                        f"/api/jobs/{metadata['id']}/presentation/export"
                    ),
                    timeout=30_000,
                ) as response_info:
                    page.locator("#presentation-download").click()
            response = response_info.value
            download = download_info.value
            headers = response.all_headers()
            if response.status != 200 or not headers.get("content-type", "").startswith(PPTX_MIME):
                raise RuntimeError("The browser presentation export endpoint did not return a PPTX")
            if "attachment" not in headers.get("content-disposition", ""):
                raise RuntimeError("The browser export response was not a downloadable attachment")
            download.save_as(deck_path)
            if not deck_path.exists() or not deck_path.read_bytes().startswith(b"PK"):
                raise RuntimeError("The browser did not download a valid PowerPoint file")
            if page.locator("#presentation-status").inner_text().strip() != "演示文稿已下载。":
                raise RuntimeError("The presentation dialog did not confirm the browser download")
            browser.close()
    except PlaywrightError as error:
        raise RuntimeError(f"Real browser presentation workflow failed: {error}") from error

    expected = {
        "deck_title": deck_title,
        "edited_section_title": edited_section_title,
        "ordered_titles": preview_titles,
        "report_date": metadata["report_date"],
        "filters": filters,
        "source_name": metadata["sources"][0]["name"],
        "excluded_titles": [
            section["title"] for section in sections if section["id"] not in selected_ids
        ],
        "table_values": ["revenue", "1650"],
        "layouts": [
            {"title": edited_section_title, "layout": "standard", "font_size": 1500},
            {"title": selected_sections[1]["title"], "layout": "compact", "font_size": 1300},
        ],
    }
    print(f"Real browser preview cards inspected: {len(preview_titles)}")
    print(
        "Browser interactions inspected: selection, exclusion, reordering, edited titles, and layouts"
    )
    return deck_path, expected


def main() -> int:
    libreoffice = shutil.which("libreoffice") or shutil.which("soffice")
    if not libreoffice:
        raise RuntimeError(
            "LibreOffice is required to render the exported deck. Install LibreOffice Impress "
            "and rerun this smoke."
        )
    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        raise RuntimeError(
            "pdftotext is required to inspect rendered slide content. Install Poppler tools "
            "and rerun this smoke."
        )

    sample_path = ROOT / "examples" / "weekly-sales.csv"
    csv_text = sample_path.read_text(encoding="utf-8")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix="slide-export-smoke-") as temporary:
        temp = Path(temporary)
        data_dir = temp / "data"
        data_dir.mkdir()
        log_path = temp / "application.log"
        log_file = log_path.open("w", encoding="utf-8")
        env = os.environ.copy()
        env["REPORT_DATA_DIR"] = str(data_dir)
        command = [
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
        ]
        process = subprocess.Popen(
            command, cwd=ROOT, env=env, stdout=log_file, stderr=subprocess.STDOUT
        )
        try:
            wait_for_app(base_url, process, log_path)
            _, _, created = request(
                base_url,
                "/api/jobs",
                method="POST",
                payload={
                    "title": "Weekly Sales Saved Report",
                    "mode": "rules",
                    "template": "overview",
                    "sources": [{"name": sample_path.name, "kind": "csv", "content": csv_text}],
                },
            )
            report_id = json.loads(created)["id"]
            deadline = time.monotonic() + 20
            while True:
                _, _, current = request(base_url, f"/api/jobs/{report_id}")
                report_before = json.loads(current)
                if report_before["status"] in {"completed", "failed", "cancelled"}:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError("The sample saved report did not finish within 20 seconds")
                time.sleep(0.1)
            if report_before["status"] != "completed":
                raise RuntimeError(
                    f"The sample saved report failed: {report_before.get('error', '')}"
                )

            _, _, metadata_body = request(base_url, f"/api/jobs/{report_id}/presentation")
            metadata = json.loads(metadata_body)
            sections = metadata.get("sections", [])
            if not sections:
                raise RuntimeError("Presentation metadata did not include report sections")
            native_chart = pick_chart(metadata.get("charts", []), True)
            image_chart = pick_chart(metadata.get("charts", []), False)
            report_date = str(metadata.get("report_date") or "")
            if not report_date:
                raise RuntimeError("Presentation metadata did not include the saved report date")
            deck_path, expected = export_through_browser(base_url, metadata, temp)
            _, _, after_body = request(base_url, f"/api/jobs/{report_id}")
            report_after = json.loads(after_body)
            if report_before != report_after:
                raise RuntimeError("Saved report changed during presentation export")
            print("Saved report unchanged after export: yes")
            slide_count = inspect_deck(deck_path, expected)
            render_dir = temp / "rendered"
            render_dir.mkdir()
            profile = temp / "libreoffice-profile"
            result = subprocess.run(
                [
                    libreoffice,
                    f"-env:UserInstallation={profile.as_uri()}",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(render_dir),
                    str(deck_path),
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            pdf_path = render_dir / "weekly-sales-meeting.pdf"
            if result.returncode != 0 or not pdf_path.exists():
                raise RuntimeError(
                    "LibreOffice failed to render the deck. "
                    + (result.stderr.strip() or result.stdout.strip())
                )
            rendered_pages = pdf_page_count(pdf_path)
            if rendered_pages != slide_count:
                raise RuntimeError(
                    f"LibreOffice rendered {rendered_pages} pages for {slide_count} slides"
                )
            print(f"LibreOffice rendered pages: {rendered_pages}")
            text_result = subprocess.run(
                [pdftotext, "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if text_result.returncode != 0:
                raise RuntimeError(
                    "Could not inspect rendered PDF text: " + text_result.stderr.strip()
                )
            rendered_text = text_result.stdout
            for value in [
                expected["deck_title"],
                expected["edited_section_title"],
                "revenue",
                "1650",
                "Chart exported as an image",
            ]:
                if value not in rendered_text:
                    raise RuntimeError(
                        f"LibreOffice-rendered PDF is missing expected content: {value}"
                    )
            print(
                "Rendered PDF content inspected: edited title, editable table values, deck title, and image-fallback label present"
            )
            print("Saved-report presentation export smoke: PASS")
            return 0
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            log_file.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Smoke failed: {error}", file=sys.stderr)
        raise SystemExit(1)
