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

    assert "--- 旧稿" in summary
    assert "+++ 新稿" in summary
    assert "```diff" in summary
    assert "-旧报告正文。" in summary
    assert "+新报告正文。" in summary


def test_review_marks_identical_report_sections_as_unchanged(tmp_path: Path):
    previous = tmp_path / "previous.md"
    current = tmp_path / "current.md"
    previous.write_text("## 结论\n内容一致。\n", encoding="utf-8")
    current.write_text("## 结论\n内容一致。\n", encoding="utf-8")

    review = compare_report_files(previous, current)

    assert "两份报告的章节及正文内容相同，未发现变化。" in review
    assert "## 未变化章节（1）" in review
    assert "### `结论`" in review
    assert "正文未变化。" in review


def test_review_marks_empty_added_and_removed_sections(tmp_path: Path):
    previous = tmp_path / "previous.md"
    current = tmp_path / "current.txt"
    previous.write_text("## 旧标题\n\n", encoding="utf-8")
    current.write_text("## 新标题\n\n", encoding="utf-8")

    review = compare_report_files(previous, current)

    assert "## 新增章节（1）" in review
    assert "### `新标题`" in review
    assert "## 删除章节（1）" in review
    assert "### `旧标题`" in review
    assert review.count("（空章节，无正文）") == 2


def test_modified_duplicate_titles_include_each_occurrence_diff(tmp_path: Path):
    previous = tmp_path / "旧稿.md"
    current = tmp_path / "新稿.md"
    previous.write_text(
        "## 重复标题\n\n首处正文不变。\n\n## 重复标题\n\n第二处旧正文。\n",
        encoding="utf-8",
    )
    current.write_text(
        "## 重复标题\n\n首处正文不变。\n\n## 重复标题\n\n第二处新正文。\n",
        encoding="utf-8",
    )

    review = compare_report_files(previous, current)

    assert "## 修改章节（1）" in review
    assert "### `重复标题`（第 2 个同名章节）" in review
    assert "-第二处旧正文。" in review
    assert "+第二处新正文。" in review
    assert "## 未变化章节（1）" in review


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
