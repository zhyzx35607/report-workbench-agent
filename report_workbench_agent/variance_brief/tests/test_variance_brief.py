from decimal import Decimal

import pytest

from report_workbench_agent.variance_brief import build_variance_brief, with_commentary


def _columns(metric="revenue"):
    return {
        "baseline": {"metric": metric, "group": "region"},
        "current": {"metric": metric, "group": "region"},
    }


def test_sum_contributions_reconcile_with_added_and_removed_segments():
    baseline = 'region,revenue\nNorth,"10,000"\nNorth,5\nSouth,20\nZero,0\n'
    current = "region,revenue\nNorth,1.001e4\nNew,5\nZero,0\n"
    brief = build_variance_brief(baseline, current, _columns())

    contributions = {row["segment"]: Decimal(row["contribution"]) for row in brief["segments"]}
    assert contributions == {"North": Decimal(5), "South": Decimal(-20), "New": Decimal(5), "Zero": Decimal(0)}
    assert sum(contributions.values()) == Decimal(brief["change"]) == Decimal(-10)
    assert brief["baseline"]["total"] == "10025" and brief["current"]["total"] == "10015"
    assert any(row["group"] == "South" and row["row"] == 4 for row in brief["source_rows"]["baseline"])
    with pytest.raises(ValueError, match="non-numeric"):
        build_variance_brief('region,revenue\nNorth,"1,2"\n', "region,revenue\nNorth,1\n", _columns())
    with pytest.raises(ValueError, match="supported precision"):
        build_variance_brief("region,revenue\nNorth,1e999999999\n", "region,revenue\nNorth,1\n", _columns())


def test_average_and_count_aggregation_reconcile():
    baseline = "region,revenue\nA,10\nB,0\n"
    current = "region,revenue\nA,20\nA,20\nC,0\n"
    average = build_variance_brief(baseline, current, _columns(), "average")
    contributions = sum((Decimal(row["contribution"]) for row in average["segments"]), Decimal(0))
    assert Decimal(average["change"]) == Decimal(average["contribution_total"]) == contributions
    assert Decimal(average["baseline"]["total"]) == Decimal(5)
    assert Decimal(average["current"]["total"]) == Decimal(40) / Decimal(3)

    counted = build_variance_brief(baseline, current, _columns(), "count")
    assert counted["baseline"]["total"] == "2" and counted["current"]["total"] == "3"
    assert Decimal(counted["change"]) == Decimal(counted["contribution_total"]) == Decimal(1)


def test_edited_commentary_is_preserved_in_exports():
    brief = build_variance_brief("region,revenue\nA,4\n", "region,revenue\nA,9\n", _columns())
    edited = with_commentary(brief, "=Analyst note: the observed increase is not a proven cause.")

    assert edited["commentary"].startswith("=Analyst note:")
    assert "Analyst note:" in edited["html"]
    assert "Analyst note:" in edited["markdown"]
    assert "'=Analyst note:" in edited["csv"]
    assert "metric,aggregation,group_by,baseline_period,baseline_total" in edited["csv"]
    assert "Analyst note:" not in brief["html"]
    assert "'=Analyst note:" not in brief["csv"]
    assert "contribution,baseline_rows,current_rows" in edited["csv"]
