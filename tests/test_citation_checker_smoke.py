from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_citation_check_reports_reference_problems_by_section_without_saving(tmp_path):
    workspace_id = str(uuid4())
    report_id = str(uuid4())
    original = "# 季度报告\n\n## 销售表现\n原始正文。"
    edited = """# 季度报告

## 销售表现
同比提升[1]。预算数字[99]。资料来源注脚[^source-1]。
错误编号[0]，格式错误[1, nope]。

## 风险提示
风险点依据[2]。

## 参考来源
[1] 销售台账
[2] 审计记录
[3] 未引用的市场资料
"""

    with TestClient(create_app(tmp_path)) as client:
        client.app.state.store.create_template_report(
            report_id, workspace_id, "季度报告", original, "smoke-test"
        )
        headers = {"X-Workspace-Id": workspace_id}
        response = client.post(
            f"/api/jobs/{report_id}/citation-check",
            headers=headers,
            json={"markdown": edited},
        )

        assert response.status_code == 200, response.text
        result = response.json()
        missing = result["missing_references"]
        invalid = result["invalid_citations"]
        unused = result["unused_sources"]

        assert len(missing) == 1
        assert missing[0]["marker"] == "[99]"
        assert missing[0]["section_title"] == "销售表现"
        assert missing[0]["section_id"] == "销售表现"
        assert missing[0]["line"] == 4
        assert len(invalid) == 2
        assert {item["marker"] for item in invalid} == {"[0]", "[1, nope]"}
        assert all(item["section_title"] == "销售表现" for item in invalid)
        assert len(unused) == 1
        assert unused[0]["source_index"] == 3
        assert unused[0]["text"] == "未引用的市场资料"
        assert unused[0]["section_id"] == "参考来源"
        assert result["citation_count"] == 3
        assert not result["ok"]

        corrected = client.post(
            f"/api/jobs/{report_id}/citation-check",
            headers=headers,
            json={"markdown": "# 季度报告\n\n## 销售表现\n同比提升[1]。\n\n## 参考来源\n[1] 销售台账"},
        )
        assert corrected.status_code == 200
        assert corrected.json()["ok"]
        assert corrected.json()["citation_count"] == 1

        # Checking the editor buffer must not save it implicitly.
        saved = client.get(f"/api/jobs/{report_id}", headers=headers)
        assert saved.status_code == 200
        assert saved.json()["markdown"] == original
