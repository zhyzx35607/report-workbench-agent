from __future__ import annotations

import time
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient
from pptx import Presentation

from report_workbench.app import create_app


def test_executive_summary_edits_versions_and_exports_without_changing_report(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    workspace = {"X-Workspace-Id": str(uuid4())}
    database = tmp_path / "data"
    pdf_documents = []
    monkeypatch.setattr(
        "report_workbench.app.export_pdf",
        lambda document: pdf_documents.append(document) or b"%PDF-test",
    )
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
        draft_export = client.get(f"{report_path}/export/md", headers=workspace)
        assert draft_export.status_code == 200, draft_export.text
        assert generated.json()["markdown"] not in draft_export.text

        edited_markdown = generated.json()["markdown"] + "\n人工复核：下周由运营负责人提交进度。\n"
        first_markdown = edited_markdown + "\n首版摘要标记：旧版。\n"
        saved = client.post(
            f"{summary_path}/versions",
            headers=workspace,
            json={
                "title": "销售管理层摘要",
                "markdown": first_markdown,
                "selected_sections": selected_sections,
            },
        )
        assert saved.status_code == 201, saved.text
        version_id = saved.json()["id"]
        assert client.get(f"{summary_path}/versions/{version_id}", headers=workspace).json()["markdown"] == first_markdown
        assert client.get(f"{report_path}", headers=workspace).json()["markdown"] == original_markdown

        latest_markdown = edited_markdown + "\n最新摘要标记：新版本。\n"
        newer = client.post(f"{summary_path}/versions", headers=workspace, json={
            "title": "销售管理层摘要第二版",
            "markdown": latest_markdown,
            "selected_sections": selected_sections,
        })
        assert newer.status_code == 201, newer.text
        assert len(client.get(f"{summary_path}/versions", headers=workspace).json()["versions"]) == 2

        markdown_export = client.get(f"{report_path}/export/md", headers=workspace)
        assert markdown_export.status_code == 200, markdown_export.text
        assert "最新摘要标记：新版本" in markdown_export.text
        assert "首版摘要标记：旧版" not in markdown_export.text

        html_export = client.get(f"{report_path}/export/html", headers=workspace)
        assert html_export.status_code == 200, html_export.text
        assert "最新摘要标记：新版本" in html_export.text
        assert "首版摘要标记：旧版" not in html_export.text

        pdf_export = client.get(f"{report_path}/export/pdf", headers=workspace)
        assert pdf_export.status_code == 200
        assert pdf_export.content == b"%PDF-test"
        assert "最新摘要标记：新版本" in pdf_documents[-1]
        assert "首版摘要标记：旧版" not in pdf_documents[-1]

        pptx_export = client.get(f"{report_path}/export/pptx", headers=workspace)
        assert pptx_export.status_code == 200
        presentation = Presentation(BytesIO(pptx_export.content))
        slide_text = "\n".join(
            shape.text for slide in presentation.slides
            for shape in slide.shapes if shape.has_text_frame
        )
        assert "最新摘要标记：新版本" in slide_text
        assert "首版摘要标记：旧版" not in slide_text

        report_versions = client.get(f"{report_path}/versions", headers=workspace).json()["versions"]
        docx_export = client.get(
            f"{report_path}/versions/{report_versions[0]['id']}/export.docx", headers=workspace,
        )
        assert docx_export.status_code == 200, docx_export.text
        document = Document(BytesIO(docx_export.content))
        word_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        assert "最新摘要标记：新版本" in word_text
        assert "首版摘要标记：旧版" not in word_text

        for export_format in ("md", "html", "print"):
            exported = client.get(
                f"{summary_path}/export/{export_format}?version_id={version_id}", headers=workspace,
            )
            assert exported.status_code == 200, exported.text
            assert "下周由运营负责人提交进度" in exported.text
            assert "最新摘要标记：新版本" not in exported.text

    with TestClient(create_app(database)) as restarted:
        recovered = restarted.get(f"/api/jobs/{report_id}/executive-summary", headers=workspace)
        assert recovered.json()["latest"]["id"] == newer.json()["id"]
        assert recovered.json()["latest"]["markdown"] == newer.json()["markdown"]
        assert restarted.get(f"/api/jobs/{report_id}", headers=workspace).json()["markdown"] == original_markdown
