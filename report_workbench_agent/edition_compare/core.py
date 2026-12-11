from __future__ import annotations

import difflib
import html
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit


_HEADING = re.compile(r"^(#{2,6})\s+(.+?)\s*#*\s*$")
_NUMBER = re.compile(r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?(?![A-Za-z0-9_])")


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")
    return slug or "section"


def _heading_key(value: str) -> str:
    return re.sub(r"[^\w]+", " ", value.casefold(), flags=re.UNICODE).strip()


def _report_sections(markdown: str) -> list[dict[str, str]]:
    if not isinstance(markdown, str):
        raise ValueError("Report Markdown must be text")

    chunks: list[tuple[str, list[str]]] = []
    title = "Overview"
    body: list[str] = []
    has_section_heading = False
    in_fence = False
    for line in markdown.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match:
            if has_section_heading or "\n".join(body).strip():
                chunks.append((title, body))
            title, body = match.group(2).strip(), []
            has_section_heading = True
        elif not in_fence and re.match(r"^#\s+", line):
            # A report's H1 is its document title. Its body remains part of the
            # overview until the first section heading.
            continue
        else:
            body.append(line)
    if has_section_heading or "\n".join(body).strip():
        chunks.append((title, body))

    if not has_section_heading:
        content = "\n".join(line for line in markdown.splitlines() if not re.match(r"^#\s+", line)).strip()
        report_text = content or markdown.strip()
        chunks = [("Report", report_text.splitlines())] if report_text else []

    sections: list[dict[str, str]] = []
    counts: dict[str, int] = {}
    for heading, lines in chunks:
        text = "\n".join(lines).strip()
        base = _slug(heading)
        counts[base] = counts.get(base, 0) + 1
        identifier = base if counts[base] == 1 else f"{base}-{counts[base]}"
        sections.append({"id": identifier, "title": heading, "text": text})
    return sections


def _diff_lines(previous: str, current: str) -> list[dict[str, str]]:
    left, right = previous.splitlines(), current.splitlines()
    changes: list[dict[str, str]] = []
    matcher = difflib.SequenceMatcher(a=left, b=right, autojunk=False)
    for operation, left_start, left_end, right_start, right_end in matcher.get_opcodes():
        if operation == "equal":
            changes.extend({"kind": "unchanged", "text": line} for line in left[left_start:left_end])
        elif operation in {"delete", "replace"}:
            changes.extend({"kind": "removed", "text": line} for line in left[left_start:left_end])
        if operation in {"insert", "replace"}:
            changes.extend({"kind": "added", "text": line} for line in right[right_start:right_end])
    return changes


def _sentences(text: str) -> list[str]:
    text = re.sub(r"(?m)^\s*[-*+]\s+", "", text)
    text = re.sub(r"(?m)^\s*\d+[.)]\s+", "", text)
    return [part.strip() for part in re.split(r"(?<=[!?。！？])\s*|(?<=\.)\s+|\n+", text) if part.strip()]


def _sentence_key(sentence: str) -> str:
    return re.sub(r"\W+", " ", _NUMBER.sub(" NUMBER ", sentence).casefold()).strip()


def _numeric_changes(previous: str, current: str) -> list[dict[str, str | None]]:
    left_sentences, right_sentences = _sentences(previous), _sentences(current)
    left_keys = [_sentence_key(sentence) for sentence in left_sentences]
    right_keys = [_sentence_key(sentence) for sentence in right_sentences]
    matcher = difflib.SequenceMatcher(a=left_keys, b=right_keys, autojunk=False)
    pairs: list[tuple[int, int]] = []
    for operation, left_start, left_end, right_start, right_end in matcher.get_opcodes():
        if operation == "equal":
            pairs.extend(zip(range(left_start, left_end), range(right_start, right_end), strict=True))
        elif operation == "replace":
            left_range, right_range = range(left_start, left_end), range(right_start, right_end)
            pairs.extend(zip(left_range, right_range))

    changes: list[dict[str, str | None]] = []
    for left_index, right_index in pairs:
        old_sentence, new_sentence = left_sentences[left_index], right_sentences[right_index]
        old_numbers, new_numbers = _NUMBER.findall(old_sentence), _NUMBER.findall(new_sentence)
        for index in range(max(len(old_numbers), len(new_numbers))):
            old_value = old_numbers[index] if index < len(old_numbers) else None
            new_value = new_numbers[index] if index < len(new_numbers) else None
            if old_value == new_value:
                continue
            changes.append({
                "previous_value": old_value,
                "current_value": new_value,
                "previous_sentence": old_sentence,
                "current_sentence": new_sentence,
                "label": "数值文本变化",
            })
    return changes


def _report_info(report: Mapping[str, Any], label: str) -> dict[str, str]:
    identifier = str(report.get("id") or "")
    title = str(report.get("title") or ("较早版本" if label == "previous" else "较新版本"))
    url = str(report.get("url") or (f"/reports/{identifier}" if identifier else ""))
    return {"id": identifier, "title": title, "url": url}


def compare_reports(
    previous_report: Mapping[str, Any],
    current_report: Mapping[str, Any],
    section_matches: Mapping[str, str] | None = None,
    changes_only: bool = False,
) -> dict[str, Any]:
    """Compare two saved reports by heading, with optional section-pair corrections.

    `section_matches` maps a previous section id to a current section id. Exact
    normalized heading matches are automatic; corrections take precedence and
    can pair renamed headings or replace an automatic pairing.
    """
    previous_sections = _report_sections(str(previous_report.get("markdown") or ""))
    current_sections = _report_sections(str(current_report.get("markdown") or ""))
    previous_info = _report_info(previous_report, "previous")
    current_info = _report_info(current_report, "current")
    previous_by_id = {section["id"]: section for section in previous_sections}
    current_by_id = {section["id"]: section for section in current_sections}

    manual = dict(section_matches or {})
    if any(left not in previous_by_id for left in manual):
        unknown = next(left for left in manual if left not in previous_by_id)
        raise ValueError(f"找不到较早版本章节：{unknown}")
    if any(right not in current_by_id for right in manual.values()):
        unknown = next(right for right in manual.values() if right not in current_by_id)
        raise ValueError(f"找不到较新版本章节：{unknown}")
    if len(set(manual.values())) != len(manual):
        raise ValueError("每个较新版本章节只能配对一次")

    matches: dict[str, tuple[str, str]] = {}
    used_current: set[str] = set()
    for left_id, right_id in manual.items():
        matches[left_id] = (right_id, "manual")
        used_current.add(right_id)

    current_by_heading: dict[str, list[dict[str, str]]] = {}
    for section in current_sections:
        if section["id"] not in used_current:
            current_by_heading.setdefault(_heading_key(section["title"]), []).append(section)
    for section in previous_sections:
        left_id = section["id"]
        if left_id in matches:
            continue
        candidates = current_by_heading.get(_heading_key(section["title"]), [])
        if candidates:
            target = candidates.pop(0)
            matches[left_id] = (target["id"], "heading")
            used_current.add(target["id"])

    sections: list[dict[str, Any]] = []
    numeric_changes: list[dict[str, Any]] = []
    used_previous = set(matches)
    for left in previous_sections:
        right_id, match_method = matches.get(left["id"], (None, ""))
        right = current_by_id.get(right_id) if right_id else None
        if right is None:
            entry = {
                "title": left["title"], "status": "removed", "match_method": None,
                "previous": left, "current": None,
                "text_diff": _diff_lines(left["text"], ""), "numeric_changes": [],
            }
        else:
            changes = [
                {
                    **change, "previous_report_url": previous_info["url"],
                    "current_report_url": current_info["url"],
                }
                for change in _numeric_changes(left["text"], right["text"])
            ]
            for change in changes:
                numeric_changes.append({
                    **change, "section": right["title"], "previous_section_id": left["id"],
                    "current_section_id": right["id"],
                })
            entry = {
                "title": right["title"],
                "status": "unchanged" if left["title"] == right["title"] and left["text"] == right["text"] else "edited",
                "match_method": match_method,
                "previous": left, "current": right,
                "text_diff": _diff_lines(left["text"], right["text"]),
                "numeric_changes": changes,
            }
        entry["previous_report_url"] = previous_info["url"]
        entry["current_report_url"] = current_info["url"]
        sections.append(entry)

    for right in current_sections:
        if right["id"] in used_current:
            continue
        sections.append({
            "title": right["title"], "status": "added", "match_method": None,
            "previous": None, "current": right,
            "text_diff": _diff_lines("", right["text"]), "numeric_changes": [],
            "previous_report_url": previous_info["url"], "current_report_url": current_info["url"],
        })

    return {
        "previous_report": previous_info,
        "current_report": current_info,
        "sections": [
            section for section in sections
            if not changes_only or section["status"] != "unchanged"
        ],
        "numeric_changes": numeric_changes,
        "numeric_change_notice": "数值差异只表示报告文本变化，不代表业务结论。",
        "unmatched": {
            "previous": [section for section in previous_sections if section["id"] not in used_previous],
            "current": [section for section in current_sections if section["id"] not in used_current],
        },
    }


def _safe_href(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme in {"http", "https"} and parts.netloc:
        return value
    if not parts.scheme and not parts.netloc and value.startswith("/"):
        return value
    return ""


def _link(report: Mapping[str, str]) -> str:
    url = _safe_href(report.get("url", ""))
    title = html.escape(report.get("title", "已保存报告"))
    if not url:
        return title
    return f'<a href="{html.escape(url, quote=True)}" rel="noreferrer">{title}</a>'


def _diff_side(text_diff: list[Mapping[str, str]], side: str) -> str:
    lines: list[str] = []
    for change in text_diff:
        kind = change["kind"]
        text = html.escape(str(change.get("text", "")))
        if side == "previous" and kind == "added":
            lines.append('<span class="diff-line empty">&nbsp;</span>')
        elif side == "current" and kind == "removed":
            lines.append('<span class="diff-line empty">&nbsp;</span>')
        elif side == "previous" and kind == "removed":
            lines.append(f'<span class="diff-line"><del>{text or "&nbsp;"}</del></span>')
        elif side == "current" and kind == "added":
            lines.append(f'<span class="diff-line"><ins>{text or "&nbsp;"}</ins></span>')
        else:
            lines.append(f'<span class="diff-line">{text or "&nbsp;"}</span>')
    return "\n".join(lines) or '<span class="diff-line empty">&nbsp;</span>'


def export_html(comparison: Mapping[str, Any]) -> str:
    """Render a self-contained HTML edition comparison with links to both reports."""
    previous = comparison["previous_report"]
    current = comparison["current_report"]
    output = [
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
        f"<title>{html.escape(previous['title'])} 与 {html.escape(current['title'])} 的版本对照</title>",
        "<style>body{font:16px/1.5 system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#1f2933}"
        "h1,h2{line-height:1.2}.notice{background:#fff7d6;padding:.8rem 1rem;border-left:4px solid #b7791f}"
        ".legend{display:flex;flex-wrap:wrap;gap:.75rem 1.25rem;padding:.75rem 1rem;background:#f5f7f9;border:1px solid #ccd3da}"
        ".legend-item{display:inline-flex;align-items:center;gap:.4rem}.legend-swatch{width:.9rem;height:.9rem;border:1px solid #52606d;border-radius:2px}"
        ".legend-swatch.added{background:#dff5e5}.legend-swatch.removed{background:#ffe1e4}.legend-swatch.unchanged{background:#fff}"
        "table{border-collapse:collapse;width:100%;table-layout:fixed;margin:1rem 0 2rem}th,td{border:1px solid #ccd3da;padding:.75rem;vertical-align:top}"
        "th{background:#eef2f5;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0;font:inherit}"
        ".diff-line{display:block;min-height:1.5em}.diff-line.empty{color:transparent}del{background:#ffe1e4;color:#8b1e2d;text-decoration:line-through}"
        "ins{background:#dff5e5;color:#176b3a;text-decoration:none}"
        ".status{font-size:.85rem;text-transform:uppercase;color:#52606d}.numeric{background:#fff7d6;padding:.65rem;margin:.4rem 0}"
        ".numeric del{color:#8b1e2d}.numeric ins{color:#176b3a}footer{color:#52606d;font-size:.9rem}</style></head><body>",
        "<h1>报告版本对照</h1>",
        f"<p>较早版本：{_link(previous)}<br>较新版本：{_link(current)}</p>",
        '<div class="legend" aria-label="差异颜色图例">'
        '<span class="legend-item"><span class="legend-swatch added" aria-hidden="true"></span>绿色表示新增内容</span>'
        '<span class="legend-item"><span class="legend-swatch removed" aria-hidden="true"></span>红色表示删除内容</span>'
        '<span class="legend-item"><span class="legend-swatch unchanged" aria-hidden="true"></span>白色表示未变化内容</span>'
        "</div>",
        f"<p class=\"notice\">{html.escape(str(comparison.get('numeric_change_notice', '数值差异只表示报告文本变化，不代表业务结论。')))}</p>",
    ]
    for section in comparison.get("sections", []):
        left = section.get("previous")
        right = section.get("current")
        left_title = left.get("title", "") if left else ""
        right_title = right.get("title", "") if right else ""
        section_title = (
            f"{left_title} → {right_title}"
            if left and right and left_title != right_title
            else right_title or left_title or section.get("title", "未命名章节")
        )
        status_names = {"unchanged": "未变化", "edited": "有编辑", "removed": "已删除", "added": "已新增"}
        text_diff = section.get("text_diff") or _diff_lines(
            left.get("text", "") if left else "", right.get("text", "") if right else ""
        )
        output.extend([
            f"<h2>{html.escape(str(section_title))}</h2>",
            f"<p class=\"status\">{html.escape(status_names.get(str(section.get('status', 'edited')), '有编辑'))}</p>",
            f"<table><thead><tr><th>较早版本：{_link(previous)}</th><th>较新版本：{_link(current)}</th></tr></thead><tbody><tr>",
            f"<td><pre>{_diff_side(text_diff, 'previous')}</pre></td>"
            f"<td><pre>{_diff_side(text_diff, 'current')}</pre></td>",
            "</tr></tbody></table>",
        ])
        for change in section.get("numeric_changes", []):
            old_value = "removed" if change.get("previous_value") is None else str(change["previous_value"])
            new_value = "added" if change.get("current_value") is None else str(change["current_value"])
            output.append(
                "<p class=\"numeric\"><strong>数值文本变化：</strong> "
                f"<del>{html.escape(old_value)}</del> → <ins>{html.escape(new_value)}</ins><br>"
                f"较早版本：{html.escape(str(change.get('previous_sentence') or ''))}<br>"
                f"较新版本：{html.escape(str(change.get('current_sentence') or ''))}</p>"
            )
    output.append("<footer>本页由以上两份已保存报告生成。</footer></body></html>")
    return "".join(output)
