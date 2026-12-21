from __future__ import annotations

import difflib
import re
from collections.abc import Mapping, Sequence

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def split_sections(markdown: str) -> list[dict]:
    sections = []
    current = {
        "title": "正文",
        "level": 0,
        "markdown": "",
        "start_line": 1,
        "body_start_line": 1,
    }
    fence = None
    saw_heading = False
    source_lines = markdown.splitlines()
    for line_number, line in enumerate(source_lines, start=1):
        fence_match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence_match:
            marker = fence_match.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            current["markdown"] += line + "\n"
            continue
        match = HEADING.match(line) if fence is None else None
        if match:
            if current["markdown"].strip() or saw_heading:
                current["end_line"] = line_number - 1
                sections.append(current)
            current = {
                "title": match.group(2).strip(),
                "level": len(match.group(1)),
                "markdown": "",
                "start_line": line_number,
                "heading_line": line_number,
                "body_start_line": line_number + 1,
            }
            saw_heading = True
        else:
            current["markdown"] += line + "\n"
    if current["markdown"].strip() or saw_heading or not sections:
        current["end_line"] = len(source_lines) if source_lines else 0
        sections.append(current)
    occurrences: dict[str, int] = {}
    ids: dict[str, int] = {}
    sibling_occurrences: dict[tuple[tuple[tuple[int, str, int], ...], int, str], int] = {}
    heading_stack: list[tuple[int, str, int]] = []
    for section in sections:
        occurrences[section["title"]] = occurrences.get(section["title"], 0) + 1
        section["key"] = (section["title"], occurrences[section["title"]])
        level = section["level"]
        if level == 0:
            path = ((0, section["title"], 1),)
        else:
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            parent_path = tuple(heading_stack)
            sibling_key = (parent_path, level, section["title"])
            sibling_occurrences[sibling_key] = sibling_occurrences.get(sibling_key, 0) + 1
            heading_stack.append((level, section["title"], sibling_occurrences[sibling_key]))
            path = tuple(heading_stack)
        section["path_key"] = path
        section["path"] = [
            {"level": path_level, "title": title, "occurrence": occurrence}
            for path_level, title, occurrence in path
        ]
        base = re.sub(r"[^\w\u3400-\u9fff-]+", "-", section["title"].casefold()).strip("-") or "section"
        ids[base] = ids.get(base, 0) + 1
        section["id"] = base if ids[base] == 1 else f'{base}-{ids[base]}'
    return sections


def _table_cells(line: str) -> list[str]:
    value = line.strip()
    value = value.removeprefix('|')
    value = value.removesuffix('|')
    cells = []
    current = []
    escaped = False
    for character in value:
        if character == '|' and not escaped:
            cells.append(''.join(current).strip())
            current = []
        else:
            current.append(character)
        escaped = character == '\\' and not escaped
        if character != '\\':
            escaped = False
    cells.append(''.join(current).strip())
    return cells


def _flush_text(blocks: list[dict], lines: list[tuple[int, str]]) -> None:
    text = '\n'.join(line for _, line in lines).strip()
    if text:
        nonempty_lines = [line_number for line_number, line in lines if line.strip()]
        blocks.append({
            'type': 'text',
            'value': text,
            'line_start': nonempty_lines[0],
            'line_end': nonempty_lines[-1],
        })
    lines.clear()


def split_blocks(markdown: str, line_offset: int = 0) -> list[dict]:
    lines = markdown.splitlines()
    blocks = []
    text_lines = []
    index = 0
    fence = None
    while index < len(lines):
        line = lines[index]
        line_number = line_offset + index + 1
        fence_match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence_match:
            marker = fence_match.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            text_lines.append((line_number, line))
            index += 1
            continue
        if fence is None and '|' in line and index + 1 < len(lines) and TABLE_SEPARATOR.match(lines[index + 1]):
            _flush_text(blocks, text_lines)
            table_lines = [line, lines[index + 1]]
            index += 2
            while index < len(lines) and '|' in lines[index] and lines[index].strip():
                table_lines.append(lines[index])
                index += 1
            rows = [_table_cells(table_line) for table_line in table_lines]
            blocks.append({
                'type': 'table', 'value': '\n'.join(table_lines),
                'rows': [rows[0], *rows[2:]],
                'line_start': line_number,
                'line_end': line_offset + index,
            })
            continue
        if fence is None:
            matches = list(IMAGE.finditer(line))
            if matches:
                last = 0
                for match in matches:
                    text_lines.extend(
                        (line_number, part)
                        for part in line[last:match.start()].splitlines()
                    )
                    _flush_text(blocks, text_lines)
                    blocks.append({
                        'type': 'image', 'value': match.group(0),
                        'alt': match.group(1), 'url': match.group(2),
                        'line_start': line_number, 'line_end': line_number,
                    })
                    last = match.end()
                if last < len(line):
                    text_lines.append((line_number, line[last:]))
                index += 1
                continue
        text_lines.append((line_number, line))
        index += 1
    _flush_text(blocks, text_lines)
    return blocks


