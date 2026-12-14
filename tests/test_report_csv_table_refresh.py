from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app
from report_workbench_agent.chart_blocks.tables import ensure_report_table_ids


REPORT = """# 城市运营月报

摘要段落保持原样。

## 客户明细

表格一：待更新客户

| 地区 | 旧字段 | 旧备注 |
| --- | --- | --- |
| 华东 | 旧说明 | 旧数据 |
| 华南 | 旧说明 | 旧数据 |

## 运营指标

第二节说明保持原样。

表格二：运营指标

| 指标 | 数值 |
| --- | ---: |
| 订单 | 42 |

报告尾注保持原样。
"""

CSV_TEXT = r"""地区,说明,备注
北区,"含 | 分隔符、**增长** 和 <核心> & A","代码 `值`\路径"
南区,,空备注
华北,"带,逗号","[新] #重点"
"""


def create_report(client, workspace, report_id, markdown=REPORT):
    client.app.state.store.create_template_report(
        report_id, workspace, "城市运营月报", markdown, "csv-table-refresh-test"
    )
    response = client.get(f"/api/jobs/{report_id}")
    assert response.status_code == 200, response.text
    return response.json()


def report_tables(client, report_id):
    response = client.get(f"/api/jobs/{report_id}/tables")
    assert response.status_code == 200, response.text
    return response.json()["tables"]


def report_versions(client, report_id):
    response = client.get(f"/api/jobs/{report_id}/versions")
    assert response.status_code == 200, response.text
    return response.json()["versions"]


def test_csv_table_refresh_preview_is_read_only_until_confirmed(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path), headers=headers) as client:
        before_job = create_report(client, workspace, report_id)
        before_versions = report_versions(client, report_id)
        tables = report_tables(client, report_id)
        assert len(tables) == 2

        preview_response = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": tables[0]["id"], "csv_text": CSV_TEXT},
        )
        assert preview_response.status_code == 200, preview_response.text
        preview = preview_response.json()
        assert preview["table"]["id"] == tables[0]["id"]
        assert preview["table"]["caption"] == "待更新客户"
        assert preview["headers"] == ["地区", "说明", "备注"]
        assert preview["rows"] == [
            ["北区", "含 | 分隔符、**增长** 和 <核心> & A", "代码 `值`\\路径"],
            ["南区", "", "空备注"],
            ["华北", "带,逗号", "[新] #重点"],
        ]
        assert preview["row_count"] == 3
        assert preview["revision"]

        after_preview = client.get(f"/api/jobs/{report_id}").json()
        assert after_preview["markdown"] == before_job["markdown"]
        assert after_preview["updated_at"] == before_job["updated_at"]
        assert report_versions(client, report_id) == before_versions

        after_cancel = client.get(f"/api/jobs/{report_id}").json()
        assert after_cancel["markdown"] == REPORT
        assert report_versions(client, report_id) == before_versions


def test_csv_table_refresh_replaces_only_selected_table_and_saves_version(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path), headers=headers) as client:
        original_job = create_report(client, workspace, report_id)
        original_tables = report_tables(client, report_id)
        original_versions = report_versions(client, report_id)
        assert len(original_versions) == 1
        assert original_versions[0]["name"] == "初始版本"

        selected_table_id = original_tables[0]["id"]
        preview_response = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": selected_table_id, "csv_text": CSV_TEXT},
        )
        assert preview_response.status_code == 200, preview_response.text
        revision = preview_response.json()["revision"]

        refresh_response = client.post(
            f"/api/jobs/{report_id}/tables/refresh",
            json={
                "table_id": selected_table_id,
                "csv_text": CSV_TEXT,
                "source_name": "区域数据.csv",
                "revision": revision,
            },
        )
        assert refresh_response.status_code == 200, refresh_response.text
        refreshed_job = refresh_response.json()
        assert refreshed_job["markdown"] != original_job["markdown"]
        assert "摘要段落保持原样。" in refreshed_job["markdown"]
        assert "表格一：待更新客户" in refreshed_job["markdown"]
        assert "第二节说明保持原样。" in refreshed_job["markdown"]
        assert "报告尾注保持原样。" in refreshed_job["markdown"]

        refreshed_tables = report_tables(client, report_id)
        assert len(refreshed_tables) == 2
        assert refreshed_tables[0]["headers"] == ["地区", "说明", "备注"]
        assert refreshed_tables[0]["preview"] == [
            ["北区", "含 | 分隔符、**增长** 和 <核心> & A", "代码 `值`\\路径"],
            ["南区", "", "空备注"],
            ["华北", "带,逗号", "[新] #重点"],
        ]
        assert refreshed_tables[1] == original_tables[1]

        versions = report_versions(client, report_id)
        assert len(versions) == len(original_versions) + 1
        assert versions[-1]["name"] == "CSV 更新：区域数据.csv"
        initial_version = client.get(
            f"/api/jobs/{report_id}/versions/{original_versions[0]['id']}"
        )
        assert initial_version.status_code == 200, initial_version.text
        assert initial_version.json()["markdown"] == original_job["markdown"]


