"""报告章节结构调整功能。"""

from .core import (
    apply_chapter_operation,
    apply_chapter_operations,
    chapter_outline,
    move_heading,
    move_heading_down,
    move_heading_up,
    parse_outline,
    preview_structure,
    renumber_headings,
    shift_heading,
)

__all__ = [
    "apply_chapter_operation",
    "apply_chapter_operations",
    "chapter_outline",
    "move_heading",
    "move_heading_down",
    "move_heading_up",
    "parse_outline",
    "preview_structure",
    "renumber_headings",
    "shift_heading",
]
