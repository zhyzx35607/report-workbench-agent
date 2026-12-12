"""CSV-backed editable chart blocks for saved reports."""

from .core import (
    aggregate_csv,
    chart_block_html,
    chart_block_markdown,
    inspect_csv,
    render_chart_block_svg,
    validate_chart_block,
)
from .tables import (
    aggregate_report_table,
    ensure_report_table_ids,
    inspect_report_tables,
    refresh_chart_blocks,
    strip_report_table_ids,
)

__all__ = [
    "aggregate_csv",
    "aggregate_report_table",
    "chart_block_html",
    "chart_block_markdown",
    "inspect_csv",
    "inspect_report_tables",
    "ensure_report_table_ids",
    "refresh_chart_blocks",
    "strip_report_table_ids",
    "render_chart_block_svg",
    "validate_chart_block",
]
