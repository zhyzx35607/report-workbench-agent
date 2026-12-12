from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


REPORT = """# 北区月度经营报告

## 区域表现

表格一：经营指标

| 区域 | 收入（万元） | 成本（万元） |
| --- | ---: | ---: |
| 华东 | 120 | 80 |
| 华南 | — | 60 |
| 华北 | 0 | |
| 西南 | 90 | 50 |
"""


def test_real_report_table_chart_preview_links_persist_and_refresh_for_export(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "北区月度经营报告", REPORT, "table-chart-api-smoke"
        )
        marked_response = client.post(
            f"/api/jobs/{report_id}/chart-tables", headers=headers, json={"markdown": REPORT}
        )
        assert marked_response.status_code == 200, marked_response.text
        marked = marked_response.json()
        table = marked["tables"][0]
        assert table["label"] == "经营指标"
        assert table["columns"] == ["区域", "收入（万元）", "成本（万元）"]
        assert table["numeric_columns"] == ["收入（万元）", "成本（万元）"]
        assert "华南" not in table["numeric_columns"]

        config = {
            "markdown": marked["markdown"],
            "source_table_id": table["id"],
            "category_column": "区域",
            "value_column": "收入（万元）",
            "aggregation": "sum",
            "sort_order": "source",
            "chart_type": "line",
            "title": "各区域收入",
            "unit": "万元",
        }
        preview_response = client.post(
            f"/api/jobs/{report_id}/chart-tables/preview", headers=headers, json=config
        )
        assert preview_response.status_code == 200, preview_response.text
        preview = preview_response.json()
        block = preview["block"]
        assert [row["value"] for row in block["rows"]] == ["120", None, "0", "90"]
        assert "未补零" in block["warnings"][0]
        assert preview["svg"].count("<circle") == 3
        assert "华南" in preview["svg"]
        assert "无法绘制图表" not in preview["svg"]

        bar = client.post(
            f"/api/jobs/{report_id}/chart-tables/preview", headers=headers,
            json={**config, "chart_type": "bar"},
        )
        assert bar.status_code == 200 and "<rect" in bar.json()["svg"]
        svg = bar.json()["svg"]
        assert svg.count("</title></rect>") == 3
        assert "<title>华东：120万元</title>" in svg and "<title>华北：0万元</title>" in svg
        assert "<title>华南：" not in svg and "折线" not in svg

        saved = client.patch(
            f"/api/jobs/{report_id}", headers=headers,
            json={"title": "北区月度经营报告", "markdown": marked["markdown"], "chart_blocks": [block]},
        )
        assert saved.status_code == 200, saved.text
        source_id = saved.json()["chart_blocks"][0]["source_table_id"]
        assert source_id == table["id"]
        assert f"<!-- report-table:{source_id} -->" in saved.json()["markdown"]
        reopened = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        assert reopened["chart_blocks"][0]["source_table_id"] == source_id

        edited_markdown = reopened["markdown"].replace("华东 | 120", "华东 | 160")
        updated = client.patch(
            f"/api/jobs/{report_id}", headers=headers,
            json={"title": "北区月度经营报告", "markdown": edited_markdown,
                  "chart_blocks": reopened["chart_blocks"]},
        )
        assert updated.status_code == 200, updated.text
        refreshed = updated.json()["chart_blocks"][0]
        assert refreshed["rows"][0]["value"] == "160"
        assert refreshed["source_table_id"] == source_id
        html_export = client.get(f"/api/jobs/{report_id}/export/html", headers=headers)
        assert html_export.status_code == 200
        assert "<svg" in html_export.text and "160" in html_export.text
        assert "<tr><td>华东</td><td>160万元</td><td>1</td></tr>" in html_export.text

    with TestClient(create_app(tmp_path)) as client:
        persisted = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        assert persisted["chart_blocks"][0]["source_table_id"] == source_id
        assert persisted["chart_blocks"][0]["rows"][0]["value"] == "160"
        table_marker = f"<!-- report-table:{source_id} -->"
        assert table_marker in persisted["markdown"]

        markdown_export = client.get(f"/api/jobs/{report_id}/export/md", headers=headers)
        assert markdown_export.status_code == 200, markdown_export.text
        assert table_marker not in markdown_export.text
        assert "| 华东 | 160 | 80 |" in markdown_export.text

        after_export = client.get(f"/api/jobs/{report_id}", headers=headers).json()
        assert after_export["chart_blocks"][0]["source_table_id"] == source_id
        assert table_marker in after_export["markdown"]

        removed = client.patch(
            f"/api/jobs/{report_id}", headers=headers,
            json={"title": "北区月度经营报告", "markdown": persisted["markdown"],
                  "chart_blocks": []},
        )
        assert removed.status_code == 200, removed.text
        expected_markdown = REPORT.replace("华东 | 120", "华东 | 160")
        assert removed.json()["markdown"] == expected_markdown
        assert table_marker not in removed.json()["markdown"]
        assert removed.json()["chart_blocks"] == []


