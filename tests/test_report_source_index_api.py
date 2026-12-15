import base64
import json
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app
from report_workbench.engine import Source, metadata


REPORT = """前言依据[^source-1]，重复引用[^source-1]。

## 执行摘要
摘要依据[^source-2]，再次引用[^source-2]。无效引用[^source-99]。

### 细分分析
细分依据[^source-3]，并引用摘要来源[^source-2]。

## 风险提示
风险依据[^source-4]。

正文中的代码标记 `[^source-5]` 和转义标记 \\[^source-5] 不构成引用。

    [^source-6]
"""


SOURCES = [
    {
        "name": "前言数据",
        "url": "https://example.org/intro?lang=zh&year=2026",
    },
    {"name": "摘要数据", "url": "https://example.org/summary"},
    {"name": "细分数据", "url": "https://example.org/detail"},
    {"name": "风险数据", "url": "https://example.org/risks"},
    {"name": "仅在代码中提及", "url": "https://example.org/unused"},
    {"name": "仅在缩进代码块中提及", "url": "https://example.org/indented-code"},
]


def _source_pairs(section):
    return [(source["name"], source["url"]) for source in section["sources"]]


def _paragraph_source_pairs(paragraph):
    return [(source["name"], source["url"]) for source in paragraph["sources"]]


def _create_report_with_sources(client, report_id, workspace_id, sources, original_sources, markdown):
    client.app.state.store.create(
        report_id,
        workspace_id,
        "来源原文测试报告",
        "rules",
        [metadata(source) for source in sources],
        original_sources=original_sources,
    )
    client.app.state.store.update(
        report_id,
        status="completed",
        stage="报告已完成",
        progress=100,
        markdown=markdown,
    )


def test_source_index_groups_valid_deduplicated_sources_by_markdown_section(tmp_path):
    workspace_id, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace_id}

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace_id, "季度报告", REPORT, "source-index-api"
        )
        with client.app.state.store.connect() as connection:
            connection.execute(
                "UPDATE jobs SET sources=? WHERE id=? AND workspace=?",
                (json.dumps(SOURCES, ensure_ascii=False), report_id, workspace_id),
            )

        response = client.get(f"/api/jobs/{report_id}/source-index", headers=headers)
        assert response.status_code == 200, response.text

        sections = response.json()["sections"]
        by_title = {section.get("title"): section for section in sections}
        assert "执行摘要" in by_title
        assert "细分分析" in by_title
        assert "风险提示" in by_title
        assert _source_pairs(by_title["执行摘要"]) == [
            ("摘要数据", "https://example.org/summary"),
        ]
        assert _source_pairs(by_title["细分分析"]) == [
            ("细分数据", "https://example.org/detail"),
            ("摘要数据", "https://example.org/summary"),
        ]
        assert _source_pairs(by_title["风险提示"]) == [
            ("风险数据", "https://example.org/risks"),
        ]
        assert [_paragraph_source_pairs(paragraph) for paragraph in by_title["执行摘要"]["paragraphs"]] == [
            [("摘要数据", "https://example.org/summary")],
        ]
        assert [_paragraph_source_pairs(paragraph) for paragraph in by_title["细分分析"]["paragraphs"]] == [
            [
                ("细分数据", "https://example.org/detail"),
                ("摘要数据", "https://example.org/summary"),
            ],
        ]
        assert [_paragraph_source_pairs(paragraph) for paragraph in by_title["风险提示"]["paragraphs"]] == [
            [("风险数据", "https://example.org/risks")],
        ]

        untitled_sections = [
            section
            for section in sections
            if not section.get("title") and any(
                source["name"] == "前言数据" for source in section["sources"]
            )
        ]
        assert len(untitled_sections) == 1
        assert _source_pairs(untitled_sections[0]) == [
            ("前言数据", "https://example.org/intro?lang=zh&year=2026"),
        ]
        assert [_paragraph_source_pairs(paragraph) for paragraph in untitled_sections[0]["paragraphs"]] == [
            [("前言数据", "https://example.org/intro?lang=zh&year=2026")],
        ]

        all_sources = [source for section in sections for source in section["sources"]]
        all_names = [source["name"] for source in all_sources]
        assert all_names.count("摘要数据") == 2
        assert "仅在代码中提及" not in all_names
        assert "仅在缩进代码块中提及" not in all_names
        assert all(source["name"] != "无效引用" for source in all_sources)

        markdown = client.get(
            f"/api/jobs/{report_id}/source-index.md", headers=headers
        )
        assert markdown.status_code == 200, markdown.text
        assert "attachment;" in markdown.headers["content-disposition"]
        assert markdown.headers["content-disposition"].endswith('.md"')
        assert "text/markdown" in markdown.headers["content-type"]
        assert "## 执行摘要" in markdown.text
        assert "### 细分分析" in markdown.text
        assert "## 风险提示" in markdown.text
        assert "前言数据" in markdown.text
        assert "摘要数据" in markdown.text
        assert "细分数据" in markdown.text
        assert "风险数据" in markdown.text
        assert "[前言数据](<https://example.org/intro?lang=zh&year=2026>)" in markdown.text
        assert "[摘要数据](<https://example.org/summary>)" in markdown.text
        assert "[细分数据](<https://example.org/detail>)" in markdown.text
        assert "[风险数据](<https://example.org/risks>)" in markdown.text
        assert "仅在代码中提及" not in markdown.text
        assert "仅在缩进代码块中提及" not in markdown.text
        assert "https://example.org/unused" not in markdown.text
        assert "https://example.org/indented-code" not in markdown.text


