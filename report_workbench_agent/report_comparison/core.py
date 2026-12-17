from __future__ import annotations

from pathlib import Path

from report_workbench_agent.version_compare import compare_sections, export_markdown_summary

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


def compare_report_files(previous: Path, current: Path) -> str:
    """Compare two UTF-8 Markdown or text report files."""
    previous = Path(previous)
    current = Path(current)
    previous_text = _read_report(previous)
    current_text = _read_report(current)
    sections = compare_sections(previous_text, current_text)
    summary = export_markdown_summary(
        {"name": previous.name},
        {"name": current.name},
        sections,
    )

    has_body = any(
        section["before_markdown"].strip() or section["after_markdown"].strip()
        for section in sections
    )
    if not has_body:
        return "报告文件没有章节正文内容可供比较。"
    if previous_text == current_text:
        return "两个报告文件内容相同。"
    return summary
