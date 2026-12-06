from __future__ import annotations

from pathlib import Path

from report_workbench_agent.cli_i18n import ChineseArgumentParser
from . import build_variance_brief


def main() -> None:
    parser = argparse.ArgumentParser(description="比较两个期间的 CSV 文件并解释 KPI 变化。")
    subparsers = parser.add_subparsers(dest="command", required=True)
    compare = subparsers.add_parser("compare", help="对比基准期间和当前期间的 CSV 文件")
    compare.add_argument("baseline", type=Path, help="基准期间 CSV 文件")
    compare.add_argument("current", type=Path, help="当前期间 CSV 文件")
    compare.add_argument("--metric", required=True, help="数值 KPI 列名称")
    compare.add_argument("--group-by", required=True, help="分组列名称")
    compare.add_argument("--aggregation", choices=("sum", "average", "count"), default="sum", help="汇总方式")
    compare.add_argument("--out", type=Path, required=True, help="输出目录")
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
    print(f"变化：{brief['change']}（{brief['change_percent'] + '%' if brief['change_percent'] is not None else '未定义'}）")
    print(f"贡献合计：{brief['contribution_total']}（与总变化核对一致）")
    print(f"HTML 文件：{html_path}")
    print(f"Markdown 文件：{markdown_path}")
    print(f"CSV 文件：{csv_path}")


if __name__ == "__main__":
    main()