def _text_segments(before: str, after: str) -> list[dict]:
    token_pattern = r'\s+|[A-Za-z0-9_]+|[\u3400-\u9fff]|[^\s]'
    before_tokens = re.findall(token_pattern, before)
    after_tokens = re.findall(token_pattern, after)
    matcher = difflib.SequenceMatcher(a=before_tokens, b=after_tokens, autojunk=False)
    segments = []
    for operation, left_start, left_end, right_start, right_end in matcher.get_opcodes():
        kind = {'equal': 'same', 'delete': 'removed', 'insert': 'added', 'replace': 'removed'}[operation]
        if operation in {'equal', 'delete', 'replace'}:
            value = ''.join(before_tokens[left_start:left_end])
            if value:
                segments.append({'kind': kind, 'text': value})
        if operation in {'insert', 'replace'}:
            value = ''.join(after_tokens[right_start:right_end])
            if value:
                segments.append({'kind': 'added', 'text': value})
    return segments


def _table_cell_changes(before: list[list[str]], after: list[list[str]]) -> list[dict]:
    changes = []
    for row_index in range(max(len(before), len(after))):
        old_row = before[row_index] if row_index < len(before) else []
        new_row = after[row_index] if row_index < len(after) else []
        for column_index in range(max(len(old_row), len(new_row))):
            old_value = old_row[column_index] if column_index < len(old_row) else ''
            new_value = new_row[column_index] if column_index < len(new_row) else ''
            if old_value != new_value:
                changes.append({
                    'row': row_index, 'column': column_index,
                    'before': old_value, 'after': new_value,
                })
    return changes


def _change(block_type: str, before: dict | None, after: dict | None) -> dict:
    status = 'added' if before is None else 'removed' if after is None else 'modified' if before['value'] != after['value'] else 'unchanged'
    result = {
        'type': block_type,
        'status': status,
        'before': before['value'] if before else '',
        'after': after['value'] if after else '',
        'before_line_start': before.get('line_start') if before else None,
        'before_line_end': before.get('line_end') if before else None,
        'after_line_start': after.get('line_start') if after else None,
        'after_line_end': after.get('line_end') if after else None,
    }
    if block_type == 'text':
        result['segments'] = _text_segments(result['before'], result['after'])
    elif block_type == 'table':
        result['rows_before'] = before['rows'] if before else []
        result['rows_after'] = after['rows'] if after else []
        result['cell_changes'] = _table_cell_changes(result['rows_before'], result['rows_after'])
    elif block_type == 'image':
        result['before_url'] = before['url'] if before else ''
        result['after_url'] = after['url'] if after else ''
        result['before_alt'] = before['alt'] if before else ''
        result['after_alt'] = after['alt'] if after else ''
    return result


