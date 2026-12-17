from pathlib import Path

import pytest

from report_workbench_agent.report_comparison import compare_report_files


def test_compares_supported_report_file_formats_and_names(tmp_path: Path):
    previous = tmp_path / "旧版.md"
    current = tmp_path / "新版.markdown"
    previous.write_text("## 结论\n收入为 12。\n", encoding="utf-8")
    current.write_text("## 结论\n收入为 15。\n", encoding="utf-8")

    summary = compare_report_files(previous, current)

    assert "`旧版.md`" in summary
    assert "`新版.markdown`" in summary
    assert "修改章节（1）" in summary
    assert "12" in summary and "15" in summary


def test_accepts_plain_text_reports(tmp_path: Path):
    previous = tmp_path / "previous.txt"
    current = tmp_path / "current.txt"
    previous.write_text("旧报告正文。\n", encoding="utf-8")
    current.write_text("新报告正文。\n", encoding="utf-8")

    summary = compare_report_files(previous, current)

    assert "删除文字" in summary
    assert "新增文字" in summary


def test_returns_concise_notice_for_identical_content(tmp_path: Path):
    previous = tmp_path / "previous.md"
    current = tmp_path / "current.md"
    previous.write_text("## 结论\n内容一致。\n", encoding="utf-8")
    current.write_text("## 结论\n内容一致。\n", encoding="utf-8")

    assert compare_report_files(previous, current) == "两个报告文件内容相同。"


def test_returns_notice_when_reports_have_no_section_body(tmp_path: Path):
    previous = tmp_path / "previous.md"
    current = tmp_path / "current.txt"
    previous.write_text("## 旧标题\n\n", encoding="utf-8")
    current.write_text("## 新标题\n\n", encoding="utf-8")

    assert compare_report_files(previous, current) == "报告文件没有章节正文内容可供比较。"


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("missing.md", None, "不存在"),
        ("report.pdf", "内容", "不支持"),
        ("report.txt", b"\xff", "无法按 UTF-8 解码"),
    ],
)
def test_invalid_files_raise_clear_value_errors(tmp_path: Path, filename, content, message):
    report = tmp_path / filename
    if content is not None:
        if isinstance(content, bytes):
            report.write_bytes(content)
        else:
            report.write_text(content, encoding="utf-8")
    other = tmp_path / "other.md"
    other.write_text("正文。", encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        compare_report_files(report, other)
