#!/usr/bin/env python3
"""Exercise report HTML directory links through the real export CLI."""

from __future__ import annotations

from html.parser import HTMLParser
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TITLE = "目录跳转冒烟报告"
SECTIONS = ["结论", "核心发现", "后续安排"]
REPORT = f"""# {TITLE}

## {SECTIONS[0]}

本节正文用于确认目录链接指向报告章节。

### {SECTIONS[1]}

嵌套章节正文。

## {SECTIONS[2]}

后续安排正文。
"""
REPORT_WITHOUT_CHAPTERS = f"""# {TITLE}

这份报告只有标题和正文，没有章节目录。
"""


class _ReportHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.heading_ids: set[str] = set()
        self.directory_links: list[str] = []
        self.directory_count = 0
        self._in_directory = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "nav" and "report-toc" in (attributes.get("class") or "").split():
            self.directory_count += 1
            self._in_directory += 1
        elif tag == "nav" and self._in_directory:
            self._in_directory += 1

        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} and attributes.get("id"):
            self.heading_ids.add(attributes["id"])
        if tag == "a" and self._in_directory:
            href = attributes.get("href")
            if href and href.startswith("#"):
                self.directory_links.append(href[1:])

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav" and self._in_directory:
            self._in_directory -= 1


def export_report(markdown_path: Path, output_path: Path, output_format: str) -> str:
    command = [
        sys.executable,
        "-m",
        "report_workbench",
        "export-report",
        str(markdown_path),
        "--format",
        output_format,
        "--output",
        str(output_path),
    ]
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    print(f"$ {shlex.join(command)}")
    print(f"退出码：{result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.returncode:
        raise RuntimeError(
            f"CLI 导出失败（退出码 {result.returncode}）：\n{result.stderr.rstrip()}"
        )
    if not output_path.is_file():
        raise AssertionError(f"CLI 未生成 HTML 文件：{output_path}")
    return output_path.read_text(encoding="utf-8")


def check_directory_links(document: str) -> None:
    parser = _ReportHTMLParser()
    parser.feed(document)
    parser.close()

    assert parser.directory_count == 1, (
        f"应生成一个章节目录，实际为 {parser.directory_count} 个"
    )
    assert parser.directory_links == SECTIONS, (
        f"目录标题或顺序错误：{parser.directory_links}"
    )
    missing_targets = [
        anchor for anchor in parser.directory_links if anchor not in parser.heading_ids
    ]
    assert not missing_targets, f"目录链接没有对应的标题锚点：{missing_targets}"


def check_no_chapters(document: str) -> None:
    parser = _ReportHTMLParser()
    parser.feed(document)
    parser.close()

    assert parser.directory_count == 0, "没有章节的报告不应生成章节目录"
    assert not parser.directory_links, "没有章节的报告不应包含目录链接"
    assert TITLE in parser.heading_ids, "没有章节的报告仍应保留标题锚点"
    assert f"<title>{TITLE}</title>" in document, "报告标题未导出"
    assert "这份报告只有标题和正文，没有章节目录。" in document, "报告正文未导出"


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="report-outline-smoke-", dir=temporary_parent
    ) as temporary:
        temporary_path = Path(temporary)
        report_path = temporary_path / "有章节报告.md"
        report_path.write_text(REPORT, encoding="utf-8")
        no_chapters_path = temporary_path / "无章节报告.md"
        no_chapters_path.write_text(REPORT_WITHOUT_CHAPTERS, encoding="utf-8")

        for output_format in ("html", "offline-html"):
            extension = "offline.html" if output_format == "offline-html" else "html"
            directory_output = temporary_path / output_format / f"报告.{extension}"
            document = export_report(report_path, directory_output, output_format)
            check_directory_links(document)

            empty_output = temporary_path / f"{output_format}-empty" / f"报告.{extension}"
            empty_document = export_report(
                no_chapters_path, empty_output, output_format
            )
            check_no_chapters(empty_document)

    print("通过：普通 HTML 和离线 HTML 的目录链接均指向对应报告章节。")
    print("通过：只有标题和正文的报告不会显示空章节目录。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
