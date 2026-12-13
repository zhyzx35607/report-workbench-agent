from report_workbench_agent.version_compare import compare_sections, export_markdown_summary


def test_summary_renders_version_metadata_and_all_section_change_types():
    before = (
        "## 已删除章节\n旧章节正文。\n\n"
        "## 调整章节\n旧段落保留一部分并删除旧结论。\n\n"
        "| 指标 | 数值 |\n| --- | ---: |\n| 收入 | 12 |\n\n"
        "![旧图](/charts/old.png)\n\n"
        "## 保持章节\n没有变化。\n"
    )
    after = (
        "## 调整章节\n旧段落保留一部分并新增新结论。\n\n"
        "| 指标 | 数值 |\n| --- | ---: |\n| 收入 | 15 |\n\n"
        "![新图](/charts/new.png)\n\n"
        "## 新增章节\n新章节正文。\n\n"
        "## 保持章节\n没有变化。\n"
    )

    summary = export_markdown_summary(
        {"name": "初稿", "saved_at": "2026-12-01T10:00:00Z"},
        {"name": "修订稿", "saved_at": "2026-12-02T10:30:00Z"},
        compare_sections(before, after),
    )

    assert "`初稿`（保存时间：`2026-12-01T10:00:00Z`）" in summary
    assert "`修订稿`（保存时间：`2026-12-02T10:30:00Z`）" in summary
    assert "## 新增章节（1）" in summary and "`新增章节`" in summary
    assert "新章节正文。" in summary
    assert "## 删除章节（1）" in summary and "`已删除章节`" in summary
    assert "旧章节正文。" in summary
    assert "## 修改章节（1）" in summary and "`调整章节`" in summary
    assert "删除旧" in summary and "新增新" in summary
    assert "第 2 行，第 2 列" in summary
    assert "`12`" in summary and "`15`" in summary
    assert "旧图片地址：`/charts/old.png`" in summary
    assert "新图片地址：`/charts/new.png`" in summary
    assert "`保持章节`" not in summary


def test_summary_safely_preserves_markdown_and_html_in_untrusted_text():
    dangerous_text = "旧值\n````\n<script>alert('x')</script>\n![恶意](javascript:alert(1))"
    sections = compare_sections(
        f"## 安全章节\n{dangerous_text}\n",
        "## 安全章节\n普通安全文本。\n",
        changes_only=True,
    )

    summary = export_markdown_summary(
        {"name": "`旧版本`"}, {"name": "新版本"}, sections,
    )

    assert dangerous_text in summary
    assert "`````text" in summary
    assert "`新版本`" in summary
    assert "\n# " not in summary


def test_summary_handles_empty_comparison_and_missing_metadata():
    summary = export_markdown_summary({}, {}, [])

    assert "较早版本" in summary
    assert "较新版本" in summary
    assert "保存时间：`未知`" in summary
    assert "两个版本没有章节内容变化。" in summary
