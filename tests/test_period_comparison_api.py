from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


PREVIOUS_CSV = "项目,金额\n南桥咖啡,100\n青禾点心,\n停产礼包,40\n".encode("utf-8")
CURRENT_CSV = "项目,金额\n南桥咖啡,130\n青禾点心,25\n春日礼盒,15\n".encode("utf-8")


def _csv_files():
    return {
        "previous_file": ("上期.csv", PREVIOUS_CSV, "text/csv"),
        "current_file": ("本期.csv", CURRENT_CSV, "text/csv"),
    }


def test_period_comparison_saves_report_and_supports_preview(tmp_path):
    workspace_id = str(uuid4())
    headers = {"X-Workspace-Id": workspace_id}

    with TestClient(create_app(tmp_path)) as client:
        compared = client.post(
            "/api/period-comparison/compare",
            headers=headers,
            data={
                "previous_key_column": "项目",
                "previous_value_column": "金额",
                "current_key_column": "项目",
                "current_value_column": "金额",
                "title": "门店期间对比",
            },
            files=_csv_files(),
        )

        assert compared.status_code == 200, compared.text
        result = compared.json()
        assert result["title"] == "门店期间对比"
        assert result["report_id"]
        coffee_row = next(row for row in result["rows"] if row["key"] == "南桥咖啡")
        assert coffee_row["difference"] == "30"
        assert "数值缺失" in result["markdown"]
        assert "春日礼盒" in result["csv"]

        report = client.get(f"/api/jobs/{result['report_id']}", headers=headers)
        assert report.status_code == 200, report.text
        assert report.json()["status"] == "completed"
        assert report.json()["title"] == result["title"]
        assert report.json()["markdown"] == result["markdown"]

        preview = client.get(
            f"/api/jobs/{result['report_id']}/preview",
            params={"workspace": workspace_id},
        )
        assert preview.status_code == 200, preview.text
        assert "门店期间对比" in preview.text
        assert "南桥咖啡" in preview.text

        other_workspace = client.get(
            f"/api/jobs/{result['report_id']}",
            headers={"X-Workspace-Id": str(uuid4())},
        )
        assert other_workspace.status_code == 404


def test_period_comparison_rejects_title_over_120_characters(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/period-comparison/compare",
            data={
                "previous_key_column": "项目",
                "previous_value_column": "金额",
                "current_key_column": "项目",
                "current_value_column": "金额",
                "title": "标题" * 121,
            },
            files=_csv_files(),
        )

    assert response.status_code == 400
    assert response.json()["detail"] == "报告标题不能超过 120 个字符"
