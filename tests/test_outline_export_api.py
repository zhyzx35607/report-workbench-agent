from html.parser import HTMLParser
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


REPORT = """# 季度运营报告

## 执行摘要
这段正文作为摘要导出。

### 关键发现
更多正文。

## 执行摘要
重复标题仍须链接到不同章节。
"""


class _HeadingIds(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"} and attributes.get("id"):
            self.ids.append(attributes["id"])


def test_report_outline_preview_and_downloads_include_section_excerpts(tmp_path):
    workspace = str(uuid4())
    report_id = str(uuid4())

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "季度运营报告", REPORT, "outline-smoke"
        )
        headers = {"X-Workspace-Id": workspace}

        preview = client.get(f"/api/jobs/{report_id}/outline", headers=headers)
        report_preview = client.get(
            f"/api/jobs/{report_id}/preview", params={"workspace": workspace}
        )
        markdown = client.get(
            f"/api/jobs/{report_id}/outline/export/md", headers=headers
        )
        plain_text = client.get(
            f"/api/jobs/{report_id}/outline/export/txt", headers=headers
        )

        assert preview.status_code == report_preview.status_code == 200
        sections = preview.json()["sections"]
        assert [
            (section["title"], section["level"], section["anchor"], section["content"])
            for section in sections
        ] == [
            ("执行摘要", 2, "执行摘要", "这段正文作为摘要导出。"),
            ("关键发现", 3, "关键发现", "更多正文。"),
            ("执行摘要", 2, "执行摘要-2", "重复标题仍须链接到不同章节。"),
        ]
        report_headings = _HeadingIds()
        report_headings.feed(report_preview.text)
        assert report_headings.ids[1:] == [section["anchor"] for section in sections]

        assert markdown.status_code == plain_text.status_code == 200
        assert markdown.headers["content-disposition"].endswith(".md\"")
        assert plain_text.headers["content-disposition"].endswith(".txt\"")
        assert "text/markdown" in markdown.headers["content-type"]
        assert "text/plain" in plain_text.headers["content-type"]
        assert "[执行摘要](#执行摘要)" in markdown.text
        assert "  - [关键发现](#关键发现)" in markdown.text
        assert "[执行摘要](#执行摘要-2)" in markdown.text
        assert "这段正文作为摘要导出。" in markdown.text
        assert "  - 关键发现" in plain_text.text
        assert "这段正文作为摘要导出。" in plain_text.text

