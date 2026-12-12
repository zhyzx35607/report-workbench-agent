"""Check numbered citations against a report's Markdown source list."""

from __future__ import annotations

import re
import unicodedata


_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_SOURCE_ENTRY = re.compile(r"^\s*(?:[-*+]\s+)?\[(\d+)\]\s+(.+?)\s*$")
_MARKER = re.compile(r"\[([^\]\n]{1,80})\]")
_NUMBERED_MARKER = re.compile(r"\s*(\d+)(?:\s*[,，]\s*(\d+))*\s*")
_INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")

_REFERENCE_HEADINGS = {
    "参考来源", "参考文献", "参考资料", "参考书目", "文献来源", "资料来源",
    "references", "reference", "sources", "source",
}


def _heading_key(title: str) -> str:
    return re.sub(r"[\s：:（(）)]+", "", title.strip()).casefold()


def _section_slug(title: str) -> str:
    normalized = unicodedata.normalize("NFKC", title).casefold()
    slug = re.sub(r"[\W_]+", "-", normalized, flags=re.UNICODE).strip("-")
    return slug or "section"


def _line_context(markdown: str) -> tuple[list[dict], set[int]]:
    """Return per-line chapter metadata and lines inside the source section."""
    contexts: list[dict] = []
    source_lines: set[int] = set()
    section_title = "Report"
    section_id = "report"
    section_occurrences: dict[str, int] = {}
    source_heading_level: int | None = None
    fence: str | None = None

    for line_number, line in enumerate(markdown.splitlines(), 1):
        fence_match = _FENCE.match(line)
        if fence_match:
            fence_marker = fence_match.group(1)
            if fence is None:
                fence = fence_marker
            elif fence_marker[0] == fence[0] and len(fence_marker) >= len(fence):
                fence = None
            contexts.append({"line": line_number, "section_id": section_id,
                             "section_title": section_title, "in_sources": source_heading_level is not None})
            if source_heading_level is not None:
                source_lines.add(line_number)
            continue

        heading = _HEADING.match(line) if fence is None else None
        if heading:
            level = len(heading.group(1))
            title = heading.group(2).strip()
            key = _heading_key(title)
            if level == 2:
                section_title = title
                base_id = _section_slug(title)
                section_occurrences[base_id] = section_occurrences.get(base_id, 0) + 1
                section_id = base_id if section_occurrences[base_id] == 1 else f"{base_id}-{section_occurrences[base_id]}"
            if source_heading_level is not None and level <= source_heading_level:
                source_heading_level = None
            if key in _REFERENCE_HEADINGS:
                source_heading_level = level

        in_sources = source_heading_level is not None
        contexts.append({"line": line_number, "section_id": section_id,
                         "section_title": section_title, "in_sources": in_sources})
        if in_sources:
            source_lines.add(line_number)

    return contexts, source_lines


def _source_entries(lines: list[str], contexts: list[dict]) -> tuple[dict[int, dict], list[dict]]:
    entries_by_number: dict[int, dict] = {}
    entries: list[dict] = []
    for line_number, line in enumerate(lines, 1):
        if line_number > len(contexts) or not contexts[line_number - 1]["in_sources"]:
            continue
        match = _SOURCE_ENTRY.match(line)
        if not match:
            continue
        number = int(match.group(1))
        entry = {
            "source_index": number,
            "line": line_number,
            "section_id": contexts[line_number - 1]["section_id"],
            "section_title": contexts[line_number - 1]["section_title"],
            "marker": f"[{match.group(1)}]",
            "text": match.group(2).strip(),
        }
        entries.append(entry)
        entries_by_number.setdefault(number, entry)
    return entries_by_number, entries


def _hidden_inline_code(line: str) -> str:
    return _INLINE_CODE.sub(lambda match: " " * len(match.group(0)), line)


def _is_escaped(value: str, index: int) -> bool:
    backslashes = 0
    index -= 1
    while index >= 0 and value[index] == "\\":
        backslashes += 1
        index -= 1
    return backslashes % 2 == 1


def _citation_numbers(marker_body: str) -> list[int] | None:
    if not _NUMBERED_MARKER.fullmatch(marker_body):
        return None
    raw_numbers = re.findall(r"\d+", marker_body)
    if any(number.startswith("0") for number in raw_numbers):
        return None
    numbers = [int(number) for number in raw_numbers]
    if any(number <= 0 for number in numbers):
        return None
    return list(dict.fromkeys(numbers))


def check_citations(markdown: str) -> dict:
    """Compare `[n]` citations with numbered rows in a References/Sources section.

    Source entries use `[1] Description` under a Markdown heading such as
    `## 参考来源`, `## 参考文献`, `## References`, or `## Sources`. Issue line
    numbers are one-based and `section_id` follows the report editor's Unicode-aware heading slug.
    """
    if not isinstance(markdown, str):
        raise TypeError("报告正文必须是 Markdown 文本")

    lines = markdown.splitlines()
    contexts, source_lines = _line_context(markdown)
    sources_by_number, sources = _source_entries(lines, contexts)
    missing_references: list[dict] = []
    invalid_citations: list[dict] = []
    cited_numbers: set[int] = set()
    citation_count = 0
    fence: str | None = None

    for line_number, raw_line in enumerate(lines, 1):
        fence_match = _FENCE.match(raw_line)
        if fence_match:
            fence_marker = fence_match.group(1)
            if fence is None:
                fence = fence_marker
            elif fence_marker[0] == fence[0] and len(fence_marker) >= len(fence):
                fence = None
            continue
        if fence is not None or line_number in source_lines:
            continue

        line = _hidden_inline_code(raw_line)
        context = contexts[line_number - 1]
        for match in _MARKER.finditer(line):
            start, end = match.span()
            if _is_escaped(line, start) or (start > 0 and line[start - 1] == "!"):
                continue
            # Link labels, reference links, and Markdown link definitions are not citations.
            following = line[end:end + 1]
            if following in {"(", "[", ":"}:
                continue

            body = match.group(1)
            if re.fullmatch(r"\^source-[1-9]\d*", body):
                continue
            numbers = _citation_numbers(body)
            if numbers is None:
                if re.search(r"\d", body) or body.lstrip().startswith(("@", "^")):
                    invalid_citations.append({
                        **context,
                        "line": line_number,
                        "marker": match.group(0),
                        "text": raw_line.strip(),
                        "reason": "引用标记应使用正整数，例如 [1] 或 [1, 2]",
                    })
                continue

            citation_count += 1
            for number in numbers:
                cited_numbers.add(number)
                if number not in sources_by_number:
                    missing_references.append({
                        **context,
                        "line": line_number,
                        "marker": match.group(0),
                        "source_index": number,
                        "text": raw_line.strip(),
                    })

    unused_sources = [entry for entry in sources if entry["source_index"] not in cited_numbers]
    return {
        "ok": not (missing_references or invalid_citations or unused_sources),
        "citation_count": citation_count,
        "missing_references": missing_references,
        "invalid_citations": invalid_citations,
        "unused_sources": unused_sources,
    }
