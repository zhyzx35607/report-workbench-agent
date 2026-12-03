from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_budget_variance_upload_direction_notes_and_exports_survive_restart(tmp_path):
    root = Path(__file__).resolve().parents[1]
    budget = (root / "examples/budget-plan.csv").read_bytes()
    actual = (root / "examples/budget-actual.csv").read_bytes()
    workspace = "c01a3ae6-27e3-4ce2-bd5f-5346390eb148"
    headers = {"X-Workspace-Id": workspace}
    files = {
        "budget_file": ("budget-plan.csv", budget, "text/csv"),
        "actual_file": ("budget-actual.csv", actual, "text/csv"),
    }
    mapping = {
        "budget_period": "Month",
        "budget_category": "Cost Center",
        "budget_amount": "Planned Spend (USD)",
        "actual_period": "Period",
        "actual_category": "Department",
        "actual_amount": "Actual Spend (USD)",
    }

    with TestClient(create_app(tmp_path)) as client:
        columns = client.post("/api/budget-variance/columns", files=files)
        assert columns.status_code == 200, columns.text
        assert columns.json()["columns"] == {
            "budget": ["Month", "Cost Center", "Planned Spend (USD)"],
            "actual": ["Period", "Department", "Actual Spend (USD)"],
        }
        assert columns.json()["budget_rows"] == 8
        assert columns.json()["actual_rows"] == 8

        lower_response = client.post(
            "/api/budget-variance/preview",
            data={**mapping, "favorable": "lower"},
            files=files,
            headers=headers,
        )
        assert lower_response.status_code == 200, lower_response.text
        lower = lower_response.json()
        assert lower["direction"] == "lower"
        assert lower["totals"]["budget"] == "47300"
        assert lower["totals"]["actual"] == "30750"
        assert lower["totals"]["amount_variance"] is None
        assert lower["totals"]["percent_status"] == "missing_side"
        categories = {row["category"]: row for row in lower["category_totals"]}
        periods = {row["period"]: row for row in lower["period_totals"]}
        assert categories["Operations"]["budget"] == "16200"
        assert categories["Operations"]["actual"] == "16300"
        assert categories["Cloud Services"]["amount_variance"] is None
        assert categories["Cloud Services"]["missing_budget_count"] == 1
        assert periods["2027-01"]["amount_variance"] is None
        assert periods["2027-01"]["missing_budget_count"] == 1
        assert periods["2027-02"]["missing_actual_count"] == 1
        by_key = {(row["period"], row["category"]): row for row in lower["rows"]}
        assert by_key[("2027-01", "Facilities")]["actual"] == "0"
        assert by_key[("2027-01", "Facilities")]["actual_present"] is True
        assert by_key[("2027-02", "Facilities")]["actual_present"] is False
        assert by_key[("2027-01", "Cloud Services")]["budget_present"] is False
        zero_budget = by_key[("2027-01", "Innovation")]
        assert zero_budget["budget"] == "0" and zero_budget["percent_variance"] is None
        assert zero_budget["percent_status"] == "zero_budget"
        assert by_key[("2027-01", "Operations")]["favorable"] is False

        higher_response = client.post(
            "/api/budget-variance/preview",
            data={**mapping, "favorable": "higher"},
            files=files,
            headers=headers,
        )
        assert higher_response.status_code == 200, higher_response.text
        higher = higher_response.json()
        assert higher["direction"] == "higher"
        higher_operations = next(
            row for row in higher["rows"]
            if row["period"] == "2027-01" and row["category"] == "Operations"
        )
        assert higher_operations["favorable"] is True
        report_id = higher["id"]

        note = "Cloud Services was an unplanned migration expense."
        saved = client.patch(
            f"/api/budget-variance/{report_id}/notes",
            json={"notes": note},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text

    # Recreate the app and SQLite store to prove notes and the report survive restart.
    with TestClient(create_app(tmp_path)) as client:
        report_response = client.get(f"/api/budget-variance/{report_id}", headers=headers)
        assert report_response.status_code == 200, report_response.text
        report = report_response.json()
        assert report["notes"] == note
        assert report["direction"] == "higher"

        html_response = client.get(
            f"/api/budget-variance/{report_id}/export.html", headers=headers
        )
        assert html_response.status_code == 200
        assert "<html" in html_response.text and "<svg" in html_response.text
        assert note in html_response.text
        assert "Cloud Services" in html_response.text

        csv_response = client.get(
            f"/api/budget-variance/{report_id}/export.csv", headers=headers
        )
        assert csv_response.status_code == 200
        assert note in csv_response.text
        rows = list(csv.reader(io.StringIO(csv_response.text)))
        assert any("2027-01" in row and "Operations" in row for row in rows)
        assert any("-500" in row for row in rows)
