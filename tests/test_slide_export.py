from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient
from pptx import Presentation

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


def test_saved_report_export_preserves_escaped_table_pipes_and_duplicate_categories():
    markdown = """# Regional sales
## Regions
| Region | Sales |
| --- | ---: |
| North\\|East | 10 |
"""
    charts = [{
        "id": "repeated-regions",
        "kind": "bar",
        "title": "Sales by region",
        "series": [
            ("Actual", [{"row": "North", "value": 10}, {"row": "North", "value": 15}]),
            ("Plan", [{"row": "North", "value": 20}, {"row": "North", "value": 30}]),
        ],
    }]

    deck = export_pptx(markdown, "Regional sales", charts=charts)
    chart_ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
    drawing_ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    with ZipFile(BytesIO(deck)) as archive:
        names = archive.namelist()
        slide_names = sorted(
            name for name in names
            if name.startswith("ppt/slides/slide") and name.endswith(".xml")
        )
        slides = [ET.fromstring(archive.read(name)) for name in slide_names]
        table_values = {
            node.text or ""
            for slide in slides
            for node in slide.findall(".//a:tbl//a:t", drawing_ns)
        }
        chart_name = next(
            name for name in names
            if name.startswith("ppt/charts/chart") and name.endswith(".xml")
        )
        chart = ET.fromstring(archive.read(chart_name))

    series = chart.findall(".//c:ser", chart_ns)
    assert "North|East" in table_values
    assert len(series) == 2
    for exported_series, expected_values in zip(series, (["10", "15"], ["20", "30"])):
        categories = [
            node.text or ""
            for node in exported_series.findall(".//c:cat//c:pt/c:v", chart_ns)
        ]
        values = [
            node.text or ""
            for node in exported_series.findall(".//c:val//c:numCache/c:pt/c:v", chart_ns)
        ]
        assert categories == ["North", "North"]
        assert values == expected_values


def test_saved_table_chart_exports_the_provided_svg_as_a_static_png():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="320">'
        '<rect width="640" height="320" fill="white"/>'
        '<text x="20" y="40" font-family="Noto Sans CJK SC">华东新增客户</text>'
        '<path d="M20 200L120 80 M320 140L420 100" fill="none" stroke="#176a61"/>'
        '</svg>'
    )
    chart = {
        "id": "table-chart", "kind": "line", "title": "区域新增客户",
        "svg": svg, "native": False,
        "note": "东北缺少数值，保留为空，不补零。",
    }
    deck = export_pptx("# 区域月报", "区域月报", charts=[chart])

    with ZipFile(BytesIO(deck)) as archive:
        names = archive.namelist()
        images = [name for name in names if name.startswith("ppt/media/")]
        assert images and all(name.endswith(".png") for name in images)
        assert archive.read(images[0]).startswith(b"\x89PNG\r\n\x1a\n")
        assert not any(name.startswith("ppt/charts/") for name in names)
        notes = "".join(
            archive.read(name).decode("utf-8")
            for name in names if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", name)
        )
        assert "东北缺少数值" in notes


def test_saved_report_pptx_uses_team_cover_and_footer_style():
    brand_kit = {
        "name": "运营分析团队",
        "cover_title": "团队经营报告",
        "cover_subtitle": "月度复盘",
        "cover_text": "仅供团队内部讨论",
        "logo_text": "运营部",
        "footer_text": "运营分析团队 · 内部使用",
        "primary_color": "#184d45",
        "accent_color": "#c18b42",
    }
    deck_bytes = export_pptx(
        "# 原报告标题\n\n## 业务概览\n\n原报告正文。",
        "原报告标题",
        brand_kit=brand_kit,
    )
    deck = Presentation(BytesIO(deck_bytes))

    cover = deck.slides[0]
    cover_text = "\n".join(
        shape.text for shape in cover.shapes if shape.has_text_frame
    )
    slide_text = "\n".join(
        shape.text
        for slide in deck.slides
        for shape in slide.shapes
        if shape.has_text_frame
    )

    assert cover.background.fill.fore_color.rgb == (24, 77, 69)
    assert "团队经营报告" in cover_text
    assert "月度复盘" in cover_text
    assert "仅供团队内部讨论" in cover_text
    assert "运营部" in cover_text
    assert "原报告正文" in slide_text
    assert slide_text.count("运营分析团队 · 内部使用") >= 2
    assert deck.slides[1].shapes[0].fill.fore_color.rgb == (24, 77, 69)
