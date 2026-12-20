from __future__ import annotations

import html
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from report_workbench.app import create_app


PREVIOUS_CSV = "区域,销售额\n华东,10\n华东,20\n华南,5\n".encode("utf-8")
CURRENT_CSV = "地区,收入\n华东,35\n华北,3\n华南,5\n".encode("utf-8")


def _csv_files():
    return {
        "previous_file": ("previous.csv", PREVIOUS_CSV, "text/csv"),
        "current_file": ("current.csv", CURRENT_CSV, "text/csv"),
    }


def test_grouped_csv_comparison_uploads_saves_and_exports_report(tmp_path):
    workspace_id = str(uuid4())
    headers = {"X-Workspace-Id": workspace_id}

    with TestClient(create_app(tmp_path)) as client:
        columns = client.post(
            "/api/grouped-csv-comparison/columns",
            files=_csv_files(),
        )

        assert columns.status_code == 200, columns.text
        assert columns.json() == {
            "previous_filename": "previous.csv",
            "current_filename": "current.csv",
            "columns": {
                "previous": ["区域", "销售额"],
                "current": ["地区", "收入"],
            },
            "previous_preview": [["华东", "10"], ["华东", "20"], ["华南", "5"]],
            "current_preview": [["华东", "35"], ["华北", "3"], ["华南", "5"]],
        }

        compared = client.post(
            "/api/grouped-csv-comparison",
            headers=headers,
            data={
                "previous_group_column": "区域",
                "previous_metric_column": "销售额",
                "current_group_column": "地区",
                "current_metric_column": "收入",
                "title": "月度分组对比",
            },
            files=_csv_files(),
        )

        assert compared.status_code == 200, compared.text
        result = compared.json()
        assert result["report_id"]
        assert result["title"] == "月度分组对比"
        assert [row["status"] for row in result["rows"]] == [
            "changed",
            "added",
            "unchanged",
        ]
        assert result["markdown"].startswith("# 月度分组对比\n\n")
        assert "华东" in result["csv"] and "华北" in result["csv"]
        rows = {row["group"]: row for row in result["rows"]}
        assert rows["华东"]["difference"] == "5"
        assert rows["华东"]["change_rate"] == "0.1666666666666666666666666667"
        assert rows["华北"]["difference"] is None
        assert rows["华北"]["change_rate"] is None
        assert "只在一个期间出现的分组不计算差值或变化率" in result["markdown"]

        report = client.get(
            f"/api/jobs/{result['report_id']}",
            headers=headers,
        )
        assert report.status_code == 200, report.text
        assert report.json()["status"] == "completed"
        assert report.json()["title"] == "月度分组对比"
        assert report.json()["markdown"] == result["markdown"]

        preview = client.get(
            f"/api/jobs/{result['report_id']}/preview",
            params={"workspace": workspace_id},
        )
        assert preview.status_code == 200, preview.text
        assert re.search(r"<h1\b[^>]*>月度分组对比</h1>", preview.text)
        assert "华东" in preview.text and "华北" in preview.text

        exported = client.get(
            f"/api/jobs/{result['report_id']}/export/md",
            headers=headers,
        )
        assert exported.status_code == 200, exported.text
        assert exported.headers["content-type"] == "text/markdown; charset=utf-8"
        assert exported.text.startswith("# 月度分组对比\n\n")
        assert result["markdown"].strip() in exported.text
        assert "| 华东 | 30 | 35 | 5 | 16.66666666666666666666666667% | 上升 | 有变化 | 0 | 0 |" in exported.text
        assert "## 新增分组" in exported.text
        assert "| 华北 | 3 | — | 不适用（新增或移除） |" in exported.text

        offline_html = client.get(
            f"/api/jobs/{result['report_id']}/export/offline-html",
            headers=headers,
        )
        assert offline_html.status_code == 200, offline_html.text
        assert "text/html" in offline_html.headers["content-type"]
        assert re.search(r"<h1\b[^>]*>月度分组对比</h1>", offline_html.text)
        assert "华东" in offline_html.text and "16.66666666666666666666666667%" in offline_html.text
        assert "华北" in offline_html.text and "新增分组" in offline_html.text


@pytest.mark.parametrize(
    ("title", "expected_title"),
    [
        ("", "分组 CSV 对比报告"),
        (
            "  季度 *增长* [说明](https://example.invalid) &copy;\n\n<script>意外</script>  ",
            "季度 *增长* [说明](https://example.invalid) &copy; <script>意外</script>",
        ),
    ],
)
def test_grouped_csv_comparison_title_is_visible_single_line_plain_text(
    tmp_path, title, expected_title
):
    workspace_id = str(uuid4())
    headers = {"X-Workspace-Id": workspace_id}
    with TestClient(create_app(tmp_path)) as client:
        compared = client.post(
            "/api/grouped-csv-comparison",
            headers=headers,
            data={
                "previous_group_column": "区域",
                "previous_metric_column": "销售额",
                "current_group_column": "地区",
                "current_metric_column": "收入",
                "title": title,
            },
            files=_csv_files(),
        )
        assert compared.status_code == 200, compared.text
        result = compared.json()
        assert result["title"] == expected_title
        assert result["markdown"].splitlines()[1] == ""
        for path in ("preview", "export/offline-html"):
            response = client.get(
                f"/api/jobs/{result['report_id']}/{path}",
                headers=headers,
                params={"workspace": workspace_id},
            )
            assert response.status_code == 200, response.text
            headings = re.findall(r"<h1\b[^>]*>(.*?)</h1>", response.text)
            assert len(headings) == 1, response.text
            assert html.unescape(headings[0]) == expected_title
            assert not re.search(r"</?(?:script|a|em)\b", headings[0])
