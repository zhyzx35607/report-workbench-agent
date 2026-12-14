import json
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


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
            {"title": "正文", "level": 2, "sources": []},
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
