from __future__ import annotations

import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient

from report_workbench.app import create_app
from report_workbench_agent.weekly_brief import build_brief


class BriefParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)


def test_cli_generates_openable_brief_with_fixture_totals(tmp_path):
    root = Path(__file__).resolve().parents[1]
    html_path = tmp_path / "weekly-brief.html"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench_agent.weekly_brief",
            "examples/weekly-sales.csv",
            "--date",
            "date",
            "--metric",
            "revenue",
            "--group",
            "category",
            "--week",
            "2027-03-15",
            "--output",
            str(html_path),
        ],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )

    markdown_path = html_path.with_suffix(".md")
    assert f"HTML 文件：{html_path}" in result.stdout
    assert f"Markdown 文件：{markdown_path}" in result.stdout

    with html_path.open(encoding="utf-8") as report_file:
        html = report_file.read()
    parser = BriefParser()
    parser.feed(html)
    parser.close()
    assert "Weekly Business Brief" in html
    assert "<svg" in html and "</html>" in html
    assert "svg" in parser.tags

    markdown = markdown_path.read_text(encoding="utf-8")
    assert "| Current · 2027-03-15 to 2027-03-21 | 1,100 | 6 |" in markdown
    assert "| Previous · 2027-03-08 to 2027-03-14 | 550 | 5 |" in markdown
    assert "| Change | 550 (+100%) | — |" in markdown
    assert "Clothing" in markdown and "450" in markdown
    assert "Grocery" in markdown and "400" in markdown
    assert "Electronics" in markdown and "250" in markdown
    assert "Rows skipped due to invalid dates or non-numeric metric values: 0." in markdown


def test_app_previews_upload_and_generates_weekly_brief(tmp_path):
    root = Path(__file__).resolve().parents[1]
    csv_data = (root / "examples/weekly-sales.csv").read_bytes()
    with TestClient(create_app(tmp_path)) as client:
        page = client.get("/")
        assert page.status_code == 200 and 'id="weekly-brief"' in page.text

        preview = client.post(
            "/api/weekly-brief/columns",
            files={"file": ("weekly-sales.csv", csv_data, "text/csv")},
        )
        assert preview.status_code == 200
        assert preview.json()["columns"] == ["date", "category", "revenue"]
        assert preview.json()["row_count"] == 11

        response = client.post(
            "/api/weekly-brief",
            data={
                "date_column": "date",
                "metric_column": "revenue",
                "group_column": "category",
                "week_start": "2027-03-15",
                "narrative": "Review the current-week sales mix.",
            },
            files={"file": ("weekly-sales.csv", csv_data, "text/csv")},
        )
        assert response.status_code == 200, response.text
        brief = response.json()
        assert brief["current_period"]["total"] == 1100
        assert brief["previous_period"]["total"] == 550
        assert brief["change"] == 550
        assert brief["rankings"][0]["category"] == "Clothing"
        assert brief["narrative"] == "Review the current-week sales mix."
        assert "Review the current-week sales mix." in brief["html"]
        assert "<svg" in brief["html"]


def test_skipped_rows_are_disclosed_in_both_exports():
    brief = build_brief(
        "date,category,revenue\n2027-03-15,Clothing,1.2345\nunknown,Grocery,5\n2027-03-16,Grocery,n/a\n",
        "date",
        "revenue",
        "category",
        "2027-03-15",
    )
    assert brief["skipped_rows"] == 2
    assert str(brief["current_period"]["total"]) == "1.2345"
    assert "1.2345" in brief["markdown"]
    assert "1.2345" in brief["html"]
    assert "Rows skipped due to invalid dates or non-numeric metric values: 2." in brief["markdown"]
    assert "Rows skipped due to invalid dates or non-numeric metric values: 2." in brief["html"]
