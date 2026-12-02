import json
from pathlib import Path

from report_workbench.sql_lineage import Catalog, LineageResolver

FIXTURES = Path(__file__).parents[1] / "report_workbench/sql_lineage/fixtures"


def test_nested_view_lineage_and_stable_json():
    catalog = Catalog.from_dict(json.loads((FIXTURES / "catalog.json").read_text()))
    sql = (FIXTURES / "report.sql").read_text()
    resolver = LineageResolver(catalog)
    first = resolver.analyze(sql)
    assert {item["name"] for item in first["tables"]} == {"orders", "customers", "order_totals", "regional_totals"}
    assert {item["column"] for item in first["columns"]} >= {"amount", "customer_id", "region", "total"}
    assert json.dumps(first, sort_keys=True) == json.dumps(resolver.analyze(sql), sort_keys=True)
    assert resolver.impact("orders") == ["order_totals", "regional_totals"]


def test_ambiguity_and_view_cycles_are_diagnostics():
    catalog = Catalog.from_dict({"tables": {"a": ["id"], "b": ["id"]},
                                 "views": {"loop_a": "SELECT id FROM loop_b", "loop_b": "SELECT id FROM loop_a"}})
    resolver = LineageResolver(catalog)
    ambiguous = resolver.analyze("SELECT id FROM a JOIN b ON a.id = b.id")
    assert any(d["code"] == "ambiguous_column" for d in ambiguous["diagnostics"])
    cyclic = resolver.analyze("SELECT id FROM loop_a")
    assert any(d["code"] == "cycle" for d in cyclic["diagnostics"])
    assert resolver.impact("loop_a") == ["loop_b", "loop_a"]
