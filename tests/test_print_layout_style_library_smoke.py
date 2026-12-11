from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_named_print_style_can_be_applied_across_reports_and_survives_restart(tmp_path):
    workspace = str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    source_id, target_id = str(uuid4()), str(uuid4())
    markdown = "# 经营报告\n\n## 摘要\n收入保持稳定。\n"
    settings = {
        "cover_title": "董事会经营报告",
        "author": "财务分析组",
        "header": "2026 年度 · 内部资料",
        "footer": "请妥善保管",
        "page_break_before_h1": True,
    }

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            source_id, workspace, "源报告", markdown, "print-style-smoke"
        )
        client.app.state.store.create_template_report(
            target_id, workspace, "目标报告", markdown, "print-style-smoke"
        )

        saved_layout = client.put(
            f"/api/jobs/{source_id}/print-layout", headers=headers, json=settings
        )
        assert saved_layout.status_code == 200, saved_layout.text
        created = client.post(
            "/api/print-layout-styles",
            headers=headers,
            json={"name": "董事会版式", "settings": saved_layout.json()},
        )
        assert created.status_code in {200, 201}, created.text
        style_id = created.json()["id"]

        applied = client.post(
            f"/api/jobs/{target_id}/print-layout/apply",
            headers=headers,
            json={"style_id": style_id},
        )
        assert applied.status_code == 200, applied.text
        assert client.get(
            f"/api/jobs/{target_id}/print-layout", headers=headers
        ).json() == settings

        preview = client.get(
            f"/api/jobs/{target_id}/print-preview", params={"workspace": workspace}
        )
        assert preview.status_code == 200, preview.text
        for expected in (
            "董事会经营报告",
            "财务分析组",
            "2026 年度 · 内部资料",
            "请妥善保管",
            "break-before:page",
            "收入保持稳定。",
        ):
            assert expected in preview.text

    # Recreating the application against the same workspace store simulates a restart.
    with TestClient(create_app(tmp_path)) as restarted:
        listed = restarted.get("/api/print-layout-styles", headers=headers)
        assert listed.status_code == 200, listed.text
        assert len(listed.json()) == 1
        assert listed.json()[0]["name"] == "董事会版式"
        assert listed.json()[0]["settings"] == settings
        assert restarted.get(
            f"/api/jobs/{target_id}/print-layout", headers=headers
        ).json() == settings

        removed = restarted.delete(
            f"/api/print-layout-styles/{style_id}", headers=headers
        )
        assert removed.status_code == 200, removed.text
        assert restarted.get("/api/print-layout-styles", headers=headers).json() == []
