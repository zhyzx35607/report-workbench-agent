from __future__ import annotations

import pytest

from report_workbench.__main__ import main
from report_workbench.report_word_count import count_report_word_sections


def test_counts_direct_heading_body_and_unassigned_intro_separately():
    markdown = """# 报告标题

前言 intro

## 第一章

中文 English 2026

### 子章节

下一步

## 空章节
"""

    sections, total = count_report_word_sections(markdown)

    assert [(section.title, section.words) for section in sections] == [
        ("未归属章节正文", 3),
        ("第一章", 4),
        ("子章节", 3),
        ("空章节", 0),
    ]
    assert total == 10


def test_cli_reports_section_counts_empty_chapters_and_empty_report(tmp_path, capsys):
    report = tmp_path / "报告.md"
    report.write_text("## 空章节\n\n## 有内容\n\n中文 text\n", encoding="utf-8")

    main(["report-section-word-count", str(report)])

    output = capsys.readouterr().out
    assert "空章节：0 字（空章节，暂无可统计正文）" in output
    assert "有内容：3 字" in output
    assert "全文字数：3 字" in output

    report.write_text("", encoding="utf-8")
    main(["report-section-word-count", str(report)])
    output = capsys.readouterr().out
    assert "全文字数：0 字" in output
    assert "报告正文为空，暂无可统计内容" in output


def test_cli_rejects_missing_report_in_chinese(tmp_path, capsys):
    missing_report = tmp_path / "不存在.md"

    with pytest.raises(SystemExit) as error:
        main(["report-section-word-count", str(missing_report)])

    assert error.value.code == 2
    assert "报告文件不存在或不是普通文件" in capsys.readouterr().err
