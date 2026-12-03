from __future__ import annotations

import argparse
from pathlib import Path

from . import build_variance_brief


def main() -> None:
    parser = argparse.ArgumentParser(description="Explain a KPI change between two period CSV files.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    compare = subparsers.add_parser("compare", help="compare baseline and current CSV files")
    compare.add_argument("baseline", type=Path, help="baseline-period CSV")
    compare.add_argument("current", type=Path, help="current-period CSV")
    compare.add_argument("--metric", required=True, help="numeric KPI column")
    compare.add_argument("--group-by", required=True, help="segment column")
    compare.add_argument("--aggregation", choices=("sum", "average", "count"), default="sum")
    compare.add_argument("--out", type=Path, required=True, help="output directory")
    args = parser.parse_args()
    try:
        brief = build_variance_brief(
            args.baseline.read_text(encoding="utf-8-sig"),
            args.current.read_text(encoding="utf-8-sig"),
            {
                "baseline": {"metric": args.metric, "group": args.group_by},
                "current": {"metric": args.metric, "group": args.group_by},
            },
            args.aggregation,
            baseline_name=args.baseline.name,
            current_name=args.current.name,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    args.out.mkdir(parents=True, exist_ok=True)
    html_path = args.out / "brief.html"
    markdown_path = args.out / "brief.md"
    csv_path = args.out / "contributions.csv"
    html_path.write_text(brief["html"], encoding="utf-8")
    markdown_path.write_text(brief["markdown"], encoding="utf-8")
    csv_path.write_text(brief["csv"], encoding="utf-8")
    print(f"Change: {brief['change']} ({brief['change_percent'] + '%' if brief['change_percent'] is not None else 'n/a'})")
    print(f"Contributions: {brief['contribution_total']} (reconciles to change)")
    print(f"HTML: {html_path}")
    print(f"Markdown: {markdown_path}")
    print(f"CSV: {csv_path}")


if __name__ == "__main__":
    main()
