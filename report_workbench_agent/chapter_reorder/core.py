"""章节树编辑操作，用于报告编辑器的 Markdown 重排。"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from markdown_it import MarkdownIt
from markdown_it.token import Token

from report_workbench_agent.table_of_contents import extract_headings


_NUMBER_PREFIX = re.compile(
    r"^\s*(?:(?:\d+(?:\.\d+)*[.)、]?|第[一二三四五六七八九十百千万零〇\d]+章)[ \t]+)"
)
_ATX_PREFIX = re.compile(r"^(\s{0,3}#{1,6}[ \t]+)(.*)$")
_CLOSING_HASHES = re.compile(r"([ \t]+#+[ \t]*)$")
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FRAGMENT_LINK = re.compile(
    r"(?:(?P<inline_prefix>\]\([ \t]*<?#)|"
    r"(?P<reference_prefix>^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*<?#))"
    r"(?P<anchor>[^)\s>]+)",
    re.MULTILINE,
)


@dataclass
class _Section:
    level: int
    original_level: int
    heading_lines: list[str]
    inline_source: str
    is_atx: bool
    body: str = ""
    children: list[_Section] = field(default_factory=list)
    parent: _Section | None = None

    def render(self, number: str) -> str:
        lines = _number_heading(
            self.heading_lines,
            number,
            self.level,
            self.original_level,
            self.is_atx,
        )
        return "".join(lines) + self.body + "".join(
            child.render(child_number)
            for child, child_number in zip(self.children, _child_numbers(number, self.children))
        )


@dataclass
class _Document:
    prefix: str
    roots: list[_Section]
    title: _Section | None

    def render(self) -> str:
        rendered = self.prefix
        if self.title is not None:
            rendered += "".join(self.title.heading_lines) + self.title.body
        rendered += "".join(
            root.render(number)
            for root, number in zip(self.roots, _root_numbers(self.roots))
        )
        return rendered


def _plain_title(token: Token) -> str:
    parts: list[str] = []
    for child in token.children or []:
        if child.type in {"text", "code_inline", "image"}:
            parts.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append(" ")
    return "".join(parts).strip()


def _parse_document(markdown: str) -> _Document:
    if not isinstance(markdown, str):
        raise TypeError("报告内容必须是 Markdown 文本")

    parser = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")
    tokens = parser.parse(markdown)
    lines = markdown.splitlines(keepends=True)
    events: list[tuple[int, int, int, str, bool]] = []
    for index, token in enumerate(tokens[:-1]):
        if token.type != "heading_open" or not token.map:
            continue
        inline = tokens[index + 1]
        if inline.type != "inline" or not _plain_title(inline):
            continue
        start, end = token.map
        events.append((start, end, int(token.tag[1:]), inline.content, token.markup.startswith("#")))

    if not events:
        return _Document(markdown, [], None)

    nodes: list[_Section] = []
    for event_index, (start, end, level, inline_source, is_atx) in enumerate(events):
        next_start = events[event_index + 1][0] if event_index + 1 < len(events) else len(lines)
        node = _Section(
            level=level,
            original_level=level,
            heading_lines=lines[start:end],
            inline_source=inline_source,
            is_atx=is_atx,
            body="".join(lines[end:next_start]),
        )
        nodes.append(node)

    roots: list[_Section] = []
    stack: list[_Section] = []
    for node in nodes:
        while stack and stack[-1].level >= node.level:
            stack.pop()
        if stack:
            node.parent = stack[-1]
            stack[-1].children.append(node)
        else:
            roots.append(node)
        stack.append(node)

    prefix = "".join(lines[:events[0][0]])
    title = None
    # Match the existing table-of-contents convention for the document title.
    if len(events) > 1 and events[0][2] == 1 and roots and roots[0] is nodes[0]:
        title = roots.pop(0)
        roots = title.children + roots
        for root in title.children:
            root.parent = None
        title.children = []
    return _Document(prefix, roots, title)


def _walk(nodes: list[_Section]):
    for node in nodes:
        yield node
        yield from _walk(node.children)


def _root_numbers(nodes: list[_Section]) -> list[str]:
    return [str(index) for index in range(1, len(nodes) + 1)]


def _child_numbers(parent_number: str, nodes: list[_Section]) -> list[str]:
    return [f"{parent_number}.{index}" for index in range(1, len(nodes) + 1)]


def _number_heading(
    heading_lines: list[str],
    number: str,
    level: int,
    original_level: int,
    is_atx: bool,
) -> list[str]:
    if not heading_lines:
        return heading_lines

    first_line = heading_lines[0]
    line_ending = ""
    ending_match = re.search(r"(?:\r\n|\n|\r)$", first_line)
    if ending_match:
        line_ending = ending_match.group(0)
        first_line = first_line[: -len(line_ending)]

    atx_match = _ATX_PREFIX.match(first_line) if is_atx else None
    if atx_match:
        marker = atx_match.group(1)
        source_title = atx_match.group(2)
    else:
        marker = ""
        source_title = first_line

    closing_match = _CLOSING_HASHES.search(source_title)
    closing = closing_match.group(1) if closing_match else ""
    if closing_match:
        source_title = source_title[: closing_match.start()]
    source_title = _NUMBER_PREFIX.sub("", source_title, count=1).lstrip()
    numbered_title = f"{number}. " + source_title if "." not in number else f"{number} " + source_title
    if closing:
        numbered_title += closing

    result = list(heading_lines)
    # A numeric prefix like "1. Heading" makes a setext heading parse as a
    # list item. Convert setext headings to ATX so renumbering preserves the
    # heading node and its generated anchor.
    if not is_atx or level != original_level:
        result[0] = f"{'#' * level} {numbered_title}{line_ending}"
        return result[:1]

    result[0] = f"{marker}{numbered_title}{line_ending}"
    return result


def _outline_nodes(document: _Document) -> list[_Section]:
    return list(_walk(document.roots))


def _heading_anchors(markdown: str, document: _Document) -> dict[int, str]:
    nodes = _outline_nodes(document)
    headings = extract_headings(markdown, max_level=6)
    return {
        id(node): str(heading["anchor"])
        for node, heading in zip(nodes, headings)
    }


def _protected_markdown_ranges(markdown: str) -> list[bool]:
    protected = [False] * len(markdown)
    offset = 0
    fence_character = ""
    fence_length = 0
    for line in markdown.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        if fence_character:
            for index in range(offset, offset + len(line)):
                protected[index] = True
            closing = re.match(
                rf"^ {{0,3}}{re.escape(fence_character)}{{{fence_length},}}[ \t]*$",
                content,
            )
            if closing:
                fence_character = ""
                fence_length = 0
        else:
            opening = _FENCE_OPEN.match(content)
            if opening and not (
                opening.group(1).startswith("`") and "`" in opening.group(2)
            ):
                fence_character = opening.group(1)[0]
                fence_length = len(opening.group(1))
                for index in range(offset, offset + len(line)):
                    protected[index] = True
            elif line.startswith("    ") or line.startswith("\t"):
                for index in range(offset, offset + len(line)):
                    protected[index] = True
        offset += len(line)

    def escaped(index: int) -> bool:
        backslashes = 0
        index -= 1
        while index >= 0 and markdown[index] == "\\":
            backslashes += 1
            index -= 1
        return backslashes % 2 == 1

    index = 0
    while index < len(markdown):
        if protected[index] or markdown[index] != "`" or escaped(index):
            index += 1
            continue
        opening_end = index + 1
        while opening_end < len(markdown) and markdown[opening_end] == "`":
            opening_end += 1
        delimiter_length = opening_end - index
        search = opening_end
        closing_start = -1
        closing_end = -1
        while search < len(markdown):
            if protected[search]:
                break
            if markdown[search] != "`" or escaped(search):
                search += 1
                continue
            run_end = search + 1
            while run_end < len(markdown) and markdown[run_end] == "`":
                run_end += 1
            if run_end - search == delimiter_length:
                closing_start = search
                closing_end = run_end
                break
            search = run_end
        if closing_start >= 0:
            for protected_index in range(index, closing_end):
                protected[protected_index] = True
            index = closing_end
        else:
            index = opening_end
    return protected


def _rewrite_fragment_links(markdown: str, anchor_changes: dict[str, str]) -> str:
    if not anchor_changes:
        return markdown
    protected = _protected_markdown_ranges(markdown)

    def replace_anchor(match: re.Match[str]) -> str:
        anchor_start, anchor_end = match.span("anchor")
        if any(protected[anchor_start:anchor_end]):
            return match.group(0)
        old_anchor = match.group("anchor")
        new_anchor = anchor_changes.get(old_anchor)
        if new_anchor is None:
            return match.group(0)
        return match.group(0)[: anchor_start - match.start()] + new_anchor

    return _FRAGMENT_LINK.sub(replace_anchor, markdown)


def _render_updated_document(document: _Document, old_anchors: dict[int, str]) -> str:
    rendered = document.render()
    new_anchors = _heading_anchors(rendered, document)
    changes = {
        old_anchor: new_anchors[node_id]
        for node_id, old_anchor in old_anchors.items()
        if node_id in new_anchors and new_anchors[node_id] != old_anchor
    }
    return _rewrite_fragment_links(rendered, changes)


def _outline_rows(markdown: str, document: _Document) -> list[dict[str, str | int | None]]:
    headings = extract_headings(markdown, max_level=6)
    nodes = _outline_nodes(document)
    if len(headings) != len(nodes):
        # The heading parser and TOC parser intentionally share the same title
        # omission rule. This fallback keeps malformed or unsupported markup usable.
        headings = headings[: len(nodes)]

    node_numbers: dict[int, str] = {}

    def assign_numbers(siblings: list[_Section], parent_number: str = "") -> None:
        for index, node in enumerate(siblings, 1):
            number = f"{parent_number}.{index}" if parent_number else str(index)
            node_numbers[id(node)] = number
            assign_numbers(node.children, number)

    assign_numbers(document.roots)
    rows: list[dict[str, str | int | None]] = []
    for index, (node, heading) in enumerate(zip(nodes, headings)):
        title = str(heading["title"])
        display_title = _NUMBER_PREFIX.sub("", title, count=1).strip()
        parent = node.parent
        rows.append(
            {
                "anchor": str(heading["anchor"]),
                "title": title,
                "display_title": display_title,
                "level": int(heading["level"]),
                "number": node_numbers[id(node)],
                "index": index,
                "parent_anchor": None,
            }
        )

    anchors_by_node = {
        id(node): str(heading["anchor"])
        for node, heading in zip(nodes, headings)
    }
    for node, row in zip(nodes, rows):
        if node.parent is not None:
            row["parent_anchor"] = anchors_by_node.get(id(node.parent))
    return rows


def parse_outline(markdown: str) -> list[dict[str, str | int | None]]:
    """Return the editable report sections in document order."""
    document = _parse_document(markdown)
    return _outline_rows(markdown, document)


def chapter_outline(markdown: str) -> list[dict[str, str | int | None]]:
    """Alias for :func:`parse_outline`."""
    return parse_outline(markdown)


def _find_node(markdown: str, document: _Document, anchor: str) -> _Section:
    rows = _outline_rows(markdown, document)
    nodes = _outline_nodes(document)
    for node, row in zip(nodes, rows):
        if row["anchor"] == anchor:
            return node
    raise ValueError(f"找不到章节锚点：{anchor}")


def _siblings(document: _Document, node: _Section) -> list[_Section]:
    return node.parent.children if node.parent is not None else document.roots


def _contains(node: _Section, candidate: _Section) -> bool:
    return any(descendant is candidate for descendant in _walk(node.children))


def _change_level(node: _Section, delta: int) -> None:
    for section in _walk([node]):
        new_level = section.level + delta
        if not 1 <= new_level <= 6:
            raise ValueError("章节层级必须在 Markdown 的 1 到 6 级之间")
    for section in _walk([node]):
        section.level += delta


def _detach(document: _Document, node: _Section) -> None:
    siblings = _siblings(document, node)
    siblings.remove(node)
    node.parent = None


def move_heading(
    markdown: str,
    anchor: str,
    target_anchor: str,
    placement: str = "before",
) -> str:
    """Move a heading subtree before, after, or inside another section."""
    if placement not in {"before", "after", "inside"}:
        raise ValueError("章节位置必须是 before、after 或 inside")
    document = _parse_document(markdown)
    old_anchors = _heading_anchors(markdown, document)
    source = _find_node(markdown, document, anchor)
    target = _find_node(markdown, document, target_anchor)
    if source is target:
        return markdown
    if _contains(source, target):
        raise ValueError("不能将章节移动到自己的子章节中")

    if placement == "inside":
        _detach(document, source)
        _change_level(source, target.level + 1 - source.level)
        source.parent = target
        target.children.append(source)
    else:
        _detach(document, source)
        siblings = _siblings(document, target)
        target_index = siblings.index(target)
        source_index = target_index if placement == "before" else target_index + 1
        _change_level(source, target.level - source.level)
        source.parent = target.parent
        siblings.insert(source_index, source)

    return _render_updated_document(document, old_anchors)


def _shift_section(document: _Document, node: _Section, direction: int) -> None:
    if direction > 0:
        siblings = _siblings(document, node)
        index = siblings.index(node)
        if index == 0:
            raise ValueError("同级章节前没有可用于缩进的章节")
        parent = siblings[index - 1]
        _detach(document, node)
        _change_level(node, 1)
        node.parent = parent
        parent.children.append(node)
        return

    parent = node.parent
    if parent is None:
        raise ValueError("顶层章节无法继续取消缩进")
    siblings = parent.children
    siblings.remove(node)
    node.parent = None
    parent_siblings = _siblings(document, parent)
    parent_index = parent_siblings.index(parent)
    _change_level(node, -1)
    node.parent = parent.parent
    parent_siblings.insert(parent_index + 1, node)


def shift_heading(markdown: str, anchor: str, delta: int) -> str:
    """Indent (positive delta) or outdent (negative delta) a section subtree."""
    if not isinstance(delta, int):
        raise TypeError("章节层级变化量必须是整数")
    if delta == 0:
        return markdown
    document = _parse_document(markdown)
    old_anchors = _heading_anchors(markdown, document)
    node = _find_node(markdown, document, anchor)
    for _ in range(abs(delta)):
        _shift_section(document, node, 1 if delta > 0 else -1)
    return _render_updated_document(document, old_anchors)


def move_heading_up(markdown: str, anchor: str) -> str:
    """Move a section one position earlier among its siblings."""
    return _move_sibling(markdown, anchor, -1)


def move_heading_down(markdown: str, anchor: str) -> str:
    """Move a section one position later among its siblings."""
    return _move_sibling(markdown, anchor, 1)


def _move_sibling(markdown: str, anchor: str, direction: int) -> str:
    document = _parse_document(markdown)
    old_anchors = _heading_anchors(markdown, document)
    node = _find_node(markdown, document, anchor)
    siblings = _siblings(document, node)
    index = siblings.index(node)
    target_index = index + direction
    if not 0 <= target_index < len(siblings):
        raise ValueError("章节已位于同级列表边界")
    siblings[index], siblings[target_index] = siblings[target_index], siblings[index]
    return _render_updated_document(document, old_anchors)


def apply_chapter_operation(
    markdown: str, operation: dict[str, object]
) -> str:
    """Apply one editor operation to Markdown and return the updated source."""
    action = str(operation.get("type", ""))
    anchor = str(operation.get("anchor", ""))
    if action == "move":
        target_anchor = str(operation.get("target_anchor", ""))
        placement = str(operation.get("placement", operation.get("position", "before")))
        return move_heading(markdown, anchor, target_anchor, placement)
    if action == "move_up":
        return move_heading_up(markdown, anchor)
    if action == "move_down":
        return move_heading_down(markdown, anchor)
    if action == "indent":
        return shift_heading(markdown, anchor, 1)
    if action == "outdent":
        return shift_heading(markdown, anchor, -1)
    raise ValueError(f"未知章节操作：{action}")


def apply_chapter_operations(
    markdown: str, operations: list[dict[str, object]]
) -> str:
    """Apply a sequence of editor operations in order."""
    for operation in operations:
        markdown = apply_chapter_operation(markdown, operation)
    return markdown


def _identity_rows(rows: list[dict[str, str | int | None]]) -> dict[tuple[str, int], dict[str, str | int | None]]:
    occurrences: dict[str, int] = {}
    identified = {}
    for row in rows:
        title = str(row["display_title"])
        occurrence = occurrences.get(title, 0) + 1
        occurrences[title] = occurrence
        identified[(title, occurrence)] = row
    return identified


def preview_structure(before: str, after: str) -> dict[str, list[dict[str, object]]]:
    """Describe section order, hierarchy, and numbering changes before saving."""
    before_rows = parse_outline(before)
    after_rows = parse_outline(after)
    before_by_identity = _identity_rows(before_rows)
    after_by_identity = _identity_rows(after_rows)

    moved: list[dict[str, object]] = []
    renumbered: list[dict[str, object]] = []
    for identity in before_by_identity.keys() & after_by_identity.keys():
        old = before_by_identity[identity]
        new = after_by_identity[identity]
        if (
            old["index"] != new["index"]
            or old["parent_anchor"] != new["parent_anchor"]
            or old["level"] != new["level"]
        ):
            moved.append(
                {
                    "title": old["display_title"],
                    "from_index": old["index"],
                    "to_index": new["index"],
                    "from_parent": old["parent_anchor"],
                    "to_parent": new["parent_anchor"],
                }
            )
        if old["number"] != new["number"]:
            renumbered.append(
                {
                    "title": old["display_title"],
                    "from_number": old["number"],
                    "to_number": new["number"],
                    "from_anchor": old["anchor"],
                    "to_anchor": new["anchor"],
                }
            )

    return {
        "before": before_rows,
        "after": after_rows,
        "moved": moved,
        "renumbered": renumbered,
    }


def renumber_headings(markdown: str) -> str:
    """Rebuild Arabic hierarchy prefixes for report sections."""
    document = _parse_document(markdown)
    old_anchors = _heading_anchors(markdown, document)
    return _render_updated_document(document, old_anchors)
