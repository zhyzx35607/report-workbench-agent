from __future__ import annotations

import time
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_weekly_brief_digest_persists_previews_and_exports_eml(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    workspace = str(uuid4())
    other_workspace = str(uuid4())
    csv_data = (root / "examples/weekly-sales.csv").read_bytes()
    headers = {"X-Workspace-Id": workspace}
    payload = {
        "report_type": "weekly_brief",
        "sections": ["summary", "kpis", "chart", "sources", "report_link"],
        "theme": "evergreen",
        "scheduled_at": "2027-03-22T09:00:00Z",
    }

    with TestClient(create_app(tmp_path)) as client:
        submitted_job = client.post(
            "/api/jobs",
            headers=headers,
            json={
                "title": "Digest fixture report",
                "mode": "rules",
                "sources": [{
                    "name": "digest-fixture.csv",
                    "kind": "csv",
                    "content": "category,revenue\nBooks,12\nGames,18\n",
                }],
            },
        )
        assert submitted_job.status_code == 202, submitted_job.text
        job_id = submitted_job.json()["id"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            saved_job = client.get(f"/api/jobs/{job_id}", headers=headers).json()
            if saved_job["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.01)
        assert saved_job["status"] == "completed", saved_job

        job_preview = client.post(
            "/api/email-digest/preview",
            headers=headers,
            json={"report_id": job_id, "report_type": "job", "sections": payload["sections"]},
        )
        assert job_preview.status_code == 200, job_preview.text
        assert "12" in job_preview.json()["html"] and "18" in job_preview.json()["html"]
        assert "digest-fixture.csv" in job_preview.json()["html"]
        assert f"/api/jobs/{job_id}/preview?workspace={workspace}" in job_preview.json()["html"]

        created = client.post(
            "/api/weekly-brief",
            headers=headers,
            data={
                "date_column": "date",
                "metric_column": "revenue",
                "group_column": "category",
                "week_start": "2027-03-15",
            },
            files={"file": ("weekly-sales.csv", csv_data, "text/csv")},
        )
        assert created.status_code == 200, created.text
        brief_id = created.json()["id"]

        reports = client.get("/api/email-digest/reports", headers=headers).json()["reports"]
        saved = next(report for report in reports if report["id"] == brief_id)
        assert saved["report_type"] == "weekly_brief"

        digest_request = {**payload, "report_id": brief_id}
        preview = client.post("/api/email-digest/preview", headers=headers, json=digest_request)
        assert preview.status_code == 200, preview.text
        preview_data = preview.json()
        assert "1,100" in preview_data["html"]
        assert "1,100" in preview_data["text"]
        for section in ("Executive summary", "Highlights", "Chart · category ranking", "Sources", "Open full report"):
            assert section in preview_data["html"]
        for section in ("Executive summary", "Highlights", "Chart · category ranking", "Sources", "Full report"):
            assert section in preview_data["text"]
        assert "weekly-sales.csv" in preview_data["html"]
        assert f"/api/weekly-brief/{brief_id}/preview?workspace={workspace}" in preview_data["html"]

        eml_response = client.post("/api/email-digest/eml", headers=headers, json=digest_request)
        assert eml_response.status_code == 200, eml_response.text
        message = BytesParser(policy=policy.default).parsebytes(eml_response.content)
        assert message.is_multipart()
        assert message.get("X-Report-Workbench-Scheduled-At") == payload["scheduled_at"]
        alternatives = {part.get_content_type(): part.get_content() for part in message.walk() if part.get_content_type() in {"text/plain", "text/html"}}
        assert "1,100" in alternatives["text/plain"]
        assert "weekly-sales.csv" in alternatives["text/html"]

        other_reports = client.get("/api/email-digest/reports", headers={"X-Workspace-Id": other_workspace}).json()["reports"]
        assert all(report["id"] != brief_id for report in other_reports)
        denied = client.post(
            "/api/email-digest/preview",
            headers={"X-Workspace-Id": other_workspace},
            json=digest_request,
        )
        assert denied.status_code == 404

        monkeypatch.delenv("REPORT_SMTP_HOST", raising=False)
        assert client.get("/api/email-digest/reports", headers=headers).json()["smtp_enabled"] is False
        disabled_send = client.post("/api/email-digest/send", headers=headers, json=digest_request)
        assert disabled_send.status_code == 503
        monkeypatch.setenv("REPORT_SMTP_HOST", "localhost")
        monkeypatch.setenv("REPORT_SMTP_PORT", "70000")
        invalid_port = client.post("/api/email-digest/send", headers=headers, json=digest_request)
        assert invalid_port.status_code == 503

        sent_messages = []

        class SMTPStub:
            def __init__(self, host, port, timeout):
                assert (host, port, timeout) == ("localhost", 587, 10)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def starttls(self, context):
                assert context is not None

            def send_message(self, message, to_addrs):
                sent_messages.append((message, to_addrs))
                return {}

        monkeypatch.setenv("REPORT_SMTP_PORT", "587")
        monkeypatch.setattr("report_workbench.app.smtplib.SMTP", SMTPStub)
        send_payload = {**digest_request, "recipients": ["owner@example.org"]}
        sent = client.post("/api/email-digest/send", headers=headers, json=send_payload)
        assert sent.status_code == 200, sent.text
        assert sent.json() == {"status": "sent", "recipient_count": 1}
        delivered_message, delivered_recipients = sent_messages[0]
        assert delivered_recipients == ["owner@example.org"]
        assert delivered_message.get("X-Report-Workbench-Scheduled-At") == payload["scheduled_at"]
        assert delivered_message.is_multipart()
