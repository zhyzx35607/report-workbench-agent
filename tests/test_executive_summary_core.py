from pathlib import Path

from report_workbench_agent.executive_summary import extract_sections, generate_summary, summary_html


def test_real_report_keeps_table_values_and_selected_sources():
    report_path = Path(__file__).parents[1] / "examples/table-workbook/示例销售报告.md"
    original = report_path.read_text(encoding="utf-8")
    sections = extract_sections(original)
    region = next(section for section in sections if section["title"] == "区域销售汇总")
    summary = generate_summary(original, selected_sections=[region["id"]])
    assert summary["title"] == "华东区域销售与回款报告"
    assert summary["source_sections"] == [{"id": region["id"], "title": "区域销售汇总"}]
    assert "38450.75" in summary["markdown"]
    assert "区域销售汇总" in summary["markdown"]
    assert "客户编号" not in summary["markdown"]
    full_summary = generate_summary(original)
    assert all(any(name in item for item in full_summary["key_data"])
               for name in ["客户回款明细", "区域销售汇总", "商品销售明细"])
    assert report_path.read_text(encoding="utf-8") == original


def test_summary_is_concise_and_preserves_manual_markdown_safely():
    report = "# 经营月报\n\n## 结论\n经营情况持续改善。\n\n"
    for heading in ["关键数据", "风险", "建议", "下一步行动"]:
        report += f"## {heading}\n" + "\n".join(f"- 第 {index} 项需要复核，金额 100 元。" for index in range(10)) + "\n\n"
    summary = generate_summary(report)
    assert len(summary["key_data"]) <= 5
    assert all(len(summary[field]) <= 2 for field in ["risks", "recommendations", "actions"])
    assert len(summary["markdown"]) < 2000
    edited = "# 决策者摘要\n\n人工确认：优先处理回款。\n\n<script>alert(1)</script>"
    exported = summary_html({"title": "经营月报", "markdown": edited})
    assert "人工确认：优先处理回款。" in exported
    assert "<script>" not in exported
    assert "&lt;script&gt;" in exported
    assert "@page{size:A4" in exported


def test_section_extraction_respects_markdown_code_fences():
    report = "# 报告\n\n```markdown\n## 代码示例\n```\n\n## 结论\n保持原有内容。"
    sections = extract_sections(report)
    assert [section["title"] for section in sections] == ["报告", "结论"]
    assert "## 代码示例" in sections[0]["content"]


def test_front_matter_title_horizontal_rule_single_column_table_and_chinese_numbers():
    report = """---
title: "前置标题"
date: 2026-12-01
---

---

## 业务进展
本月收入增长12%。

| 指标 |
| --- |
| 回款 |
900
"""

    sections = extract_sections(report)
    summary = generate_summary(report)

    assert all("前置标题" not in section["content"] for section in sections)
    assert summary["title"] == "前置标题"
    assert summary["conclusion"] == "本月收入增长12%。"
    assert any("指标：900" in item for item in summary["key_data"])
    assert any("增长12%" in item for item in summary["key_data"])
