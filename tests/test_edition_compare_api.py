from __future__ import annotations

import time
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def _saved_report(client: TestClient, headers: dict[str, str], title: str, markdown: str) -> dict:
    created = client.post("/api/jobs", headers=headers, json={
        "title": title,
        "mode": "rules",
        "sources": [{"name": f"{title}.md", "kind": "md", "content": markdown}],
    })
    assert created.status_code == 202, created.text
    report_id = created.json()["id"]

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        report = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.01)
    assert report["status"] == "completed"

    saved = client.patch(f"/api/jobs/{report_id}", headers=headers, json={
        "title": title,
        "markdown": markdown,
        "chart_blocks": [],
        "version_name": title,
    })
    assert saved.status_code == 200, saved.text
    return saved.json()


def test_saved_report_comparison_filters_changes_exports_and_preserves_sources(tmp_path):
    headers = {"X-Workspace-Id": str(uuid4())}
    previous_markdown = "# 报告\n\n## 结论\n旧句子。\n删除段落。\n\n## 保持\n共同内容。\n\n## 待删除章节\n旧章节。"
    current_markdown = "# 报告\n\n## 结论\n新句子。\n\n## 保持\n共同内容。\n\n## 新增章节\n新增正文。"

    with TestClient(create_app(tmp_path)) as client:
        previous = _saved_report(client, headers, "较早报告", previous_markdown)
        current = _saved_report(client, headers, "较新报告", current_markdown)
        payload = {"previous_id": previous["id"], "current_id": current["id"]}

        complete = client.post("/api/edition-compare", headers=headers, json=payload)
        assert complete.status_code == 200, complete.text
        sections = complete.json()["sections"]
        assert {section["status"] for section in sections} == {"edited", "unchanged", "removed", "added"}
        conclusion = next(section for section in sections if section["title"] == "结论")
        assert {change["kind"] for change in conclusion["text_diff"]} == {"removed", "added"}
        assert any(change["text"] == "删除段落。" for change in conclusion["text_diff"])

        filtered = client.post(
            "/api/edition-compare",
            headers=headers,
            json={**payload, "changes_only": True},
        )
        assert filtered.status_code == 200, filtered.text
        assert filtered.json()["changes_only"] is True
        assert all(section["status"] != "unchanged" for section in filtered.json()["sections"])

        exported = client.post(
            "/api/edition-compare/export",
            headers=headers,
            json={**payload, "changes_only": True},
        )
        assert exported.status_code == 200
        assert "绿色表示新增内容" in exported.text
        assert "红色表示删除内容" in exported.text
        assert "<h2>保持</h2>" not in exported.text
        assert "共同内容。" not in exported.text
        assert "删除段落。" in exported.text and "新增正文。" in exported.text

        for report_id, markdown in ((previous["id"], previous_markdown), (current["id"], current_markdown)):
            after = client.get(f"/api/jobs/{report_id}", headers=headers).json()
            assert after["markdown"] == markdown
