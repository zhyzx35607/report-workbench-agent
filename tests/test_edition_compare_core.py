from report_workbench_agent.edition_compare import compare_reports, export_html


def test_compare_matches_duplicate_chinese_headings_and_filters_unchanged_sections():
    previous = {
        "id": "old-report",
        "title": "较早报告",
        "markdown": (
            "# 经营情况\n\n"
            "## 重复中文标题\n共有内容\n\n旧句子。\n\n"
            "## 重复中文标题\n第二章节内容\n\n"
            "## 待删除\n旧章节正文\n\n"
            "## 空章节"
        ),
    }
    current = {
        "id": "new-report",
        "title": "较新报告",
        "markdown": (
            "# 经营情况\n\n"
            "## 重复中文标题\n共有内容\n\n新句子。\n\n"
            "## 重复中文标题\n第二章节内容\n\n"
            "## 新增\n新章节正文\n\n"
            "## 留空章节"
        ),
    }

    comparison = compare_reports(previous, current)
    sections = comparison["sections"]
    duplicate_sections = [section for section in sections if section["previous"] and section["previous"]["title"] == "重复中文标题"]
    assert [section["previous"]["id"] for section in duplicate_sections] == ["section", "section-2"]
    assert [section["status"] for section in duplicate_sections] == ["edited", "unchanged"]

    first_diff = duplicate_sections[0]["text_diff"]
    assert {change["kind"] for change in first_diff} == {"unchanged", "removed", "added"}
    assert any(change == {"kind": "removed", "text": "旧句子。"} for change in first_diff)
    assert any(change == {"kind": "added", "text": "新句子。"} for change in first_diff)
    assert any(section["status"] == "removed" and section["title"] == "待删除" for section in sections)
    assert any(section["status"] == "added" and section["title"] == "新增" for section in sections)
    assert any(section["status"] == "removed" and section["title"] == "空章节" for section in sections)
    assert any(section["status"] == "added" and section["title"] == "留空章节" for section in sections)

    filtered = compare_reports(previous, current, changes_only=True)
    assert filtered["sections"]
    assert all(section["status"] != "unchanged" for section in filtered["sections"])


def test_comparison_export_has_explicit_simplified_chinese_color_legend():
    comparison = compare_reports(
        {"title": "旧版", "markdown": "## 章节\n旧内容"},
        {"title": "新版", "markdown": "## 章节\n新内容"},
    )

    exported = export_html(comparison)
    assert 'aria-label="差异颜色图例"' in exported
    assert "绿色表示新增内容" in exported
    assert "红色表示删除内容" in exported
    assert "白色表示未变化内容" in exported


def test_reports_without_section_headings_keep_paragraph_text_intact():
    comparison = compare_reports(
        {"markdown": "保留段落\n旧句子。"},
        {"markdown": "保留段落\n新句子。"},
    )

    assert comparison["sections"][0]["previous"]["text"] == "保留段落\n旧句子。"
    assert comparison["sections"][0]["text_diff"] == [
        {"kind": "unchanged", "text": "保留段落"},
        {"kind": "removed", "text": "旧句子。"},
        {"kind": "added", "text": "新句子。"},
    ]
    assert compare_reports({"markdown": ""}, {"markdown": ""})["sections"] == []