def test_chart_stays_with_its_source_table_between_sections(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    second_table = REPORT[REPORT.index("| 区域"):].replace("120", "186")
    report = f"{REPORT}\n## 次月表现\n\n{second_table}\n## 后续安排\n"
    with TestClient(create_app(tmp_path), headers=headers) as client:
        client.app.state.store.create_template_report(report_id, workspace, "经营报告", report, "multi-table")
        path = f"/api/jobs/{report_id}"
        marked = client.post(f"{path}/chart-tables", json={"markdown": report}).raise_for_status().json()
        ids = [table["id"] for table in marked["tables"]]
        block = client.post(f"{path}/chart-tables/preview", json={
            "markdown": marked["markdown"], "source_table_id": ids[1], "category_column": "区域",
            "value_column": "收入（万元）", "title": "次月收入", "chart_type": "bar",
        }).raise_for_status().json()["block"]
        client.patch(path, json={
            "title": "经营报告", "markdown": marked["markdown"], "chart_blocks": [block],
        }).raise_for_status()

        tables = client.get(f"{path}/tables").raise_for_status().json()["tables"]
        assert [table["source_table_id"] for table in tables] == ids
        assert tables[0]["caption"] == "经营指标"
        html = client.get(f"{path}/export/html").raise_for_status().text
        assert "report-table:" not in html and html.count('<figure class="report-chart-block"') == 1
        table_end = html.index("</table>", html.index("次月表现"))
        assert table_end < html.index("次月收入") < html.index("后续安排")
        assert "华东：186" in html


def test_report_table_chart_preview_rejects_empty_or_removed_sources_in_chinese(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "北区月度经营报告", REPORT, "table-chart-empty-smoke"
        )
        marked = client.post(
            f"/api/jobs/{report_id}/chart-tables", headers=headers,
            json={"markdown": REPORT.replace("120", "—").replace("90", "–")
                  .replace("| 华北 | 0 |", "| 华北 | N/A |")},
        ).json()
        table = marked["tables"][0]
        request = {
            "markdown": marked["markdown"], "source_table_id": table["id"],
            "category_column": "区域", "value_column": "收入（万元）",
            "chart_type": "bar",
        }
        assert table["numeric_columns"] == ["成本（万元）"]
        empty = client.post(
            f"/api/jobs/{report_id}/chart-tables/preview", headers=headers, json=request
        )
        assert empty.status_code == 422
        assert "没有可绘制的数值" in empty.json()["detail"]

        removed = client.post(
            f"/api/jobs/{report_id}/chart-tables/preview", headers=headers,
            json={**request, "source_table_id": "removed-table"},
        )
        assert removed.status_code == 422
        assert "来源表格不存在" in removed.json()["detail"]

        valid_markdown = marked["markdown"].replace("华东 | —", "华东 | 120")
        valid = client.post(
            f"/api/jobs/{report_id}/chart-tables/preview", headers=headers,
            json={**request, "markdown": valid_markdown},
        ).json()["block"]
        saved = client.patch(
            f"/api/jobs/{report_id}", headers=headers,
            json={"title": "来源已删除", "markdown": "# 来源已删除\n\n请补充经营指标。",
                  "chart_blocks": [valid]},
        )
        assert saved.status_code == 200, saved.text
        invalid_block = saved.json()["chart_blocks"][0]
        assert invalid_block["rows"] == [] and invalid_block["row_count"] == 0
        assert "来源表格不存在" in invalid_block["source_error"]
        html_export = client.get(f"/api/jobs/{report_id}/export/html", headers=headers)
        assert "无法绘制图表：来源表格不存在" in html_export.text
        assert "120" not in html_export.text
