from __future__ import annotations

from pathlib import Path

import pytest

from report_workbench.__main__ import main


def _assert_bundle_error(arguments, capsys, expected_message):
    with pytest.raises(SystemExit) as error:
        main(arguments)

    captured = capsys.readouterr()
    assert error.value.code != 0
    assert "无法汇编报告" in captured.err
    assert expected_message in captured.err
    assert "Traceback" not in captured.err
    assert not captured.out


def test_bundle_reports_cli_builds_ordered_contents_and_source_index(tmp_path, capsys):
    first_input = tmp_path / "第一份报告.md"
    second_input = tmp_path / "第二份报告.md"
    output = tmp_path / "汇编报告.md"
    first_markdown = "# 第一份报告\n\n第一份正文内容。\n"
    second_markdown = "# 第二份报告\n\n第二份正文内容。\n"
    first_input.write_text(first_markdown, encoding="utf-8")
    second_input.write_text(second_markdown, encoding="utf-8")

    main([
        "bundle-reports",
        str(first_input),
        str(second_input),
        "--output",
        str(output),
    ])

    assembled = output.read_text(encoding="utf-8")
    captured = capsys.readouterr()
    assert captured.out.startswith("已汇编报告：")
    assert "## 目录" in assembled
    assert "[第一份报告](#chapter-1)" in assembled
    assert "[第二份报告](#chapter-2)" in assembled
    assert "## 来源索引" in assembled
    source_index = assembled.split("## 来源索引\n", 1)[1].split("\n<a id=", 1)[0]
    source_rows = [line for line in source_index.splitlines() if line.startswith("| [")]
    assert len(source_rows) == 2
    assert source_rows[0].startswith("| [第一份报告](#chapter-1) | [")
    assert "第一份报告.md" in source_rows[0]
    assert source_rows[1].startswith("| [第二份报告](#chapter-2) | [")
    assert "第二份报告.md" in source_rows[1]
    assert assembled.index("第一份正文内容。") < assembled.index("第二份正文内容。")
    assert first_input.read_bytes() == first_markdown.encode("utf-8")
    assert second_input.read_bytes() == second_markdown.encode("utf-8")


def test_bundle_reports_cli_rejects_missing_input_in_chinese(tmp_path, capsys):
    missing_input = tmp_path / "不存在的报告.md"
    existing_input = tmp_path / "现有报告.md"
    existing_input.write_text("# 现有报告\n\n正文。\n", encoding="utf-8")
    output = tmp_path / "汇编报告.md"

    _assert_bundle_error(
        [
            "bundle-reports",
            str(missing_input),
            str(existing_input),
            "--output",
            str(output),
        ],
        capsys,
        "不存在",
    )
    assert not output.exists()


def test_bundle_reports_cli_rejects_duplicate_input_in_chinese(tmp_path, capsys):
    report = tmp_path / "重复报告.md"
    report.write_text("# 重复报告\n\n正文。\n", encoding="utf-8")
    output = tmp_path / "汇编报告.md"

    _assert_bundle_error(
        ["bundle-reports", str(report), str(report), "--output", str(output)],
        capsys,
        "重复",
    )
    assert report.read_bytes() == "# 重复报告\n\n正文。\n".encode("utf-8")
    assert not output.exists()


@pytest.mark.parametrize("markdown", ["", " \t\n\u3000\r\n"])
def test_bundle_reports_cli_rejects_empty_or_whitespace_report_in_chinese(
    tmp_path, capsys, markdown
):
    empty_input = tmp_path / "空白报告.md"
    other_input = tmp_path / "有效报告.md"
    output = tmp_path / "汇编报告.md"
    empty_input.write_text(markdown, encoding="utf-8")
    other_input.write_text("# 有效报告\n\n正文。\n", encoding="utf-8")

    _assert_bundle_error(
        [
            "bundle-reports",
            str(empty_input),
            str(other_input),
            "--output",
            str(output),
        ],
        capsys,
        "为空",
    )
    assert empty_input.read_bytes() == markdown.encode("utf-8")
    assert not output.exists()


def test_bundle_reports_cli_refuses_to_overwrite_input_in_chinese(tmp_path, capsys):
    first_input = tmp_path / "第一份报告.md"
    second_input = tmp_path / "第二份报告.md"
    first_markdown = "# 第一份报告\n\n正文一。\n"
    second_markdown = "# 第二份报告\n\n正文二。\n"
    first_input.write_text(first_markdown, encoding="utf-8")
    second_input.write_text(second_markdown, encoding="utf-8")

    _assert_bundle_error(
        [
            "bundle-reports",
            str(first_input),
            str(second_input),
            "--output",
            str(first_input),
        ],
        capsys,
        "不能覆盖输入",
    )
    assert first_input.read_text(encoding="utf-8") == first_markdown
    assert second_input.read_text(encoding="utf-8") == second_markdown
