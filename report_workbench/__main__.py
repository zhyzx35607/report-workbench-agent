"""启动本地报告工作台。"""
from __future__ import annotations

from report_workbench_agent.cli_i18n import ChineseArgumentParser


def main(argv: list[str] | None = None) -> None:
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
    args = parser.parse_args(argv)

    import uvicorn

    uvicorn.run("report_workbench.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
