import re
import unicodedata
from pathlib import Path
from urllib.parse import quote, urlparse
from uuid import uuid4

import time
from fastapi.testclient import TestClient

from report_workbench.app import create_app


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


def _create_report(client, workspace):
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
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        report = client.get(f"/api/jobs/{report_id}", headers=workspace).json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            assert report["status"] == "completed", report
            return report
        time.sleep(0.01)
    raise AssertionError("报告未在时限内完成")


def test_review_share_guest_comment_author_reply_resolve_and_revoke(tmp_path):
    workspace = {"X-Workspace-Id": str(uuid4())}
    with TestClient(create_app(tmp_path)) as client:
        report = _create_report(client, workspace)
        report_id = report["id"]
        section = next(
            line.removeprefix("## ").strip()
            for line in report["markdown"].splitlines()
            if line.startswith("## ")
        )

        shared = client.post(
            f"/api/jobs/{report_id}/review-share", headers=workspace
        )
        assert shared.status_code == 201, shared.text
        share = shared.json()
        token = share["token"]
        assert f"/review/{token}" in share["url"]

        with TestClient(create_app(tmp_path)) as guest:
            page = guest.get(urlparse(share["url"]).path)
            assert page.status_code == 200
            assert "text/html" in page.headers["content-type"]

            guest_report = guest.get(f"/api/review-shares/{token}")
            assert guest_report.status_code == 200, guest_report.text
            shared_report = guest_report.json()["report"]
            assert shared_report["title"] == report["title"]
            assert shared_report["markdown"] == report["markdown"]

            # A separate guest client has no owner workspace or access to owner APIs.
            assert guest.get(f"/api/jobs/{report_id}").status_code == 400
            anchor_id = _section_anchor_id(report["markdown"], section)
            comment_response = guest.post(
                f"/api/review-shares/{token}/comments",
                json={
                    "anchor_type": "section",
                    "anchor_id": anchor_id,
                    "anchor_label": section,
                    "body": "请复核本章节的销售汇总。",
                    "author": "同事",
                },
            )
            assert comment_response.status_code == 201, comment_response.text
            comment = comment_response.json()
            assert comment["anchor_label"] == section
            assert comment["status"] == "open"

            author_comments = client.get(
                f"/api/jobs/{report_id}/review-comments?status=all", headers=workspace
            )
            assert author_comments.status_code == 200, author_comments.text
            assert comment["id"] in {item["id"] for item in author_comments.json()["comments"]}

            reply = client.post(
                f"/api/jobs/{report_id}/review-comments/{comment['id']}/replies",
                headers=workspace,
                json={"body": "已核对原始数据，汇总正确。", "author": "报告作者"},
            )
            assert reply.status_code == 201, reply.text
            assert reply.json()["replies"][0]["body"] == "已核对原始数据，汇总正确。"

            resolved = client.patch(
                f"/api/jobs/{report_id}/review-comments/{comment['id']}",
                headers=workspace,
                json={"status": "resolved"},
            )
            assert resolved.status_code == 200, resolved.text
            assert resolved.json()["status"] == "resolved"

            revoked = client.delete(
                f"/api/jobs/{report_id}/review-share", headers=workspace
            )
            assert revoked.status_code == 200, revoked.text
            assert guest.get(f"/api/review-shares/{token}").status_code == 404
            assert guest.get("/api/review-shares/not-a-valid-token").status_code == 404
