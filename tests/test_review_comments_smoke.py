import time
import re
import unicodedata
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient

from report_workbench.app import create_app
from report_workbench_agent.chart_blocks import aggregate_csv


EXAMPLE = Path(__file__).parents[1] / "examples" / "weekly-sales.csv"


def _section_anchor_id(markdown, target):
    occurrences = {}
    for match in re.finditer(r"^#{1,6}\s+(.+?)\s*#*\s*$", markdown, re.MULTILINE):
        label = match.group(1).strip()
        normalized = unicodedata.normalize("NFKC", label).lower()
        slug_parts = []
        separated = False
        for character in normalized:
            if unicodedata.category(character)[0] in {"L", "N"}:
                if separated and slug_parts:
                    slug_parts.append("-")
                slug_parts.append(character)
                separated = False
            else:
                separated = True
        slug = "".join(slug_parts) or quote(normalized, safe="-_.!~*'()")
        occurrence = occurrences.get(slug, 0) + 1
        occurrences[slug] = occurrence
        if label == target:
            suffix = f"-{occurrence}" if occurrence > 1 else ""
            return f"section:heading:{slug}{suffix}"
    raise AssertionError(f"报告中找不到章节：{target}")


def _submit_example(client, workspace):
    csv_text = EXAMPLE.read_text(encoding="utf-8")
    response = client.post(
        "/api/jobs",
        headers=workspace,
        json={
            "title": "每周销售报告",
            "mode": "rules",
            "sources": [{"name": EXAMPLE.name, "kind": "csv", "content": csv_text}],
        },
    )
    assert response.status_code == 202, response.text
    report_id = response.json()["id"]
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        report = client.get(f"/api/jobs/{report_id}", headers=workspace).json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            assert report["status"] == "completed", report
            return report
        time.sleep(0.01)
    raise AssertionError("报告未在时限内完成")


