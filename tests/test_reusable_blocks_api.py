from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_reusable_blocks_crud_search_persistence_and_workspace_isolation(tmp_path):
    workspace = {"X-Workspace-Id": str(uuid4())}
    other_workspace = {"X-Workspace-Id": str(uuid4())}
    source_body = "我们为企业提供数据分析服务。\n\n适用于年度经营报告。"
    updated_body = "## 公司介绍\n\n我们提供持续的数据分析服务。"

    with TestClient(create_app(tmp_path)) as client:
        created = client.post("/api/reusable-blocks", headers=workspace, json={
            "name": "  公司介绍  ", "category": "公司背景", "body": source_body,
        })
        assert created.status_code == 201, created.text
        block = created.json()
        assert block["name"] == "公司介绍"
        assert block["body"] == source_body

        assert client.get("/api/reusable-blocks", headers=workspace,
                          params={"query": "公司背景"}).json()["blocks"] == [block]
        assert client.get("/api/reusable-blocks", headers=workspace,
                          params={"query": "年度经营"}).json()["blocks"] == [block]
        assert client.get("/api/reusable-blocks", headers=other_workspace).json()["blocks"] == []
        assert client.put(f"/api/reusable-blocks/{block['id']}", headers=other_workspace, json={
            "name": "不可跨工作区修改", "category": "其他", "body": "正文",
        }).status_code == 404

        updated = client.put(f"/api/reusable-blocks/{block['id']}", headers=workspace, json={
            "name": "公司介绍（新版）", "category": "公司背景", "body": updated_body,
        })
        assert updated.status_code == 200, updated.text
        assert updated.json()["body"] == updated_body
        assert client.post("/api/reusable-blocks", headers=workspace, json={
            "name": "免责声明", "category": "", "body": "  \n",
        }).status_code == 422

    with TestClient(create_app(tmp_path)) as restarted:
        saved = restarted.get("/api/reusable-blocks", headers=workspace,
                              params={"query": "新版"}).json()["blocks"]
        assert len(saved) == 1
        assert saved[0]["id"] == block["id"]
        assert saved[0]["body"] == updated_body
        assert restarted.get("/api/reusable-blocks", headers=other_workspace).json()["blocks"] == []
        assert restarted.delete(f"/api/reusable-blocks/{block['id']}",
                                headers=other_workspace).status_code == 404
        deleted = restarted.delete(f"/api/reusable-blocks/{block['id']}", headers=workspace)
        assert deleted.status_code == 204
        assert restarted.get("/api/reusable-blocks", headers=workspace).json()["blocks"] == []
