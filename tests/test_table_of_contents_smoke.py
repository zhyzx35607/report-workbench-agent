from html.parser import HTMLParser
from io import BytesIO
import posixpath
from uuid import uuid4
from zipfile import ZipFile
import xml.etree.ElementTree as ET
from urllib.parse import unquote

from fastapi.testclient import TestClient
from markdown_it import MarkdownIt

from report_workbench.app import create_app
from report_workbench_agent.table_of_contents import extract_headings, markdown_with_toc


REPORT = """# 季度运营报告

## 执行摘要
第一部分正文。

### 关键发现
需要进一步核实的发现。

## 执行摘要
重复章节用于验证目录锚点唯一。

## 后续计划
下一季度的行动安排。

## A
第一段英文标题。

## A
重复英文标题。

## A-2
标题 slug 与重复标题后缀冲突。

## 目录
正文中的“目录”标题不应被自动目录抢占锚点。
"""


class _ReportNavigation(HTMLParser):
    def __init__(self):
        super().__init__()
        self.heading_ids = []
        self.toc_targets = []
        self._inside_toc = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "nav" and "report-toc" in attributes.get("class", "").split():
            self._inside_toc = True
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} and attributes.get("id"):
            self.heading_ids.append(attributes["id"])
        if self._inside_toc and tag == "a":
            href = attributes.get("href", "")
            if href.startswith("#"):
                self.toc_targets.append(href[1:])

    def handle_endtag(self, tag):
        if tag == "nav":
            self._inside_toc = False


class _MarkdownNavigation(HTMLParser):
    def __init__(self):
        super().__init__()
        self.anchor_ids = []
        self.fragment_targets = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if attributes.get("id"):
            self.anchor_ids.append(attributes["id"])
        if tag == "a" and attributes.get("href", "").startswith("#"):
            self.fragment_targets.append(unquote(attributes["href"][1:]))


def _navigation(document):
    parsed = _ReportNavigation()
    parsed.feed(document)
    return parsed


def _pptx_toc_links(content):
    namespaces = {
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    }
    with ZipFile(BytesIO(content)) as archive:
        slide_paths = sorted(
            path for path in archive.namelist()
            if path.startswith("ppt/slides/slide") and path.endswith(".xml")
        )
        slides = {path: ET.fromstring(archive.read(path)) for path in slide_paths}
        slide_text = {
            path: " ".join(node.text or "" for node in slide.findall(".//a:t", namespaces))
            for path, slide in slides.items()
        }
        toc_path = next(path for path, text in slide_text.items() if "章节目录" in text)
        relationship_path = posixpath.join(
            "ppt/slides/_rels", posixpath.basename(toc_path) + ".rels"
        )
        relationship_root = ET.fromstring(archive.read(relationship_path))
        relationships = {
            relationship.attrib["Id"]: relationship.attrib["Target"]
            for relationship in relationship_root.findall("rel:Relationship", namespaces)
        }
        links = []
        for shape in slides[toc_path].findall(".//p:sp", namespaces):
            label = "".join(
                node.text or "" for node in shape.findall(".//a:t", namespaces)
            )
            click = shape.find(".//a:hlinkClick", namespaces)
            if click is None:
                continue
            target = relationships[click.attrib[f"{{{namespaces['r']}}}id"]]
            target_path = (
                target.lstrip("/")
                if target.startswith("/")
                else posixpath.normpath(posixpath.join(posixpath.dirname(toc_path), target))
            )
            links.append((label.removeprefix("›").strip(), slide_text[target_path]))
        return links


def test_multisection_report_toc_can_be_toggled_and_links_to_headings(tmp_path):
    workspace_id = str(uuid4())
    report_id = str(uuid4())

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace_id, "季度运营报告", REPORT, "toc-smoke"
        )
        headers = {"X-Workspace-Id": workspace_id}

        preview_without_toc = client.get(
            f"/api/jobs/{report_id}/preview", params={"workspace": workspace_id}
        )
        export_without_toc = client.get(
            f"/api/jobs/{report_id}/export/html", headers=headers,
            params={"include_toc": "false"},
        )
        markdown_without_toc = client.get(
            f"/api/jobs/{report_id}/export/md", headers=headers,
            params={"include_toc": "false"},
        )
        assert preview_without_toc.status_code == 200
        assert export_without_toc.status_code == 200
        assert markdown_without_toc.status_code == 200
        assert "**目录**" not in markdown_without_toc.text
        without_toc = _navigation(export_without_toc.text)
        extracted = extract_headings(REPORT)
        extracted_ids = [str(heading["anchor"]) for heading in extracted]
        assert not without_toc.toc_targets
        assert without_toc.heading_ids == ["季度运营报告", *extracted_ids]
        assert extracted_ids[-4:] == ["a", "a-2", "a-2-2", "目录"]
        assert len(extracted_ids) == len(set(extracted_ids))

        preview_with_toc = client.get(
            f"/api/jobs/{report_id}/preview",
            params={"workspace": workspace_id, "include_toc": "true"},
        )
        export_with_toc = client.get(
            f"/api/jobs/{report_id}/export/html", headers=headers,
            params={"include_toc": "true"},
        )
        markdown_with_toc_response = client.get(
            f"/api/jobs/{report_id}/export/md", headers=headers,
            params={"include_toc": "true"},
        )
        assert preview_with_toc.status_code == 200
        assert export_with_toc.status_code == 200
        assert markdown_with_toc_response.status_code == 200
        assert markdown_with_toc_response.text.startswith("**目录**\n")
        assert "- [目录](#目录)" in markdown_with_toc_response.text
        markdown_navigation = _MarkdownNavigation()
        markdown_navigation.feed(
            MarkdownIt("commonmark", {"html": True}).enable("table").render(
                markdown_with_toc_response.text
            )
        )
        assert markdown_navigation.fragment_targets == extracted_ids
        assert markdown_navigation.anchor_ids == extracted_ids
        with_toc = _navigation(export_with_toc.text)
        assert with_toc.heading_ids == without_toc.heading_ids
        assert with_toc.toc_targets == extracted_ids
        assert len(with_toc.toc_targets) == len(set(with_toc.toc_targets))
        assert preview_with_toc.text == export_with_toc.text

        pptx_export = client.get(
            f"/api/jobs/{report_id}/export/pptx", headers=headers,
            params={"include_toc": "true"},
        )
        assert pptx_export.status_code == 200, pptx_export.text
        pptx_links = _pptx_toc_links(pptx_export.content)
        expected_slides = ["执行摘要", "执行摘要", "后续计划", "A", "A", "A-2", "目录"]
        assert [label for label, _ in pptx_links] == expected_slides
        assert len({target for _, target in pptx_links}) == len(pptx_links)
        assert all(label in target for label, target in pptx_links)

    chapter_headings = extract_headings("# 报告标题\n\n# 第一章\n\n## 子章节\n\n# 第二章")
    assert [heading["title"] for heading in chapter_headings] == [
        "第一章", "子章节", "第二章",
    ]
    markdown = markdown_with_toc("# 报告\n\n## 目录\n章节正文")
    assert markdown.startswith("**目录**\n")
    assert "- [目录](#目录)" in markdown

