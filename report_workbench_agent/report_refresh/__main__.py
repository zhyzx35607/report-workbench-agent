from __future__ import annotations

import copy
import json
import webbrowser
from pathlib import Path

from report_workbench_agent.cli_i18n import ChineseArgumentParser
from .core import build_refresh, export_pdf, inspect_csv, load_template
from .web import archive_refresh, ensure_filter_mappings, load_baseline, run_web


def _print_column_changes(previous_columns: list[str], current_columns: list[str]) -> None:
    previous = set(previous_columns)
    current = set(current_columns)
    print("列变化")
    print(f"  新增：{', '.join(column for column in current_columns if column not in previous) or '无'}")
    print(f"  移除：{', '.join(column for column in previous_columns if column not in current) or '无'}")


def _print_preview(result: dict) -> None:
    print("KPI 对比")
    for metric in result["kpis"]:
        previous = metric["previous"] if metric["previous"] is not None else "—"
        current = metric["current"] if metric["current"] is not None else "—"
        delta = metric["delta"] if metric["delta"] is not None else "—"
        print(f"  {metric['label']}：{previous} → {current}（变化 {delta}）")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="使用新的 CSV 期间数据更新已保存的报告模板。"
    )
    parser.add_argument("--template", type=Path, help="已保存的报告模板 JSON 文件")
    parser.add_argument("--input", type=Path, help="新的 UTF-8 编码 CSV 文件")
    parser.add_argument("--prior", type=Path, help="可选的基准 CSV 文件覆盖项")
    parser.add_argument("--mapping", type=Path, help="包含替代来源映射的 JSON 文件")
    parser.add_argument("--export", type=Path, help="更新后的 HTML 报告输出路径")
    parser.add_argument("--pdf", type=Path, help="同时输出 PDF 报告")
    parser.add_argument("--open", action="store_true", help="使用默认浏览器打开导出的 HTML")
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="导出成功后确认本次刷新，并将新期间设为保存的基准数据",
    )
    parser.add_argument("--web", action="store_true", help="启动浏览器刷新流程")
    parser.add_argument("--host", default="127.0.0.1", help="Web 服务监听地址")
    parser.add_argument("--port", type=int, default=8768, help="Web 服务端口")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args()

    if args.web:
        if not args.template:
            parser.error("使用 --web 时必须提供 --template")
        run_web(args.template, args.host, args.port, open_browser=not args.no_browser)
        return

    if not args.template or not args.input or not args.export:
        parser.error("必须提供 --template、--input 和 --export")

    try:
        template = load_template(args.template)
        prior_text, prior_name = load_baseline(args.template, template, args.prior)
        ensure_filter_mappings(template)
        current_mapping = copy.deepcopy(template["source_mapping"])
        if args.mapping:
            replacement = json.loads(args.mapping.read_text(encoding="utf-8"))
            if not isinstance(replacement, dict) or "source_mapping" not in replacement:
                raise ValueError("--mapping JSON 必须包含 source_mapping 对象")
            overrides = replacement["source_mapping"]
            if not isinstance(overrides, dict):
                raise ValueError("source_mapping 必须是对象")
            for group in ("dimensions", "metrics"):
                selected = overrides.get(group, {})
                if not isinstance(selected, dict):
                    raise TypeError(f"source_mapping.{group} 必须是对象")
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
        print(f"HTML 文件：{args.export}")
        if args.pdf:
            print(f"PDF 文件：{args.pdf}")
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
            print("已确认刷新，新数据现已成为保存的基准数据。")
        else:
            print("预览已导出。添加 --confirm 可将当前期间保存为新基准。")
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(2, f"报告刷新失败：{exc}\n")


if __name__ == "__main__":
    main()
