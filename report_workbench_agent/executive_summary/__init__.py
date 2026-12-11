"""一页式中文执行摘要生成与导出。"""

from .core import extract_sections, generate_summary, render_summary_markdown, summary_html

__all__ = ["extract_sections", "generate_summary", "render_summary_markdown", "summary_html"]
