from __future__ import annotations

from pathlib import Path

from report_workbench_agent.cli_i18n import ChineseArgumentParser
from .core import build_brief


def main() -> None:
    parser = argparse.ArgumentParser(description="根据 CSV 文件生成每周经营简报。")
    parser.add_argument("csv", type=Path, help="UTF-8 编码的 CSV 文件")
    parser.add_argument("--date", required=True, help="日期列名称")
    parser.add_argument("--metric", required=True, help="数值指标列名称")
    parser.add_argument("--group", required=True, help="分类列名称")
    parser.add_argument("--week", required=True, help="周一的起始日期，格式为 YYYY-MM-DD")
    parser.add_argument("--output", type=Path, default=Path("weekly-brief.html"), help="HTML 文件输出路径")
    parser.add_argument("--markdown-output", type=Path, help="Markdown 文件输出路径，默认与 HTML 文件同目录同名")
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
    print(f"HTML 文件：{args.output}")
    print(f"Markdown 文件：{markdown_path}")


if __name__ == "__main__":
    main()
