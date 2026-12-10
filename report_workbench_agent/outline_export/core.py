"""Build Markdown and plain-text outlines from report Markdown."""

from __future__ import annotations

from report_workbench_agent.table_of_contents import extract_headings


def extract_outline(markdown: str) -> list[dict[str, str | int]]:
    """Return report headings with their rendered anchor IDs and levels.

    Heading extraction and anchor generation are shared with the report table of
    contents so the links generated here match the IDs used in report previews.
    The document title is omitted when the report has other sections, following
    the existing table-of-contents convention.
    """
    return extract_headings(markdown, max_level=6)


def _outline_lines(markdown: str) -> list[tuple[int, str, str]]:
    headings = extract_outline(markdown)
    if not headings:
        return []
    base_level = min(int(heading["level"]) for heading in headings)
    return [
        (
            max(0, int(heading["level"]) - base_level),
            str(heading["title"]),
            str(heading["anchor"]),
        )
        for heading in headings
    ]


def render_outline_markdown(markdown: str) -> str:
    """Render a linked, nested Markdown outline without report body text."""
    lines = ["# 章节大纲", ""]
    for depth, title, anchor in _outline_lines(markdown):
        safe_title = (
            title.replace("\\", "\\\\")
            .replace("[", "\\[")
            .replace("]", "\\]")
            .replace("<", "\\<")
            .replace(">", "\\>")
        )
        safe_anchor = anchor.replace("%", "%25").replace("(", "%28").replace(")", "%29")
        lines.append(f'{"  " * depth}- [{safe_title}](#{safe_anchor})')
    return "\n".join(lines).rstrip() + "\n"


def render_outline_text(markdown: str) -> str:
    """Render a nested plain-text outline without report body text."""
    lines = ["章节大纲", ""]
    for depth, title, _ in _outline_lines(markdown):
        lines.append(f'{"  " * depth}- {title}')
    return "\n".join(lines).rstrip() + "\n"
