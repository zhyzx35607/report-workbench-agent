"""Markdown heading navigation helpers for long reports."""

from __future__ import annotations

import html
import re
import unicodedata

from markdown_it import MarkdownIt
from markdown_it.token import Token


def _heading_text(token: Token) -> str:
    """Return readable heading text while dropping Markdown formatting."""
    parts: list[str] = []
    for child in token.children or []:
        if child.type in {"text", "code_inline", "image"}:
            parts.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append(" ")
    return "".join(parts).strip()


def _slug(title: str) -> str:
    normalized = unicodedata.normalize("NFKC", title).lower()
    slug = re.sub(r"-+", "-", "".join(character if character.isalnum() else "-" for character in normalized)).strip("-")
    if slug:
        return slug
    from urllib.parse import quote

    return quote(unicodedata.normalize("NFKC", title), safe="~!*'()-._")


def _parse(markdown: str) -> tuple[MarkdownIt, list[Token], list[dict[str, str | int]]]:
    if not isinstance(markdown, str):
        raise TypeError("报告内容必须是 Markdown 文本")

    parser = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")
    tokens = parser.parse(markdown)
    headings: list[dict[str, str | int]] = []
    occurrences: dict[str, int] = {}
    used_anchors: set[str] = set()
    for index, token in enumerate(tokens[:-1]):
        if token.type != "heading_open":
            continue
        inline = tokens[index + 1]
        if inline.type != "inline":
            continue
        title = _heading_text(inline)
        if not title:
            continue
        level = int(token.tag[1:])
        slug = _slug(title)
        occurrence = occurrences.get(slug, 0) + 1
        anchor = slug if occurrence == 1 else f"{slug}-{occurrence}"
        while anchor in used_anchors:
            occurrence += 1
            anchor = f"{slug}-{occurrence}"
        occurrences[slug] = occurrence
        used_anchors.add(anchor)
        token.attrSet("id", anchor)
        headings.append({"anchor": anchor, "title": title, "level": level})
    return parser, tokens, headings


def _toc_headings(
    headings: list[dict[str, str | int]], max_level: int
) -> list[dict[str, str | int]]:
    eligible = [heading for heading in headings if int(heading["level"]) <= max_level]
    if len(eligible) > 1 and int(eligible[0]["level"]) == 1:
        eligible.pop(0)
    return eligible


def extract_headings(markdown: str, *, max_level: int = 3) -> list[dict[str, str | int]]:
    """Return chapter headings, excluding a document title when sections exist."""
    _, _, headings = _parse(markdown)
    return _toc_headings(headings, max_level)


def render_toc_html(headings: list[dict[str, str | int]]) -> str:
    """Render a compact accessible table of contents for extracted headings."""
    if not headings:
        return ""

    items = []
    for heading in headings:
        level = int(heading["level"])
        identifier = html.escape(str(heading["anchor"]), quote=True)
        fragment = identifier.replace("%", "%25")
        title = html.escape(str(heading["title"]))
        items.append(
            f'<li class="report-toc-level-{level}"><a href="#{fragment}">{title}</a></li>'
        )
    return '<nav class="report-toc" aria-label="章节目录"><ol>' + "".join(items) + "</ol></nav>"


def render_markdown(
    markdown: str, *, include_toc: bool = True, max_level: int = 3,
    after_tables: list[str] | None = None,
) -> str:
    """Render report Markdown with heading anchors and an optional linked TOC."""
    parser, tokens, all_headings = _parse(markdown)
    if after_tables:
        figures = iter(after_tables)
        annotated = []
        for token in tokens:
            annotated.append(token)
            if token.type == "table_close" and (figure := next(figures, "")):
                annotated.append(Token("html_block", "", 0, content=figure))
        tokens = annotated
    rendered = parser.renderer.render(tokens, parser.options, {})
    if not include_toc:
        return rendered
    headings = _toc_headings(all_headings, max_level)
    return render_toc_html(headings) + rendered


def markdown_with_toc(markdown: str, *, include_toc: bool = True, max_level: int = 3) -> str:
    """Prepend a Markdown TOC and explicit anchors for renderer-independent links."""
    if not include_toc:
        return markdown
    _, tokens, all_headings = _parse(markdown)
    headings = _toc_headings(all_headings, max_level)
    if not headings:
        return markdown

    toc_anchors = {str(heading["anchor"]) for heading in headings}
    source_lines = markdown.splitlines()
    for token in tokens:
        if token.type != "heading_open" or not token.map:
            continue
        anchor = token.attrGet("id")
        if anchor not in toc_anchors:
            continue

        line_index = token.map[0]
        line = source_lines[line_index]
        anchor_markup = f'<a id="{html.escape(anchor, quote=True)}"></a>'
        if token.markup.startswith("#"):
            marker = re.search(r"#{1,6}(?=[ \t]|$)", line)
            if marker:
                position = marker.end()
                source_lines[line_index] = (
                    line[:position] + " " + anchor_markup + line[position:]
                )
        else:
            position = len(line.rstrip())
            source_lines[line_index] = (
                line[:position] + " " + anchor_markup + line[position:]
            )

    first_level = min(int(heading["level"]) for heading in headings)
    lines = ["**目录**", ""]
    for heading in headings:
        indent = "  " * (int(heading["level"]) - first_level)
        title = str(heading["title"]).replace("[", "\\[").replace("]", "\\]")
        anchor = str(heading["anchor"]).replace("%", "%25")
        lines.append(f"{indent}- [{title}](#{anchor})")
    return "\n".join(lines) + "\n\n" + "\n".join(source_lines)
