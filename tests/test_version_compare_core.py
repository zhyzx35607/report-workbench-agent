import pytest

from report_workbench_agent.version_compare import compare_sections, compare_versions
from report_workbench_agent.version_compare.core import render_comparison_document


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (
            "## 分析\n第一节\n## 分析\n旧值\n## 分析-2\n尾节\n",
            "## 分析\n第一节\n## 分析\n新值\n## 分析-2\n尾节\n",
            [("分析", "modified", "旧值\n", "新值\n")],
        ),
        (
            "## Foo\n正文\n",
            "## FOO\n正文\n",
            [("Foo", "removed", "正文\n", ""), ("FOO", "added", "", "正文\n")],
        ),
    ],
)
def test_exact_section_titles_survive_slug_collisions_and_case_changes(before, after, expected):
    sections = compare_sections(before, after)
    assert len({section["id"] for section in sections}) == len(sections)
    changed = compare_sections(before, after, changes_only=True)
    assert [
        (section["title"], section["status"], section["before_markdown"], section["after_markdown"])
        for section in changed
    ] == expected
    assert changed == [section for section in sections if section["status"] != "unchanged"]


def test_fenced_examples_and_adjacent_tables_keep_their_section_boundaries():
    before = (
        "# 报告\n\n## 结论\n稳定\n````md\n## 示例\n![示例](/fake.png)\n```\n````\n\n"
        "## 明细\n说明\n项目 | 数量 |\n--- | ---: |\nA\\|B | 12 |\n\n## 附录\n保留\n"
    )
    after = before.replace("12", "15") + "\n## 新章节\n"

    sections = compare_sections(before, after, changes_only=True)
    assert [section["title"] for section in sections] == ["明细", "新章节"]
    table = next(change for change in sections[0]["changes"] if change["type"] == "table")
    assert table["rows_before"][1] == [r"A\|B", "12"]
    assert table["cell_changes"] == [{"row": 1, "column": 1, "before": "12", "after": "15"}]
    assert sections[1]["status"] == "added"
    assert compare_versions({"markdown": before}, {"markdown": after})["change_count"] == 2


def test_single_column_table_changes_keep_cell_coordinates():
    before = "## 汇总\n| 合计 |\n| --- |\n| 12 |\n"
    after = before.replace("12", "15")

    sections = compare_sections(before, after, changes_only=True)
    assert len(sections) == 1
    assert len(sections[0]["changes"]) == 1
    table = sections[0]["changes"][0]
    assert table["type"] == "table"
    assert table["rows_before"] == [["合计"], ["12"]]
    assert table["rows_after"] == [["合计"], ["15"]]
    assert table["cell_changes"] == [{"row": 1, "column": 0, "before": "12", "after": "15"}]
    legacy = compare_versions({"markdown": before}, {"markdown": after})
    assert legacy["change_count"] == 1
    assert '<table class="version-table">' in legacy["sections"][0]["html"]


def test_legacy_html_comparison_keeps_each_versions_image_and_escapes_text():
    before = {
        "name": "初稿", "saved_at": "2026-12-08T10:00:00Z",
        "markdown": "## 图片\n![旧图](/api/jobs/j/resources/old)\n\n## 结论\n<旧文字>\n",
        "resources": [{"id": "old", "media_type": "image/png", "content": b"old"}],
    }
    after = {
        "name": "复核", "saved_at": "2026-12-08T11:00:00Z",
        "markdown": "## 图片\n![新图](/api/jobs/j/resources/new)\n\n## 结论\n<新文字>\n",
        "resources": [{"id": "new", "media_type": "image/png", "content": b"new"}],
    }
    document = render_comparison_document(before, after, compare_versions(before, after))
    assert "data:image/png;base64,b2xk" in document
    assert "data:image/png;base64,bmV3" in document
    assert "&lt;旧文字&gt;" in document and "&lt;新文字&gt;" in document
    assert "<旧文字>" not in document
