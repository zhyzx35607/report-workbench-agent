from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_print_layout_is_saved_and_used_without_changing_report_or_reviews(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    report_title = "打印设置烟测报告"
    markdown = """# 经营报告

## 经营概览
收入保持稳定。

## 财务分析
成本有所下降。
"""
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, report_title, markdown, "print-layout-smoke"
        )
        other_report_id = str(uuid4())
        client.app.state.store.create_template_report(
            other_report_id, workspace, "另一份报告", markdown, "print-layout-smoke"
        )
        outline = client.get(f"/api/jobs/{report_id}/outline", headers=headers).json()
        comment = client.post(
            f"/api/jobs/{report_id}/review-comments",
            headers=headers,
            json={
                "anchor_type": "section",
                "anchor_id": f"section:heading:{outline['sections'][0]['anchor']}",
                "anchor_label": outline["sections"][0]["title"],
                "body": "请复核摘要数字",
                "author": "审阅人",
            },
        ).json()
        resolved = client.patch(
            f"/api/jobs/{report_id}/review-comments/{comment['id']}",
            headers=headers,
            json={"status": "resolved"},
        ).json()
        before = client.get(f"/api/jobs/{report_id}", headers=headers).json()

        settings = {
            "cover_title": "董事会经营报告",
            "author": "财务分析组",
            "header": "2026 年度 · 内部资料",
            "footer": "请妥善保管",
            "page_break_before_h1": True,
        }
        saved = client.put(
            f"/api/jobs/{report_id}/print-layout", headers=headers, json=settings
        )
        restored = client.get(f"/api/jobs/{report_id}/print-layout", headers=headers)
        preview = client.get(
            f"/api/jobs/{report_id}/print-preview", params={"workspace": workspace}
        )
        exported = client.get(
            f"/api/jobs/{report_id}/export/html", headers=headers
        )

        assert saved.status_code == restored.status_code == preview.status_code == 200
        assert saved.json() == restored.json() == settings
        for response in (preview, exported):
            assert 'class="print-layout-cover"' in response.text
            assert "董事会经营报告" in response.text
            assert "财务分析组" in response.text
            assert "2026 年度 · 内部资料" in response.text
            assert "请妥善保管" in response.text
            assert "break-before:page" in response.text
            assert "article > h2" in response.text
            assert "收入保持稳定。" in response.text
            assert "成本有所下降。" in response.text

        other_layout = client.get(
            f"/api/jobs/{other_report_id}/print-layout", headers=headers
        )
        assert other_layout.status_code == 200
        assert other_layout.json()["page_break_before_h1"] is False

        after = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        review_after = client.get(
            f"/api/jobs/{report_id}/review-comments", headers=headers
        ).json()
        assert after["markdown"] == before["markdown"] == markdown
        assert after["title"] == before["title"] == report_title
        assert review_after["comments"][0]["status"] == resolved["status"] == "resolved"
        assert review_after["comments"][0]["body"] == "请复核摘要数字"
