"""启动本地报告工作台。"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

from report_workbench_agent.cli_i18n import ChineseArgumentParser


class _ReportComparisonArgumentParser(ChineseArgumentParser):
    def error(self, message: str) -> None:
        if message.startswith("unrecognized arguments:"):
            message = f"无法识别的参数：{message.partition(':')[2].strip()}"
        elif "compare-csv" in self.prog and message.startswith("the following arguments are required:"):
            message = "请提供上期 CSV、本期 CSV、两侧的键列和数值列，以及 --output 输出路径。"
        elif "compare-csv" in self.prog and message.startswith("argument ") and "expected one argument" in message:
            option = message.split(":", 1)[0].removeprefix("argument ")
            option_labels = {
                "--previous-key-column": "上期键列",
                "--previous-value-column": "上期数值列",
                "--current-key-column": "本期键列",
                "--current-value-column": "本期数值列",
                "--output": "Markdown 输出路径",
                "-o": "Markdown 输出路径",
            }
            message = f"选项 {option} 需要提供{option_labels.get(option, '参数值')}。"
        elif "compare-report" in self.prog and message.startswith("the following arguments are required:"):
            message = "请提供旧报告和新报告的文件路径。"
        elif "compare-report" in self.prog and message.startswith("argument ") and "expected one argument" in message:
            option = message.split(":", 1)[0].removeprefix("argument ")
            if option == "--output/-o":
                option = "--output"
            message = f"选项 {option} 需要提供输出路径。"
        elif "export-report" in self.prog and message.startswith("the following arguments are required:"):
            message = "请提供要导出的 Markdown 报告文件。"
        elif self.prog.endswith("template create") and message.startswith(
            "the following arguments are required:"
        ):
            message = "请提供模板名称；用法：report-workbench template create 名称 --source 报告.md。"
        elif self.prog.endswith("template apply") and message.startswith(
            "the following arguments are required:"
        ):
            message = "请提供模板名称；可先运行 report-workbench template list 查看可用模板。"
        elif self.prog.endswith("report-section-word-count") and message.startswith(
            "the following arguments are required:"
        ):
            message = "请提供要统计的 Markdown 报告文件。"
        elif self.prog.endswith("report-sections") and message.startswith(
            "the following arguments are required:"
        ):
            message = "请提供要查看章节的 Markdown 报告文件。"
        elif self.prog.endswith("export-sections") and message.startswith(
            "the following arguments are required:"
        ):
            message = "请提供要导出的 Markdown 报告文件、至少一个 --section 章节和 --output 输出路径。"
        elif self.prog.endswith("export-action-items") and message.startswith(
            "the following arguments are required:"
        ):
            message = "请提供要提取待办的 Markdown 报告文件。"
        elif self.prog.endswith("export-action-items") and message.startswith(
            "argument "
        ) and "expected one argument" in message:
            message = "选项 --output/-o 需要提供清单输出路径。"
        elif self.prog.endswith(("report-sections", "export-sections")) and message.startswith(
            "unrecognized arguments:"
        ):
            message = f"无法识别的参数：{message.partition(':')[2].strip()}"
        elif self.prog.endswith(("report-sections", "export-sections")) and message in {
            "argument --section: expected one argument",
            "argument --output: expected one argument",
            "argument --format: expected one argument",
        }:
            option = message.split(":", 1)[0].removeprefix("argument ")
            value = {"--section": "章节编号", "--output": "输出路径", "--format": "导出格式"}[option]
            message = f"选项 {option} 需要提供{value}。"
        elif self.prog.endswith("export-sections") and message.startswith(
            "argument --format: invalid choice:"
        ):
            message = "导出格式无效，请选择 markdown 或 offline-html。"
        elif self.prog.endswith("report-tables") and message.startswith(
            "the following arguments are required:"
        ):
            message = "请提供要查看表格的 Markdown 报告文件。"
        elif self.prog.endswith("export-table-csv") and message.startswith(
            "the following arguments are required:"
        ):
            if "报告" in message:
                message = "请提供要导出表格的 Markdown 报告文件。"
            elif "--output" in message:
                message = "请提供 CSV 输出路径；导出全部表格时请使用 --output-dir。"
        elif self.prog.endswith("export-table-csv") and "one of the arguments --table --all is required" in message:
            message = "请选择要导出的表格序号（--table）或导出全部表格（--all）。"
        elif self.prog.endswith("export-table-csv") and "invalid int value" in message:
            message = "表格序号必须是正整数。"
        elif self.prog.endswith("export-table-csv") and message.startswith("argument ") and "expected one argument" in message:
            option = message.split(":", 1)[0].removeprefix("argument ")
            value = {
                "--table": "表格序号",
                "--output": "CSV 输出路径",
                "--output-dir": "CSV 输出目录",
            }.get(option, "参数值")
            message = f"选项 {option} 需要提供{value}。"
        elif self.prog.endswith("export-table-csv") and "not allowed with argument" in message:
            message = "参数 --table 与 --all 不能同时使用，请选择导出单张表格或全部表格。"
        elif self.prog.endswith("bundle-reports") and message.startswith(
            "the following arguments are required:"
        ):
            message = "请至少提供两份输入报告，并通过 --output 指定汇编输出路径。"
        if self.prog.endswith(("report-tables", "export-table-csv", "export-action-items")):
            self.print_usage(sys.stderr)
            self.exit(2, f"{self.prog}：错误：{message}\n")
        super().error(message)


def _parser() -> tuple[
    ChineseArgumentParser,
    ChineseArgumentParser,
    ChineseArgumentParser,
    ChineseArgumentParser,
    ChineseArgumentParser,
    ChineseArgumentParser,
    ChineseArgumentParser,
    ChineseArgumentParser,
    ChineseArgumentParser,
]:
    parser = _ReportComparisonArgumentParser(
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
        description="比较旧稿和新稿的章节与正文，展示新增、删除、修改内容及原文行号，并可导出 Markdown 审阅稿。",
    )
    compare_parser.add_argument(
        "old_report", type=Path, metavar="旧稿", help="旧报告 Markdown 文件"
    )
    compare_parser.add_argument(
        "new_report", type=Path, metavar="新稿", help="新报告 Markdown 文件"
    )
    compare_parser.add_argument(
        "--output",
        "-o",
        type=Path,
        metavar="输出.md",
        help="导出 Markdown 审阅稿；默认只显示在终端",
    )

    compare_csv_parser = subparsers.add_parser(
        "compare-csv",
        help="比较上期与本期 CSV 并生成 Markdown 报告",
        description="按两侧指定的键列匹配记录，比较数值列并生成 Markdown 对比报告。",
    )
    compare_csv_parser.add_argument("previous_csv", type=Path, metavar="上期.csv", help="上期 CSV 文件")
    compare_csv_parser.add_argument("current_csv", type=Path, metavar="本期.csv", help="本期 CSV 文件")
    compare_csv_parser.add_argument(
        "--previous-key-column", required=True, metavar="列名", help="上期 CSV 中用于匹配记录的键列"
    )
    compare_csv_parser.add_argument(
        "--previous-value-column", required=True, metavar="列名", help="上期 CSV 中要比较的数值列"
    )
    compare_csv_parser.add_argument(
        "--current-key-column", required=True, metavar="列名", help="本期 CSV 中用于匹配记录的键列"
    )
    compare_csv_parser.add_argument(
        "--current-value-column", required=True, metavar="列名", help="本期 CSV 中要比较的数值列"
    )
    compare_csv_parser.add_argument(
        "--output", "-o", required=True, type=Path, metavar="输出.md", help="Markdown 对比报告输出路径"
    )

    word_count_parser = subparsers.add_parser(
        "report-section-word-count",
        help="统计 Markdown 报告各章节和全文字数",
        description="按 Markdown 标题统计报告各章节及全文正文的字数。",
    )
    word_count_parser.add_argument("report", type=Path, help="要统计的报告 Markdown 文件")

    report_sections_parser = subparsers.add_parser(
        "report-sections",
        help="列出 Markdown 报告章节",
        description="按文档顺序列出 Markdown 报告中的章节编号和标题。",
    )
    report_sections_parser.add_argument("report", type=Path, metavar="报告.md", help="报告 Markdown 文件")

    export_sections_parser = subparsers.add_parser(
        "export-sections",
        help="将所选报告章节导出为精简 Markdown 或离线 HTML",
        description=(
            "按章节编号提取内容，选择父章节时包含其子章节，按原文顺序去重，"
            "并重新生成节选目录。支持精简 Markdown 和带正文搜索的单文件离线 HTML。"
            "内容节选不会自动识别或删除所选章节内部的敏感信息，请在分享前检查。"
        ),
    )
    export_sections_parser.add_argument("report", type=Path, metavar="报告.md", help="报告 Markdown 文件")
    export_sections_parser.add_argument(
        "--section", action="append", required=True, metavar="编号", help="要导出的章节编号（可重复指定）"
    )
    export_sections_parser.add_argument(
        "--output", required=True, type=Path, metavar="输出文件", help="导出文件路径"
    )
    export_sections_parser.add_argument(
        "--format",
        choices=("markdown", "offline-html"),
        default="markdown",
        help="输出格式（默认：markdown）；offline-html 可离线阅读和搜索，远程图片不会打包",
    )
    export_sections_parser.add_argument(
        "--no-toc",
        action="store_false",
        dest="include_toc",
        default=True,
        help="省略导出文件中的章节目录（默认按节选内容重新生成）",
    )

    action_items_parser = subparsers.add_parser(
        "export-action-items",
        help="从 Markdown 报告提取待办并导出可勾选清单",
        description=(
            "提取带任务语气、负责人或截止日期的待办，保留章节和原文行号；"
            "默认在终端显示 Markdown 可勾选清单。"
        ),
    )
    action_items_parser.add_argument("report", type=Path, metavar="报告.md", help="来源 Markdown 报告文件")
    action_items_parser.add_argument(
        "--output", "-o", type=Path, metavar="待办.md", help="可勾选清单输出路径；默认只显示在终端"
    )

    export_parser = subparsers.add_parser(
        "export-report",
        help="将 Markdown 报告导出为可本地阅读的 HTML 页面",
        description=(
            "将 Markdown 报告导出为 HTML 页面；offline-html 为可双击阅读、支持正文搜索的单文件，"
            "不依赖外部字体、脚本或样式，远程图片不会打包。"
        ),
    )
    export_parser.add_argument("report", type=Path, help="报告 Markdown 文件")
    export_parser.add_argument(
        "--format",
        choices=("html", "offline-html"),
        default="html",
        help="输出格式：普通 HTML 或内置正文搜索的单文件离线 HTML（默认：html）",
    )
    export_parser.add_argument("--output", "-o", type=Path, help="输出文件路径，默认与输入同目录同名")
    export_parser.add_argument(
        "--no-toc",
        action="store_false",
        dest="include_toc",
        default=True,
        help="不在 HTML 页面中包含目录（默认包含；不影响离线正文搜索）",
    )

    report_tables_parser = subparsers.add_parser(
        "report-tables",
        help="按顺序列出 Markdown 报告中的表格",
        description="按文档顺序列出报告中的表格、章节、表头和数据行数。",
    )
    report_tables_parser.add_argument("report", type=Path, metavar="报告.md", help="报告 Markdown 文件")

    export_table_csv_parser = subparsers.add_parser(
        "export-table-csv",
        help="将 Markdown 报告表格导出为 CSV",
        description=(
            "导出指定表格或报告中的全部表格，CSV 使用 UTF-8 BOM 编码。"
            "公式样式文本和含前导制表符、回车或换行符的文本会前加单引号，"
            "数字文本保留原始写法。"
        ),
    )
    export_table_csv_parser.add_argument("report", type=Path, metavar="报告.md", help="报告 Markdown 文件")
    export_selection = export_table_csv_parser.add_mutually_exclusive_group(required=True)
    export_selection.add_argument("--table", type=int, metavar="N", help="导出按文档顺序编号的第 N 张表")
    export_selection.add_argument("--all", action="store_true", help="导出报告中的全部表格")
    export_table_csv_parser.add_argument("--output", type=Path, metavar="FILE", help="单张表格的 CSV 输出文件")
    export_table_csv_parser.add_argument("--output-dir", type=Path, metavar="DIR", help="全部表格的 CSV 输出目录")

    bundle_reports_parser = subparsers.add_parser(
        "bundle-reports",
        help="按顺序汇编多份 Markdown 报告",
        description="按指定顺序将两份或多份 Markdown 报告汇编为一个文件。",
    )
    bundle_reports_parser.add_argument(
        "reports", nargs="+", type=Path, metavar="输入.md", help="要汇编的 Markdown 报告（至少两份）"
    )
    bundle_reports_parser.add_argument(
        "--output", required=True, type=Path, metavar="汇编.md", help="汇编输出文件路径（必填）"
    )

    template_parser = subparsers.add_parser(
        "template",
        help="创建、列出和应用本地报告模板",
        description="管理可复用的本地报告模板。",
    )
    template_subparsers = template_parser.add_subparsers(
        dest="template_command", parser_class=_ReportComparisonArgumentParser
    )

    create_template_parser = template_subparsers.add_parser(
        "create",
        help="从 Markdown 报告创建本地模板",
        description="从 Markdown 报告或指定章节创建本地模板。",
    )
    create_template_parser.add_argument("name", help="模板名称")
    source_or_sections = create_template_parser.add_mutually_exclusive_group()
    source_or_sections.add_argument("--source", type=Path, help="源 Markdown 报告文件")
    source_or_sections.add_argument(
        "--section", action="append", dest="sections", help="要包含的章节（可重复指定）"
    )
    create_template_parser.add_argument("--instructions", help="模板使用说明")
    create_template_parser.add_argument("--directory", type=Path, help="本地模板存储目录")

    list_template_parser = template_subparsers.add_parser(
        "list", help="列出本地报告模板", description="列出本地保存的报告模板。"
    )
    list_template_parser.add_argument("--directory", type=Path, help="本地模板存储目录")

    apply_template_parser = template_subparsers.add_parser(
        "apply", help="应用本地报告模板", description="将本地模板渲染为 Markdown 报告。"
    )
    apply_template_parser.add_argument("name", help="模板名称")
    apply_template_parser.add_argument("--output", "-o", type=Path, help="输出 Markdown 文件；默认输出到终端")
    apply_template_parser.add_argument("--directory", type=Path, help="本地模板存储目录")
    return (
        parser,
        compare_parser,
        compare_csv_parser,
        report_tables_parser,
        export_table_csv_parser,
        bundle_reports_parser,
        report_sections_parser,
        export_sections_parser,
        action_items_parser,
    )


def main(argv: list[str] | None = None) -> None:
    (
        parser,
        compare_parser,
        compare_csv_parser,
        report_tables_parser,
        export_table_csv_parser,
        bundle_reports_parser,
        report_sections_parser,
        export_sections_parser,
        action_items_parser,
    ) = _parser()
    args = parser.parse_args(argv)

    if args.command == "compare-csv":
        for csv_path, label in ((args.previous_csv, "上期 CSV"), (args.current_csv, "本期 CSV")):
            if not csv_path.is_file():
                compare_csv_parser.error(f"{label}文件不存在或不是普通文件：{csv_path}")
        try:
            input_paths = {args.previous_csv.resolve(), args.current_csv.resolve()}
            output_path = args.output.resolve()
        except (OSError, RuntimeError):
            compare_csv_parser.error("无法确认输入文件与输出路径，请检查路径及符号链接。")
        if output_path in input_paths:
            compare_csv_parser.error("Markdown 输出文件不能覆盖上期或本期 CSV 文件。")

        try:
            from report_workbench_agent.period_comparison import compare_periods, render_markdown

            result = compare_periods(
                args.previous_csv.read_text(encoding="utf-8-sig"),
                args.current_csv.read_text(encoding="utf-8-sig"),
                previous_key_column=args.previous_key_column,
                previous_value_column=args.previous_value_column,
                current_key_column=args.current_key_column,
                current_value_column=args.current_value_column,
                previous_filename=args.previous_csv.name,
                current_filename=args.current_csv.name,
            )
            markdown = render_markdown(result)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            temporary_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    newline="",
                    prefix=f".{args.output.name}.",
                    suffix=".tmp",
                    dir=args.output.parent,
                    delete=False,
                ) as temporary_file:
                    temporary_path = Path(temporary_file.name)
                    temporary_file.write(markdown)
                    temporary_file.flush()
                    os.fsync(temporary_file.fileno())
                os.replace(temporary_path, args.output)
                temporary_path = None
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
        except UnicodeError:
            compare_csv_parser.error("无法读取 CSV：请确认文件使用 UTF-8 或 UTF-8-SIG 编码。")
        except ValueError:
            compare_csv_parser.error("CSV 数据无效，请检查表头、所选列、键值唯一性和数值格式。")
        except OSError:
            compare_csv_parser.error("无法读取 CSV 或写入 Markdown 报告，请检查文件权限和输出路径。")

        print(f"已生成两期 CSV 对比报告：{args.output}")
        return

    if args.command == "bundle-reports":
        if len(args.reports) < 2:
            bundle_reports_parser.error("至少需要提供两份输入报告。")

        try:
            from report_workbench_agent.report_source_bundle.core import bundle_reports

            bundle_reports(args.reports, args.output)
        except (OSError, UnicodeError, ValueError) as exc:
            bundle_reports_parser.error(f"无法汇编报告：{exc}")
        print(f"已汇编报告：{args.output}")
        return

    if args.command == "compare-report":
        for report_path, label in ((args.old_report, "旧报告"), (args.new_report, "新报告")):
            if not report_path.is_file():
                compare_parser.error(f"{label}文件不存在或不是普通文件：{report_path}")
        if args.output is not None:
            try:
                resolved_inputs = {args.old_report.resolve(), args.new_report.resolve()}
                overwrites_input = args.output.resolve() in resolved_inputs
                if not overwrites_input and args.output.exists():
                    overwrites_input = any(
                        os.path.samefile(args.output, report_path)
                        for report_path in (args.old_report, args.new_report)
                    )
            except (OSError, RuntimeError) as exc:
                compare_parser.error(f"无法检查输出路径：{exc}")
            if overwrites_input:
                compare_parser.error("Markdown 审阅稿不能覆盖旧报告或新报告。")

        try:
            from report_workbench_agent.report_comparison import compare_report_files

            result = compare_report_files(args.old_report, args.new_report)
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(result, encoding="utf-8")
        except (OSError, ValueError) as exc:
            compare_parser.error(f"无法比较或导出报告：{exc}")
        if result is None:
            print("报告比较完成。")
        else:
            print(result, end="" if result.endswith("\n") else "\n")
        if args.output is not None:
            print(f"已导出 Markdown 审阅稿：{args.output}", file=sys.stderr)
        return

    if args.command == "report-section-word-count":
        if not args.report.is_file():
            parser.error(f"报告文件不存在或不是普通文件：{args.report}")

        try:
            from report_workbench.report_word_count import count_report_word_sections

            markdown = args.report.read_text(encoding="utf-8")
            sections, total = count_report_word_sections(markdown)
        except (OSError, UnicodeError, ValueError) as exc:
            parser.error(f"无法统计报告字数：{exc}")

        print(f"报告：{args.report}")
        print("章节字数（子章节单独统计，不重复计入父章节）：")
        if sections:
            for section in sections:
                label = f"{section.title}：{section.words} 字"
                if section.words == 0:
                    label += "（空章节，暂无可统计正文）"
                print(f"- {label}")
        else:
            print("- 未发现章节正文。")
        print(f"全文字数：{total} 字")
        if total == 0:
            print("提示：报告正文为空，暂无可统计内容。")
        return

    if args.command == "report-sections":
        if not args.report.is_file():
            report_sections_parser.error(f"报告文件不存在或不是普通文件：{args.report}")

        try:
            markdown = args.report.read_text(encoding="utf-8-sig")
            if not markdown.strip():
                report_sections_parser.error("报告内容为空，请填写 Markdown 报告后再查看章节。")
            from report_workbench_agent.section_extract.core import list_report_sections

            sections = list_report_sections(markdown)
        except (OSError, UnicodeError, ValueError) as exc:
            report_sections_parser.error(f"无法读取或解析报告章节：{exc}")

        print(f"报告：{args.report}")
        if not sections:
            print("报告中没有可识别的 Markdown 章节。")
            return
        print(f"共找到 {len(sections)} 个章节：")
        for section in sections:
            if isinstance(section, dict):
                number, title = section["number"], section["title"]
            else:
                number, title = section.number, section.title
            print(f"- {number}. {title}")
        return

    if args.command == "export-sections":
        if not args.report.is_file():
            export_sections_parser.error(f"报告文件不存在或不是普通文件：{args.report}")

        try:
            if args.report.resolve() == args.output.resolve() or (
                args.output.exists() and os.path.samefile(args.output, args.report)
            ):
                export_sections_parser.error("导出文件不能覆盖输入 Markdown 报告。")
            markdown = args.report.read_text(encoding="utf-8-sig")
            if not markdown.strip():
                export_sections_parser.error("报告内容为空，请填写 Markdown 报告后再导出章节。")
            from report_workbench_agent.section_extract import export_selected_sections

            document, selected_sections = export_selected_sections(
                markdown,
                args.section,
                include_toc=args.include_toc and args.format == "markdown",
            )
            if args.format == "offline-html":
                from markdown_it import MarkdownIt
                from report_workbench.app import export_html
                from report_workbench_agent.offline_html import export_offline_html

                title = args.report.stem
                tokens = MarkdownIt("commonmark").parse(document)
                for index, token in enumerate(tokens[:-1]):
                    if token.type == "heading_open" and token.tag == "h1":
                        inline = tokens[index + 1]
                        if inline.type == "inline" and inline.content.strip():
                            title = inline.content.strip()
                        break
                document = export_offline_html(
                    export_html(
                        document, title, include_toc=args.include_toc, toc_max_level=6
                    )
                )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(document, encoding="utf-8")
        except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
            export_sections_parser.error(f"无法导出所选章节：{exc}")

        print("已导出所选章节：")
        for section in selected_sections:
            if isinstance(section, dict):
                number, title = section["number"], section["title"]
            else:
                number, title = section.number, section.title
            print(f"- {number}. {title}")
        print(f"导出路径：{args.output}")
        print("提示：内容节选不会自动识别或删除所选章节内部的敏感信息，请在分享前检查。")
        return

    if args.command == "export-action-items":
        try:
            if not args.report.is_file():
                action_items_parser.error(f"报告文件不存在或不是普通文件：{args.report}")
            if args.output is not None:
                if args.report.resolve() == args.output.resolve() or (
                    args.output.exists() and args.report.samefile(args.output)
                ):
                    action_items_parser.error("清单输出文件不能覆盖输入 Markdown 报告。")
            markdown = args.report.read_text(encoding="utf-8-sig")
            from report_workbench_agent.action_items import (
                extract_action_items,
                render_action_items_markdown,
            )

            items = extract_action_items(markdown)
            checklist = render_action_items_markdown(items, source=args.report.name)
            if args.output is not None:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(checklist, encoding="utf-8")
        except UnicodeError:
            action_items_parser.error("无法读取报告：请确认文件使用 UTF-8 或 UTF-8-SIG 编码。")
        except (OSError, ValueError, RuntimeError) as exc:
            action_items_parser.error(f"无法提取或导出报告待办：{exc}")

        if args.output is None:
            print(checklist, end="" if checklist.endswith("\n") else "\n")
        else:
            print(f"已识别 {len(items)} 项待办并导出 Markdown 清单：{args.output}")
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
            if not markdown.strip():
                parser.error("报告内容为空，请填写 Markdown 报告后再导出。")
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

    if args.command == "report-tables":
        if not args.report.is_file():
            report_tables_parser.error(f"报告文件不存在或不是普通文件：{args.report}")

        try:
            markdown = args.report.read_text(encoding="utf-8-sig")
            from report_workbench_agent.table_workbook import list_tables

            tables = list_tables(markdown)
        except (OSError, UnicodeError, ValueError) as exc:
            report_tables_parser.error(f"无法读取或解析报告表格：{exc}")

        if not tables:
            print("报告中没有可导出的 Markdown 表格。")
            return

        print(f"报告：{args.report}")
        print(f"共找到 {len(tables)} 张表格（按文档顺序编号）：")
        for number, table in enumerate(tables, 1):
            caption = table.get("caption") or "未命名表格"
            section = table.get("section") or "未分章"
            headers = table.get("headers") or []
            rows = table.get("rows") or []
            print(f"{number}. 第 {number} 张表：{caption}")
            print(f"   章节：{section}")
            print(f"   表头：{' | '.join(headers) if headers else '无'}")
            print(f"   数据行：{len(rows)}")
        return

    if args.command == "export-table-csv":
        if not args.report.is_file():
            export_table_csv_parser.error(f"报告文件不存在或不是普通文件：{args.report}")

        if args.table is not None:
            if args.output is None:
                export_table_csv_parser.error("导出单张表格时必须提供 --output FILE。")
            if args.output_dir is not None:
                export_table_csv_parser.error("导出单张表格时请使用 --output FILE。")
        else:
            if args.output_dir is None:
                export_table_csv_parser.error("导出全部表格时必须提供 --output-dir DIR。")
            if args.output is not None:
                export_table_csv_parser.error("导出全部表格时请使用 --output-dir DIR。")

        try:
            markdown = args.report.read_text(encoding="utf-8-sig")
            from report_workbench_agent.table_workbook import (
                export_all_tables_csv,
                export_table_csv,
                list_tables,
            )

            tables = list_tables(markdown)
            if not tables:
                export_table_csv_parser.error("报告中没有可导出的 Markdown 表格。")
            if args.table is not None:
                if args.table < 1 or args.table > len(tables):
                    export_table_csv_parser.error(
                        f"表格序号无效：{args.table}；该报告共找到 {len(tables)} 张表格，"
                        f"请使用 1 到 {len(tables)} 之间的序号。"
                    )
                output_paths = [args.output]
            else:
                output_paths = [args.output_dir] + [
                    args.output_dir / f"表格-{number:02d}.csv"
                    for number in range(1, len(tables) + 1)
                ]
            source_path = args.report.resolve()
            if any(
                output_path.resolve() == source_path
                or (output_path.exists() and os.path.samefile(output_path, args.report))
                for output_path in output_paths
            ):
                export_table_csv_parser.error("CSV 输出路径不能覆盖输入 Markdown 报告。")
            if args.table is not None:
                export_table_csv(markdown, args.table, args.output)
                print(f"已导出第 {args.table} 张表为 CSV：{args.output}")
            else:
                export_all_tables_csv(markdown, args.output_dir)
                print(f"已导出 {len(tables)} 张表为 CSV：{args.output_dir}")
        except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
            export_table_csv_parser.error(f"无法导出报告表格 CSV：{exc}")
        return

    if args.command == "template":
        if args.template_command is None:
            parser.error("请指定 template 子命令：create、list 或 apply。")

        try:
            from report_workbench_agent.report_templates.local import (
                create_local_template,
                list_local_templates,
                render_local_template,
            )

            if args.template_command == "create":
                if args.source is None and not args.sections:
                    parser.error(
                        "请提供 --source 报告.md 或至少一个 --section 章节；"
                        "可用 --instructions 添加模板使用说明。"
                    )
                source_markdown = None
                if args.source is not None:
                    if not args.source.is_file():
                        parser.error(f"源 Markdown 报告不存在或不是普通文件：{args.source}")
                    try:
                        source_markdown = args.source.read_text(encoding="utf-8")
                    except (OSError, UnicodeError):
                        parser.error(f"无法读取源 Markdown 报告：{args.source}")
                created = create_local_template(
                    args.name,
                    source_markdown=source_markdown,
                    section_titles=args.sections,
                    instructions=args.instructions,
                    directory=args.directory,
                )
                created_name = created.get("name", args.name) if isinstance(created, dict) else args.name
                print(f"已创建本地模板：{created_name}")
                return

            if args.template_command == "list":
                templates = list_local_templates(directory=args.directory)
                if not templates:
                    print("尚无本地模板。可运行 report-workbench template create 名称 --source 报告.md 创建。")
                    return
                for template in templates:
                    name = template.get("name", "") if isinstance(template, dict) else str(template)
                    print(name)
                return

            rendered = render_local_template(args.name, directory=args.directory)
            markdown = rendered.get("markdown", "") if isinstance(rendered, dict) else rendered
            if not isinstance(markdown, str):
                raise ValueError("模板没有生成有效的 Markdown 内容。")
            if args.output is None:
                print(markdown, end="" if markdown.endswith("\n") else "\n")
            else:
                try:
                    args.output.parent.mkdir(parents=True, exist_ok=True)
                    args.output.write_text(markdown, encoding="utf-8")
                except (OSError, UnicodeError):
                    parser.error(f"无法写入 Markdown 输出文件：{args.output}")
                print(f"已生成 Markdown 报告：{args.output}")
        except ValueError as exc:
            message = str(exc)
            if message.startswith("找不到本地模板："):
                message += "；请先运行 report-workbench template list 查看可用模板。"
            parser.error(message)
        return

    import uvicorn

    uvicorn.run("report_workbench.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