def compare_sections(
    left_markdown: str,
    right_markdown: str,
    changes_only: bool = False,
    match_by_path: bool = False,
) -> list[dict]:
    left = split_sections(left_markdown)
    right = split_sections(right_markdown)
    key_name = "path_key" if match_by_path else "key"
    left_by_key = {section[key_name]: section for section in left}
    right_by_key = {section[key_name]: section for section in right}
    if match_by_path:
        ordered_keys = [section[key_name] for section in right]
        ordered_keys.extend(section[key_name] for section in left if section[key_name] not in right_by_key)
    else:
        ordered_keys = [section[key_name] for section in left]
        ordered_keys.extend(section[key_name] for section in right if section[key_name] not in left_by_key)
    result = []
    used_ids = set()

    for section_key in ordered_keys:
        before_section = left_by_key.get(section_key)
        after_section = right_by_key.get(section_key)
        source_section = after_section or before_section
        title = source_section['title']
        section_id = source_section['id']
        suffix = 2
        while section_id in used_ids:
            section_id = f"{source_section['id']}-{suffix}"
            suffix += 1
        used_ids.add(section_id)
        before_blocks = (
            split_blocks(before_section['markdown'], before_section['body_start_line'] - 1)
            if before_section else []
        )
        after_blocks = (
            split_blocks(after_section['markdown'], after_section['body_start_line'] - 1)
            if after_section else []
        )
        matcher = difflib.SequenceMatcher(
            a=[block['type'] for block in before_blocks],
            b=[block['type'] for block in after_blocks],
            autojunk=False,
        )
        changes = []
        for operation, left_start, left_end, right_start, right_end in matcher.get_opcodes():
            old_blocks = before_blocks[left_start:left_end]
            new_blocks = after_blocks[right_start:right_end]
            if operation == 'equal':
                pairs = zip(old_blocks, new_blocks)
                changes.extend(_change(old['type'], old, new) for old, new in pairs)
            elif operation == 'replace':
                pair_count = min(len(old_blocks), len(new_blocks))
                for index in range(pair_count):
                    old, new = old_blocks[index], new_blocks[index]
                    if old['type'] == new['type']:
                        changes.append(_change(old['type'], old, new))
                    else:
                        changes.extend((_change(old['type'], old, None), _change(new['type'], None, new)))
                changes.extend(_change(block['type'], block, None) for block in old_blocks[pair_count:])
                changes.extend(_change(block['type'], None, block) for block in new_blocks[pair_count:])
            elif operation == 'delete':
                changes.extend(_change(block['type'], block, None) for block in old_blocks)
            else:
                changes.extend(_change(block['type'], None, block) for block in new_blocks)
        changed_blocks = [change for change in changes if change['status'] != 'unchanged']
        status = 'added' if before_section is None else 'removed' if after_section is None else 'modified' if changed_blocks else 'unchanged'
        section = {
            'id': section_id, 'title': title,
            'occurrence': source_section['path'][-1]['occurrence'] if match_by_path else source_section['key'][1],
            'path': source_section['path'], 'status': status,
            'before_markdown': before_section['markdown'] if before_section else '',
            'after_markdown': after_section['markdown'] if after_section else '',
            'before_line_start': before_section['start_line'] if before_section else None,
            'before_line_end': before_section['end_line'] if before_section else None,
            'after_line_start': after_section['start_line'] if after_section else None,
            'after_line_end': after_section['end_line'] if after_section else None,
            'changes': changed_blocks if changes_only else changes,
        }
        if not changes_only or status != 'unchanged':
            result.append(section)
    return result


def _display_value(value: object) -> str:
    return "" if value is None else str(value)


def _inline_code(value: object) -> str:
    text = _display_value(value)
    if not text:
        return "（空）"
    backtick_runs = [len(match.group(0)) for match in re.finditer(r"`+", text)]
    delimiter = "`" * (max(backtick_runs, default=0) + 1)
    content = text
    if content.startswith((" ", "`")) or content.endswith((" ", "`")):
        content = f" {content} "
    return f"{delimiter}{content}{delimiter}"


def _code_block(value: object) -> list[str]:
    text = _display_value(value)
    longest_fence = max(
        (len(match.group(0)) for match in re.finditer(r"`+", text)),
        default=0,
    )
    fence = "`" * (longest_fence + 1)
    return [f"{fence}text", *text.splitlines(), fence]


def _append_block(lines: list[str], label: str, value: object) -> None:
    lines.append(f"- {label}：")
    lines.extend(_code_block(value))


def _append_cell_value(lines: list[str], label: str, value: object) -> None:
    text = _display_value(value)
    if "\n" in text or "\r" in text:
        lines.append(f"  - {label}：")
        lines.extend(f"  {line}" for line in _code_block(text))
    else:
        lines.append(f"  - {label}：{_inline_code(text)}")


def _append_text_change(lines: list[str], change: Mapping[str, object]) -> None:
    status = _display_value(change.get("status"))
    segments = change.get("segments")
    removed: list[str] = []
    added: list[str] = []
    if isinstance(segments, Sequence) and not isinstance(segments, (str, bytes)):
        for segment in segments:
            if not isinstance(segment, Mapping):
                continue
            text = _display_value(segment.get("text"))
            if segment.get("kind") == "removed" and text:
                removed.append(text)
            elif segment.get("kind") == "added" and text:
                added.append(text)

    if status == "added":
        after = _display_value(change.get("after"))
        added = [after] if after else added
    elif status == "removed":
        before = _display_value(change.get("before"))
        removed = [before] if before else removed
    elif not removed and not added:
        before = _display_value(change.get("before"))
        after = _display_value(change.get("after"))
        if before != after:
            removed = [before] if before else []
            added = [after] if after else []

    if removed:
        _append_block(lines, "删除文字", "".join(removed))
    if added:
        _append_block(lines, "新增文字", "".join(added))


