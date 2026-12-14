"""Build Markdown and plain-text outlines from report Markdown.

The outline is intentionally small enough to copy into another document while
still carrying the first useful piece of prose from each section.  Heading
parsing and anchor generation remain delegated to the table-of-contents
helpers so that links in an exported outline continue to point at the same
report headings.
"""

from __future__ import annotations

import re

from markdown_it import MarkdownIt
from markdown_it.token import Token

from report_workbench_agent.table_of_contents.core import _parse, _toc_headings


_EXCERPT_LIMIT = 320


def _inline_text(token: Token) -> str:
    """Return readable text for an inline Markdown token."""
    parts: list[str] = []
    for child in token.children or []:
        if child.type in {"text", "code_inline", "image"}:
            parts.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append(" ")
    return "".join(parts)


def _body_blocks(markdown: str) -> list[str]:
    """Extract readable block text while dropping Markdown syntax."""
    parser = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")
    blocks: list[str] = []
    for token in parser.parse(markdown):
        if token.type == "inline":
            value = _inline_text(token)
        elif token.type in {"code_block", "fence"}:
            value = token.content
        else:
            continue
        value = re.sub(r"\s+", " ", value).strip()
        if value:
            blocks.append(value)
    return blocks


def _excerpt(markdown: str) -> str:
    """Return the first meaningful direct body excerpt for a heading."""
    blocks = _body_blocks(markdown)
    if not blocks:
        return ""
    value = " ".join(blocks)
    if len(value) <= _EXCERPT_LIMIT:
        return value
    # Keep the excerpt at a word/punctuation boundary where possible.  The
    # trailing ellipsis makes truncation explicit in copied outlines.
    clipped = value[: _EXCERPT_LIMIT - 1].rstrip()
    clipped = re.sub(r"[,，;；、。.!！?？:：\s]+$", "", clipped)
    return clipped + "…"


def _source_lines(markdown: str) -> list[str]:
    return markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def extract_outline(markdown: str) -> list[dict[str, str | int]]:
    """Return report headings and concise direct body excerpts.

    Heading extraction and anchor generation are shared with the report table of
    contents so the links generated here match the IDs used in report previews.
    The document title is omitted when the report has other sections, following
    the existing table-of-contents convention.  ``content`` contains the
    first meaningful body block after each heading.  Content belonging to a
    nested heading is kept with that nested heading instead of being repeated
    in its parent section.
    """
    parser, tokens, all_headings = _parse(markdown)
    del parser  # The parser is only needed by _parse to produce the tokens.
    headings = _toc_headings(all_headings, max_level=6)
    if not headings:
        return []

    lines = _source_lines(markdown)
    # Empty headings are intentionally omitted by ``_parse``.  Filter heading
    # tokens by the anchor that _parse assigns so they cannot shift the
    # heading/token pairing used for body ranges.
    heading_tokens = [
        token for token in tokens
        if token.type == "heading_open" and token.attrGet("id")
    ]
    selected_ids = {id(heading) for heading in headings}
    result: list[dict[str, str | int]] = []
    for index, (heading, token) in enumerate(zip(all_headings, heading_tokens)):
        if id(heading) not in selected_ids or not token.map:
            continue

        start = token.map[1]
        # Only direct body text belongs to an entry.  The next heading, at any
        # level, starts a separate entry and prevents nested prose from being
        # duplicated in its parent.
        end = len(lines)
        for next_token in heading_tokens[index + 1 :]:
            if next_token.map:
                end = next_token.map[0]
                break
        body = "\n".join(lines[start:end]).strip()
        result.append({
            "anchor": str(heading["anchor"]),
            "title": str(heading["title"]),
            "level": int(heading["level"]),
            "content": _excerpt(body),
        })
    return result


def _outline_lines(markdown: str) -> list[tuple[int, str, str, str]]:
    headings = extract_outline(markdown)
    if not headings:
        return []
    base_level = min(int(heading["level"]) for heading in headings)
    return [
        (
            max(0, int(heading["level"]) - base_level),
            str(heading["title"]),
            str(heading["anchor"]),
            str(heading.get("content", "")),
        )
        for heading in headings
    ]


def render_outline_markdown(markdown: str) -> str:
    """Render a linked, nested Markdown outline with section excerpts."""
    lines = ["# 章节大纲", ""]
    for depth, title, anchor, content in _outline_lines(markdown):
        safe_title = (
            title.replace("\\", "\\\\")
            .replace("[", "\\[")
            .replace("]", "\\]")
            .replace("<", "\\<")
            .replace(">", "\\>")
        )
        safe_anchor = anchor.replace("%", "%25").replace("(", "%28").replace(")", "%29")
        safe_content = (
            content.replace("\\", "\\\\")
            .replace("`", "\\`")
            .replace("*", "\\*")
            .replace("_", "\\_")
            .replace("[", "\\[")
            .replace("]", "\\]")
            .replace("<", "\\<")
            .replace(">", "\\>")
            .replace("\n", " ")
        )
        suffix = f" — {safe_content}" if safe_content else ""
        lines.append(f'{"  " * depth}- [{safe_title}](#{safe_anchor}){suffix}')
    return "\n".join(lines).rstrip() + "\n"


def render_outline_text(markdown: str) -> str:
    """Render a nested plain-text outline with section excerpts."""
    lines = ["章节大纲", ""]
    for depth, title, _, content in _outline_lines(markdown):
        suffix = f" — {content}" if content else ""
        lines.append(f'{"  " * depth}- {title}{suffix}')
    return "\n".join(lines).rstrip() + "\n"
