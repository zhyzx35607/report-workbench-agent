from __future__ import annotations

import difflib
import html
import re
from html.parser import HTMLParser

from markdown_it import MarkdownIt


MARKDOWN = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _plain_text(markdown: str) -> str:
    parser = _Text()
    parser.feed(MARKDOWN.render(markdown))
    return " ".join(" ".join(parser.parts).split())


def _blocks(markdown: str) -> list[dict]:
    blocks = []
    for block in split_blocks(markdown):
        item = {"kind": block["type"], "raw": block["value"]}
        if block["type"] == "table":
            item["rows"] = block["rows"]
        elif block["type"] == "image":
            item["images"] = list(IMAGE.finditer(block["value"]))
        else:
            item["text"] = _plain_text(block["value"])
        blocks.append(item)
    return blocks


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
                sections.append({**current, "blocks": _blocks(current["markdown"])})
            current = {"title": match.group(2).strip(), "markdown": ""}
            saw_heading = True
        else:
            current["markdown"] += line + "\n"
    if current["markdown"].strip() or saw_heading or not sections:
        sections.append({**current, "blocks": _blocks(current["markdown"])})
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
    if value.startswith('|'):
        value = value[1:]
    if value.endswith('|'):
        value = value[:-1]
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


def _data_uri(resource: dict) -> str:
    import base64

    return f"data:{resource['media_type']};base64,{base64.b64encode(resource['content']).decode('ascii')}"


def _resource_map(resources: list[dict]) -> dict[str, dict]:
    return {resource["id"]: resource for resource in resources}


def _image_source(match: re.Match, resources: dict[str, dict]) -> tuple[str, str]:
    alt, path = match.group(1), match.group(2)
    resource_id = path.split("/resources/", 1)[-1].split("?", 1)[0]
    resource = resources.get(resource_id)
    return alt, _data_uri(resource) if resource else path


def _inline_diff(before: str, after: str) -> str:
    left = re.findall(r"\s+|[^\s]+", before)
    right = re.findall(r"\s+|[^\s]+", after)
    output = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=left, b=right, autojunk=False).get_opcodes():
        if tag == "equal":
            output.append(html.escape("".join(left[i1:i2])))
        elif tag in {"delete", "replace"}:
            output.append(f"<del>{html.escape(''.join(left[i1:i2]))}</del>")
        if tag in {"insert", "replace"}:
            output.append(f"<ins>{html.escape(''.join(right[j1:j2]))}</ins>")
    return "".join(output)


def _render_text_change(before: dict | None, after: dict | None) -> str:
    if before and after:
        return f'<p class="version-text-change">{_inline_diff(before["text"], after["text"])}</p>'
    block = after or before
    if block is None:
        return ""
    tag = "ins" if after else "del"
    return f'<p class="version-text-change"><{tag}>{html.escape(block["text"])}</{tag}></p>'


def _render_table(before: dict | None, after: dict | None) -> str:
    old_rows = before["rows"] if before else []
    new_rows = after["rows"] if after else []
    row_count = max(len(old_rows), len(new_rows))
    col_count = max((len(row) for row in old_rows + new_rows), default=0)
    output = ['<div class="version-table-wrap"><table class="version-table"><tbody>']
    for row_index in range(row_count):
        output.append("<tr>")
        for col_index in range(col_count):
            old = old_rows[row_index][col_index] if row_index < len(old_rows) and col_index < len(old_rows[row_index]) else None
            new = new_rows[row_index][col_index] if row_index < len(new_rows) and col_index < len(new_rows[row_index]) else None
            tag = "th" if row_index == 0 else "td"
            if old == new:
                value = html.escape(old or "")
            elif old is None:
                value = f"<ins>{html.escape(new or '')}</ins>"
            elif new is None:
                value = f"<del>{html.escape(old)}</del>"
            else:
                value = f"<del>{html.escape(old)}</del><br><ins>{html.escape(new)}</ins>"
            output.append(f"<{tag}>{value}</{tag}>")
        output.append("</tr>")
    output.append("</tbody></table></div>")
    return "".join(output)


