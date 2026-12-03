from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient

from report_workbench.app import create_app
from report_workbench_agent.slide_export import export_pptx
from report_workbench_agent.weekly_brief import build_brief


def test_weekly_brief_exports_sections_figures_visual_and_source_note():
    root = Path(__file__).resolve().parents[1]
    csv_text = (root / "examples/weekly-sales.csv").read_text(encoding="utf-8")
    brief = build_brief(
        csv_text, "date", "revenue", "category", "2027-03-15",
        source_name="weekly-sales.csv",
    )

    deck = export_pptx(
        brief["markdown"], "Weekly Business Brief", evidence=[{"name": "weekly-sales.csv"}]
    )
    assert deck.startswith(b"PK")

    with ZipFile(BytesIO(deck)) as archive:
        slide_files = sorted(
            name for name in archive.namelist()
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        )
        slides = [ET.fromstring(archive.read(name)) for name in slide_files]
        ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        text = " ".join(
            node.text or "" for slide in slides for node in slide.findall(".//a:t", ns)
        )
        has_table = any(slide.findall(".//a:tbl", ns) for slide in slides)
        has_chart = any(name.startswith("ppt/charts/chart") for name in archive.namelist())

    assert slide_files
    assert "Weekly Business Brief" in text
    assert "Executive summary" in text
    assert "Period comparison" in text
    assert "Category ranking" in text
    assert "1,100" in text and "550" in text
    assert "Clothing" in text and "450" in text
    assert "weekly-sales.csv" in text
    assert has_table or has_chart


def test_weekly_brief_api_downloads_powerpoint(tmp_path):
    root = Path(__file__).resolve().parents[1]
    csv_text = (root / "examples/weekly-sales.csv").read_text(encoding="utf-8")
    brief = build_brief(
        csv_text, "date", "revenue", "category", "2027-03-15",
        source_name="weekly-sales.csv",
    )

    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/weekly-brief/export/pptx",
            json={
                "markdown": brief["markdown"],
                "title": "Weekly Business Brief",
                "source_name": "weekly-sales.csv",
            },
        )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    )
    assert 'filename="weekly-business-brief.pptx"' in response.headers["content-disposition"]
    with ZipFile(BytesIO(response.content)) as archive:
        assert "ppt/presentation.xml" in archive.namelist()
