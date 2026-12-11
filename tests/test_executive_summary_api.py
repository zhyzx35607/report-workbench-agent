from __future__ import annotations

import time
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_executive_summary_edits_versions_and_exports_without_changing_report(tmp_path):
    root = Path(__file__).resolve().parents[1]
    workspace = {"X-Workspace-Id": str(uuid4())}
    database = tmp_path / "data"
    with TestClient(create_app(database)) as client:
        created = client.post("/api/jobs", headers=workspace, json={
            "title": "每周销售决策报告",
            "mode": "rules",
            "sources": [{
                "name": "weekly-sales.csv",
                "kind": "csv",
                "content": (root / "examples/weekly-sales.csv").read_text(encoding="utf-8"),
            }],
        })
        assert created.status_code == 202, created.text
        report_id = created.json()["id"]
        report_path = f"/api/jobs/{report_id}"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            report = client.get(report_path, headers=workspace).json()
            if report["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert report["status"] == "completed", report
        original_markdown = report["markdown"]

        summary_path = f"{report_path}/executive-summary"
        context = client.get(summary_path, headers=workspace).json()
        assert context["sections"]
        assert any("|" in section["content"] for section in context["sections"])
        selected_sections = [section["id"] for section in context["sections"]]
        generated = client.post(
            f"{summary_path}/generate",
            headers=workspace,
            json={"selected_sections": selected_sections},
        )
        assert generated.status_code == 200, generated.text
        assert "每周销售决策报告" in generated.json()["markdown"]

        edited_markdown = generated.json()["markdown"] + "\n人工复核：下周由运营负责人提交进度。\n"
        saved = client.post(
            f"{summary_path}/versions",
            headers=workspace,
            json={
                "title": "销售管理层摘要",
                "markdown": edited_markdown,
                "selected_sections": selected_sections,
            },
        )
        assert saved.status_code == 201, saved.text
        version_id = saved.json()["id"]
        assert client.get(f"{summary_path}/versions/{version_id}", headers=workspace).json()["markdown"] == edited_markdown
        assert client.get(f"{report_path}", headers=workspace).json()["markdown"] == original_markdown

        newer = client.post(f"{summary_path}/versions", headers=workspace, json={
            "title": "销售管理层摘要第二版",
            "markdown": edited_markdown + "\n复核版本二。\n",
            "selected_sections": selected_sections,
        })
        assert newer.status_code == 201, newer.text
        assert len(client.get(f"{summary_path}/versions", headers=workspace).json()["versions"]) == 2
        for export_format in ("md", "html", "print"):
            exported = client.get(
                f"{summary_path}/export/{export_format}?version_id={version_id}", headers=workspace,
            )
            assert exported.status_code == 200, exported.text
            assert "下周由运营负责人提交进度" in exported.text
            assert "复核版本二" not in exported.text

    with TestClient(create_app(database)) as restarted:
        recovered = restarted.get(f"/api/jobs/{report_id}/executive-summary", headers=workspace)
        assert recovered.json()["latest"]["id"] == newer.json()["id"]
        assert recovered.json()["latest"]["markdown"] == newer.json()["markdown"]
        assert restarted.get(f"/api/jobs/{report_id}", headers=workspace).json()["markdown"] == original_markdown
