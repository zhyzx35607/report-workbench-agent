"""启动本地报告工作台或导出 Git 项目活动报告。"""
from __future__ import annotations

from pathlib import Path

from report_workbench_agent.cli_i18n import ChineseArgumentParser


def main(argv: list[str] | None = None) -> None:
    parser = ChineseArgumentParser(
        prog="report-workbench",
        description="启动本地报告工作台，或按日期范围导出 Git 项目活动报告。",
        epilog=(
            "不传子命令时启动 Web 工作台。报告对比：启动后打开一份已完成报告，在详情中选择另一份报告，"
            "按章节查看新增、删除和改写内容，并可导出静态 HTML 对照稿。"
        ),
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认：127.0.0.1）")
    parser.add_argument("--port", type=int, default=8767, help="监听端口（默认：8767）")
    commands = parser.add_subparsers(dest="command")
    activity = commands.add_parser("activity", prog=f"{parser.prog} activity", help="按日期范围生成 Git 项目活动报告")
    activity.add_argument("--repo", type=Path, default=Path("."), help="Git 仓库路径（默认：当前目录）")
    activity.add_argument("--start-date", help="包含在内的开始日期，格式为 YYYY-MM-DD")
    activity.add_argument("--end-date", help="包含在内的结束日期，格式为 YYYY-MM-DD")
    activity.add_argument("--out", type=Path, default=Path("activity-report"), help="输出目录（默认：activity-report）")
    args = parser.parse_args(argv)

    if args.command == "activity":
        from report_workbench_agent.activity_report.core import build_activity_report
        from report_workbench_agent.activity_report.render import write_reports

        try:
            report = build_activity_report(args.repo, args.start_date, args.end_date)
            paths = write_reports(report, args.out)
        except (ValueError, OSError) as exc:
            parser.error(f"无法生成项目活动报告：{exc}")
        print(f"日期范围：{report['period_label']}")
        print(f"提交数：{report['commit_count']}")
        print(f"作者数：{report['author_count']}")
        print(f"活动天数：{report['active_days']}")
        if report["commit_count"] == 0:
            print("所选日期范围内暂无活动记录。")
        print(f"HTML 文件：{paths['html']}")
        print(f"Markdown 文件：{paths['markdown']}")
        print(f"CSV 文件：{paths['csv']}")
        return

    import uvicorn

    uvicorn.run("report_workbench.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
