from __future__ import annotations

import argparse
from pathlib import Path

from .core import build_brief


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a weekly business brief from a CSV file.")
    parser.add_argument("csv", type=Path, help="UTF-8 CSV input")
    parser.add_argument("--date", required=True, help="Date column name")
    parser.add_argument("--metric", required=True, help="Numeric metric column name")
    parser.add_argument("--group", required=True, help="Category column name")
    parser.add_argument("--week", required=True, help="Monday start date in YYYY-MM-DD format")
    parser.add_argument("--output", type=Path, default=Path("weekly-brief.html"), help="HTML output path")
    parser.add_argument("--markdown-output", type=Path, help="Markdown output path (defaults beside HTML)")
    args = parser.parse_args()

    brief = build_brief(
        args.csv.read_text(encoding="utf-8-sig"), args.date, args.metric, args.group, args.week,
        source_name=args.csv.name,
    )
    markdown_path = args.markdown_output or args.output.with_suffix(".md")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(brief["html"], encoding="utf-8")
    markdown_path.write_text(brief["markdown"], encoding="utf-8")
    print(f"HTML: {args.output}")
    print(f"Markdown: {markdown_path}")


if __name__ == "__main__":
    main()
