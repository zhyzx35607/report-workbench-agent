#!/usr/bin/env python3
"""Exercise reusable report templates through a running Report Workbench."""
from __future__ import annotations

import argparse
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4


class Workbench:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.workspace = str(uuid4())

    def request(self, path: str, method: str = "GET", body: dict | None = None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"X-Workspace-Id": self.workspace}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=30) as response:
                payload = response.read().decode("utf-8")
                content_type = response.headers.get_content_type()
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"{method} {path} returned HTTP {error.code}: {detail}") from error
        except URLError as error:
            raise RuntimeError(f"Cannot reach Report Workbench at {self.base_url}: {error.reason}") from error
        if content_type == "application/json":
            return json.loads(payload)
        return payload

    def finish_report(self, report_id: str):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            report = self.request(f"/api/jobs/{report_id}")
            if report["status"] in {"completed", "failed", "cancelled"}:
                if report["status"] != "completed":
                    raise RuntimeError(f"Source report did not complete: {report['error']}")
                return report
            time.sleep(0.25)
        raise RuntimeError("Source report did not finish within 60 seconds")


def patch_report(workbench: Workbench, report_id: str, note: str):
    report = workbench.request(f"/api/jobs/{report_id}")
    markdown = report["markdown"] + f"\n\n{note}\n"
    workbench.request(f"/api/jobs/{report_id}", "PATCH", {
        "title": report["title"] + " · reviewed",
        "markdown": markdown,
    })
    reopened = workbench.request(f"/api/jobs/{report_id}")
    if note not in reopened["markdown"]:
        raise RuntimeError(f"Edited report {report_id} did not reopen with its saved edit")
    rendered = workbench.request(
        f"/api/jobs/{report_id}/preview?{urlencode({'workspace': workbench.workspace})}"
    )
    if note not in rendered:
        raise RuntimeError(f"Edited report {report_id} did not render the saved edit")
    return reopened


def sample_values(template: dict, client: str) -> dict[str, str]:
    values = {}
    for field in template["fields"]:
        if field["type"] == "date":
            values[field["name"]] = "2026-12-01"
        elif field["type"] == "choice":
            values[field["name"]] = field["choices"][0]
        elif field["name"] == "client":
            values[field["name"]] = client
        elif field["name"] == "project":
            values[field["name"]] = "Harbor renewal"
        else:
            values[field["name"]] = f"{client} {field['label']}"
    return values


