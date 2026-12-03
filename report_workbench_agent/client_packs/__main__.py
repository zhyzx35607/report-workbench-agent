from __future__ import annotations

import argparse
from pathlib import Path

from .core import build_client_packs, infer_column, inspect_csv, write_client_packs


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate project status briefs grouped by client.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "preview"):
        command = commands.add_parser(name, help=f"{name.title()} client status briefs")
        command.add_argument("--csv", type=Path, required=True, help="UTF-8 CSV input")
        command.add_argument("--group-by", required=True, help="Client column name")
        command.add_argument("--project-column", help="Project column name, inferred from common headers when omitted")
        command.add_argument("--status-column", help="Status column name, inferred from common headers when omitted")
        command.add_argument("--note-column", help="Notes column name, inferred from common headers when omitted")
        command.add_argument("--due-column", help="Due-date column name, inferred from common headers when omitted")
        command.add_argument("--introduction", default="", help="Introduction included in each brief")
        command.add_argument("--out", type=Path, required=True, help="Output directory for build or file for preview")
        if name == "preview":
            command.add_argument("--client", required=True, help="Exact client value to preview")
            command.add_argument("--format", choices=("html", "markdown"), default="html")
    return parser


def main() -> None:
    args = _parser().parse_args()
    csv_text = args.csv.read_text(encoding="utf-8-sig")
    columns = inspect_csv(csv_text)["columns"]
    client_column = infer_column(columns, "client", args.group_by)
    project_column = infer_column(columns, "project", args.project_column)
    status_column = infer_column(columns, "status", args.status_column)
    note_column = infer_column(columns, "note", args.note_column)
    due_column = infer_column(columns, "due", args.due_column)
    if project_column is None:
        raise SystemExit("Could not infer project column. Pass --project-column.")
    if status_column is None:
        raise SystemExit("Could not infer status column. Pass --status-column.")

    result = build_client_packs(
        csv_text,
        client_column=client_column,
        project_column=project_column,
        status_column=status_column,
        note_column=note_column,
        due_column=due_column,
        introduction=args.introduction,
        source_name=args.csv.name,
    )
    if args.command == "build":
        archive_path = write_client_packs(result, args.out)
        print(f"Generated {len(result['clients'])} client briefs in {args.out}")
        print(f"ZIP: {archive_path}")
        return

    selected = next((pack for pack in result["clients"] if pack["client"] == args.client), None)
    if selected is None:
        raise SystemExit(f"No client named {args.client!r} was found")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    content = selected["html"] if args.format == "html" else selected["markdown"]
    args.out.write_text(content, encoding="utf-8")
    print(f"Preview: {args.out}")


if __name__ == "__main__":
    main()
