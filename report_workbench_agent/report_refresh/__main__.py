from __future__ import annotations

import argparse
import copy
import json
import webbrowser
from pathlib import Path

from .core import build_refresh, export_pdf, inspect_csv, load_template
from .web import archive_refresh, ensure_filter_mappings, load_baseline, run_web


def _print_column_changes(previous_columns: list[str], current_columns: list[str]) -> None:
    previous = set(previous_columns)
    current = set(current_columns)
    print("Column changes")
    print(f"  Added: {', '.join(column for column in current_columns if column not in previous) or 'none'}")
    print(f"  Removed: {', '.join(column for column in previous_columns if column not in current) or 'none'}")


def _print_preview(result: dict) -> None:
    print("KPI comparison")
    for metric in result["kpis"]:
        previous = metric["previous"] if metric["previous"] is not None else "—"
        current = metric["current"] if metric["current"] is not None else "—"
        delta = metric["delta"] if metric["delta"] is not None else "—"
        print(f"  {metric['label']}: {previous} → {current} (change {delta})")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Refresh a saved report template with a new CSV period."
    )
    parser.add_argument("--template", type=Path, help="Saved report template JSON")
    parser.add_argument("--input", type=Path, help="New UTF-8 CSV file")
    parser.add_argument("--prior", type=Path, help="Optional prior CSV override")
    parser.add_argument("--mapping", type=Path, help="JSON file containing a replacement source_mapping")
    parser.add_argument("--export", type=Path, help="Write the refreshed HTML report")
    parser.add_argument("--pdf", type=Path, help="Also write the refreshed PDF report")
    parser.add_argument("--open", action="store_true", help="Open the exported HTML in the default browser")
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm this refresh and replace the saved baseline after export succeeds",
    )
    parser.add_argument("--web", action="store_true", help="Open the browser-based refresh flow")
    parser.add_argument("--host", default="127.0.0.1", help="Web server bind address")
    parser.add_argument("--port", type=int, default=8768, help="Web server port")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser automatically")
    args = parser.parse_args()

    if args.web:
        if not args.template:
            parser.error("--template is required with --web")
        run_web(args.template, args.host, args.port, open_browser=not args.no_browser)
        return

    if not args.template or not args.input or not args.export:
        parser.error("--template, --input, and --export are required")

    try:
        template = load_template(args.template)
        prior_text, prior_name = load_baseline(args.template, template, args.prior)
        ensure_filter_mappings(template)
        current_mapping = copy.deepcopy(template["source_mapping"])
        if args.mapping:
            replacement = json.loads(args.mapping.read_text(encoding="utf-8"))
            if not isinstance(replacement, dict) or "source_mapping" not in replacement:
                raise ValueError("--mapping JSON must contain a source_mapping object")
            overrides = replacement["source_mapping"]
            if not isinstance(overrides, dict):
                raise ValueError("source_mapping must be an object")
            for group in ("dimensions", "metrics"):
                selected = overrides.get(group, {})
                if not isinstance(selected, dict):
                    raise TypeError(f"source_mapping.{group} must be an object")
                current_mapping[group].update(selected)

        current_text = args.input.read_text(encoding="utf-8-sig")
        previous_columns = inspect_csv(prior_text)["columns"]
        current_columns = inspect_csv(current_text)["columns"]
        _print_column_changes(previous_columns, current_columns)
        result = build_refresh(
            template,
            prior_text,
            current_text,
            prior_name=prior_name,
            current_name=args.input.name,
            current_mapping=current_mapping,
        )
        args.export.parent.mkdir(parents=True, exist_ok=True)
        args.export.write_text(result["html"], encoding="utf-8")
        if args.pdf:
            args.pdf.parent.mkdir(parents=True, exist_ok=True)
            export_pdf(result, args.pdf)

        _print_preview(result)
        print(f"HTML: {args.export}")
        if args.pdf:
            print(f"PDF: {args.pdf}")
        if args.open:
            webbrowser.open(args.export.resolve().as_uri())
        if args.confirm:
            archive_refresh(
                args.template,
                template,
                prior_text,
                current_text,
                prior_name=prior_name,
                current_name=args.input.name,
                result=result,
                save_mapping=True,
                current_mapping=current_mapping,
            )
            print("Refresh confirmed. The new data is now the saved baseline.")
        else:
            print("Preview exported. Add --confirm to save this period as the new baseline.")
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(2, f"report-refresh: {exc}\n")


if __name__ == "__main__":
    main()
