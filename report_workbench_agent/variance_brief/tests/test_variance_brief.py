import csv
import io
from decimal import Decimal, localcontext

import pytest
from fastapi.testclient import TestClient

from report_workbench.app import create_app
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


def test_wide_metric_range_preserves_small_variance_and_contributions():
    brief = build_variance_brief(
        "region,revenue\nA,1e38\n",
        "region,revenue\nA,1e38\nA,1e-38\n",
        _columns(),
    )

    smallest_change = f"0.{'0' * 37}1"
    assert brief["change"] == smallest_change
    assert brief["contribution_total"] == smallest_change
    assert brief["segments"][0]["contribution"] == smallest_change
    assert brief["current"]["total"] == f"{'1' + '0' * 38}.{'0' * 37}1"


def test_average_preserves_variance_across_large_periods_with_different_row_counts():
    high_value = str(10**38 + 1)
    baseline = "region,revenue\n" + "\n".join([f"A,{high_value}"] + ["A,1e38"] * 999) + "\n"
    current = "region,revenue\n" + "\n".join([f"A,{high_value}"] + ["A,1e38"] * 1000) + "\n"

    brief = build_variance_brief(baseline, current, _columns(), "average")

    change = Decimal(brief["change"])
    contributions = [Decimal(row["contribution"]) for row in brief["segments"]]
    assert change < 0
    assert change != 0
    assert sum(contributions) == change
    assert Decimal(brief["contribution_total"]) == change


def test_average_respects_callers_decimal_precision():
    with localcontext() as context:
        context.prec = 51
        brief = build_variance_brief(
            "region,revenue\nA,0\n",
            "region,revenue\nA,1\nA,0\nA,0\n",
            _columns(),
            "average",
        )

    assert brief["current"]["total"] == f"0.{'3' * 51}"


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


def test_api_exports_source_rows_filtered_to_selected_group(tmp_path):
    baseline = b"region,revenue,baseline_note\nA,10.00,old-a\nB,90,old-b\nA,12.0,old-a2\n"
    current = b"region,revenue,current_note\nA,20.00,new-a\nB,80,new-b\n"
    workspace = "c01a3ae6-27e3-4ce2-bd5f-5346390eb148"
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path)) as client:
        created = client.post(
            "/api/variance-brief/compare",
            data={
                "baseline_metric": "revenue",
                "baseline_group": "region",
                "current_metric": "revenue",
                "current_group": "region",
                "aggregation": "sum",
            },
            files={
                "baseline_file": ("baseline.csv", baseline, "text/csv"),
                "current_file": ("current.csv", current, "text/csv"),
            },
            headers=headers,
        )
        assert created.status_code == 200, created.text
        report_id = created.json()["id"]

        exported = client.get(
            f"/api/variance-brief/{report_id}/source-rows.csv",
            params={"group": "A"},
            headers=headers,
        )

        assert exported.status_code == 200, exported.text
        assert exported.headers["content-type"].startswith("text/csv")
        rows = list(csv.reader(io.StringIO(exported.text, newline="")))
        assert rows == [
            ["期间", "CSV 行", "分组", "指标原值", "region", "revenue", "baseline_note", "current_note"],
            ["基准期间", "2", "A", "10", "A", "10.00", "old-a", ""],
            ["基准期间", "4", "A", "12", "A", "12.0", "old-a2", ""],
            ["当前期间", "2", "A", "20", "A", "20.00", "", "new-a"],
        ]

        foreign_workspace = {"X-Workspace-Id": "b01a3ae6-27e3-4ce2-bd5f-5346390eb148"}
        inaccessible = client.get(
            f"/api/variance-brief/{report_id}/source-rows.csv",
            params={"group": "A"},
            headers=foreign_workspace,
        )
        assert inaccessible.status_code == 404
