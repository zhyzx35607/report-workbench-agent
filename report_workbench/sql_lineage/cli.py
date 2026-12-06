"""SQL 依赖关系分析命令行工具。"""
from __future__ import annotations

import json
from pathlib import Path

from report_workbench_agent.cli_i18n import ChineseArgumentParser
from . import Catalog, LineageResolver


def main(argv=None):
    parser = argparse.ArgumentParser(description="根据 JSON 目录解析 SQL 依赖关系。")
    parser.add_argument("query", type=Path, help="SQL 查询文件")
    parser.add_argument("--catalog", required=True, type=Path, help="包含表和视图定义的 JSON 目录文件")
    parser.add_argument("--impact", help="同时列出受此表影响的下游视图")
    args = parser.parse_args(argv)
    catalog = Catalog.from_dict(json.loads(args.catalog.read_text(encoding="utf-8")))
    resolver = LineageResolver(catalog)
    result = resolver.analyze(args.query.read_text(encoding="utf-8"))
    if args.impact:
        result["impact"] = resolver.impact(args.impact)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
