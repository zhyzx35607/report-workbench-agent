"""启动本地报告工作台。"""
from __future__ import annotations

from pathlib import Path

from report_workbench_agent.cli_i18n import ChineseArgumentParser


class _ReportComparisonArgumentParser(ChineseArgumentParser):
    def error(self, message: str) -> None:
        if "compare-report" in self.prog and message.startswith("the following arguments are required:"):
            message = "请提供旧报告和新报告的文件路径。"
        elif "export-report" in self.prog and message.startswith("the following arguments are required:"):
            message = "请提供要导出的 Markdown 报告文件。"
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

    export_parser = subparsers.add_parser(
        "export-report",
        help="将 Markdown 报告导出为独立 HTML 页面",
        description="将 Markdown 报告导出为可在本地浏览器打开的独立 HTML 页面。",
    )
    export_parser.add_argument("report", type=Path, help="报告 Markdown 文件")
    export_parser.add_argument(
        "--format",
        choices=("html", "offline-html"),
        default="html",
        help="输出格式：普通 HTML 或单文件离线 HTML（默认：html）",
    )
    export_parser.add_argument("--output", "-o", type=Path, help="输出文件路径，默认与输入同目录同名")
    export_parser.add_argument(
        "--no-toc",
        action="store_false",
        dest="include_toc",
        default=True,
        help="不在 HTML 页面中包含目录（默认包含）",
    )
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

    if args.command == "export-report":
        if not args.report.is_file():
            parser.error(f"报告文件不存在或不是普通文件：{args.report}")
        output_path = args.output or args.report.with_suffix(
            ".offline.html" if args.format == "offline-html" else ".html"
        )
        if args.report.resolve() == output_path.resolve():
            parser.error("输出文件不能覆盖输入 Markdown 报告。")

        try:
            markdown = args.report.read_text(encoding="utf-8")
            from markdown_it import MarkdownIt
            from report_workbench.app import export_html

            title = args.report.stem
            tokens = MarkdownIt("commonmark").parse(markdown)
            for index, token in enumerate(tokens):
                if token.type == "heading_open" and token.tag == "h1":
                    inline = tokens[index + 1] if index + 1 < len(tokens) else None
                    if inline is not None and inline.type == "inline" and inline.content.strip():
                        title = inline.content.strip()
                    break
            document = export_html(markdown, title, include_toc=args.include_toc)
            if args.format == "offline-html":
                from report_workbench_agent.offline_html import export_offline_html

                document = export_offline_html(document)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(document, encoding="utf-8")
        except (OSError, UnicodeError, ValueError) as exc:
            parser.error(f"无法导出报告：{exc}")
        print(f"已导出 HTML 报告：{output_path}")
        return

    import uvicorn

    uvicorn.run("report_workbench.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