def test_csv_table_refresh_rejects_invalid_csv_missing_table_and_stale_revision(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}

    with TestClient(create_app(tmp_path), headers=headers) as client:
        original_job = create_report(client, workspace, report_id)
        original_versions = report_versions(client, report_id)
        tables = report_tables(client, report_id)

        invalid_csv = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": tables[0]["id"], "csv_text": '地区,数值\n北区,"未闭合\n'},
        )
        assert invalid_csv.status_code == 422

        missing_table = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": "table-does-not-exist", "csv_text": CSV_TEXT},
        )
        assert missing_table.status_code == 422

        preview = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": tables[0]["id"], "csv_text": CSV_TEXT},
        )
        assert preview.status_code == 200, preview.text

        concurrent_markdown = original_job["markdown"] + "\n\n并发修改后的段落。\n"
        concurrent_update = client.patch(
            f"/api/jobs/{report_id}",
            json={
                "title": original_job["title"],
                "markdown": concurrent_markdown,
                "chart_blocks": [],
            },
        )
        assert concurrent_update.status_code == 200, concurrent_update.text
        concurrent_versions = report_versions(client, report_id)
        before_stale_refresh = client.get(f"/api/jobs/{report_id}").json()

        stale_refresh = client.post(
            f"/api/jobs/{report_id}/tables/refresh",
            json={
                "table_id": tables[0]["id"],
                "csv_text": CSV_TEXT,
                "source_name": "stale.csv",
                "revision": preview.json()["revision"],
            },
        )
        assert stale_refresh.status_code == 409
        after_stale_refresh = client.get(f"/api/jobs/{report_id}").json()
        assert after_stale_refresh["markdown"] == before_stale_refresh["markdown"]
        assert report_versions(client, report_id) == concurrent_versions
        assert len(concurrent_versions) == len(original_versions) + 1


def test_csv_table_refresh_maps_marker_ids_and_preserves_chart_source(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    markdown = """# 城市运营月报

## 客户明细

表格一：销售额明细

| 地区 | 销售额 |
| --- | ---: |
| 华东 | 42 |
"""
    csv_text = "地区,销售额\n北区,105\n南区,88\n"

    with TestClient(create_app(tmp_path), headers=headers) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "城市运营月报", markdown, "csv-table-marker-test"
        )
        marked_response = client.post(
            f"/api/jobs/{report_id}/chart-tables", json={"markdown": markdown}
        )
        assert marked_response.status_code == 200, marked_response.text
        marked = marked_response.json()
        source_id = marked["tables"][0]["id"]
        chart_preview = client.post(
            f"/api/jobs/{report_id}/chart-tables/preview",
            json={
                "markdown": marked["markdown"],
                "source_table_id": source_id,
                "category_column": "地区",
                "value_column": "销售额",
                "chart_type": "bar",
                "title": "地区销售额",
            },
        )
        assert chart_preview.status_code == 200, chart_preview.text
        saved = client.patch(
            f"/api/jobs/{report_id}",
            json={
                "title": "城市运营月报",
                "markdown": marked["markdown"],
                "chart_blocks": [chart_preview.json()["block"]],
            },
        )
        assert saved.status_code == 200, saved.text

        table, = report_tables(client, report_id)
        assert table["id"] != table["refresh_id"]
        assert table["refresh_id"].startswith("table-")
        assert table["source_table_id"] == source_id
        assert table["section"] == "城市运营月报 / 客户明细"
        assert table["caption"] == "销售额明细"

        preview_response = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": table["refresh_id"], "csv_text": csv_text},
        )
        assert preview_response.status_code == 200, preview_response.text
        preview = preview_response.json()
        assert preview["table"] == {
            "id": table["id"],
            "refresh_id": table["refresh_id"],
            "section": table["section"],
            "caption": table["caption"],
        }

        refresh_response = client.post(
            f"/api/jobs/{report_id}/tables/refresh",
            json={
                "table_id": table["id"],
                "csv_text": csv_text,
                "source_name": "sales.csv",
                "revision": preview["revision"],
            },
        )
        assert refresh_response.status_code == 200, refresh_response.text
        updated = refresh_response.json()
        assert f"<!-- report-table:{source_id} -->" in updated["markdown"]
        assert updated["chart_blocks"][0]["source_table_id"] == source_id
        assert [row["value"] for row in updated["chart_blocks"][0]["rows"]] == ["105", "88"]


