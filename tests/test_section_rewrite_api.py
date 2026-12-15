import json
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench import engine
from report_workbench.app import create_app


REPORT = """## 前言
人工修改后的前言。

## 执行摘要
原摘要依据[^source-1]。

## 风险提示
人工修改后的风险章节。
"""

SOURCES = [
    {"name": "原摘要来源", "url": "https://example.org/source-1"},
    {"name": "改写建议来源", "url": "https://example.org/source-2"},
    {"name": "未引用来源", "url": "https://example.org/source-3"},
]

PROPOSED_MARKDOWN = "改写后的摘要依据[^source-2]。"


def _create_report(client, report_id, workspace_id):
    client.app.state.store.create_template_report(
        report_id, workspace_id, "季度分析报告", REPORT, "section-rewrite-api"
    )
    with client.app.state.store.connect() as connection:
        connection.execute(
            "UPDATE jobs SET sources=? WHERE id=? AND workspace=?",
            (json.dumps(SOURCES, ensure_ascii=False), report_id, workspace_id),
        )


def _model_response(monkeypatch, response=PROPOSED_MARKDOWN):
    calls = []

    async def call_model(instruction, items):
        calls.append((instruction, items))
        return response

    monkeypatch.setattr(engine, "call_model", call_model)
    return calls


def _create_proposal(client, report_id, workspace_id):
    return client.post(
        f"/api/jobs/{report_id}/section-rewrites",
        headers={"X-Workspace-Id": workspace_id},
        json={
            "section_id": "section-2",
            "instructions": "保留核心结论，使用建议来源支持行动建议。",
        },
    )


def test_section_rewrite_proposal_is_workspace_scoped_persisted_and_discardable(
    tmp_path, monkeypatch
):
    workspace_id, other_workspace_id, report_id = str(uuid4()), str(uuid4()), str(uuid4())
    calls = _model_response(monkeypatch)

    with TestClient(create_app(tmp_path)) as client:
        _create_report(client, report_id, workspace_id)
        report_path = f"/api/jobs/{report_id}"
        proposal_path = f"{report_path}/section-rewrites"

        hidden = client.get(
            proposal_path, headers={"X-Workspace-Id": other_workspace_id}
        )
        assert hidden.status_code == 404
        hidden_create = client.post(
            proposal_path,
            headers={"X-Workspace-Id": other_workspace_id},
            json={
                "section_id": "section-2",
                "instructions": "不应触发模型调用。",
            },
        )
        assert hidden_create.status_code == 404
        assert calls == []

        original = client.get(
            report_path, headers={"X-Workspace-Id": workspace_id}
        ).json()
        versions = client.get(
            f"{report_path}/versions", headers={"X-Workspace-Id": workspace_id}
        ).json()["versions"]

        generated = _create_proposal(client, report_id, workspace_id)
        assert generated.status_code == 200, generated.text
        proposal = generated.json()
        assert {
            "id",
            "section_id",
            "section_title",
            "original_markdown",
            "proposed_markdown",
            "sources",
        } <= proposal.keys()
        assert proposal["section_id"] == "section-2"
        assert proposal["section_title"] == "执行摘要"
        assert proposal["original_markdown"] == "原摘要依据[^source-1]。"
        assert proposal["proposed_markdown"] == PROPOSED_MARKDOWN
        assert [(source["name"], source["url"]) for source in proposal["sources"]] == [
            ("改写建议来源", "https://example.org/source-2"),
        ]
        assert len(calls) == 1
        assert "保留核心结论" in calls[0][0]

        persisted = client.get(
            proposal_path, headers={"X-Workspace-Id": workspace_id}
        )
        assert persisted.status_code == 200, persisted.text
        assert persisted.json()["proposal"]["id"] == proposal["id"]

        after_preview = client.get(
            report_path, headers={"X-Workspace-Id": workspace_id}
        ).json()
        after_preview_versions = client.get(
            f"{report_path}/versions", headers={"X-Workspace-Id": workspace_id}
        ).json()["versions"]
        assert after_preview["markdown"] == original["markdown"]
        assert after_preview["updated_at"] == original["updated_at"]
        assert after_preview_versions == versions

        exported_before_apply = client.get(
            f"{report_path}/export/md", headers={"X-Workspace-Id": workspace_id}
        )
        assert exported_before_apply.status_code == 200
        assert PROPOSED_MARKDOWN not in exported_before_apply.text

        discarded = client.post(
            f"{proposal_path}/{proposal['id']}/discard",
            headers={"X-Workspace-Id": workspace_id},
        )
        assert discarded.status_code == 200, discarded.text
        assert discarded.json()["status"] == "discarded"
        assert client.get(report_path, headers={"X-Workspace-Id": workspace_id}).json()[
            "markdown"
        ] == REPORT


