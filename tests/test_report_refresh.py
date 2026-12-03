from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from shutil import copyfile

from fastapi.testclient import TestClient

from report_workbench_agent.report_refresh import (
    build_refresh,
    export_pdf,
    load_template,
)
from report_workbench_agent.report_refresh.web import create_app

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "report_refresh"


def test_template_mapping_comparison_and_exports(tmp_path):
    template = load_template(EXAMPLES / "template.json")
    previous = (EXAMPLES / "prior.csv").read_text(encoding="utf-8")
    current = (EXAMPLES / "current.csv").read_text(encoding="utf-8")

    report = build_refresh(template, previous, current, "prior.csv", "current.csv")

    assert report["changed_columns"] == {"added": ["region"], "removed": []}
    revenue, orders = report["kpis"]
    assert (revenue["previous"], revenue["current"], revenue["delta"]) == ("250", "305", "55")
    assert revenue["delta_percent"] == "22"
    assert (orders["previous"], orders["current"], orders["delta"]) == ("6", "7", "1")
    assert "1,200" not in report["html"]

    chart = report["charts"][0]
    atlas = next(category for category in chart["categories"] if category["label"] == "Atlas")
    assert (atlas["previous"], atlas["current"]) == ("120", "160")
    assert "Revenue by product" in report["html"] and "<svg" in report["html"]
    assert "Revenue changed from 250 to 305, a difference of 55." in report["html"]

    pdf_path = tmp_path / "refreshed-report.pdf"
    export_pdf(report, pdf_path)
    assert pdf_path.read_bytes().startswith(b"%PDF-")


def test_exact_cli_smoke_exports_updated_report_with_saved_layout(tmp_path):
    html_path = tmp_path / "refreshed-report.html"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench_agent.report_refresh",
            "--template",
            "examples/report_refresh/template.json",
            "--input",
            "examples/report_refresh/current.csv",
            "--export",
            str(html_path),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    html = html_path.read_text(encoding="utf-8")
    assert "Total revenue" in html and "305" in html
    assert "Revenue by product" in html and "<svg" in html
    assert "Executive summary" in html


def test_web_preview_requires_confirmation_and_archives_downloads(tmp_path):
    template_path = tmp_path / "template.json"
    copyfile(EXAMPLES / "template.json", template_path)
    copyfile(EXAMPLES / "prior.csv", tmp_path / "prior.csv")
    current_text = (EXAMPLES / "current.csv").read_text(encoding="utf-8")
    current_text = current_text.replace(
        "month,product,revenue,orders,status,region",
        "month,product,net_revenue,orders,stage,region",
    )

    with TestClient(create_app(template_path)) as client:
        assert "Upload source data" in client.get("/").text
        assert client.get("/static/app.js").status_code == 200
        preview = client.post(
            "/api/preview",
            files={"file": ("current.csv", current_text.encode(), "text/csv")},
            data={
                "current_mapping_json": json.dumps({
                    "dimensions": {"month": "month", "product": "product", "status": "stage"},
                    "metrics": {"revenue": "net_revenue", "orders": "orders"},
                })
            },
        )
        assert preview.status_code == 200
        data = preview.json()
        assert data["kpis"][0]["current"] == "305"
        assert data["changed_columns"]["added"] == ["net_revenue", "stage", "region"]
        assert data["changed_columns"]["removed"] == ["revenue", "status"]
        assert client.get("/api/history").json() == []
        assert "<svg" in client.get(data["html_url"]).text
        assert client.get(data["pdf_url"]).content.startswith(b"%PDF-")

        confirmed = client.post("/api/confirm", data={"token": data["token"]})
        assert confirmed.status_code == 200
        history = client.get("/api/history").json()
        assert [version["source_name"] for version in reversed(history)] == ["prior.csv", "current.csv"]
        assert client.get(confirmed.json()["html_url"]).status_code == 200
        assert client.get(confirmed.json()["pdf_url"]).content.startswith(b"%PDF-")
        saved_template = load_template(template_path)
        assert saved_template["source_mapping"]["metrics"]["revenue"] == "net_revenue"
