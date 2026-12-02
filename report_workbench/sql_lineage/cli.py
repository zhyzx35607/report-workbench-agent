"""Command line interface for SQL lineage analysis."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import Catalog, LineageResolver


def main(argv=None):
    parser = argparse.ArgumentParser(description="Resolve SQL dependencies against a JSON catalog")
    parser.add_argument("query", type=Path, help="SQL query file")
    parser.add_argument("--catalog", required=True, type=Path, help="JSON catalog with tables and views")
    parser.add_argument("--impact", help="Also list downstream views affected by this table")
    args = parser.parse_args(argv)
    catalog = Catalog.from_dict(json.loads(args.catalog.read_text(encoding="utf-8")))
    resolver = LineageResolver(catalog)
    result = resolver.analyze(args.query.read_text(encoding="utf-8"))
    if args.impact:
        result["impact"] = resolver.impact(args.impact)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
