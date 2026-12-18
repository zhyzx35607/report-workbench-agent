"""Count readable words in report Markdown, grouped by heading sections."""

from __future__ import annotations

from dataclasses import dataclass
import re

from markdown_it import MarkdownIt
from markdown_it.token import Token


_HAN_CHARACTER = r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]"
_WORD_PATTERN = re.compile(
    rf"{_HAN_CHARACTER}|[^\W_]+(?:['’][^\W_]+)*",
    re.UNICODE,
)


@dataclass(frozen=True)
class SectionWordCount:
    title: str
    level: int
    words: int


def _inline_text(token: Token) -> str:
    parts: list[str] = []
    for child in token.children or []:
        if child.type in {"text", "code_inline", "image"}:
            parts.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append(" ")
    return "".join(parts)


def _word_count(text: str) -> int:
    return len(_WORD_PATTERN.findall(text))


def count_report_word_sections(
    markdown: str,
) -> tuple[list[SectionWordCount], int]:
    """Return direct body counts per heading and the full report body count."""
    if not isinstance(markdown, str):
        raise TypeError("报告内容必须是 Markdown 文本")

    parser = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")
    tokens = parser.parse(markdown)
    section_parts: list[tuple[str, int, list[str]]] = []
    unassigned_parts: list[str] = []
    current_section: int | None = None
    first_heading = True
    skip_heading_inline = False

    def add_body(text: str) -> None:
        if not text.strip():
            return
        if current_section is None:
            unassigned_parts.append(text)
        else:
            section_parts[current_section][2].append(text)

    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            level = int(token.tag[1:])
            if first_heading and level == 1:
                current_section = None
            else:
                inline_token = tokens[index + 1] if index + 1 < len(tokens) else None
                title = _inline_text(inline_token).strip() or "未命名章节"
                section_parts.append((title, level, []))
                current_section = len(section_parts) - 1
            first_heading = False
            skip_heading_inline = True
            continue

        if token.type == "inline":
            if skip_heading_inline:
                skip_heading_inline = False
                continue
            add_body(_inline_text(token))
        elif token.type in {"code_block", "fence"}:
            skip_heading_inline = False
            add_body(token.content)
        else:
            skip_heading_inline = False

    sections = [
        SectionWordCount(title=title, level=level, words=_word_count(" ".join(parts)))
        for title, level, parts in section_parts
    ]
    unassigned_count = _word_count(" ".join(unassigned_parts))
    if unassigned_count:
        sections.insert(0, SectionWordCount("未归属章节正文", 0, unassigned_count))

    total = unassigned_count + sum(section.words for section in sections if section.level > 0)
    return sections, total
