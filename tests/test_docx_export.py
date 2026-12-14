from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree

from docx import Document

from report_workbench_agent.docx_export import export_docx


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
RELATIONSHIP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_RELATIONSHIP_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _read_xml(docx_bytes: bytes, path: str):
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as archive:
        return ElementTree.fromstring(archive.read(path))


def _paragraph_number_id(paragraph):
    properties = paragraph._p.pPr
    if properties is None or properties.numPr is None:
        return None
    return properties.numPr.numId.val


def test_export_docx_preserves_chinese_heading_styles_and_editable_tables():
    document = Document(io.BytesIO(export_docx(
        "# 执行摘要\n\n## 关键发现\n\n| 指标 | 数值 |\n| --- | --- |\n| 收入 | 120 |",
        "年度报告",
    )))

    headings = [(paragraph.style.name, paragraph.text) for paragraph in document.paragraphs]
    assert ("Heading 1", "执行摘要") in headings
    assert ("Heading 2", "关键发现") in headings
    assert len(document.tables) == 1
    table = document.tables[0]
    assert table.style.name == "Table Grid"
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["指标", "数值"],
        ["收入", "120"],
    ]


def test_export_docx_does_not_duplicate_matching_report_title_heading():
    document = Document(io.BytesIO(export_docx("# 年度报告\n\n## 执行摘要", "年度报告")))

    matching_titles = [paragraph for paragraph in document.paragraphs if paragraph.text == "年度报告"]

    assert len(matching_titles) == 1
    assert matching_titles[0].style.name == "Heading 1"


def test_export_docx_uses_separate_native_numbering_and_honors_ordered_start():
    document = Document(io.BytesIO(export_docx(
        "1. 第一项\n2. 第二项\n\n- 无序甲\n- 无序乙\n\n5. 第五项\n6. 第六项",
        "报告",
    )))

    list_paragraphs = {
        paragraph.text: paragraph
        for paragraph in document.paragraphs
        if _paragraph_number_id(paragraph) is not None
    }
    first_numbered_id = _paragraph_number_id(list_paragraphs["第一项"])
    bullet_id = _paragraph_number_id(list_paragraphs["无序甲"])
    restarted_numbered_id = _paragraph_number_id(list_paragraphs["第五项"])

    assert _paragraph_number_id(list_paragraphs["第二项"]) == first_numbered_id
    assert _paragraph_number_id(list_paragraphs["无序乙"]) == bullet_id
    assert first_numbered_id != bullet_id
    assert restarted_numbered_id not in {first_numbered_id, bullet_id}
    restarted_list = document.part.numbering_part.element.num_having_numId(restarted_numbered_id)
    assert restarted_list.lvlOverride_lst[0].startOverride.val == 5


def test_export_docx_creates_external_hyperlinks_in_body_and_table_cells():
    docx_bytes = export_docx(
        "查看[**重要**与*补充*](https://example.org/report?year=2026)，或联系[支持](mailto:help@example.org)。\n\n"
        "[不安全](javascript:alert%281%29)\n\n"
        "| 来源 |\n| --- |\n| [数据集](https://data.example.org/source) |",
        "报告",
    )
    document_xml = _read_xml(docx_bytes, "word/document.xml")
    relationships_xml = _read_xml(docx_bytes, "word/_rels/document.xml.rels")
    relationship_by_id = {
        relationship.attrib["Id"]: relationship
        for relationship in relationships_xml.findall(f"{{{PACKAGE_RELATIONSHIP_NS}}}Relationship")
    }
    hyperlinks = document_xml.findall(f".//{{{WORD_NS}}}hyperlink")
    links_by_text = {
        "".join(text.text or "" for text in hyperlink.findall(f".//{{{WORD_NS}}}t")): hyperlink
        for hyperlink in hyperlinks
    }

    assert set(links_by_text) == {"重要与补充", "支持", "数据集"}
    targets = {}
    for text, hyperlink in links_by_text.items():
        relationship_id = hyperlink.attrib[f"{{{RELATIONSHIP_NS}}}id"]
        relationship = relationship_by_id[relationship_id]
        assert relationship.attrib["Type"].endswith("/hyperlink")
        assert relationship.attrib["TargetMode"] == "External"
        targets[text] = relationship.attrib["Target"]
    assert targets == {
        "重要与补充": "https://example.org/report?year=2026",
        "支持": "mailto:help@example.org",
        "数据集": "https://data.example.org/source",
    }

    linked_runs = links_by_text["重要与补充"].findall(f"{{{WORD_NS}}}r")
    run_properties = [run.find(f"{{{WORD_NS}}}rPr") for run in linked_runs]
    assert any(properties is not None and properties.find(f"{{{WORD_NS}}}b") is not None
               for properties in run_properties)
    assert any(properties is not None and properties.find(f"{{{WORD_NS}}}i") is not None
               for properties in run_properties)

    all_text = "".join(text.text or "" for text in document_xml.findall(f".//{{{WORD_NS}}}t"))
    assert "不安全" in all_text
