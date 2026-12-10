from report_workbench_agent.section_version_compare import compare_section_versions
import time
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_section_text_comparison_marks_added_removed_and_unchanged_text():
    before = "## 背景\n背景旧内容。\n\n## 结论\n保持稳定。\n这段内容应该删除。\n旧方案持续运行。\n"
    after = "## 背景\n背景新内容。\n\n## 结论\n保持稳定。\n新增内容已经确认。\n新方案现在启动。\n"

    section = compare_section_versions(before, after, "结论", changes_only=True)

    assert section is not None
    assert section["title"] == "结论"
    assert section["status"] == "modified"
    assert len(section["changes"]) == 1
    text_change = section["changes"][0]
    assert text_change["type"] == "text"
    assert text_change["status"] == "modified"

    segments = text_change["segments"]
    assert any(segment["kind"] == "same" and "保持稳定" in segment["text"] for segment in segments)
    assert any(segment["kind"] == "removed" and "删除" in segment["text"] for segment in segments)
    assert any(segment["kind"] == "added" and "新增" in segment["text"] for segment in segments)
    assert any(segment["kind"] == "removed" and "持续运行" in segment["text"] for segment in segments)
    assert any(segment["kind"] == "added" and "现在启动" in segment["text"] for segment in segments)
    assert compare_section_versions(before, after, "不存在的章节") is None


def test_saved_section_comparison_opens_newer_snapshot_for_continued_editing(tmp_path):
    workspace = {"X-Workspace-Id": str(uuid4())}
    with TestClient(create_app(tmp_path)) as client:
        created = client.post("/api/jobs", headers=workspace, json={
            "title": "章节版本比较冒烟报告", "mode": "rules",
            "sources": [{"name": "记录.md", "kind": "md", "content": "本周记录"}],
        })
        assert created.status_code == 202, created.text
        report_id = created.json()["id"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            report = client.get(f"/api/jobs/{report_id}", headers=workspace).json()
            if report["status"] == "completed":
                break
            time.sleep(.01)
        assert report["status"] == "completed"

        title = "章节版本比较冒烟报告"

        def save(name, markdown):
            response = client.patch(f"/api/jobs/{report_id}", headers=workspace, json={
                "title": title, "markdown": markdown, "version_name": name,
            })
            assert response.status_code == 200, response.text

        before = (
            "# 章节版本比较冒烟报告\n\n## 结论\n总体保持稳定。\n"
            "旧方案继续执行。\n待复核的指标保留。\n\n## 附录\n背景资料。\n"
        )
        after = (
            "# 章节版本比较冒烟报告\n\n## 结论\n总体保持稳定。\n"
            "新版方案正式执行。\n新增完成了关键指标复核。\n\n## 附录\n背景资料。\n"
        )
        save("章节初稿", before)
        save("章节修订", after)

        versions = client.get(f"/api/jobs/{report_id}/versions", headers=workspace).json()["versions"]
        by_name = {version["name"]: version for version in versions}
        compared = client.get(
            f"/api/jobs/{report_id}/versions/compare-section",
            headers=workspace,
            params={
                "left": by_name["章节初稿"]["id"],
                "right": by_name["章节修订"]["id"],
                "section": "结论",
                "changes_only": "true",
            },
        )
        assert compared.status_code == 200, compared.text
        result = compared.json()
        assert result["left"]["name"] == "章节初稿"
        assert result["right"]["name"] == "章节修订"
        assert result["left"]["saved_at"] and result["right"]["saved_at"]
        assert len(result["sections"]) == 1
        section = result["sections"][0]
        assert section["title"] == "结论"
        segments = [segment for change in section["changes"] for segment in change.get("segments", [])]
        assert any(segment["kind"] == "same" and "总体保持稳定" in segment["text"] for segment in segments)
        removed_text = "".join(segment["text"] for segment in segments if segment["kind"] == "removed")
        added_text = "".join(segment["text"] for segment in segments if segment["kind"] == "added")
        assert all(text in removed_text for text in ("旧", "继续", "保留"))
        assert all(text in added_text for text in ("新版", "正式", "新增", "关键指标"))

        exported = client.get(
            f"/api/jobs/{report_id}/versions/export.html",
            headers=workspace,
            params={
                "left": by_name["章节初稿"]["id"],
                "right": by_name["章节修订"]["id"],
                "changes_only": "true",
            },
        )
        assert exported.status_code == 200, exported.text
        assert "章节初稿" in exported.text and "章节修订" in exported.text

        snapshot_response = client.get(
            f"/api/jobs/{report_id}/versions/{result['right']['id']}", headers=workspace,
        )
        assert snapshot_response.status_code == 200, snapshot_response.text
        snapshot = snapshot_response.json()
        assert snapshot["markdown"] == after
        continued = snapshot["markdown"].replace("关键指标复核", "核心指标复核并已确认")
        save("继续编辑", continued)

        updated_versions = client.get(
            f"/api/jobs/{report_id}/versions", headers=workspace,
        ).json()["versions"]
        continued_version = next(version for version in updated_versions if version["name"] == "继续编辑")
        continued_snapshot = client.get(
            f"/api/jobs/{report_id}/versions/{continued_version['id']}", headers=workspace,
        )
        assert continued_snapshot.status_code == 200, continued_snapshot.text
        assert continued_snapshot.json()["markdown"] == continued
