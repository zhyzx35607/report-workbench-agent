from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient
from PIL import Image, ImageChops
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.util import Inches
import pytest

from report_workbench.app import create_app
from report_workbench_agent.chart_blocks import render_chart_block_svg
from report_workbench_agent.slide_export import export_pptx
from report_workbench_agent.weekly_brief import build_brief


def _slide_text(slide):
    return "\n".join(
        shape.text for shape in slide.shapes if shape.has_text_frame
    )


def _internal_link_target(slide, run):
    drawing_namespace = "http://schemas.openxmlformats.org/drawingml/2006/main"
    relationships_namespace = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    run_xml = ET.fromstring(run._r.xml)
    hyperlink = run_xml.find(f".//{{{drawing_namespace}}}hlinkClick")
    if hyperlink is None:
        return None
    relationship_id = hyperlink.get(f"{{{relationships_namespace}}}id")
    relationship = slide.part.rels[relationship_id]
    if relationship.reltype != RT.SLIDE:
        return None
    return relationship.target_part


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


def test_pptx_citations_and_source_slides_follow_first_use_order():
    markdown = """# Citation order
## Evidence
Beta appears first [^source-2], then Alpha [^source-1], then Beta again [^source-2].
"""
    sources = [
        {"name": "Alpha", "url": "https://example.com/alpha"},
        {"name": "Beta", "url": "https://example.com/beta"},
        {"name": "Uncited", "url": "https://example.com/uncited"},
    ]
    deck = Presentation(BytesIO(export_pptx(
        markdown,
        "Citation order",
        sources=sources,
        notes={"include_title": False, "include_findings": False},
    )))

    section_slide = next(slide for slide in deck.slides if "Evidence" in _slide_text(slide))
    source_slide = next(slide for slide in deck.slides if "资料来源" in _slide_text(slide))
    source_rows = [
        shape.text for shape in source_slide.shapes
        if shape.has_text_frame and re.match(r"^\[\d+\] ", shape.text)
    ]

    assert "Beta appears first [1], then Alpha [2], then Beta again [1]." in _slide_text(section_slide)
    assert source_rows == [
        "[1] Beta — https://example.com/beta",
        "[2] Alpha — https://example.com/alpha",
    ]


def test_pptx_source_slides_omit_uncited_sources():
    deck = Presentation(BytesIO(export_pptx(
        "# Report\n\n## Findings\n\nOnly Alpha is cited [^source-1].",
        "Report",
        sources=[
            {"name": "Alpha"},
            {"name": "Uncited Beta"},
            {"name": "Also uncited"},
        ],
        notes={"include_title": False, "include_findings": False},
    )))
    source_slide = next(slide for slide in deck.slides if "资料来源" in _slide_text(slide))

    assert "[1] Alpha" in _slide_text(source_slide)
    assert "Uncited Beta" not in _slide_text(source_slide)
    assert "Also uncited" not in _slide_text(source_slide)


def test_pptx_citations_and_source_backlinks_navigate_between_slides():
    markdown = """# Citation links
## Evidence
Beta appears first [^source-2], then Alpha [^source-1].
"""
    deck = Presentation(BytesIO(export_pptx(
        markdown,
        "Citation links",
        sources=[{"name": "Alpha"}, {"name": "Beta"}],
        notes={"include_title": False, "include_findings": False},
    )))
    section_slide = next(slide for slide in deck.slides if "Evidence" in _slide_text(slide))
    source_slide = next(slide for slide in deck.slides if "资料来源" in _slide_text(slide))

    citation_targets = [
        _internal_link_target(section_slide, run)
        for shape in section_slide.shapes if shape.has_text_frame
        for paragraph in shape.text_frame.paragraphs
        for run in paragraph.runs if run.text in {"[1]", "[2]"}
    ]
    backlink_targets = [
        _internal_link_target(source_slide, run)
        for shape in source_slide.shapes if shape.has_text_frame
        for paragraph in shape.text_frame.paragraphs
        for run in paragraph.runs if run.text == "↩"
    ]

    assert len(citation_targets) == 2
    assert all(target.partname == source_slide.part.partname for target in citation_targets)
    assert len(backlink_targets) == 2
    assert all(target.partname == section_slide.part.partname for target in backlink_targets)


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


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_rendered_table_chart_is_visible_and_fits_above_slide_caption(kind):
    rows = [
        {"category": "华东", "value": "182.4"},
        {"category": "华南", "value": "146.8"},
        {"category": "东北", "value": None},
        {"category": "西北区域重点客户服务中心的月度业务统计", "value": "-125.8"},
    ]
    if kind == "bar":
        rows.extend({"category": f"门店{index}", "value": index} for index in range(26))
    svg = render_chart_block_svg({
        "chart_type": kind, "title": "各区域销售额", "unit": "万元", "rows": rows,
    })
    deck = Presentation(BytesIO(export_pptx(
        "# 区域月报", "区域月报", charts=[{"kind": kind, "title": "各区域销售额", "svg": svg}],
    )))
    slide = deck.slides[-1]
    picture = next(shape for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE)
    caption = next(shape for shape in slide.shapes if shape.has_text_frame and "静态图像" in shape.text)
    image = Image.open(BytesIO(picture.image.blob)).convert("RGBA")
    assert image.getchannel("A").getextrema() == (255, 255)
    ink = ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, "white"))
    bounds = ink.getbbox()
    assert bounds and 0 < bounds[0] < bounds[2] < image.width
    root = ET.fromstring(svg)
    green = (23, 106, 97, 255)
    if kind == "bar":
        bar = root.find('.//{*}rect[@fill="#176a61"]')
        scale = image.width / float(root.attrib["viewBox"].split()[2])
        center_x = (float(bar.attrib["x"]) + float(bar.attrib["width"]) / 2) * scale
        center_y = (float(bar.attrib["y"]) + float(bar.attrib["height"]) / 2) * scale
        assert image.getpixel((round(center_x), round(center_y))) == green
        value_label = next(
            node for node in root.findall('.//{*}text')
            if node.attrib.get("fill") == "#203b41" and node.text == "182.4万元"
        )
        label_x = round(float(value_label.attrib["x"]) * scale)
        assert ink.crop((label_x, round(center_y - 10), image.width, round(center_y + 10))).getbbox()
    else:
        point = root.find('.//{*}circle')
        scale = image.width / float(root.attrib["viewBox"].split()[2])
        assert image.getpixel((round(float(point.attrib["cx"]) * scale), round(float(point.attrib["cy"]) * scale))) == green
    assert picture.width / picture.height == pytest.approx(image.width / image.height)
    assert abs(picture.left * 2 + picture.width - deck.slide_width) <= 1
    assert picture.top >= Inches(1.72)
    assert picture.top + picture.height <= caption.top - Inches(0.1)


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
