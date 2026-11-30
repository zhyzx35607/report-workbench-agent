"""Match model claims to numeric evidence without inferring semantic support."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
import re

NUMBER = re.compile(
    r"(?<![\w.])(?P<number>[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+\-]?\d+)?|[+\-−]?\.\d+)"
    r"(?P<unit>[ \t]*(?:个百分点|percentage points?|pp\b|[%％]))?(?![A-Za-z_\d])",
    re.ASCII | re.IGNORECASE,
)
NON_METRICS = {
    "source", "name", "table", "type", "column", "columns_names", "records", "top", "note",
    "headings", "excerpts", "row", "line", "line_number", "source_id", "baseline_source_id",
    "sha256", "bytes", "arguments", "failure_type", "charts", "limitation", "numeric_policy",
}


def quantity(raw: str, unit: str = "") -> tuple[Decimal, str] | None:
    raw = raw.strip().replace("−", "-").replace(",", "")
    unit = unit.strip().lower()
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if not value.is_finite() or abs(value.adjusted()) > 1000 or len(raw) > 256:
        return None
    return value, "%" if unit in ("%", "％") else "pp" if unit else ""


def evidence_index(items: list[dict], tool_results: list[dict] | None = None):
    index = defaultdict(list)

    def add(key, path):
        if key is not None and path not in index[key] and len(index[key]) < 5:
            index[key].append(path)

    def collect(node, path, metric=""):
        if isinstance(node, dict):
            for key, value in node.items():
                if key not in NON_METRICS:
                    collect(value, f"{path}/{key}", key)
        elif isinstance(node, (tuple, list)):
            for i, value in enumerate(node, 1):
                label = value.get("name", i) if isinstance(value, dict) else i
                collect(value, f"{path}/{label}", metric)
        elif type(node) in (str, int, Decimal):
            match = NUMBER.fullmatch(str(node))
            if match:
                unit = match["unit"] or ("%" if metric.endswith(("_percent", "_pct", "_percentage")) else "")
                add(quantity(match["number"], unit), path)

    for item in items:
        source = item["source"]
        analysis = item["analysis"]
        root = f"{source['name']} [{source['sha256'][:12]}]"
        collect(analysis, root)
        for chart in analysis.get("charts", []):
            for point in chart["points"]:
                if point["value"] is not None:
                    add(quantity(point["value"]), f"{root}/{chart['column']}/row {point['row']}")
    for i, result in enumerate(tool_results or [], 1):
        if result.get("numeric_policy") and not result.get("exact"):
            continue
        collect(result, f"Tool result {i}")
    return index


def verify_numbers(text: str, items: list[dict], tool_results: list[dict] | None = None) -> dict:
    index = evidence_index(items, tool_results)
    claims = []
    for match in NUMBER.finditer(text):
        refs = index.get(quantity(match["number"], match["unit"] or ""), [])
        claims.append({"text": match[0], "start": match.start(), "end": match.end(),
                       "status": "verified" if refs else "unverified", "evidence": refs})
    verified = sum(claim["status"] == "verified" for claim in claims)
    return {"verified": verified, "unverified": len(claims) - verified, "claims": claims}
