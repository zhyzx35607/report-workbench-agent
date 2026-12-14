"""Source citation helpers for report Markdown."""

from __future__ import annotations

import html
import re
from urllib.parse import quote, urlsplit


_SOURCE_MARKER = re.compile(r"\[\^source-(\d+)\]")
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _is_escaped(value: str, index: int) -> bool:
    backslashes = 0
    index -= 1
    while index >= 0 and value[index] == "\\":
        backslashes += 1
        index -= 1
    return backslashes % 2 == 1


def _protected_ranges(markdown: str) -> list[tuple[int, int]]:
    """Find fenced and inline code spans where citation-like text is literal."""
    fenced_ranges: list[tuple[int, int]] = []
    offset = 0
    fence_char: str | None = None
    fence_size = 0
    fence_start = 0

    for line in markdown.splitlines(keepends=True):
        line_end = offset + len(line)
        line_content = line.rstrip("\r\n")
        fence_match = _FENCE_OPEN.match(line_content)
        if fence_char is not None:
            if fence_match:
                marker = fence_match.group(1)
                if marker[0] == fence_char and len(marker) >= fence_size and not line_content[fence_match.end():].strip():
                    fenced_ranges.append((fence_start, line_end))
                    fence_char = None
            offset = line_end
            continue

        if fence_match and not _is_escaped(line_content, fence_match.start(1)):
            marker = fence_match.group(1)
            fence_char = marker[0]
            fence_size = len(marker)
            fence_start = offset
            offset = line_end
            continue

        offset = line_end

    if fence_char is not None:
        fenced_ranges.append((fence_start, len(markdown)))

    ranges = list(fenced_ranges)
    fence_index = 0
    cursor = 0
    while cursor < len(markdown):
        while fence_index < len(fenced_ranges) and fenced_ranges[fence_index][1] <= cursor:
            fence_index += 1
        if fence_index < len(fenced_ranges):
            fence_start, fence_end = fenced_ranges[fence_index]
            if fence_start <= cursor < fence_end:
                cursor = fence_end
                continue
            segment_end = fence_start
        else:
            segment_end = len(markdown)

        if markdown[cursor] != "`" or _is_escaped(markdown, cursor):
            cursor += 1
            continue

        run_end = cursor + 1
        while run_end < segment_end and markdown[run_end] == "`":
            run_end += 1
        marker = markdown[cursor:run_end]
        close = run_end
        while close < segment_end:
            close = markdown.find(marker, close, segment_end)
            if close < 0:
                break
            before_is_backtick = close > 0 and markdown[close - 1] == "`"
            after = close + len(marker)
            after_is_backtick = after < len(markdown) and markdown[after] == "`"
            if after <= segment_end and not before_is_backtick and not after_is_backtick:
                ranges.append((cursor, after))
                cursor = after
                break
            close = after
        else:
            cursor = run_end
            continue
        if close < 0:
            cursor = run_end

    return sorted(ranges)


def _safe_url(value: object) -> str:
    url = str(value or "").strip()
    if not url or any(ord(character) < 32 or ord(character) == 127 for character in url):
        return ""
    try:
        parsed = urlsplit(url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return ""
        parsed.port
    except ValueError:
        return ""
    return url


def _markdown_text(value: object) -> str:
    text = html.escape(str(value or "").replace("\r", " ").replace("\n", " "), quote=False)
    return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", text)


def _markdown_url(url: str) -> str:
    return quote(url, safe=":/?#[]@!$&'()*+,;=%")


def _footnote_identifier(footnote: dict) -> str:
    return str(footnote.get("id", ""))


def prepare_source_footnotes(markdown: str, sources: list[dict]) -> tuple[str, list[dict]]:
    """Replace valid source markers with ordered links and return cited sources.

    Sources are indexed from one. Repeated citations reuse their original
    citation number, while footnotes are ordered by each source's first use.
    """
    if not isinstance(markdown, str):
        raise TypeError("报告正文必须是 Markdown 文本")
    if not isinstance(sources, list):
        raise TypeError("来源必须是列表")

    protected_ranges = _protected_ranges(markdown)
    protected_index = 0
    seen: dict[int, dict] = {}
    output: list[str] = []
    cursor = 0

    for match in _SOURCE_MARKER.finditer(markdown):
        while protected_index < len(protected_ranges) and protected_ranges[protected_index][1] <= match.start():
            protected_index += 1
        if protected_index < len(protected_ranges):
            start, end = protected_ranges[protected_index]
            if start <= match.start() < end:
                continue
        if _is_escaped(markdown, match.start()):
            continue

        source_index_text = match.group(1).lstrip("0") or "0"
        maximum_index = str(len(sources))
        if len(source_index_text) > len(maximum_index) or (
            len(source_index_text) == len(maximum_index) and source_index_text > maximum_index
        ):
            continue
        source_index = int(source_index_text)
        if source_index < 1:
            continue
        source = sources[source_index - 1]
        if not isinstance(source, dict):
            continue

        footnote = seen.get(source_index)
        is_first_reference = footnote is None
        if is_first_reference:
            raw_name = source.get("name") or source.get("title") or source.get("url") or f"来源 {source_index}"
            footnote = {
                "id": f"source-{source_index}",
                "number": len(seen) + 1,
                "name": str(raw_name),
                "url": _safe_url(source.get("url")),
            }
            seen[source_index] = footnote

        output.append(markdown[cursor:match.start()])
        if is_first_reference:
            output.append(f'<a id="source-{source_index}-ref"></a>')
        output.append(f'[{footnote["number"]}](#source-{source_index})')
        cursor = match.end()

    output.append(markdown[cursor:])
    return "".join(output), list(seen.values())


def source_footnotes_markdown(footnotes: list[dict]) -> str:
    """Render cited sources as a Markdown section with return links."""
    lines = ["## 资料来源", ""]
    for footnote in footnotes:
        identifier = _footnote_identifier(footnote)
        safe_identifier = html.escape(identifier, quote=True)
        number = html.escape(str(footnote.get("number", "")), quote=False)
        name = _markdown_text(footnote.get("name", ""))
        url = _safe_url(footnote.get("url"))
        if url:
            source_name = f"[{name}](<{_markdown_url(url)}>)"
        else:
            source_name = name
        backlink_fragment = quote(f"{identifier}-ref", safe="-._~")
        lines.append(
            f'- <a id="{safe_identifier}"></a>[{number}] {source_name} '
            f'[↩](#{backlink_fragment})'
        )
    return "\n".join(lines)


def source_footnotes_html(footnotes: list[dict]) -> str:
    """Render a safe HTML source list with external and return links."""
    items: list[str] = []
    for footnote in footnotes:
        identifier = html.escape(_footnote_identifier(footnote), quote=True)
        number = html.escape(str(footnote.get("number", "")), quote=False)
        name = html.escape(str(footnote.get("name", "")))
        url = _safe_url(footnote.get("url"))
        source_name = f'<a href="{html.escape(url, quote=True)}" rel="noopener noreferrer">{name}</a>' if url else name
        backlink = quote(f"{_footnote_identifier(footnote)}-ref", safe="-._~")
        items.append(
            f'<li id="{identifier}"><span class="source-footnote-number">[{number}]</span> '
            f'{source_name} <a href="#{backlink}" aria-label="返回正文引用 {number}">↩</a></li>'
        )
    return '<ol class="source-footnotes">' + "".join(items) + "</ol>"
