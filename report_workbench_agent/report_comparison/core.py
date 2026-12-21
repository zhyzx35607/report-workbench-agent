from __future__ import annotations

import difflib
import re
from pathlib import Path

from report_workbench_agent.version_compare import compare_sections

SUPPORTED_SUFFIXES = {".md", ".markdown", ".txt"}


def _read_report(path: Path) -> str:
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        suffix = path.suffix or "（无扩展名）"
        raise ValueError(
            f"不支持的报告文件格式：{suffix}。仅支持 .md、.markdown、.txt。"
        )
    if not path.is_file():
        raise ValueError(f"报告文件不存在或不是普通文件：{path}")
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"报告文件无法按 UTF-8 解码：{path}") from exc
    except OSError as exc:
        raise ValueError(f"无法读取报告文件：{path}（{exc.strerror or exc}）") from exc


def _inline_code(value: str) -> str:
    backtick_runs = [len(match.group(0)) for match in re.finditer(r"`+", value)]
    delimiter = "`" * (max(backtick_runs, default=0) + 1)
    content = f" {value} " if value.startswith((" ", "`")) or value.endswith((" ", "`")) else value
    return f"{delimiter}{content}{delimiter}"


def _code_block(value: str, language: str = "text") -> list[str]:
    longest_fence = max(
        (len(match.group(0)) for match in re.finditer(r"`+", value)),
        default=0,
    )
    fence = "`" * max(3, longest_fence + 1)
    return [f"{fence}{language}", *value.splitlines(), fence]


def _section_title(section: dict) -> str:
    title = str(section.get("title") or "未命名章节")
    path = section.get("path") or []
    occurrence = int(path[-1].get("occurrence") or 1) if path else int(section.get("occurrence") or 1)
    suffix = f"（第 {occurrence} 个同级章节）" if occurrence > 1 else ""
    return f"### {_inline_code(title)}{suffix}"


def _section_path(section: dict) -> str:
    items = section.get("path") or [{"title": section.get("title") or "未命名章节", "occurrence": 1}]
    labels = []
    for item in items:
        title = str(item.get("title") or "未命名章节")
        occurrence = int(item.get("occurrence") or 1)
        suffix = f"（第 {occurrence} 个同级章节）" if occurrence > 1 else ""
        labels.append(f"{_inline_code(title)}{suffix}")
    return " / ".join(labels)


def _line_range(label: str, start: int | None, end: int | None) -> str | None:
    if start is None or end is None or end < start:
        return None
    span = f"第 {start} 行" if start == end else f"第 {start}–{end} 行"
    return f"{label}{span}"


def _section_location(section: dict) -> str:
    locations = [
        _line_range("旧稿", section.get("before_line_start"), section.get("before_line_end")),
        _line_range("新稿", section.get("after_line_start"), section.get("after_line_end")),
    ]
    return "；".join(location for location in locations if location) or "未提供行号"


def _change_location(change: dict) -> str:
    locations = [
        _line_range("旧稿", change.get("before_line_start"), change.get("before_line_end")),
        _line_range("新稿", change.get("after_line_start"), change.get("after_line_end")),
    ]
    label = "段落原文位置" if change.get("type") == "text" else "内容原文位置"
    return f"{label}：" + "；".join(location for location in locations if location)


def _render_review(previous: Path, current: Path, sections: list[dict]) -> str:
    labels = (
        ("新增章节", "added"),
        ("删除章节", "removed"),
        ("修改章节", "modified"),
        ("未变化章节", "unchanged"),
    )
    counts = {
        status: sum(section.get("status") == status for section in sections)
        for _, status in labels
    }
    lines = [
        "# 报告修订审阅稿",
        "",
        f"- 旧稿：{_inline_code(previous.name)}",
        f"- 新稿：{_inline_code(current.name)}",
        "",
        "## 变化统计",
    ]
    lines.extend(f"- {label}：{counts[status]}" for label, status in labels)
    if not counts["added"] and not counts["removed"] and not counts["modified"]:
        lines.extend(["", "两份报告的章节及正文内容相同，未发现变化。"])

    for label, status in labels:
        group = [section for section in sections if section.get("status") == status]
        lines.extend(["", f"## {label}（{len(group)}）"])
        if not group:
            lines.append("- 无。")
            continue
        for section in group:
            lines.extend(["", _section_title(section)])
            lines.append(f"章节位置：{_section_path(section)}")
            if status == "unchanged":
                lines.append("正文未变化。")
                lines.append(f"章节原文位置：{_section_location(section)}")
                continue
            lines.append(f"章节原文位置：{_section_location(section)}")
            for change in section.get("changes") or []:
                if change.get("status") != "unchanged":
                    lines.append(_change_location(change))
            if status == "added":
                body = str(section.get("after_markdown") or "")
                lines.extend(_code_block(body) if body.strip() else ["（空章节，无正文）"])
            elif status == "removed":
                body = str(section.get("before_markdown") or "")
                lines.extend(_code_block(body) if body.strip() else ["（空章节，无正文）"])
            elif status == "modified":
                before = str(section.get("before_markdown") or "")
                after = str(section.get("after_markdown") or "")
                diff = "\n".join(
                    difflib.unified_diff(
                        before.splitlines(),
                        after.splitlines(),
                        fromfile="旧稿",
                        tofile="新稿",
                        lineterm="",
                    )
                )
                lines.extend(["", "#### 修改前正文"])
                lines.extend(_code_block(before) if before.strip() else ["（空章节，无正文）"])
                lines.extend(["", "#### 修改后正文"])
                lines.extend(_code_block(after) if after.strip() else ["（空章节，无正文）"])
                lines.extend(["", "#### 逐行差异"])
                lines.extend(_code_block(diff, "diff") if diff else ["（正文无可显示的逐行差异）"])

    return "\n".join(lines).rstrip() + "\n"


def compare_report_files(previous: Path, current: Path) -> str:
    """Compare two UTF-8 Markdown or text report files."""
    previous = Path(previous)
    current = Path(current)
    previous_text = _read_report(previous)
    current_text = _read_report(current)
    sections = compare_sections(previous_text, current_text, match_by_path=True)
    return _render_review(previous, current, sections)
