from __future__ import annotations

import argparse
from pathlib import Path

from report_workbench_agent.cli_i18n import ChineseArgumentParser
from .core import build_client_packs, infer_column, inspect_csv, write_client_packs


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="按客户汇总项目状态并生成简报。")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("build", "preview"):
        command = commands.add_parser(name, help="生成客户简报" if name == "build" else "预览单个客户简报")
        command.add_argument("--csv", type=Path, required=True, help="UTF-8 编码的 CSV 文件")
        command.add_argument("--group-by", required=True, help="客户分类列名称")
        command.add_argument("--project-column", help="项目列名称，省略时尝试根据常见列名识别")
        command.add_argument("--status-column", help="状态列名称，省略时尝试根据常见列名识别")
        command.add_argument("--note-column", help="备注列名称，省略时尝试根据常见列名识别")
        command.add_argument("--due-column", help="到期日列名称，省略时尝试根据常见列名识别")
        command.add_argument("--introduction", default="", help="写入每份简报的介绍")
        command.add_argument("--out", type=Path, required=True, help="生成模式的输出目录，或预览模式的输出文件")
        if name == "preview":
            command.add_argument("--client", required=True, help="要预览的客户名称，须与 CSV 内容完全一致")
            command.add_argument("--format", choices=("html", "markdown"), default="html", help="预览文件格式")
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
        raise SystemExit("无法识别项目列，请传入 --project-column。")
    if status_column is None:
        raise SystemExit("无法识别状态列，请传入 --status-column。")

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
        print(f"已为 {len(result['clients'])} 位客户生成简报：{args.out}")
        print(f"ZIP 文件：{archive_path}")
        return

    selected = next((pack for pack in result["clients"] if pack["client"] == args.client), None)
    if selected is None:
        raise SystemExit(f"找不到客户 {args.client!r}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    content = selected["html"] if args.format == "html" else selected["markdown"]
    args.out.write_text(content, encoding="utf-8")
    print(f"预览文件：{args.out}")


if __name__ == "__main__":
    main()
