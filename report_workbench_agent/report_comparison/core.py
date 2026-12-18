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


def _section_title(section: dict, title_counts: dict[str, int]) -> str:
    title = str(section.get("title") or "未命名章节")
    occurrence = int(section.get("occurrence") or 1)
    suffix = f"（第 {occurrence} 个同名章节）" if title_counts.get(title, 0) > 1 else ""
    return f"### {_inline_code(title)}{suffix}"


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
    title_counts: dict[str, int] = {}
    for section in sections:
        title = str(section.get("title") or "未命名章节")
        title_counts[title] = title_counts.get(title, 0) + 1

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
            lines.extend(["", _section_title(section, title_counts)])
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
                lines.extend(_code_block(diff, "diff"))
            else:
                lines.append("正文未变化。")

    return "\n".join(lines).rstrip() + "\n"


def compare_report_files(previous: Path, current: Path) -> str:
    """Compare two UTF-8 Markdown or text report files."""
    previous = Path(previous)
    current = Path(current)
    previous_text = _read_report(previous)
    current_text = _read_report(current)
    sections = compare_sections(previous_text, current_text)
    return _render_review(previous, current, sections)
