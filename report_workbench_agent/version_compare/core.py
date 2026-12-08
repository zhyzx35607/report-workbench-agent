from __future__ import annotations

import difflib
import re

HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def split_sections(markdown: str) -> list[dict]:
    sections = []
    current = {"title": "正文", "markdown": ""}
    fence = None
    saw_heading = False
    for line in markdown.splitlines():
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
                sections.append(current)
            current = {"title": match.group(2).strip(), "markdown": ""}
            saw_heading = True
        else:
            current["markdown"] += line + "\n"
    if current["markdown"].strip() or saw_heading or not sections:
        sections.append(current)
    occurrences: dict[str, int] = {}
    ids: dict[str, int] = {}
    for section in sections:
        occurrences[section["title"]] = occurrences.get(section["title"], 0) + 1
        section["key"] = (section["title"], occurrences[section["title"]])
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


def _flush_text(blocks: list[dict], lines: list[str]) -> None:
    text = '\n'.join(lines).strip()
    if text:
        blocks.append({'type': 'text', 'value': text})
    lines.clear()


def split_blocks(markdown: str) -> list[dict]:
    lines = markdown.splitlines()
    blocks = []
    text_lines = []
    index = 0
    fence = None
    while index < len(lines):
        line = lines[index]
        fence_match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence_match:
            marker = fence_match.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            text_lines.append(line)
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
            })
            continue
        if fence is None:
            matches = list(IMAGE.finditer(line))
            if matches:
                last = 0
                for match in matches:
                    text_lines.extend(line[last:match.start()].splitlines())
                    _flush_text(blocks, text_lines)
                    blocks.append({'type': 'image', 'value': match.group(0), 'alt': match.group(1), 'url': match.group(2)})
                    last = match.end()
                if last < len(line):
                    text_lines.append(line[last:])
                index += 1
                continue
        text_lines.append(line)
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


def compare_sections(left_markdown: str, right_markdown: str, changes_only: bool = False) -> list[dict]:
    left = split_sections(left_markdown)
    right = split_sections(right_markdown)
    left_by_key = {section['key']: section for section in left}
    right_by_key = {section['key']: section for section in right}
    ordered_keys = [section['key'] for section in left]
    ordered_keys.extend(section['key'] for section in right if section['key'] not in left_by_key)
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
        before_blocks = split_blocks(before_section['markdown']) if before_section else []
        after_blocks = split_blocks(after_section['markdown']) if after_section else []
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
            'id': section_id, 'title': title, 'status': status,
            'before_markdown': before_section['markdown'] if before_section else '',
            'after_markdown': after_section['markdown'] if after_section else '',
            'changes': changed_blocks if changes_only else changes,
        }
        if not changes_only or status != 'unchanged':
            result.append(section)
    return result
