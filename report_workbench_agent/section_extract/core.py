"""List numbered report sections and export selected Markdown sections."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from markdown_it import MarkdownIt
from markdown_it.token import Token


@dataclass(frozen=True)
class ReportSection:
    """A report heading with a hierarchical number and inclusive source lines.

    ``start_line`` and ``end_line`` are one-based line numbers. A section's
    range includes all nested sections and ends immediately before its next
    same-level or higher-level heading.
    """

    number: str
    title: str
    level: int
    start_line: int
    end_line: int


@dataclass(frozen=True)
class _SectionSpan:
    section: ReportSection
    start: int
    end: int


def _heading_title(token: Token) -> str:
    parts: list[str] = []
    for child in token.children or []:
        if child.type in {"text", "code_inline", "image"}:
            parts.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append(" ")
    return "".join(parts).strip()


def _section_spans(markdown: str) -> tuple[list[str], list[_SectionSpan]]:
    if not isinstance(markdown, str):
        raise TypeError("报告内容必须是 Markdown 文本")

    lines = markdown.splitlines(keepends=True)
    tokens = MarkdownIt("commonmark", {"html": False}).parse(markdown)
    headings: list[tuple[int, int, str]] = []
    for index, token in enumerate(tokens[:-1]):
        if token.type != "heading_open" or not token.map:
            continue
        inline = tokens[index + 1]
        if inline.type != "inline":
            continue
        title = _heading_title(inline)
        if title:
            headings.append((token.map[0], int(token.tag[1:]), title))

    if headings and headings[0][1] == 1:
        headings = headings[1:]

    numbers: list[str] = []
    parents: list[tuple[int, str]] = []
    sibling_counts: dict[str | None, int] = {}
    for _, level, _ in headings:
        while parents and parents[-1][0] >= level:
            parents.pop()
        parent_number = parents[-1][1] if parents else None
        sibling_counts[parent_number] = sibling_counts.get(parent_number, 0) + 1
        component = sibling_counts[parent_number]
        number = f"{parent_number}.{component}" if parent_number else str(component)
        numbers.append(number)
        parents.append((level, number))

    spans: list[_SectionSpan] = []
    for index, ((start, level, title), number) in enumerate(zip(headings, numbers)):
        end = len(lines)
        for next_start, next_level, _ in headings[index + 1 :]:
            if next_level <= level:
                end = next_start
                break
        spans.append(
            _SectionSpan(
                section=ReportSection(
                    number=number,
                    title=title,
                    level=level,
                    start_line=start + 1,
                    end_line=end,
                ),
                start=start,
                end=end,
            )
        )
    return lines, spans


def _leading_title_span(markdown: str, lines: list[str]) -> tuple[int, int] | None:
    """Return the source range for a leading H1 used as the report title.

    The range contains only the heading itself.  In particular, prose between
    the title and the first selected section is intentionally left out when a
    selection is exported.
    """
    tokens = MarkdownIt("commonmark", {"html": False}).parse(markdown)
    for index, token in enumerate(tokens[:-1]):
        if token.type != "heading_open" or not token.map:
            continue
        inline = tokens[index + 1]
        if inline.type != "inline" or not _heading_title(inline):
            continue
        if int(token.tag[1:]) != 1:
            return None
        return token.map[0], token.map[1]
    return None


def _referenced_definition_lines(
    markdown: str,
    selected_markdown: str,
) -> str:
    """Return reference definitions needed by an extracted Markdown fragment.

    CommonMark permits a link or image definition to live outside the section
    using it.  Parse the selected fragment against the complete document's
    definitions, then append only the definitions actually referenced.  This
    keeps existing image and link handling while avoiding unrelated preface or
    section content.
    """
    parser = MarkdownIt(
        "commonmark",
        {"html": False, "linkify": False, "store_labels": True},
    ).enable("table")
    source_environment: dict[str, object] = {}
    parser.parse(markdown, source_environment)
    references = source_environment.get("references")
    if not isinstance(references, dict) or not references:
        return ""

    selected_environment: dict[str, object] = {
        "references": references.copy(),
    }
    tokens = parser.parse(selected_markdown, selected_environment)
    used: set[str] = set()
    for token in tokens:
        for child in token.children or []:
            if child.type not in {"image", "link_open"}:
                continue
            label = child.meta.get("label")
            if label:
                used.add(str(label))
    if not used:
        return ""

    lines = markdown.splitlines(keepends=True)
    definitions: list[tuple[int, int, str]] = []
    for label in used:
        reference = references.get(label)
        if not isinstance(reference, dict):
            continue
        source_map = reference.get("map")
        if not isinstance(source_map, list) or len(source_map) != 2:
            continue
        start, end = source_map
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        value = "".join(lines[start:end])
        if value:
            definitions.append((start, end, value))

    # Preserve source order and do not duplicate a definition already kept in
    # the selected section itself.
    definitions.sort(key=lambda item: item[0])
    appended = "".join(
        value for _, _, value in definitions if value not in selected_markdown
    )
    if not appended:
        return ""
    if selected_markdown.endswith(("\n", "\r")):
        return appended
    newline = "\r\n" if "\r\n" in markdown else "\n"
    return newline + appended


def list_report_sections(markdown: str) -> list[ReportSection]:
    """Return selectable Markdown headings in document order.

    Section numbers follow the heading hierarchy (for example, ``1``,
    ``1.1``, ``1.2``, ``2``). A leading H1 is treated as the report title.
    """
    _, spans = _section_spans(markdown)
    return [span.section for span in spans]


def extract_selected_sections(
    markdown: str,
    section_numbers: Iterable[str],
) -> tuple[str, list[ReportSection]]:
    """Export selected sections and descendants without duplicating source.

    The exported Markdown is assembled from original source lines, preserving
    list syntax, code fences, line endings, and other formatting. Every input
    number must identify a section returned by :func:`list_report_sections`.
    """
    lines, spans = _section_spans(markdown)
    if isinstance(section_numbers, str):
        requested = [section_numbers]
    else:
        try:
            requested = list(section_numbers)
        except TypeError as error:
            raise ValueError("章节编号必须是可迭代的编号集合") from error

    spans_by_number = {span.section.number: span for span in spans}
    requested_spans: list[_SectionSpan] = []
    seen_requested: set[str] = set()
    for number in requested:
        if not isinstance(number, str) or number not in spans_by_number:
            raise ValueError(f"无效章节编号: {number!r}")
        if number not in seen_requested:
            requested_spans.append(spans_by_number[number])
            seen_requested.add(number)

    selected_numbers = {
        candidate.section.number
        for span in requested_spans
        for candidate in spans
        if candidate.section.number == span.section.number
        or candidate.section.number.startswith(span.section.number + ".")
    }
    selected_spans = [
        span for span in spans if span.section.number in selected_numbers
    ]

    merged_ranges: list[tuple[int, int]] = []
    for span in selected_spans:
        if merged_ranges and span.start <= merged_ranges[-1][1]:
            previous_start, previous_end = merged_ranges[-1]
            merged_ranges[-1] = (previous_start, max(previous_end, span.end))
        else:
            merged_ranges.append((span.start, span.end))

    exported = "".join(
        "".join(lines[start:end]) for start, end in merged_ranges
    )
    return exported, [span.section for span in selected_spans]


def export_selected_sections(
    markdown: str,
    section_numbers: Iterable[str],
    *,
    include_toc: bool = True,
) -> tuple[str, list[ReportSection]]:
    """Export selected sections with an optional rebuilt Markdown TOC.

    A leading report H1 is retained as a title while the prose before the
    first selected section is omitted.  Selection itself keeps the original
    source lines, and the TOC is regenerated from the resulting fragment so
    duplicate headings receive collision-safe anchors.  ``include_toc=False``
    returns the title and extracted Markdown ready for another renderer.
    """
    lines, spans = _section_spans(markdown)
    if isinstance(section_numbers, str):
        requested = [section_numbers]
    else:
        try:
            requested = list(section_numbers)
        except TypeError as error:
            raise ValueError("章节编号必须是可迭代的编号集合") from error

    spans_by_number = {span.section.number: span for span in spans}
    requested_spans: list[_SectionSpan] = []
    seen_requested: set[str] = set()
    for number in requested:
        if not isinstance(number, str) or number not in spans_by_number:
            raise ValueError(f"无效章节编号: {number!r}")
        if number not in seen_requested:
            requested_spans.append(spans_by_number[number])
            seen_requested.add(number)

    selected_numbers = {
        candidate.section.number
        for span in requested_spans
        for candidate in spans
        if candidate.section.number == span.section.number
        or candidate.section.number.startswith(span.section.number + ".")
    }
    selected_spans = [
        span for span in spans if span.section.number in selected_numbers
    ]
    if not selected_spans:
        return "", []

    merged_ranges: list[tuple[int, int]] = []
    for span in selected_spans:
        if merged_ranges and span.start <= merged_ranges[-1][1]:
            previous_start, previous_end = merged_ranges[-1]
            merged_ranges[-1] = (previous_start, max(previous_end, span.end))
        else:
            merged_ranges.append((span.start, span.end))

    extracted = "".join(
        "".join(lines[start:end]) for start, end in merged_ranges
    )
    extracted += _referenced_definition_lines(markdown, extracted)

    title_span = _leading_title_span(markdown, lines)
    title = ""
    if title_span is not None:
        title = "".join(lines[title_span[0] : title_span[1]])
        if title and not title.endswith(("\n", "\r")):
            title += "\n"
        if title:
            newline = "\r\n" if "\r\n" in markdown else "\n"
            title += newline

    result = title + extracted
    if not include_toc:
        return result, [span.section for span in selected_spans]

    # Import lazily to keep the section parser usable without importing the
    # rendering package during module initialization.
    from report_workbench_agent.table_of_contents.core import markdown_with_toc

    result = markdown_with_toc(result, include_toc=True, max_level=6)
    return result, [span.section for span in selected_spans]