def run(base_url: str):
    workbench = Workbench(base_url)
    source_response = workbench.request("/api/jobs", "POST", {
        "title": "Alpha source report",
        "mode": "rules",
        "template": "overview",
        "sources": [{
            "name": "alpha-private-output.csv",
            "kind": "csv",
            "content": "work,minutes\nDesign,45\nReview,30\n",
        }],
    })
    source = workbench.finish_report(source_response["id"])
    sections = workbench.request(f"/api/jobs/{source['id']}/template-sections")
    if not sections:
        raise RuntimeError("Source report has no sections available for a template")

    reusable_section = sections[0]
    structure = f"## {reusable_section['title']}\n" + """# {{field:project}} · {{field:client}}
# {{field:project}} · {{field:client}}

Prepared for {{field:client}} for {{field:period}}.
Status: {{field:status}}.
The mapping keeps the literal token {account_id}.

## Client data output
Download [Alpha results](alpha-private-output.csv).

## Attachments
- [Alpha workbook](alpha-confidential.xlsx)
"""
    workbench.request(f"/api/jobs/{source['id']}", "PATCH", {
        "title": source["title"],
        "markdown": structure,
    })
    offered_sections = workbench.request(f"/api/jobs/{source['id']}/template-sections")
    offered_titles = {section["title"] for section in offered_sections}
    if "Client data output" in offered_titles or "Attachments" in offered_titles:
        raise RuntimeError("Client-specific output and attachment sections were offered for reuse")

    saved = workbench.request("/api/report-templates", "POST", {
        "name": "Client delivery brief",
        "report_id": source["id"],
        "sections": [reusable_section["id"]],
        "fields": [
            {"name": "client", "label": "Client", "type": "text", "required": True},
            {"name": "project", "label": "Project", "type": "text", "required": True},
            {"name": "period", "label": "Reporting date", "type": "date", "required": True},
            {"name": "status", "label": "Status", "type": "choice", "choices": ["On track", "At risk"], "required": True},
        ],
    })
    template_id = saved["id"]
    template_document = workbench.request(f"/api/report-templates/{template_id}")
    encoded_template = json.dumps(template_document)
    if "alpha-private-output.csv" in encoded_template or "alpha-confidential.xlsx" in encoded_template:
        raise RuntimeError("Client-specific data output or attachment leaked into the saved template")

    values = [
        {"client": "Acme", "project": "Northstar", "period": "2026-12-01", "status": "On track"},
        {"client": "Beacon", "project": "Harbor", "period": "2026-12-15", "status": "At risk"},
    ]
    report_ids = []
    for index, fill in enumerate(values, start=1):
        result = workbench.request(f"/api/report-templates/{template_id}/preview", "POST", {"values": fill})
        if result["missing"] or "{account_id}" not in result["markdown"]:
            raise RuntimeError("Filled template preview is missing values or altered literal braces")
        report = workbench.request(f"/api/report-templates/{template_id}/reports", "POST", {
            "title": f"Client delivery brief {index}",
            "values": fill,
        })
        report_ids.append(report["id"])

    first = workbench.request(f"/api/jobs/{report_ids[0]}")
    second = workbench.request(f"/api/jobs/{report_ids[1]}")
    if "Acme" not in first["markdown"] or "Beacon" not in second["markdown"]:
        raise RuntimeError("Saved reports did not retain their separate client values")
    first_after_edit = patch_report(workbench, first["id"], "Edited after reopening.")
    if workbench.request(f"/api/jobs/{second['id']}")["markdown"] != second["markdown"]:
        raise RuntimeError("Editing one report changed the other report")
    fresh_preview = workbench.request(
        f"/api/report-templates/{template_id}/preview", "POST", {"values": values[0]}
    )
    if fresh_preview["markdown"] != first["markdown"]:
        raise RuntimeError("Editing a report changed its template")

    changed_sections = [
        {**section, "markdown": section["markdown"] + "\n\nTemplate updated later."}
        for section in template_document["sections"]
    ]
    workbench.request(f"/api/report-templates/{template_id}", "PUT", {
        "name": "Client delivery brief v2",
        "sections": changed_sections,
        "fields": template_document["fields"],
    })
    if workbench.request(f"/api/jobs/{first['id']}")["markdown"] != first_after_edit["markdown"]:
        raise RuntimeError("Editing the template changed an existing edited report")
    if workbench.request(f"/api/jobs/{second['id']}")["markdown"] != second["markdown"]:
        raise RuntimeError("Editing the template changed the other existing report")

    exported = workbench.request(f"/api/report-templates/{template_id}/export")
    if isinstance(exported, str):
        exported = json.loads(exported)
    imported = workbench.request("/api/report-templates/import", "POST", {"template": exported})
    if not imported.get("id"):
        raise RuntimeError("Template import did not create an independent template")

    gallery_payload = workbench.request("/api/report-templates")
    gallery = gallery_payload.get("templates", []) if isinstance(gallery_payload, dict) else gallery_payload
    builtins = [
        item for item in gallery
        if item.get("name") in {"Client project status", "Client KPI review"}
    ]
    expected_names = {"Client project status", "Client KPI review"}
    if {item["name"] for item in builtins} != expected_names:
        raise RuntimeError("Both original built-in templates are not available in the gallery")
    for template in builtins:
        fill = sample_values(template, template["name"])
        preview = workbench.request(
            f"/api/report-templates/{template['id']}/preview", "POST", {"values": fill}
        )
        if preview["missing"]:
            raise RuntimeError(f"Built-in template {template['name']} has unfilled required fields")
        created = workbench.request(
            f"/api/report-templates/{template['id']}/reports", "POST",
            {"title": template["name"] + " walkthrough", "values": fill},
        )
        result = patch_report(workbench, created["id"], "Reviewed in the walkthrough.")
        print(f"Rendered {template['name']} as {result['id']}")

    print(f"Saved template {template_id} from source report {source['id']}.")
    print(f"Created, reopened, edited, and rendered reports {report_ids[0]} and {report_ids[1]}.")
    print(f"Exported and imported template {imported['id']}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8767")
    arguments = parser.parse_args()
    run(arguments.base_url)


if __name__ == "__main__":
    main()
