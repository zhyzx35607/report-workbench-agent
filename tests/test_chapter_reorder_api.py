from html.parser import HTMLParser
import re
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app
from report_workbench_agent.table_of_contents import extract_headings


REPORT = """# Annual Report

## 1. Overview
See [risks](#3-risks) and [results](#2-results).

## 2. Results
Results text.

## 3. Risks
Risk text.
"""


class _Navigation(HTMLParser):
    def __init__(self):
        super().__init__()
        self.heading_ids = []
        self.fragment_targets = []
        self.toc_targets = []
        self._in_toc = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "nav" and "report-toc" in attributes.get("class", "").split():
            self._in_toc = True
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} and attributes.get("id"):
            self.heading_ids.append(attributes["id"])
        if tag == "a" and attributes.get("href", "").startswith("#"):
            target = attributes["href"][1:]
            self.fragment_targets.append(target)
            if self._in_toc:
                self.toc_targets.append(target)

    def handle_endtag(self, tag):
        if tag == "nav":
            self._in_toc = False


def test_reordered_report_is_saved_and_exports_renumbered_linked_sections(tmp_path):
    workspace = str(uuid4())
    report_id = str(uuid4())

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "Annual Report", REPORT, "chapter-reorder-smoke"
        )
        headers = {"X-Workspace-Id": workspace}
        original_job = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        original_versions = client.get(f"/api/jobs/{report_id}/versions", headers=headers).json()["versions"]

        draft = client.post(
            f"/api/jobs/{report_id}/chapter-reorder",
            headers=headers,
            json={
                "markdown": REPORT,
                "operations": [{
                    "type": "move",
                    "anchor": "3-risks",
                    "target_anchor": "1-overview",
                    "placement": "before",
                }],
            },
        )
        assert draft.status_code == 200, draft.text
        reordered = draft.json()
        assert [(section["title"], section["number"], section["anchor"])
                for section in reordered["sections"]] == [
            ("1. Risks", "1", "1-risks"),
            ("2. Overview", "2", "2-overview"),
            ("3. Results", "3", "3-results"),
        ]
        assert "[risks](#1-risks)" in reordered["markdown"]
        assert "[results](#3-results)" in reordered["markdown"]

        current_job = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        current_versions = client.get(f"/api/jobs/{report_id}/versions", headers=headers).json()["versions"]
        assert current_job["markdown"] == original_job["markdown"]
        assert current_job["updated_at"] == original_job["updated_at"]
        assert current_versions == original_versions

        saved = client.patch(
            f"/api/jobs/{report_id}",
            headers=headers,
            json={
                "title": "Annual Report",
                "markdown": reordered["markdown"],
                "chart_blocks": [],
                "version_name": "章节重排",
            },
        )
        assert saved.status_code == 200, saved.text
        assert client.get(f"/api/jobs/{report_id}", headers=headers).json()["markdown"] == reordered["markdown"]

        outline = client.get(f"/api/jobs/{report_id}/outline", headers=headers)
        assert outline.status_code == 200
        assert [(section["title"], section["anchor"]) for section in outline.json()["sections"]] == [
            ("1. Risks", "1-risks"),
            ("2. Overview", "2-overview"),
            ("3. Results", "3-results"),
        ]

        markdown_export = client.get(
            f"/api/jobs/{report_id}/export/md", headers=headers,
            params={"include_toc": "true"},
        )
        assert markdown_export.status_code == 200
        markdown = markdown_export.text
        assert markdown.index("- [1. Risks](#1-risks)") < markdown.index("- [2. Overview](#2-overview)")
        markdown_without_explicit_anchors = re.sub(r'<a id="[^"]+"></a>\s*', "", markdown)
        assert [heading["title"] for heading in extract_headings(markdown_without_explicit_anchors, max_level=6)] == [
            "1. Risks", "2. Overview", "3. Results",
        ]
        assert "[risks](#1-risks)" in markdown
        assert "[results](#3-results)" in markdown

        for path in (
            f"/api/jobs/{report_id}/preview",
            f"/api/jobs/{report_id}/export/html",
        ):
            response = client.get(
                path,
                params={"workspace": workspace, "include_toc": "true"}
                if path.endswith("/preview")
                else {"include_toc": "true"},
                headers={} if path.endswith("/preview") else headers,
            )
            assert response.status_code == 200, response.text
            navigation = _Navigation()
            navigation.feed(response.text)
            expected = ["1-risks", "2-overview", "3-results"]
            assert navigation.heading_ids[1:] == expected
            assert navigation.toc_targets == expected
            assert {"1-risks", "3-results"}.issubset(navigation.fragment_targets)
            assert set(navigation.fragment_targets).issubset(set(navigation.heading_ids))


def test_chapter_reorder_rejects_missing_and_foreign_workspace_reports(tmp_path):
    workspace, foreign_workspace = str(uuid4()), str(uuid4())
    report_id, foreign_report_id = str(uuid4()), str(uuid4())

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "Annual Report", REPORT, "chapter-reorder-smoke"
        )
        client.app.state.store.create_template_report(
            foreign_report_id, foreign_workspace, "Foreign Report", REPORT, "chapter-reorder-smoke"
        )

        for requested_report_id in (str(uuid4()), foreign_report_id):
            response = client.post(
                f"/api/jobs/{requested_report_id}/chapter-reorder",
                headers={"X-Workspace-Id": workspace},
                json={"markdown": REPORT, "operations": []},
            )
            assert response.status_code == 404
            assert response.json()["detail"] == "找不到该工作区的报告"


def test_empty_chapter_reorder_draft_is_allowed_and_does_not_persist(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path), headers=headers) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "Annual Report", REPORT, "chapter-reorder-smoke"
        )
        original_job = client.get(f"/api/jobs/{report_id}").json()
        original_versions = client.get(f"/api/jobs/{report_id}/versions").json()["versions"]

        response = client.post(
            f"/api/jobs/{report_id}/chapter-reorder",
            json={"markdown": "", "operations": []},
        )

        assert response.status_code == 200, response.text
        result = response.json()
        assert result["markdown"] == ""
        assert result["sections"] == []
        assert result["structure"]["after"] == []
        assert result["structure"]["moved"] == []
        assert result["structure"]["renumbered"] == []

        current_job = client.get(f"/api/jobs/{report_id}").json()
        current_versions = client.get(f"/api/jobs/{report_id}/versions").json()["versions"]
        assert current_job["markdown"] == original_job["markdown"]
        assert current_job["updated_at"] == original_job["updated_at"]
        assert current_versions == original_versions


def test_chapter_reorder_returns_specific_validation_errors(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path), headers=headers) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "Annual Report", REPORT, "chapter-reorder-smoke"
        )

        invalid_requests = (
            ({"type": "move", "anchor": "1-overview"}, "拖动章节时必须指定目标章节"),
            ({"type": "move_up", "anchor": "missing"}, "找不到章节锚点：missing"),
            ({"type": "indent", "anchor": "1-overview"}, "同级章节前没有可用于缩进的章节"),
        )
        for operation, expected_detail in invalid_requests:
            response = client.post(
                f"/api/jobs/{report_id}/chapter-reorder",
                json={"markdown": REPORT, "operations": [operation]},
            )
            assert response.status_code == 422
            assert response.json()["detail"] == expected_detail
