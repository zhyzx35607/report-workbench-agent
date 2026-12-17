from __future__ import annotations

import subprocess
import sys
from html.parser import HTMLParser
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

TOC_MARKDOWN = """# 示例报告

## 执行摘要
第一部分正文。

## 执行摘要
重复章节正文。
"""


class _HtmlNavigation(HTMLParser):
    def __init__(self):
        super().__init__()
        self.heading_ids = []
        self.toc_targets = []
        self._inside_toc = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "nav" and "report-toc" in attributes.get("class", "").split():
            self._inside_toc = True
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} and attributes.get("id"):
            self.heading_ids.append(attributes["id"])
        if self._inside_toc and tag == "a":
            href = attributes.get("href", "")
            if href.startswith("#"):
                self.toc_targets.append(href[1:])

    def handle_endtag(self, tag):
        if tag == "nav":
            self._inside_toc = False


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
    navigation = _HtmlNavigation()
    navigation.feed(document)
    assert navigation.toc_targets == ["结论", "数据"]


def test_export_report_cli_includes_linked_toc_by_default(tmp_path):
    markdown_path = tmp_path / "重复章节.md"
    output_path = tmp_path / "重复章节.html"
    markdown_path.write_text(TOC_MARKDOWN, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench",
            "export-report",
            str(markdown_path),
            "--output",
            str(output_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    document = output_path.read_text(encoding="utf-8")
    assert "<title>示例报告</title>" in document
    navigation = _HtmlNavigation()
    navigation.feed(document)
    assert navigation.heading_ids == ["示例报告", "执行摘要", "执行摘要-2"]
    assert navigation.toc_targets == ["执行摘要", "执行摘要-2"]
    assert set(navigation.toc_targets) <= set(navigation.heading_ids)


def test_export_report_cli_can_disable_toc(tmp_path):
    markdown_path = tmp_path / "重复章节.md"
    output_path = tmp_path / "重复章节.html"
    markdown_path.write_text(TOC_MARKDOWN, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench",
            "export-report",
            str(markdown_path),
            "--no-toc",
            "--output",
            str(output_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    navigation = _HtmlNavigation()
    navigation.feed(output_path.read_text(encoding="utf-8"))
    assert navigation.toc_targets == []
    assert navigation.heading_ids == ["示例报告", "执行摘要", "执行摘要-2"]


def test_export_report_cli_omits_toc_when_report_has_no_headings(tmp_path):
    markdown_path = tmp_path / "无标题.md"
    output_path = tmp_path / "无标题.html"
    markdown_path.write_text("报告正文没有章节标题。", encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench",
            "export-report",
            str(markdown_path),
            "--output",
            str(output_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    document = output_path.read_text(encoding="utf-8")
    navigation = _HtmlNavigation()
    navigation.feed(document)
    assert navigation.toc_targets == []
    assert navigation.heading_ids == []
    assert "报告正文没有章节标题。" in document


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
