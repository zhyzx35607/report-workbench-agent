from report_workbench_agent.outline_export import (
    extract_outline,
    render_outline_markdown,
    render_outline_text,
)


REPORT = """# 季度运营报告

## 执行摘要
正文不应出现在大纲里。

### 关键发现

## 执行摘要
第二处重复章节。
"""


def test_outline_keeps_levels_and_links_to_report_anchors_without_body():
    outline = extract_outline(REPORT)
    assert [(item["title"], item["level"], item["anchor"]) for item in outline] == [
        ("执行摘要", 2, "执行摘要"),
        ("关键发现", 3, "关键发现"),
        ("执行摘要", 2, "执行摘要-2"),
    ]

    markdown = render_outline_markdown(REPORT)
    assert "- [执行摘要](#执行摘要)" in markdown
    assert "  - [关键发现](#关键发现)" in markdown
    assert "- [执行摘要](#执行摘要-2)" in markdown
    assert "正文不应出现" not in markdown

    text = render_outline_text(REPORT)
    assert "- 执行摘要\n  - 关键发现\n- 执行摘要" in text
    assert "正文不应出现" not in text


def test_empty_and_heading_free_documents_still_export_a_header():
    assert render_outline_markdown("") == "# 章节大纲\n"
    assert render_outline_text("普通正文") == "章节大纲\n"


def test_markdown_encodes_punctuation_in_anchor_destinations():
    assert "- [)](#%29)" in render_outline_markdown("### )")


def test_markdown_escapes_raw_html_in_heading_titles():
    assert r"- [\<b\>HTML\</b\> Heading](#b-html-b-heading)" in render_outline_markdown(
        "## <b>HTML</b> Heading"
    )
