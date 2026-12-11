import time
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


EXAMPLE = Path(__file__).parents[1] / "examples" / "weekly-sales.csv"


def _submit_example(client, workspace):
    response = client.post(
        "/api/jobs",
        headers=workspace,
        json={
            "title": "每周销售报告",
            "mode": "rules",
            "sources": [{
                "name": EXAMPLE.name,
                "kind": "csv",
                "content": EXAMPLE.read_text(encoding="utf-8"),
            }],
        },
    )
    assert response.status_code == 202, response.text
    report_id = response.json()["id"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        report = client.get(f"/api/jobs/{report_id}", headers=workspace).json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            assert report["status"] == "completed", report
            return report
        time.sleep(0.01)
    raise AssertionError("报告未在时限内完成")


def test_section_checklists_save_reopen_and_export(tmp_path):
    workspace = {"X-Workspace-Id": str(uuid4())}
    with TestClient(create_app(tmp_path)) as client:
        editor = client.get("/")
        assert editor.status_code == 200
        assert 'id="report-checklists"' in editor.text
        assert 'id="report-checklist-filter"' in editor.text
        assert "仅未完成" in editor.text
        app_script = client.get("/static/app.js")
        assert app_script.status_code == 200
        assert "function addReportChecklistItem()" in app_script.text
        assert "function renderReportChecklists()" in app_script.text

        report = _submit_example(client, workspace)
        section = next(
            line.removeprefix("## ").strip()
            for line in report["markdown"].splitlines()
            if line.startswith("## ")
        )
        checklist = [{
            "section": section,
            "items": [
                {"id": "sales-reviewed", "text": "已完成项：核对销售汇总", "completed": True},
                {"id": "source-checked", "text": "未完成项：复核来源记录", "completed": False},
            ],
        }]
        saved = client.patch(
            f"/api/jobs/{report['id']}",
            headers=workspace,
            json={
                "title": report["title"],
                "markdown": report["markdown"],
                "chart_blocks": report.get("chart_blocks", []),
                "section_checklists": checklist,
            },
        )
        assert saved.status_code == 200, saved.text

        oversized_item = client.patch(
            f"/api/jobs/{report['id']}",
            headers=workspace,
            json={
                "title": report["title"],
                "markdown": report["markdown"],
                "section_checklists": [{
                    "section": section,
                    "items": [{"text": "超长" * 251}],
                }],
            },
        )
        assert oversized_item.status_code == 422

        too_many_items = client.patch(
            f"/api/jobs/{report['id']}",
            headers=workspace,
            json={
                "title": report["title"],
                "markdown": report["markdown"],
                "section_checklists": [{
                    "section": section,
                    "items": [{"text": f"核对项 {index}"} for index in range(101)],
                }],
            },
        )
        assert too_many_items.status_code == 422

    # Recreate the app against the same database to verify the checklist survives reopening.
    with TestClient(create_app(tmp_path)) as client:
        report_id = report["id"]
        reopened = client.get(f"/api/jobs/{report_id}", headers=workspace)
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["section_checklists"] == checklist

        markdown = client.get(f"/api/jobs/{report_id}/export/md", headers=workspace)
        html = client.get(f"/api/jobs/{report_id}/export/html", headers=workspace)
        preview = client.get(
            f"/api/jobs/{report_id}/preview",
            params={"workspace": workspace["X-Workspace-Id"]},
        )
        print_preview = client.get(
            f"/api/jobs/{report_id}/print-preview",
            params={"workspace": workspace["X-Workspace-Id"]},
        )
        for response in (markdown, html, preview, print_preview):
            assert response.status_code == 200, response.text
            assert "已完成项：核对销售汇总" in response.text
            assert "未完成项：复核来源记录" in response.text
            assert "完成 1/2" in response.text
        assert "[x] 已完成项：核对销售汇总" in markdown.text
        assert "[ ] 未完成项：复核来源记录" in markdown.text