def test_source_index_ignores_oversized_numeric_citation_markers(tmp_path):
    workspace_id, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace_id}
    markdown = f"## 正文\n这个超大编号不是有效来源引用 [^source-{'9' * 5000}]。\n"

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace_id, "超大编号报告", markdown, "source-index-api"
        )

        response = client.get(f"/api/jobs/{report_id}/source-index", headers=headers)

        assert response.status_code == 200, response.text
        assert response.json()["sections"] == [
            {"title": "正文", "level": 2, "sources": [], "paragraphs": []},
        ]


def test_source_index_hides_cross_workspace_reports_and_rejects_incomplete_reports(tmp_path):
    workspace_id, other_workspace_id = str(uuid4()), str(uuid4())
    report_id, incomplete_report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace_id}

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace_id, "私有报告", "## 正文\n引用[^source-1]。", "source-index-api"
        )
        with client.app.state.store.connect() as connection:
            connection.execute(
                "UPDATE jobs SET sources=? WHERE id=? AND workspace=?",
                (json.dumps(SOURCES[:1], ensure_ascii=False), report_id, workspace_id),
            )
        client.app.state.store.create(
            incomplete_report_id, workspace_id, "未完成报告", "rules", []
        )

        hidden = client.get(
            f"/api/jobs/{report_id}/source-index",
            headers={"X-Workspace-Id": other_workspace_id},
        )
        incomplete = client.get(
            f"/api/jobs/{incomplete_report_id}/source-index", headers=headers
        )

        assert hidden.status_code == 404
        assert incomplete.status_code == 409


def test_source_content_endpoint_returns_text_sqlite_and_hides_missing_or_foreign_content(tmp_path):
    workspace_id, other_workspace_id = str(uuid4()), str(uuid4())
    report_id = str(uuid4())
    text_source = Source(
        name="notes.txt",
        kind="txt",
        content="这是保存的原文内容。",
        url="https://example.org/notes",
    )
    sqlite_bytes = b"SQLite format 3\x00saved source snapshot"
    sqlite_source = Source(
        name="snapshot.sqlite",
        kind="sqlite",
        content=base64.b64encode(sqlite_bytes).decode("ascii"),
        url="https://example.org/snapshot",
    )
    missing_source = Source(
        name="external.csv",
        kind="csv",
        content="name,value\nexample,1\n",
        url="https://example.org/external",
    )

    with TestClient(create_app(tmp_path)) as client:
        _create_report_with_sources(
            client,
            report_id,
            workspace_id,
            [text_source, sqlite_source, missing_source],
            [text_source, sqlite_source],
            "## 正文\n文本依据[^source-1]，快照依据[^source-2]，外部来源[^source-3]。",
        )

        index_response = client.get(
            f"/api/jobs/{report_id}/source-index",
            headers={"X-Workspace-Id": workspace_id},
        )
        assert index_response.status_code == 200, index_response.text
        indexed_sources = index_response.json()["sections"][0]["sources"]
        assert indexed_sources[0]["content_url"] == (
            f"/api/jobs/{report_id}/sources/1/content?workspace={workspace_id}"
        )
        assert indexed_sources[1]["content_url"] == (
            f"/api/jobs/{report_id}/sources/2/content?workspace={workspace_id}"
        )
        assert "content_url" not in indexed_sources[2]
        assert indexed_sources[0]["url"] == text_source.url

        text_response = client.get(
            f"/api/jobs/{report_id}/sources/1/content?workspace={workspace_id}"
        )
        assert text_response.status_code == 200
        assert text_response.content == text_source.content.encode("utf-8")
        assert text_response.headers["content-type"] == "text/plain; charset=utf-8"
        assert text_response.headers["x-content-type-options"] == "nosniff"
        assert text_response.headers["cache-control"] == "private, no-store"

        sqlite_response = client.get(
            f"/api/jobs/{report_id}/sources/2/content?workspace={workspace_id}"
        )
        assert sqlite_response.status_code == 200
        assert sqlite_response.content == sqlite_bytes
        assert sqlite_response.headers["content-type"] == "application/octet-stream"
        assert 'attachment; filename="source-2.sqlite"' == sqlite_response.headers[
            "content-disposition"
        ]
        assert sqlite_response.headers["x-content-type-options"] == "nosniff"
        assert sqlite_response.headers["cache-control"] == "private, no-store"

        missing = client.get(
            f"/api/jobs/{report_id}/sources/3/content?workspace={workspace_id}"
        )
        foreign = client.get(
            f"/api/jobs/{report_id}/sources/1/content?workspace={other_workspace_id}"
        )
        assert missing.status_code == 404
        assert foreign.status_code == 404


def test_source_content_endpoint_rejects_incomplete_reports(tmp_path):
    workspace_id, report_id = str(uuid4()), str(uuid4())
    source = Source(name="notes.txt", kind="txt", content="原文")

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create(
            report_id,
            workspace_id,
            "未完成报告",
            "rules",
            [metadata(source)],
            original_sources=[source],
        )

        response = client.get(
            f"/api/jobs/{report_id}/sources/1/content?workspace={workspace_id}"
        )

        assert response.status_code == 409
