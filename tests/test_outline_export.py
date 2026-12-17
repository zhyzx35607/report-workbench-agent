from urllib.parse import unquote

from markdown_it import MarkdownIt

from report_workbench_agent.outline_export import (
    extract_outline,
    render_outline_markdown,
    render_outline_text,
)
from report_workbench_agent.table_of_contents import extract_headings


REPORT = """# 季度运营报告

## 执行摘要
本季度交付按计划完成，来源数据已核验。

### 关键发现
新客户增长高于目标。

## 执行摘要
第二处重复章节。
"""


def test_outline_keeps_levels_and_links_to_report_anchors_with_excerpts():
    outline = extract_outline(REPORT)
    assert [
        (item["title"], item["level"], item["anchor"], item["content"])
        for item in outline
    ] == [
        ("执行摘要", 2, "执行摘要", "本季度交付按计划完成，来源数据已核验。"),
        ("关键发现", 3, "关键发现", "新客户增长高于目标。"),
        ("执行摘要", 2, "执行摘要-2", "第二处重复章节。"),
    ]

    markdown = render_outline_markdown(REPORT)
    assert "- [执行摘要](#执行摘要) — 本季度交付按计划完成，来源数据已核验。" in markdown
    assert "  - [关键发现](#关键发现) — 新客户增长高于目标。" in markdown
    assert "- [执行摘要](#执行摘要-2) — 第二处重复章节。" in markdown

    text = render_outline_text(REPORT)
    assert "- 执行摘要 — 本季度交付按计划完成，来源数据已核验。\n  - 关键发现 — 新客户增长高于目标。\n- 执行摘要 — 第二处重复章节。" in text


def test_outline_excerpts_strip_markdown_and_stop_at_next_heading():
    report = """## 运营摘要
这是 **摘要**，包含[来源链接](https://example.test/source)。

| 指标 | 值 |
| --- | ---: |
| 完成率 | 98% |

### 关键发现
嵌套章节内容不应重复在父章节摘要中。

## 后续计划
`下周`继续跟进。
"""

    outline = extract_outline(report)
    assert outline[0]["content"] == "这是 摘要，包含来源链接。 指标 值 完成率 98%"
    assert outline[1]["content"] == "嵌套章节内容不应重复在父章节摘要中。"
    assert outline[2]["content"] == "下周继续跟进。"
    assert "嵌套章节内容" not in outline[0]["content"]


def test_empty_and_heading_free_documents_still_export_a_header():
    assert extract_outline("") == []
    assert extract_outline("普通正文") == []
    assert render_outline_markdown("") == "# 章节大纲\n"
    assert render_outline_markdown("普通正文") == "# 章节大纲\n"
    assert render_outline_text("普通正文") == "章节大纲\n"


def test_single_document_title_is_omitted_but_single_section_is_kept():
    title_only = "# 单独的报告标题\n\n正文内容。"
    assert extract_outline(title_only) == []
    assert render_outline_markdown(title_only) == "# 章节大纲\n"
    assert render_outline_text(title_only) == "章节大纲\n"

    single_section = "## 唯一章节\n\n章节内容。"
    assert [item["title"] for item in extract_outline(single_section)] == ["唯一章节"]


def test_export_links_match_chinese_duplicate_and_special_heading_anchors():
    report = """# 季度报告

## 风险与计划
第一章。

## 风险与计划
重复章节。

## 风险与计划-2
锚点后缀冲突。

## %
百分号标题。

## )
括号标题。

## 🎯
符号标题。
"""

    headings = extract_outline(report)
    assert [heading["anchor"] for heading in headings] == [
        "风险与计划",
        "风险与计划-2",
        "风险与计划-2-2",
        "%25",
        ")",
        "%F0%9F%8E%AF",
    ]

    exported = MarkdownIt("commonmark").parse(render_outline_markdown(report))
    targets = [
        unquote(child.attrGet("href")[1:])
        for token in exported
        if token.type == "inline"
        for child in token.children or []
        if child.type == "link_open" and (child.attrGet("href") or "").startswith("#")
    ]
    report_anchors = [
        str(heading["anchor"])
        for heading in extract_headings(report, max_level=6)
    ]
    assert targets == report_anchors


def test_markdown_encodes_punctuation_in_anchor_destinations():
    assert "- [)](#%29)" in render_outline_markdown("### )")


def test_markdown_escapes_raw_html_in_heading_titles():
    assert r"- [\<b\>HTML\</b\> Heading](#b-html-b-heading)" in render_outline_markdown(
        "## <b>HTML</b> Heading"
    )


def test_markdown_escapes_excerpt_syntax_from_inline_code_and_literal_text():
    report = r"""## *格式* 标题
Literal \*stars\*, \_underscores\_, and `*code* _text_`.
"""

    markdown = render_outline_markdown(report)
    assert r"- [格式 标题](#格式-标题) — Literal \*stars\*, \_underscores\_, and \*code\* \_text\_." in markdown
