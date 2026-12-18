"""Assemble Markdown reports while retaining links to their source files."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Sequence
from urllib.parse import quote

from markdown_it import MarkdownIt


_MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+!|>~-])")


def _markdown_text(value: str) -> str:
    """Escape text for use in Markdown labels, headings, and table cells."""
    one_line = " ".join(value.replace("\r", " ").replace("\n", " ").split())
    return _MARKDOWN_SPECIAL.sub(r"\\\1", one_line)


def _first_h1(markdown: str) -> str | None:
    parser = MarkdownIt("commonmark", {"html": False})
    tokens = parser.parse(markdown)
    for index, token in enumerate(tokens[:-1]):
        if token.type != "heading_open" or token.tag != "h1":
            continue
        inline = tokens[index + 1]
        if inline.type != "inline":
            continue
        parts: list[str] = []
        for child in inline.children or []:
            if child.type in {"text", "code_inline", "html_inline", "image"}:
                parts.append(child.content)
            elif child.type in {"softbreak", "hardbreak"}:
                parts.append(" ")
        title = " ".join("".join(parts).split())
        if title:
            return title
    return None


def _source_link(input_path: Path, output_path: Path) -> str:
    try:
        relative_path = os.path.relpath(input_path.resolve(), start=output_path.resolve().parent)
    except ValueError:
        relative_path = str(input_path.resolve())
    relative_path = relative_path.replace(os.sep, "/")
    return quote(relative_path, safe="/:@-._~")


def _resolve(path: Path) -> Path:
    try:
        return path.resolve()
    except RuntimeError as exc:
        raise ValueError(f"路径无效（可能存在符号链接循环）：{path}") from exc


def bundle_reports(input_paths: Sequence[Path], output_path: Path) -> Path:
    """Validate and combine Markdown reports in input order.

    The generated document includes a linked table of contents and a source
    index that maps each assembled chapter back to its original file.
    """
    if not input_paths:
        raise ValueError("至少需要提供一个 Markdown 输入文件")

    paths = [Path(path) for path in input_paths]
    resolved_paths = [_resolve(path) for path in paths]
    if len(set(resolved_paths)) != len(resolved_paths):
        raise ValueError("输入文件重复（路径解析后指向同一文件）")

    output = Path(output_path)
    resolved_output = _resolve(output)
    reports: list[tuple[Path, str, str]] = []
    for path in paths:
        try:
            mode = path.stat().st_mode
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"Markdown 输入文件不存在：{path}") from exc
        if not stat.S_ISREG(mode):
            raise ValueError(f"Markdown 输入不是普通文件：{path}")
        if _resolve(path) == resolved_output:
            raise ValueError(f"输出路径不能覆盖输入文件：{path}")
        if output.exists() and os.path.samefile(path, output):
            raise ValueError(f"输出路径不能覆盖输入文件：{path}")

        with path.open("r", encoding="utf-8", newline="") as stream:
            markdown = stream.read()
        if not markdown.strip():
            raise ValueError(f"Markdown 输入为空或仅包含空白字符：{path}")
        chapter = _first_h1(markdown) or path.stem
        reports.append((path, markdown, chapter))

    lines = ["# 报告汇编", "", "## 目录", ""]
    for index, (_, _, chapter) in enumerate(reports, start=1):
        lines.append(f"- [{_markdown_text(chapter)}](#chapter-{index})")

    lines.extend(("", "## 来源索引", "", "| 汇编章节 | 原文件 |", "| --- | --- |"))
    for index, (path, _, chapter) in enumerate(reports, start=1):
        link = _source_link(path, output)
        label = _markdown_text(str(path))
        lines.append(
            f"| [{_markdown_text(chapter)}](#chapter-{index}) "
            f"| [{label}](<{link}>) |"
        )

    assembled = "\n".join(lines).rstrip() + "\n"
    for index, (_, markdown, chapter) in enumerate(reports, start=1):
        assembled += (
            f'\n<a id="chapter-{index}"></a>\n\n'
            f"## {_markdown_text(chapter)}\n\n"
        )
        assembled += markdown
        if index < len(reports):
            assembled += "\n"

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as stream:
        stream.write(assembled)
    return output
