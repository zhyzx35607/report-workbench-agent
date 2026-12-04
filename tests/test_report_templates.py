import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def _complete_report(client, headers):
    response = client.post("/api/jobs", headers=headers, json={
        "title": "Alpha project source report",
        "mode": "rules",
        "template": "overview",
        "sources": [{
            "name": "alpha-private-output.csv",
            "kind": "csv",
            "content": "work,minutes\nDesign,45\nReview,30\n",
        }],
    })
    assert response.status_code == 202, response.text
    report_id = response.json()["id"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        report = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            assert report["status"] == "completed", report
            return report
        time.sleep(0.01)
    raise AssertionError("source report did not finish")


def test_template_creation_fill_edit_and_render_are_independent(tmp_path):
    headers = {"X-Workspace-Id": str(uuid4())}
    with TestClient(create_app(tmp_path)) as client:
        source = _complete_report(client, headers)
        template_markdown = """## Overview
# {{field:project}} · {{field:client}}

Prepared for {{field:client}} for {{field:period}}.
Status: {{field:status}}.
The mapping keeps the literal token {account_id} and braces {x: 1}.

## Delivery plan
The {{field:client}} team will review {{field:project}}.

## Client data output
Download [Alpha results](alpha-private-output.csv).

## Attachments
- [Alpha workbook](alpha-confidential.xlsx)
"""
        edited_source = client.patch(f"/api/jobs/{source['id']}", headers=headers, json={
            "title": source["title"],
            "markdown": template_markdown,
        })
        assert edited_source.status_code == 200, edited_source.text
        offered_sections = client.get(
            f"/api/jobs/{source['id']}/template-sections", headers=headers
        )
        assert offered_sections.status_code == 200, offered_sections.text
        available_titles = {section["title"] for section in offered_sections.json()}
        assert "Client data output" not in available_titles
        assert "Attachments" not in available_titles

        saved = client.post("/api/report-templates", headers=headers, json={
            "name": "Client delivery brief",
            "report_id": source["id"],
            "sections": ["overview", "delivery-plan"],
            "fields": [
                {"name": "client", "label": "Client", "type": "text", "required": True},
                {"name": "project", "label": "Project", "type": "text", "required": True},
                {"name": "period", "label": "Reporting date", "type": "date", "required": True},
                {"name": "status", "label": "Status", "type": "choice", "choices": ["On track", "At risk"], "required": True},
            ],
        })
        assert saved.status_code in {200, 201}, saved.text
        template_id = saved.json()["id"]
        stored_template = client.get(f"/api/report-templates/{template_id}", headers=headers)
        assert stored_template.status_code == 200
        template_json = stored_template.json()
        assert "alpha-private-output.csv" not in str(template_json)
        assert "alpha-confidential.xlsx" not in str(template_json)
        assert "Client data output" not in str(template_json)
        assert "Attachments" not in str(template_json)

        exported = client.get(f"/api/report-templates/{template_id}/export", headers=headers)
        assert exported.status_code == 200, exported.text
        imported = client.post("/api/report-templates/import", headers=headers, json={
            "template": json.loads(exported.text),
        })
        assert imported.status_code in {200, 201}, imported.text
        imported_template = client.get(
            f"/api/report-templates/{imported.json()['id']}", headers=headers
        )
        assert imported_template.json()["sections"] == template_json["sections"]

        missing = client.post(
            f"/api/report-templates/{template_id}/preview", headers=headers,
            json={"values": {"client": "", "project": "Northstar", "period": "2026-12-01", "status": "On track"}},
        )
        assert missing.status_code == 200, missing.text
        assert missing.json()["missing"] == [{"name": "client", "label": "Client"}]
        rejected = client.post(
            f"/api/report-templates/{template_id}/reports", headers=headers,
            json={"title": "Incomplete report", "values": {"client": "", "project": "Northstar", "period": "2026-12-01", "status": "On track"}},
        )
        assert rejected.status_code == 422

        clients = [
            {"client": "Acme", "project": "Northstar", "period": "2026-12-01", "status": "On track"},
            {"client": "Beacon", "project": "Harbor", "period": "2026-12-15", "status": "At risk"},
        ]
        reports = []
        for index, values in enumerate(clients, start=1):
            preview = client.post(
                f"/api/report-templates/{template_id}/preview", headers=headers,
                json={"values": values},
            )
            assert preview.status_code == 200, preview.text
            assert preview.json()["missing"] == []
            markdown = preview.json()["markdown"]
            assert markdown.count(values["client"]) == 3
            assert "{account_id}" in markdown and "{x: 1}" in markdown
            assert "alpha-private-output.csv" not in markdown
            created = client.post(
                f"/api/report-templates/{template_id}/reports", headers=headers,
                json={"title": f"Client report {index}", "values": values},
            )
            assert created.status_code in {200, 201}, created.text
            reports.append(client.get(f"/api/jobs/{created.json()['id']}", headers=headers).json())

        first_id, second_id = reports[0]["id"], reports[1]["id"]
        first_before_edit, second_before_edit = reports[0]["markdown"], reports[1]["markdown"]
        assert "Acme" in first_before_edit and "Beacon" not in first_before_edit
        assert "Beacon" in second_before_edit and "Acme" not in second_before_edit
        assert reports[0]["sources"] == reports[1]["sources"] == []
        assert reports[0]["evidence"] == reports[1]["evidence"] == []

        reopened = client.get(f"/api/jobs/{first_id}", headers=headers)
        assert reopened.status_code == 200 and reopened.json()["markdown"] == first_before_edit
        edited = client.patch(f"/api/jobs/{first_id}", headers=headers, json={
            "title": "Acme delivery brief · revised",
            "markdown": first_before_edit + "\n\nEdited after reopening.\n",
        })
        assert edited.status_code == 200, edited.text
        first_after_edit = client.get(f"/api/jobs/{first_id}", headers=headers).json()["markdown"]
        assert "Edited after reopening." in first_after_edit
        assert client.get(f"/api/jobs/{second_id}", headers=headers).json()["markdown"] == second_before_edit

        for report_id, client_name in [(first_id, "Acme"), (second_id, "Beacon")]:
            rendered = client.get(
                f"/api/jobs/{report_id}/preview", params={"workspace": headers["X-Workspace-Id"]}
            )
            assert rendered.status_code == 200
            assert client_name in rendered.text and "<h2>Overview</h2>" in rendered.text

        unchanged_template = client.post(
            f"/api/report-templates/{template_id}/preview", headers=headers,
            json={"values": clients[1]},
        )
        assert unchanged_template.json()["markdown"] == second_before_edit

        changed_sections = [
            {**section, "markdown": section["markdown"] + "\n\nTemplate updated later."}
            for section in template_json["sections"]
        ]
        updated_template = client.put(
            f"/api/report-templates/{template_id}", headers=headers, json={
                "name": "Client delivery brief v2",
                "sections": changed_sections,
                "fields": template_json["fields"],
            },
        )
        assert updated_template.status_code == 200, updated_template.text
        later_preview = client.post(
            f"/api/report-templates/{template_id}/preview", headers=headers,
            json={"values": clients[1]},
        )
        assert "Template updated later." in later_preview.json()["markdown"]
        assert client.get(f"/api/jobs/{first_id}", headers=headers).json()["markdown"] == first_after_edit
        assert client.get(f"/api/jobs/{second_id}", headers=headers).json()["markdown"] == second_before_edit