def _append_table_change(lines: list[str], change: Mapping[str, object]) -> None:
    status = _display_value(change.get("status"))
    if status in {"added", "removed"}:
        label = "新增表格" if status == "added" else "删除表格"
        table_value = change.get("after") if status == "added" else change.get("before")
        _append_block(lines, label, table_value)
        return

    cell_changes = change.get("cell_changes")
    if isinstance(cell_changes, Sequence) and not isinstance(cell_changes, (str, bytes)) and cell_changes:
        for cell in cell_changes:
            if not isinstance(cell, Mapping):
                continue
            row = cell.get("row", 0)
            column = cell.get("column", 0)
            lines.append(f"- 表格单元格（第 {row + 1} 行，第 {column + 1} 列）：")
            _append_cell_value(lines, "旧值", cell.get("before"))
            _append_cell_value(lines, "新值", cell.get("after"))
        return

    before = _display_value(change.get("before"))
    after = _display_value(change.get("after"))
    if before != after:
        _append_block(lines, "修改前表格", before)
        _append_block(lines, "修改后表格", after)


def _append_image_change(lines: list[str], change: Mapping[str, object]) -> None:
    status = _display_value(change.get("status"))
    action = {"added": "新增图片", "removed": "删除图片", "modified": "修改图片"}.get(status, "图片变化")
    lines.append(f"- {action}：")
    before_alt = _display_value(change.get("before_alt"))
    after_alt = _display_value(change.get("after_alt"))
    before_url = _display_value(change.get("before_url"))
    after_url = _display_value(change.get("after_url"))
    if status != "added":
        lines.append(f"  - 旧替代文本：{_inline_code(before_alt)}")
        lines.append(f"  - 旧图片地址：{_inline_code(before_url)}")
    if status != "removed":
        lines.append(f"  - 新替代文本：{_inline_code(after_alt)}")
        lines.append(f"  - 新图片地址：{_inline_code(after_url)}")


def _append_change(lines: list[str], change: Mapping[str, object]) -> None:
    block_type = _display_value(change.get("type"))
    if block_type == "text":
        _append_text_change(lines, change)
    elif block_type == "table":
        _append_table_change(lines, change)
    elif block_type == "image":
        _append_image_change(lines, change)
    else:
        status = _display_value(change.get("status"))
        if status == "added":
            _append_block(lines, f"新增内容（{block_type or '其他'}）", change.get("after"))
        elif status == "removed":
            _append_block(lines, f"删除内容（{block_type or '其他'}）", change.get("before"))
        else:
            _append_block(lines, f"修改前内容（{block_type or '其他'}）", change.get("before"))
            _append_block(lines, f"修改后内容（{block_type or '其他'}）", change.get("after"))


def export_markdown_summary(
    left: Mapping[str, object],
    right: Mapping[str, object],
    sections: Sequence[Mapping[str, object]],
) -> str:
    """Render a safe, readable Simplified Chinese summary of compared versions."""
    left_name = _display_value(left.get("name") or left.get("title") or "较早版本")
    right_name = _display_value(right.get("name") or right.get("title") or "较新版本")
    left_saved_at = _display_value(left.get("saved_at") or "未知")
    right_saved_at = _display_value(right.get("saved_at") or "未知")
    changed_sections = [
        section for section in sections
        if _display_value(section.get("status")) != "unchanged"
    ]
    groups = (
        ("新增章节", "added"),
        ("删除章节", "removed"),
        ("修改章节", "modified"),
    )
    lines = [
        "# 版本差异摘要",
        "",
        f"- 较早版本：{_inline_code(left_name)}（保存时间：{_inline_code(left_saved_at)}）",
        f"- 较新版本：{_inline_code(right_name)}（保存时间：{_inline_code(right_saved_at)}）",
    ]

    if not changed_sections:
        lines.extend(["", "两个版本没有章节内容变化。"])
        return "\n".join(lines) + "\n"

    for group_title, status in groups:
        group = [section for section in changed_sections if section.get("status") == status]
        if not group:
            continue
        lines.extend(["", f"## {group_title}（{len(group)}）"])
        for section in group:
            title = _display_value(section.get("title") or "未命名章节")
            lines.extend(["", f"### {_inline_code(title)}"])
            changes = section.get("changes")
            if isinstance(changes, Sequence) and not isinstance(changes, (str, bytes)):
                for change in changes:
                    if isinstance(change, Mapping) and change.get("status") != "unchanged":
                        _append_change(lines, change)
            if len(lines) == 0 or lines[-1].startswith("### "):
                lines.append("- 章节结构有变化。")

    return "\n".join(lines).rstrip() + "\n"
