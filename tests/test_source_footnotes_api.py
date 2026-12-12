import json
from io import BytesIO
import posixpath
from uuid import uuid4
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient

from report_workbench.app import create_app


REPORT = """# 来源注脚 API 报告

## 结论

此结论有依据[^source-2]，重复引用仍指向同一来源[^source-2]。
"""

PPTX_REPORT = """# 来源注脚 PPTX 报告

## 执行摘要
此摘要不引用来源，用于确认引用不会进入自动摘要幻灯片。

## 详细分析
年度公开数据[^source-2]支持结论，重复引证仍应跳转[^source-2]。
"""

PPTX_NAMESPACES = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}


def _slide_relationship_target(slide_path, relationship):
    target = relationship["Target"]
    return (
        target.lstrip("/")
        if target.startswith("/")
        else posixpath.normpath(posixpath.join(posixpath.dirname(slide_path), target))
    )


def test_report_preview_and_exports_render_source_footnotes_and_backlinks(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    sources = [
        {"name": "未引用来源", "url": "https://example.org/unused"},
        {"name": "年度公开数据", "url": "https://example.org/annual-data"},
    ]

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "来源注脚 API 报告", REPORT, "source-footnotes-api"
        )
        with client.app.state.store.connect() as connection:
            connection.execute(
                "UPDATE jobs SET sources=? WHERE id=? AND workspace=?",
                (json.dumps(sources, ensure_ascii=False), report_id, workspace),
            )

        preview = client.get(
            f"/api/jobs/{report_id}/preview", params={"workspace": workspace}
        )
        markdown = client.get(f"/api/jobs/{report_id}/export/md", headers=headers)
        html = client.get(f"/api/jobs/{report_id}/export/html", headers=headers)

        assert preview.status_code == markdown.status_code == html.status_code == 200

        assert 'id="source-2-ref"' in markdown.text
        assert markdown.text.count("[1](#source-2)") == 2
        assert 'id="source-2"' in markdown.text
        assert "[年度公开数据](<https://example.org/annual-data>)" in markdown.text
        assert "[↩](#source-2-ref)" in markdown.text
        assert "未引用来源" not in markdown.text
        assert "https://example.org/unused" not in markdown.text

        for rendered_html in (preview.text, html.text):
            assert 'id="source-2-ref"' in rendered_html
            assert 'href="#source-2"' in rendered_html
            assert 'id="source-2"' in rendered_html
            assert 'href="#source-2-ref"' in rendered_html
            assert 'href="https://example.org/annual-data"' in rendered_html
            assert "年度公开数据" in rendered_html
            assert "未引用来源" not in rendered_html
            assert "https://example.org/unused" not in rendered_html


def test_pptx_export_links_source_citations_and_omits_unused_sources(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    sources = [
        {"name": "未引用来源", "url": "https://example.org/unused"},
        {"name": "年度公开数据", "url": "https://example.org/annual-data"},
    ]

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "来源注脚 PPTX 报告", PPTX_REPORT, "source-footnotes-pptx"
        )
        with client.app.state.store.connect() as connection:
            connection.execute(
                "UPDATE jobs SET sources=? WHERE id=? AND workspace=?",
                (json.dumps(sources, ensure_ascii=False), report_id, workspace),
            )

        response = client.get(f"/api/jobs/{report_id}/export/pptx", headers=headers)

    assert response.status_code == 200, response.text

    with ZipFile(BytesIO(response.content)) as archive:
        slide_paths = sorted(
            (
                path for path in archive.namelist()
                if path.startswith("ppt/slides/slide") and path.endswith(".xml")
            ),
            key=lambda path: int(path.removesuffix(".xml").rsplit("slide", 1)[1]),
        )
        slides = {path: ET.fromstring(archive.read(path)) for path in slide_paths}
        relationships = {}
        for path in slide_paths:
            rels_path = posixpath.join(
                "ppt/slides/_rels", posixpath.basename(path) + ".rels"
            )
            rels_root = ET.fromstring(archive.read(rels_path))
            relationships[path] = {
                item.attrib["Id"]: item.attrib
                for item in rels_root.findall("rel:Relationship", PPTX_NAMESPACES)
            }

    slide_text = {
        path: " ".join(
            node.text or ""
            for node in slide.findall(".//a:t", PPTX_NAMESPACES)
        )
        for path, slide in slides.items()
    }
    all_text = " ".join(slide_text.values())
    assert "未引用来源" not in all_text
    assert "https://example.org/unused" not in all_text

    source_slide = next(path for path, text in slide_text.items() if "资料来源" in text)
    assert "年度公开数据" in slide_text[source_slide]
    citation_targets = []
    body_slide = None
    for path, slide in slides.items():
        for run in slide.findall(".//a:r", PPTX_NAMESPACES):
            run_text = "".join(
                node.text or "" for node in run.findall(".//a:t", PPTX_NAMESPACES)
            )
            if run_text != "[1]":
                continue
            body_slide = path
            click = run.find("a:rPr/a:hlinkClick", PPTX_NAMESPACES)
            assert click is not None
            relationship = relationships[path][click.attrib[f"{{{PPTX_NAMESPACES['r']}}}id"]]
            assert relationship["Type"].endswith("/slide")
            citation_targets.append(_slide_relationship_target(path, relationship))

    assert body_slide is not None
    assert "重复引证仍应跳转" in slide_text[body_slide]
    assert citation_targets == [source_slide, source_slide]

    backlinks = []
    for run in slides[source_slide].findall(".//a:r", PPTX_NAMESPACES):
        run_text = "".join(
            node.text or "" for node in run.findall(".//a:t", PPTX_NAMESPACES)
        )
        if run_text != "↩":
            continue
        click = run.find("a:rPr/a:hlinkClick", PPTX_NAMESPACES)
        assert click is not None
        relationship = relationships[source_slide][click.attrib[f"{{{PPTX_NAMESPACES['r']}}}id"]]
        assert relationship["Type"].endswith("/slide")
        backlinks.append(_slide_relationship_target(source_slide, relationship))
    assert backlinks == [body_slide]

    source_urls = [
        relationship["Target"]
        for relationship in relationships[source_slide].values()
        if relationship.get("Type", "").endswith("/hyperlink")
        and relationship.get("TargetMode") == "External"
    ]
    assert "https://example.org/annual-data" in source_urls
    assert "https://example.org/unused" not in source_urls