def _render_image_change(before: dict | None, after: dict | None,
                         old_resources: dict[str, dict], new_resources: dict[str, dict]) -> str:
    return ('<div class="version-images">'
            f'<div><strong>旧版本</strong>{_render_images(before, old_resources, "旧图片") or "<span>无图片</span>"}</div>'
            f'<div><strong>新版本</strong>{_render_images(after, new_resources, "新图片") or "<span>无图片</span>"}</div>'
            '</div>')


def _render_block_change(before: dict | None, after: dict | None,
                         old_resources: dict[str, dict], new_resources: dict[str, dict]) -> str:
    rendered = []
    text_before = before if before and before["kind"] in {"text", "mixed"} else None
    text_after = after if after and after["kind"] in {"text", "mixed"} else None
    if text_before or text_after:
        rendered.append(_render_text_change(text_before, text_after))
    if (before and before["kind"] == "table") or (after and after["kind"] == "table"):
        rendered.append(_render_table(before if before and before["kind"] == "table" else None,
                                      after if after and after["kind"] == "table" else None))
    has_images = any(block and block["kind"] in {"image", "mixed"} for block in (before, after))
    if has_images:
        rendered.append(_render_image_change(
            before if before and before["kind"] in {"image", "mixed"} else None,
            after if after and after["kind"] in {"image", "mixed"} else None,
            old_resources, new_resources,
        ))
    return "".join(rendered)


def _render_images(block: dict | None, resources: dict[str, dict], label: str) -> str:
    if not block:
        return ""
    rendered = []
    for match in block["images"]:
        alt, source = _image_source(match, resources)
        rendered.append(f'<figure><img src="{html.escape(source, quote=True)}" alt="{html.escape(alt, quote=True)}"><figcaption>{html.escape(alt or label)}</figcaption></figure>')
    return "".join(rendered)


def _render_unchanged_section(section: dict, resources: dict[str, dict]) -> str:
    rendered = []
    for block in section["blocks"]:
        if block["kind"] == "table":
            rendered.append(_render_table(block, block))
        elif block["kind"] == "image":
            rendered.append(f'<div class="version-images"><div><strong>图片</strong>{_render_images(block, resources, "图片")}</div></div>')
        elif block["kind"] == "mixed":
            text_markdown = IMAGE.sub("", block["raw"])
            rendered.append(MARKDOWN.render(text_markdown))
            rendered.append(f'<div class="version-images"><div><strong>图片</strong>{_render_images(block, resources, "图片")}</div></div>')
        else:
            rendered.append(MARKDOWN.render(block["raw"]))
    return "".join(rendered)


def _block_key(block: dict) -> tuple:
    if block["kind"] == "table":
        return "table", tuple(tuple(row) for row in block["rows"])
    if block["kind"] == "image":
        return "image", block["raw"]
    if block["kind"] == "mixed":
        return "mixed", block["text"], tuple(match.group(0) for match in block["images"])
    return "text", block["text"]


def _section_changes(before: dict | None, after: dict | None,
                     old_resources: dict[str, dict], new_resources: dict[str, dict]) -> dict:
    old_blocks = before["blocks"] if before else []
    new_blocks = after["blocks"] if after else []
    rendered = []
    old_keys = [_block_key(block) for block in old_blocks]
    new_keys = [_block_key(block) for block in new_blocks]
    matcher = difflib.SequenceMatcher(a=old_keys, b=new_keys, autojunk=False)
    changed = before is None or after is None
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        changed = True
        removed = old_blocks[i1:i2]
        added = new_blocks[j1:j2]
        if tag == "replace":
            for index in range(max(len(removed), len(added))):
                old = removed[index] if index < len(removed) else None
                new = added[index] if index < len(added) else None
                rendered.append(_render_block_change(old, new, old_resources, new_resources))
        else:
            for block in removed + added:
                rendered.append(_render_block_change(block if block in removed else None,
                                                     block if block in added else None,
                                                     old_resources, new_resources))
    return {"changed": changed, "html": "".join(rendered)}