def test_applying_section_rewrite_preserves_other_sections_and_survives_restart(
    tmp_path, monkeypatch
):
    workspace_id, report_id = str(uuid4()), str(uuid4())
    _model_response(monkeypatch)
    expected_markdown = """## 前言
人工修改后的前言。

## 执行摘要
改写后的摘要依据[^source-2]。

## 风险提示
人工修改后的风险章节。
"""

    with TestClient(create_app(tmp_path)) as client:
        _create_report(client, report_id, workspace_id)
        generated = _create_proposal(client, report_id, workspace_id)
        assert generated.status_code == 200, generated.text
        proposal = generated.json()

        applied = client.post(
            f"/api/jobs/{report_id}/section-rewrites/{proposal['id']}/apply",
            headers={"X-Workspace-Id": workspace_id},
        )
        assert applied.status_code == 200, applied.text

        report = client.get(
            f"/api/jobs/{report_id}", headers={"X-Workspace-Id": workspace_id}
        ).json()
        assert report["markdown"] == expected_markdown

        exported = client.get(
            f"/api/jobs/{report_id}/export/md",
            headers={"X-Workspace-Id": workspace_id},
        )
        assert exported.status_code == 200, exported.text
        assert "改写后的摘要依据" in exported.text
        assert "改写建议来源" in exported.text
        assert "原摘要来源" not in exported.text
        assert "未引用来源" not in exported.text

    with TestClient(create_app(tmp_path)) as restarted_client:
        restarted = restarted_client.get(
            f"/api/jobs/{report_id}", headers={"X-Workspace-Id": workspace_id}
        )
        assert restarted.status_code == 200, restarted.text
        assert restarted.json()["markdown"] == expected_markdown


def test_section_rewrite_apply_rejects_a_changed_target_without_overwriting_edits(
    tmp_path, monkeypatch
):
    workspace_id, report_id = str(uuid4()), str(uuid4())
    _model_response(monkeypatch)
    edited_markdown = """## 前言
再次人工修改的前言。

## 执行摘要
提案生成后被人工改过的摘要。

## 风险提示
仍然保留的人工风险编辑。
"""

    with TestClient(create_app(tmp_path)) as client:
        _create_report(client, report_id, workspace_id)
        generated = _create_proposal(client, report_id, workspace_id)
        assert generated.status_code == 200, generated.text
        proposal = generated.json()

        edited = client.patch(
            f"/api/jobs/{report_id}",
            headers={"X-Workspace-Id": workspace_id},
            json={
                "title": "季度分析报告",
                "markdown": edited_markdown,
                "chart_blocks": [],
            },
        )
        assert edited.status_code == 200, edited.text

        rejected = client.post(
            f"/api/jobs/{report_id}/section-rewrites/{proposal['id']}/apply",
            headers={"X-Workspace-Id": workspace_id},
        )
        assert rejected.status_code == 409, rejected.text
        current = client.get(
            f"/api/jobs/{report_id}", headers={"X-Workspace-Id": workspace_id}
        ).json()
        assert current["markdown"] == edited_markdown