def test_csv_table_refresh_maps_marked_ids_to_clean_catalog_and_preserves_markers(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    markdown = """# 城市运营月报

表格一：待更新客户
<!-- report-table:customer-stable-id -->
| 地区 | 数值 |
| --- | --- |
| 华东 | 旧数据 |

表格二：保留指标

| 指标 | 数值 |
| --- | ---: |
| 订单 | 42 |
"""

    with TestClient(create_app(tmp_path), headers=headers) as client:
        create_report(client, workspace, report_id, markdown)
        tables = report_tables(client, report_id)
        assert tables[0]["caption"] == "待更新客户"
        assert tables[0]["source_table_id"] == "customer-stable-id"

        catalog_id_preview = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": tables[0]["id"], "csv_text": CSV_TEXT},
        )
        assert catalog_id_preview.status_code == 200, catalog_id_preview.text
        preview = catalog_id_preview.json()
        assert preview["table"]["caption"] == "待更新客户"

        stable_id_preview = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": tables[0]["source_table_id"], "csv_text": CSV_TEXT},
        )
        assert stable_id_preview.status_code == 200, stable_id_preview.text
        assert stable_id_preview.json()["table"] == preview["table"]

        refreshed = client.post(
            f"/api/jobs/{report_id}/tables/refresh",
            json={
                "table_id": tables[0]["source_table_id"],
                "csv_text": CSV_TEXT,
                "source_name": "客户.csv",
                "revision": preview["revision"],
            },
        )
        assert refreshed.status_code == 200, refreshed.text
        updated_markdown = refreshed.json()["markdown"]
        assert "表格一：待更新客户\n<!-- report-table:customer-stable-id -->" in updated_markdown
        assert "表格二：保留指标" in updated_markdown
        assert "| 指标 | 数值 |" in updated_markdown
        assert report_tables(client, report_id)[0]["caption"] == "待更新客户"


def test_csv_table_refresh_preserves_list_contained_table_structure(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    markdown = ensure_report_table_ids(
        """# 城市运营月报

- 客户数据

  | 地区 | 数值 |
  | --- | --- |
  | 华东 | 旧数据 |

正文保持原样。
"""
    )

    with TestClient(create_app(tmp_path), headers=headers) as client:
        create_report(client, workspace, report_id, markdown)
        tables = report_tables(client, report_id)
        assert len(tables) == 1

        preview = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": tables[0]["id"], "csv_text": CSV_TEXT},
        )
        assert preview.status_code == 200, preview.text
        refreshed = client.post(
            f"/api/jobs/{report_id}/tables/refresh",
            json={
                "table_id": tables[0]["id"],
                "csv_text": CSV_TEXT,
                "source_name": "客户.csv",
                "revision": preview.json()["revision"],
            },
        )
        assert refreshed.status_code == 200, refreshed.text
        updated_markdown = refreshed.json()["markdown"]
        assert "  <!-- report-table:" in updated_markdown
        assert "  | 地区 | 说明 | 备注 |" in updated_markdown
        assert "  | 北区 |" in updated_markdown
        assert "- 客户数据" in updated_markdown
        assert "正文保持原样。" in updated_markdown
        assert len(report_tables(client, report_id)) == 1


def test_csv_table_refresh_uses_catalog_id_for_persistently_marked_table(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    headers = {"X-Workspace-Id": workspace}
    marked_report = REPORT.replace(
        "| 地区 | 旧字段 | 旧备注 |",
        "<!-- report-table:stable-customer-table -->\n| 地区 | 旧字段 | 旧备注 |",
        1,
    )

    with TestClient(create_app(tmp_path), headers=headers) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "城市运营月报", marked_report, "csv-table-refresh-marked-test"
        )
        tables = report_tables(client, report_id)
        assert len(tables) == 2
        assert tables[0]["caption"] == "待更新客户"

        preview = client.post(
            f"/api/jobs/{report_id}/tables/refresh-preview",
            json={"table_id": tables[0]["id"], "csv_text": CSV_TEXT},
        )

        assert preview.status_code == 200, preview.text
        assert preview.json()["table"]["id"] == tables[0]["id"]
        assert preview.json()["table"]["caption"] == "待更新客户"
