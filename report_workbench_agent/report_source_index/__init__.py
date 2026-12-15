"""Build a chapter- and paragraph-aware index of cited report sources."""

from __future__ import annotations

import html
import re
from urllib.parse import quote

from markdown_it import MarkdownIt

from report_workbench_agent.source_footnotes import prepare_source_footnotes


_MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+.!|>~-])")


def _heading_title(tokens, index: int) -> str:
    for token in tokens[index + 1:]:
        if token.type == "heading_close":
            break
        if token.type == "inline":
            parts = []
            for child in token.children or []:
                if child.type in {"text", "code_inline", "html_inline"}:
                    parts.append(child.content)
                elif child.type in {"softbreak", "hardbreak"}:
                    parts.append(" ")
            title = " ".join("".join(parts).split())
            return title or "未命名章节"
    return "未命名章节"


def _markdown_sections(markdown: str) -> list[tuple[str, int | None, str]]:
    lines = markdown.splitlines(keepends=True)
    headings = []
    tokens = MarkdownIt("commonmark").parse(markdown)
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and token.map:
            headings.append((token.map[0], _heading_title(tokens, index), int(token.tag[1:])))

    if not headings:
        return [("", None, markdown)] if markdown.strip() else []

    sections = []
    first_heading_line = headings[0][0]
    preface = "".join(lines[:first_heading_line])
    if preface.strip():
        sections.append(("", None, preface))

    for index, (start_line, title, level) in enumerate(headings):
        end_line = headings[index + 1][0] if index + 1 < len(headings) else len(lines)
        sections.append((title, level, "".join(lines[start_line:end_line])))
    return sections


def _without_indented_code(markdown: str) -> str:
    lines = markdown.splitlines(keepends=True)
    for token in MarkdownIt("commonmark").parse(markdown):
        if token.type != "code_block" or not token.map:
            continue
        for line_index in range(*token.map):
            lines[line_index] = re.sub(r"[^\r\n]", " ", lines[line_index])
    return "".join(lines)


def _source_entries(footnotes: list[dict]) -> list[dict]:
    return [
        {
            "source_index": int(footnote["id"].removeprefix("source-")),
            "name": footnote["name"],
            "url": footnote["url"],
        }
        for footnote in footnotes
    ]


def _cited_paragraphs(markdown: str, sources: list) -> list[dict]:
    paragraphs = []
    tokens = MarkdownIt("commonmark").parse(markdown)
    lines = markdown.splitlines(keepends=True)
    for index, token in enumerate(tokens):
        if token.type != "paragraph_open" or not token.map:
            continue
        if index + 1 >= len(tokens) or tokens[index + 1].type != "inline":
            continue
        inline = tokens[index + 1]
        raw_markdown = "".join(lines[token.map[0]:token.map[1]])
        _, footnotes = prepare_source_footnotes(raw_markdown, sources)
        cited_sources = _source_entries(footnotes)
        if cited_sources:
            paragraphs.append(
                {
                    "text": " ".join(inline.content.split()),
                    "sources": cited_sources,
                }
            )
    return paragraphs


def build_source_index(report_id: str, title: str, markdown: str, sources: list) -> dict:
    """Return cited sources grouped by section and paragraph."""
    source_list = sources if isinstance(sources, list) else []
    sections = []
    for section_title, section_level, section_markdown in _markdown_sections(markdown or ""):
        _, footnotes = prepare_source_footnotes(_without_indented_code(section_markdown), source_list)
        sections.append(
            {
                "title": section_title,
                "level": section_level,
                "sources": _source_entries(footnotes),
                "paragraphs": _cited_paragraphs(section_markdown, source_list),
            }
        )
    return {"report_id": report_id, "title": title, "sections": sections}


def _markdown_text(value: object) -> str:
    text = html.escape(str(value or "").replace("\r", " ").replace("\n", " "), quote=False)
    return _MARKDOWN_SPECIAL.sub(r"\\\1", text)


def _markdown_url(url: str) -> str:
    return quote(url, safe=":/?#[]@!$&'()*+,;=%")


def render_source_index_markdown(index: dict) -> str:
    """Render a source index as a safe Markdown attachment."""
    lines = ["# 报告来源清单", "", f"**报告：** {_markdown_text(index.get('title', ''))}", ""]
    for section in index.get("sections", []):
        section_title = _markdown_text(section.get("title", "正文")) or "正文"
        level = section.get("level")
        heading_level = level if isinstance(level, int) and 1 <= level <= 6 else 2
        lines.extend((f"{'#' * heading_level} {section_title}", ""))
        sources = section.get("sources", [])
        if not sources:
            lines.extend(("本章节无有效来源引用。", ""))
            continue
        for source in sources:
            name = _markdown_text(source.get("name", ""))
            url = str(source.get("url") or "")
            source_index = source.get("source_index", "")
            if url:
                lines.append(f"- 来源 {source_index}：[{name}](<{_markdown_url(url)}>)")
            else:
                lines.append(f"- 来源 {source_index}：{name}")
        lines.append("")
    if not index.get("sections"):
        lines.extend(("未发现有效的来源引用。", ""))
    return "\n".join(lines).rstrip() + "\n"


__all__ = ["build_source_index", "render_source_index_markdown"]
