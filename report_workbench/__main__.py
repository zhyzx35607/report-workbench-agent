"""启动本地报告工作台。"""
from __future__ import annotations

from pathlib import Path

from report_workbench_agent.cli_i18n import ChineseArgumentParser


class _ReportComparisonArgumentParser(ChineseArgumentParser):
    def error(self, message: str) -> None:
        if "compare-report" in self.prog and message.startswith("the following arguments are required:"):
            message = "请提供旧报告和新报告的文件路径。"
        super().error(message)


def _parser() -> tuple[ChineseArgumentParser, ChineseArgumentParser]:
    parser = ChineseArgumentParser(
        prog="report-workbench",
        description="启动本地报告工作台，并在浏览器中编辑、查看和导出报告。",
        epilog=(
            "报告对比：启动后打开一份已完成报告，在详情中选择另一份报告，"
            "按章节查看新增、删除和改写内容，并可导出静态 HTML 对照稿。"
        ),
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认：127.0.0.1）")
    parser.add_argument("--port", type=int, default=8767, help="监听端口（默认：8767）")

    subparsers = parser.add_subparsers(dest="command", parser_class=_ReportComparisonArgumentParser)
    compare_parser = subparsers.add_parser(
        "compare-report",
        help="比较两份 Markdown 报告",
        description="比较旧报告和新报告的内容。",
    )
    compare_parser.add_argument("old_report", type=Path, help="旧报告 Markdown 文件")
    compare_parser.add_argument("new_report", type=Path, help="新报告 Markdown 文件")
    return parser, compare_parser


def main(argv: list[str] | None = None) -> None:
    parser, compare_parser = _parser()
    args = parser.parse_args(argv)

    if args.command == "compare-report":
        for report_path, label in ((args.old_report, "旧报告"), (args.new_report, "新报告")):
            if not report_path.is_file():
                compare_parser.error(f"{label}文件不存在或不是普通文件：{report_path}")

        try:
            from report_workbench_agent.report_comparison import compare_report_files

            result = compare_report_files(args.old_report, args.new_report)
        except (OSError, ValueError) as exc:
            compare_parser.error(f"无法比较报告：{exc}")
        if result is None:
            print("报告比较完成。")
        else:
            print(result)
        return

    import uvicorn

    uvicorn.run("report_workbench.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
