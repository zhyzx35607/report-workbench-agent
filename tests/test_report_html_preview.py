from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
MARKDOWN = """# 示例报告

## 结论

报告正文包含需要保留的内容。

## 数据

| 项目 | 数值 |
| --- | ---: |
| 完成数 | 3 |
"""


@pytest.mark.parametrize(
    ("output_format", "expected_csp"),
    [("html", "img-src 'self' data:"), ("offline-html", "img-src data:")],
)
def test_export_report_cli_preserves_report_content(
    tmp_path, output_format, expected_csp
):
    markdown_path = tmp_path / "示例报告.md"
    output_path = tmp_path / "输出" / "示例页面.html"
    markdown_path.write_text(MARKDOWN, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench",
            "export-report",
            str(markdown_path),
            "--format",
            output_format,
            "--output",
            str(output_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "已导出 HTML 报告" in result.stdout
    document = output_path.read_text(encoding="utf-8")
    assert "<title>示例报告</title>" in document
    assert "<h1" in document and "示例报告</h1>" in document
    assert "<h2" in document and "结论</h2>" in document and "数据</h2>" in document
    assert "报告正文包含需要保留的内容。" in document
    assert "<table>" in document and "完成数" in document and ">3</td>" in document
    assert expected_csp in document


def test_export_report_cli_rejects_missing_input_in_chinese(tmp_path):
    missing_path = tmp_path / "不存在.md"
    result = subprocess.run(
        [sys.executable, "-m", "report_workbench", "export-report", str(missing_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "报告文件不存在" in result.stderr


def test_export_report_cli_does_not_overwrite_input(tmp_path):
    markdown_path = tmp_path / "示例报告.md"
    markdown_path.write_text(MARKDOWN, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench",
            "export-report",
            str(markdown_path),
            "--output",
            str(markdown_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "输出文件不能覆盖输入 Markdown 报告" in result.stderr
    assert markdown_path.read_text(encoding="utf-8") == MARKDOWN
