"""Chapter-scoped comparisons for saved report versions."""

from __future__ import annotations

from report_workbench_agent.version_compare import compare_sections


def compare_section_versions(
    left_markdown: str,
    right_markdown: str,
    section_title: str,
    occurrence: int = 1,
    changes_only: bool = False,
) -> dict | None:
    """Compare one exact-title chapter from two saved report snapshots.

    ``occurrence`` selects among repeated chapter titles in document order.
    The returned shape matches an item from ``compare_sections`` so the report
    detail view can render it with the existing comparison components.
    """
    if occurrence < 1:
        raise ValueError("章节序号必须大于零")

    matching_occurrence = 0
    for section in compare_sections(left_markdown, right_markdown):
        if section["title"] != section_title:
            continue
        matching_occurrence += 1
        if matching_occurrence == occurrence:
            if changes_only:
                section["changes"] = [
                    change for change in section["changes"]
                    if change["status"] != "unchanged"
                ]
            return section
    return None
