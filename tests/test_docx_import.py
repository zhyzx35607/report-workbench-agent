import base64
import re
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


EXAMPLE = Path(__file__).parents[1] / "examples" / "docx-import" / "示例-春日公园观察报告.docx"


def test_docx_import_edit_reopen_and_html_export(tmp_path):
    workspace = str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    raw = EXAMPLE.read_bytes()

    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/docx-import",
            headers=headers,
            files={"file": (EXAMPLE.name, raw, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert response.status_code == 201, response.text
        imported = response.json()
        assert imported["summary"]["headings"] == 4
        assert imported["summary"]["list_items"] == 4
        assert imported["summary"]["tables"] == 1
        assert imported["summary"]["images"] == 1

        report_id = imported["id"]
        report = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        assert report["title"] == "春日公园观察报告"
        assert "## 观察要点" in report["markdown"]
        assert "- 海棠花进入盛开期" in report["markdown"]
        assert "| 海棠树 | 3 株 | 花朵盛开 |" in report["markdown"]
        image_path = re.search(r"!\[[^\]]*\]\(([^)]+)\)", report["markdown"]).group(1)
        image = client.get(image_path)
        assert image.status_code == 200
        assert image.headers["content-type"] == "image/png"
        image_markup = re.search(r"!\[[^\]]*\]\([^)]+\)", report["markdown"]).group(0)
        inserted = client.post(
            f"/api/jobs/{report_id}/resources",
            headers=headers,
            files={"file": ("替换插图.png", image.content, "image/png")},
        )
        assert inserted.status_code == 201, inserted.text

        updated_markdown = report["markdown"].replace(image_markup, inserted.json()["markdown"])
        updated_markdown = updated_markdown.replace("海棠花进入盛开期", "海棠花瓣开始飘落")
        updated_markdown = updated_markdown.replace("| 海棠树 | 3 株 |", "| 海棠树 | 4 株 |")
        saved = client.patch(
            f"/api/jobs/{report_id}",
            headers=headers,
            json={"title": report["title"], "markdown": updated_markdown, "chart_blocks": []},
        )
        assert saved.status_code == 200, saved.text

    with TestClient(create_app(tmp_path)) as client:
        reopened = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        assert "海棠花瓣开始飘落" in reopened["markdown"]
        assert "| 海棠树 | 4 株 | 花朵盛开 |" in reopened["markdown"]
        assert reopened["import_summary"]["limitations"]

        exported = client.get(f"/api/jobs/{report_id}/export/html", headers=headers)
        assert exported.status_code == 200
        assert "海棠花瓣开始飘落" in exported.text
        assert "<td>4 株</td>" in exported.text
        match = re.search(r"src=\"(data:image/png;base64,[^\"]+)\"", exported.text)
        assert match
        assert base64.b64decode(match.group(1).split(",", 1)[1]) == image.content
