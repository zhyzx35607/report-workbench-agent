from __future__ import annotations

import re

from fastapi.testclient import TestClient

from report_workbench.app import create_app


ACTUAL_CSV = "产品,已完成数量\n青禾点心,120\n南桥咖啡,75\n".encode("utf-8")
TARGET_CSV = "目标产品,计划数量\n青禾点心,100\n南桥咖啡,100\n".encode("utf-8")
DUPLICATE_ACTUAL_CSV = "产品,已完成数量\n青禾点心,120\n青禾点心,5\n".encode("utf-8")
DUPLICATE_TARGET_CSV = "目标产品,计划数量\n青禾点心,100\n青禾点心,5\n".encode("utf-8")


def _files(actual: bytes = ACTUAL_CSV, target: bytes = TARGET_CSV):
    return {
        "actual_file": ("actual.csv", actual, "text/csv"),
        "target_file": ("target.csv", target, "text/csv"),
    }


def _mapping():
    return {
        "actual_key_column": "产品",
        "actual_metric_column": "已完成数量",
        "target_key_column": "目标产品",
        "target_metric_column": "计划数量",
    }


def test_target_attainment_columns_preview_and_markdown_export(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        columns = client.post(
            "/api/target-attainment/columns",
            files=_files(),
        )
        assert columns.status_code == 200, columns.text
        assert columns.json() == {
            "actual_filename": "actual.csv",
            "target_filename": "target.csv",
            "columns": {
                "actual": ["产品", "已完成数量"],
                "target": ["目标产品", "计划数量"],
            },
            "actual_preview": [["青禾点心", "120"], ["南桥咖啡", "75"]],
            "target_preview": [["青禾点心", "100"], ["南桥咖啡", "100"]],
        }

        preview = client.post(
            "/api/target-attainment",
            data=_mapping(),
            files=_files(),
        )
        assert preview.status_code == 200, preview.text
        result = preview.json()
        assert result["actual_filename"] == "actual.csv"
        assert result["target_filename"] == "target.csv"
        assert result["rows"] == [
            {
                "key": "青禾点心",
                "actual": "120",
                "target": "100",
                "actual_present": True,
                "target_present": True,
                "rate": "120",
                "gap": "-20",
                "status": "over_target",
            },
            {
                "key": "南桥咖啡",
                "actual": "75",
                "target": "100",
                "actual_present": True,
                "target_present": True,
                "rate": "75",
                "gap": "25",
                "status": "below_target",
            },
        ]
        assert isinstance(result["markdown"], str)
        assert "青禾点心" in result["markdown"]
        assert "120%" in result["markdown"]
        assert "| 青禾点心 | 120 | 100 | 120% | -20 | 超额完成 |" in result["markdown"]
        assert "| 南桥咖啡 | 75 | 100 | 75% | 25 | 低于目标 |" in result["markdown"]

        markdown = client.post(
            "/api/target-attainment/export.md",
            data=_mapping(),
            files=_files(),
        )
        assert markdown.status_code == 200, markdown.text
        assert markdown.headers["content-type"] == "text/markdown; charset=utf-8"
        assert "attachment;" in markdown.headers["content-disposition"]
        assert ".md" in markdown.headers["content-disposition"]
        assert markdown.text == result["markdown"]


def test_target_attainment_offline_html_export(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        response = client.post(
            "/api/target-attainment/export.html",
            data=_mapping(),
            files=_files(),
        )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert "attachment;" in response.headers["content-disposition"]
    assert ".html" in response.headers["content-disposition"]
    assert "目标完成率与缺口报告" in response.text
    assert "青禾点心" in response.text
    assert "<style>" in response.text
    assert "default-src 'none'" in response.text
    assert not re.search(
        r"(?:src|href)\s*=\s*[\"']?https?://|url\(\s*[\"']?https?://",
        response.text,
        re.IGNORECASE,
    )


def test_target_attainment_rejects_duplicate_keys_with_422(tmp_path):
    duplicate_inputs = (
        _files(actual=DUPLICATE_ACTUAL_CSV),
        _files(target=DUPLICATE_TARGET_CSV),
    )
    with TestClient(create_app(tmp_path)) as client:
        for files in duplicate_inputs:
            response = client.post(
                "/api/target-attainment",
                data=_mapping(),
                files=files,
            )

            assert response.status_code == 422, response.text
            detail = response.json()["detail"]
            assert isinstance(detail, str)
            assert any("\u4e00" <= character <= "\u9fff" for character in detail)
            assert "重复" in detail