def compare_versions(before: dict, after: dict) -> dict:
    old_sections = split_sections(before["markdown"])
    new_sections = split_sections(after["markdown"])
    old_by_key = {section["key"]: section for section in old_sections}
    new_by_key = {section["key"]: section for section in new_sections}
    section_order = [section["key"] for section in old_sections]
    section_order.extend(section["key"] for section in new_sections if section["key"] not in old_by_key)
    old_resources = _resource_map(before.get("resources", []))
    new_resources = _resource_map(after.get("resources", []))
    output = []
    for key in section_order:
        old = old_by_key.get(key)
        new = new_by_key.get(key)
        changes = _section_changes(old, new, old_resources, new_resources)
        state = "新增" if old is None else "删除" if new is None else "已修改" if changes["changed"] else "无变化"
        unchanged_html = _render_unchanged_section(new or old, new_resources if new else old_resources)
        output.append({"title": key[0], "occurrence": key[1], "state": state,
                       "changed": changes["changed"],
                       "html": changes["html"] if changes["changed"] else unchanged_html})
    return {"sections": output, "change_count": sum(section["changed"] for section in output)}


def render_comparison(before: dict, after: dict, comparison: dict, changes_only: bool = True) -> str:
    sections = [section for section in comparison["sections"] if section["changed"] or not changes_only]
    body = []
    if not sections:
        body.append('<p class="version-empty">两个版本没有章节内容变化。</p>')
    for section in sections:
        title = html.escape(section["title"])
        suffix = f'（第 {section["occurrence"]} 次出现）' if section["occurrence"] > 1 else ""
        body.append(f'<section class="version-section"><h3>{title}{suffix}<span>{section["state"]}</span></h3>{section["html"]}</section>')
    return (f'<div class="version-diff" data-changes-only="{str(changes_only).lower()}">'
            f'<header><strong>{html.escape(before["name"])}</strong><time>{html.escape(before["saved_at"])}</time>'
            f'<span aria-hidden="true"> → </span><strong>{html.escape(after["name"])}</strong>'
            f'<time>{html.escape(after["saved_at"])}</time></header>{"".join(body)}</div>')


def render_comparison_document(before: dict, after: dict, comparison: dict, changes_only: bool = True) -> str:
    title = f'{before["name"]} 与 {after["name"]} 的改动清单'
    styles = """body{font:15px/1.65 system-ui,sans-serif;max-width:980px;margin:36px auto;padding:0 24px;color:#203b41}header{display:flex;gap:12px;align-items:baseline;flex-wrap:wrap;border-bottom:1px solid #dce6e5;padding-bottom:14px}.version-section{border-bottom:1px solid #dce6e5;padding:14px 0}.version-section h3{display:flex;justify-content:space-between;gap:12px}.version-section h3 span{font-size:12px;color:#176a61}del{background:#ffe7e5;color:#9b332a;text-decoration:line-through}ins{background:#ddf4e8;color:#176a61;text-decoration:none}.version-table-wrap{overflow:auto}.version-table{border-collapse:collapse;width:100%;margin:12px 0}.version-table td,.version-table th{border:1px solid #ccd8dc;padding:8px 10px;text-align:left}.version-table th{background:#eef5f5}.version-images{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:12px 0}.version-images>div{border:1px solid #dce6e5;padding:12px;border-radius:8px}.version-images figure{display:inline-flex;flex-direction:column;gap:5px;margin:8px}.version-images img{max-width:220px;max-height:180px;object-fit:contain}.version-images figcaption{font-size:12px;color:#61756c}.version-empty{color:#74858a}@media(max-width:600px){.version-images{grid-template-columns:1fr}}"""
    fragment = render_comparison(before, after, comparison, changes_only)
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}</title><style>{styles}</style></head><body>'
            f'<h1>{html.escape(title)}</h1>{fragment}</body></html>')
