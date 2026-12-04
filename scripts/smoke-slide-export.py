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
            name for name in names
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        )
        slides = [ET.fromstring(archive.read(name)) for name in slide_names]
        slide_text = [
            " ".join(node.text or "" for node in slide.findall(".//a:t", NS))
            for slide in slides
        ]
        text = " ".join(slide_text)
        chart_names = [
            name for name in names
            if name.startswith("ppt/charts/chart") and name.endswith(".xml")
        ]
        chart_series_count = sum(
            len(ET.fromstring(archive.read(name)).findall(".//c:ser", NS))
            for name in chart_names
        )
        tables = [slide.find(".//a:tbl", NS) for slide in slides]
        table_count = sum(table is not None for table in tables)
        notes_names = [
            name for name in names
            if name.startswith("ppt/notesSlides/notesSlide") and name.endswith(".xml")
        ]
        notes_text = " ".join(
            node.text or ""
            for name in notes_names
            for node in ET.fromstring(archive.read(name)).findall(".//a:t", NS)
        )
        native_count = sum(
            len(slide.findall(".//a:graphicData", NS))
            for slide in slides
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
    previous_position = -1
    for title in expected["ordered_titles"]:
        position = next(
            (index for index in range(previous_position + 1, len(slide_text)) if title in slide_text[index]),
            None,
        )
        if position is None:
            raise RuntimeError(f"Deck slide order does not include {title} in the expected position")
        previous_position = position
    for value in (expected["report_date"], expected["filters"], expected["source_name"]):
        if value not in notes_text:
            raise RuntimeError(f"Speaker notes are missing expected report context: {value}")
    if not chart_names or native_count == 0 or chart_series_count == 0:
        raise RuntimeError("The downloaded deck contains no editable native chart structure")
    if table_count == 0:
        raise RuntimeError("The downloaded deck contains no editable PowerPoint table")
    if not notes_names:
        raise RuntimeError("The downloaded deck contains no speaker notes")

    print(f"PPTX slides: {len(slides)}")
    print(f"Editable slide text items: {sum(len(slide.findall('.//a:t', NS)) for slide in slides)}")
    print(f"Native PowerPoint charts: {len(chart_names)}")
    print(f"Native chart data series: {chart_series_count}")
    print(f"Editable PowerPoint tables: {table_count}")
    print(f"Speaker-note slides: {len(notes_names)}")
    print("Image-export chart label: present")
    return len(slides)


def pdf_page_count(pdf_path: Path) -> int:
    # LibreOffice emits ordinary page dictionaries, so page count can be checked
    # without adding a PDF parsing dependency to the project.
    contents = pdf_path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page\b", contents))


def main() -> int:
    libreoffice = shutil.which("libreoffice") or shutil.which("soffice")
    if not libreoffice:
        raise RuntimeError(
            "LibreOffice is required to render the exported deck. Install LibreOffice Impress "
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
            sys.executable, "-m", "uvicorn", "report_workbench.app:app",
            "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning",
        ]
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log_file, stderr=subprocess.STDOUT)
        try:
            wait_for_app(base_url, process, log_path)
            _, _, created = request(base_url, "/api/jobs", method="POST", payload={
                "title": "Weekly Sales Saved Report",
                "mode": "rules",
                "template": "overview",
                "sources": [{"name": sample_path.name, "kind": "csv", "content": csv_text}],
            })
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
                raise RuntimeError(f"The sample saved report failed: {report_before.get('error', '')}")

            _, _, metadata_body = request(base_url, f"/api/jobs/{report_id}/presentation")
            metadata = json.loads(metadata_body)
            sections = metadata.get("sections", [])
            if not sections:
                raise RuntimeError("Presentation metadata did not include report sections")
            native_chart = pick_chart(metadata.get("charts", []), True)
            image_chart = pick_chart(metadata.get("charts", []), False)
            selected_sections = sections[:2]
            edited_section_title = "Meeting: " + selected_sections[0]["title"]
            filters = "Week starting 2027-03-15"
            report_date = str(metadata.get("report_date") or "")
            if not report_date:
                raise RuntimeError("Presentation metadata did not include the saved report date")
            selected = [
                {
                    **section,
                    "included": True,
                    "slide_title": edited_section_title if index == 0 else section["title"],
                    "layout": "standard" if index == 0 else "compact",
                }
                for index, section in enumerate(selected_sections)
            ]
            slide_order = ["title", "findings"]
            slide_order.extend(f"section:{section['id']}" for section in selected)
            slide_order.extend((f"chart:{native_chart['id']}", f"chart:{image_chart['id']}"))
            section_titles = [section["slide_title"] for section in selected]
            payload = {
                "sections": selected,
                "chart_ids": [native_chart["id"], image_chart["id"]],
                "slide_order": slide_order,
                "include_title": True,
                "include_findings": True,
                "filters": filters,
                "deck_title": "Weekly Sales Meeting",
            }

            # The browser renders preview cards from this metadata and selection
            # before download. Keep its chosen preview order explicit here too.
            preview_titles = [payload["deck_title"], "关键发现"]
            preview_titles.extend(section["slide_title"] for section in selected)
            preview_titles.extend((native_chart["title"], image_chart["title"]))
            if edited_section_title not in preview_titles or len(preview_titles) != len(slide_order):
                raise RuntimeError("Presentation preview outline omitted a selected slide")
            print(f"Client preview outline prepared before download: {len(preview_titles)} slides")

            status, headers, deck_bytes = request(
                base_url, f"/api/jobs/{report_id}/presentation/export", method="POST", payload=payload
            )
            if status != 200 or not headers.get("Content-Type", "").startswith(PPTX_MIME):
                raise RuntimeError("Presentation export did not return a PowerPoint file")
            if not deck_bytes.startswith(b"PK") or "attachment" not in headers.get("Content-Disposition", ""):
                raise RuntimeError("Presentation export response is not a downloadable PPTX attachment")
            deck_path = temp / "weekly-sales-meeting.pptx"
            deck_path.write_bytes(deck_bytes)
            _, _, after_body = request(base_url, f"/api/jobs/{report_id}")
            report_after = json.loads(after_body)
            if report_before != report_after:
                raise RuntimeError("Saved report changed during presentation export")
            print("Saved report unchanged after export: yes")

            slide_count = inspect_deck(deck_path, {
                "deck_title": payload["deck_title"],
                "edited_section_title": edited_section_title,
                "ordered_titles": [
                    payload["deck_title"], "关键发现", *section_titles,
                    native_chart["title"], image_chart["title"],
                ],
                "report_date": report_date,
                "filters": filters,
                "source_name": sample_path.name,
            })
            render_dir = temp / "rendered"
            render_dir.mkdir()
            profile = temp / "libreoffice-profile"
            result = subprocess.run([
                libreoffice,
                f"-env:UserInstallation={profile.as_uri()}",
                "--headless", "--convert-to", "pdf", "--outdir", str(render_dir), str(deck_path),
            ], capture_output=True, text=True, timeout=90)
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