def test_review_comments_persist_resolve_and_export_appendix(tmp_path):
    workspace = {"X-Workspace-Id": str(uuid4())}
    with TestClient(create_app(tmp_path)) as client:
        report = _submit_example(client, workspace)
        report_id = report["id"]
        section = next(
            line.removeprefix("## ").strip()
            for line in report["markdown"].splitlines()
            if line.startswith("## ")
        )

        chart_data = aggregate_csv(
            EXAMPLE.read_text(encoding="utf-8"),
            "category",
            "revenue",
            "sum",
            "category_asc",
            EXAMPLE.name,
        )
        chart = {
            **chart_data,
            "id": "weekly-sales-by-category",
            "chart_type": "bar",
            "title": "按品类汇总销售额",
            "unit": "元",
            "description": "每周销售示例数据的品类汇总",
        }
        saved = client.patch(
            f"/api/jobs/{report_id}",
            headers=workspace,
            json={"title": report["title"], "markdown": report["markdown"], "chart_blocks": [chart]},
        )
        assert saved.status_code == 200, saved.text

        section_comment = client.post(
            f"/api/jobs/{report_id}/review-comments",
            headers=workspace,
            json={
                "anchor_type": "section",
                "anchor_id": _section_anchor_id(report["markdown"], section),
                "anchor_label": section,
                "body": "请复核该章节中的收入汇总。",
                "author": "审阅人",
            },
        )
        assert section_comment.status_code == 201, section_comment.text
        comment_id = section_comment.json()["id"]
        edited = client.patch(
            f"/api/jobs/{report_id}/review-comments/{comment_id}",
            headers=workspace,
            json={"body": "请复核该章节中的品类收入汇总。"},
        )
        assert edited.status_code == 200, edited.text

        reply = client.post(
            f"/api/jobs/{report_id}/review-comments/{comment_id}/replies",
            headers=workspace,
            json={"body": "已重新核对原始数据。", "author": "报告作者"},
        )
        assert reply.status_code == 201, reply.text
        reply_id = reply.json()["replies"][0]["id"]
        edited_reply = client.patch(
            f"/api/jobs/{report_id}/review-comments/{comment_id}/replies/{reply_id}",
            headers=workspace,
            json={"body": "已重新核对原始数据，汇总无误。"},
        )
        assert edited_reply.status_code == 200, edited_reply.text

        chart_comment = client.post(
            f"/api/jobs/{report_id}/review-comments",
            headers=workspace,
            json={
                "anchor_type": "block",
                "anchor_id": chart["id"],
                "anchor_label": chart["title"],
                "body": "请确认图表的单位标注。",
                "author": "负责人",
            },
        )
        assert chart_comment.status_code == 201, chart_comment.text
        chart_comment_id = chart_comment.json()["id"]

        resolved = client.patch(
            f"/api/jobs/{report_id}/review-comments/{comment_id}",
            headers=workspace,
            json={"status": "resolved"},
        )
        assert resolved.status_code == 200 and resolved.json()["status"] == "resolved"
        reopened = client.patch(
            f"/api/jobs/{report_id}/review-comments/{comment_id}",
            headers=workspace,
            json={"status": "open"},
        )
        assert reopened.status_code == 200 and reopened.json()["status"] == "open"

        open_comments = client.get(
            f"/api/jobs/{report_id}/review-comments?status=open", headers=workspace
        )
        assert open_comments.status_code == 200
        assert len(open_comments.json()["comments"]) == 2
        assert open_comments.json()["progress"]["unresolved"] == 2
        assert section_comment.json()["author"] == "审阅人"
        assert section_comment.json()["created_at"]

        for current_id in (comment_id, chart_comment_id):
            response = client.patch(
                f"/api/jobs/{report_id}/review-comments/{current_id}",
                headers=workspace,
                json={"status": "resolved"},
            )
            assert response.status_code == 200

    # Recreating the app against the same database simulates reloading the workbench.
    with TestClient(create_app(tmp_path)) as client:
        comments = client.get(
            f"/api/jobs/{report_id}/review-comments?status=all", headers=workspace
        )
        assert comments.status_code == 200
        result = comments.json()
        assert result["progress"]["unresolved"] == 0
        assert result["progress"]["all_resolved"] is True
        assert result["progress"]["progress_percent"] == 100
        saved_comment = next(item for item in result["comments"] if item["id"] == comment_id)
        assert saved_comment["status"] == "resolved"
        assert saved_comment["body"] == "请复核该章节中的品类收入汇总。"
        assert saved_comment["author"] == "审阅人" and saved_comment["created_at"]
        assert saved_comment["replies"][0]["body"] == "已重新核对原始数据，汇总无误。"
        saved_chart_comment = next(item for item in result["comments"] if item["id"] == chart_comment_id)
        assert saved_chart_comment["anchor_type"] == "block"
        assert saved_chart_comment["anchor_label"] == "按品类汇总销售额"

        without_appendix = client.get(f"/api/jobs/{report_id}/export/md", headers=workspace)
        assert "## 审阅意见" not in without_appendix.text
        markdown = client.get(
            f"/api/jobs/{report_id}/export/md?include_review_comments=true", headers=workspace
        )
        assert markdown.status_code == 200
        assert "## 审阅意见" in markdown.text
        assert "已重新核对原始数据，汇总无误。" in markdown.text
        assert "按品类汇总销售额" in markdown.text

        presentation = client.get(f"/api/jobs/{report_id}/presentation", headers=workspace)
        assert presentation.status_code == 200
        selected = presentation.json()["sections"][0]
        presentation_payload = {
            "sections": [{
                "id": selected["id"], "included": True,
                "slide_title": selected["title"], "layout": "standard",
            }],
            "include_title": False,
            "include_findings": False,
            "slide_order": [f"section:{selected['id']}"],
        }
        default_deck = client.post(
            f"/api/jobs/{report_id}/presentation/export",
            headers=workspace,
            json=presentation_payload,
        )
        assert default_deck.status_code == 200, default_deck.text
        with ZipFile(BytesIO(default_deck.content)) as archive:
            default_slides = "".join(
                archive.read(name).decode("utf-8")
                for name in archive.namelist()
                if name.startswith("ppt/slides/slide") and name.endswith(".xml")
            )
        assert "请复核该章节中的品类收入汇总。" not in default_slides

        review_deck = client.post(
            f"/api/jobs/{report_id}/presentation/export",
            headers=workspace,
            json={**presentation_payload, "include_review_comments": True},
        )
        assert review_deck.status_code == 200, review_deck.text
        with ZipFile(BytesIO(review_deck.content)) as archive:
            review_slides = "".join(
                archive.read(name).decode("utf-8")
                for name in archive.namelist()
                if name.startswith("ppt/slides/slide") and name.endswith(".xml")
            )
        assert "审阅意见" in review_slides
        assert "请复核该章节中的品类收入汇总。" in review_slides
        assert "已重新核对原始数据，汇总无误。" in review_slides
        assert "请确认图表的单位标注。" in review_slides

        html = client.get(
            f"/api/jobs/{report_id}/export/html?include_review_comments=true", headers=workspace
        )
        assert html.status_code == 200
        assert "审阅意见" in html.text
        assert '<figure class="report-chart-block">' in html.text
        assert "weekly-sales-by-category" not in html.text
        assert "按品类汇总销售额" in html.text
        assert html.text.index("按品类汇总销售额") < html.text.index("审阅意见")

        print_preview = client.get(
            f"/api/jobs/{report_id}/preview?workspace={workspace['X-Workspace-Id']}&include_review_comments=true",
            headers=workspace,
        )
        assert print_preview.status_code == 200
        assert "审阅意见" in print_preview.text
        assert "已重新核对原始数据，汇总无误。" in print_preview.text
        assert print_preview.text.index("按品类汇总销售额") < print_preview.text.index("审阅意见")

