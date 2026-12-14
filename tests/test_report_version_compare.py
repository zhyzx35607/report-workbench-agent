import base64
from io import BytesIO
import re
import struct
import time
import zlib
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient
from PIL import Image

from report_workbench.app import create_app


def png(color):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" + bytes(color)))
            + chunk(b"IEND", b""))


def test_three_saved_report_versions_compare_and_export_offline(tmp_path):
    workspace = {"X-Workspace-Id": str(uuid4())}
    with TestClient(create_app(tmp_path)) as client:
        created = client.post("/api/jobs", headers=workspace, json={
            "title": "版本对比冒烟报告", "mode": "rules",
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

        def photo(color):
            uploaded = client.post(f"/api/jobs/{report_id}/resources", headers=workspace,
                                   files={"file": ("照片.png", png(color), "image/png")})
            assert uploaded.status_code == 201, uploaded.text
            return re.search(r"\(([^)]+)\)", uploaded.json()["markdown"]).group(1)

        def save(name, text, amount, image_url="", chart_title="", checklist_text=""):
            markdown = ("# 销售复盘\n\n## 结论\n市场{0}\n\n## 明细\n"
                        "| 项目 | 数量 |\n| --- | ---: |\n| 订单 | {1} |\n\n"
                        "## 图片\n{2}\n\n## 附录\n保留内容\n").format(text, amount, image_url)
            chart_blocks = ([{
                "chart_type": "bar", "title": chart_title, "category_column": "渠道",
                "value_column": "销售额", "aggregation": "sum",
                "rows": [{"category": "旧版渠道", "value": str(amount), "count": 1}],
            }] if chart_title else [])
            section_checklists = ([{
                "section": "结论", "items": [{"text": checklist_text, "completed": True}],
            }] if checklist_text else [])
            response = client.patch(f"/api/jobs/{report_id}", headers=workspace, json={
                "title": "版本对比冒烟报告", "markdown": markdown,
                "chart_blocks": chart_blocks, "section_checklists": section_checklists,
                "version_name": name,
            })
            assert response.status_code == 200, response.text
            return markdown

        first = save("初稿", "有所扩大", 10)
        old_image = photo((255, 0, 0, 255))
        second = save(
            "数据修订", "持续扩大", 12, f"![现场照片]({old_image})",
            "旧版趋势图", "旧版核对项",
        )
        new_image = photo((0, 0, 255, 255))
        third = save(
            "复核完成", "快速扩大", 15, f"![现场照片]({new_image})",
            "新版趋势图", "新版核对项",
        )
        versions = client.get(f"/api/jobs/{report_id}/versions", headers=workspace).json()["versions"]
        assert {version["name"] for version in versions} >= {"初始版本", "初稿", "数据修订", "复核完成"}
        by_name = {version["name"]: version["id"] for version in versions}
        current_before = client.get(f"/api/jobs/{report_id}", headers=workspace).json()

        compared = client.get(f"/api/jobs/{report_id}/compare", headers=workspace, params={
            "left": by_name["数据修订"], "right": by_name["复核完成"], "changes_only": "false",
        }).json()
        sections = {section["title"]: section for section in compared["sections"]}
        changes = [change for section in compared["sections"] for change in section["changes"]]
        assert any(segment["kind"] == "removed" and "持续" in segment["text"]
                   for change in changes for segment in change.get("segments", []))
        changed_cells = next(change["cell_changes"] for change in changes if change["type"] == "table")
        assert any(cell["before"] == "12" and cell["after"] == "15" for cell in changed_cells)
        image_change = next(change for change in changes if change["type"] == "image")
        assert image_change["before_url"] != image_change["after_url"]
        assert sections["附录"]["status"] == "unchanged"

        filtered = client.get(f"/api/jobs/{report_id}/compare", headers=workspace, params={
            "left": by_name["数据修订"], "right": by_name["复核完成"], "changes_only": "true",
        }).json()
        assert all(section["status"] != "unchanged" for section in filtered["sections"])
        # 离线清单使用保存时的图片，即使当前资源已清理也可完整查看。
        with client.app.state.store.connect() as conn:
            conn.execute("DELETE FROM report_resources WHERE report_id=?", (report_id,))
        exported = client.get(f"/api/jobs/{report_id}/versions/export.html", headers=workspace, params={
            "left": by_name["数据修订"], "right": by_name["复核完成"], "changes_only": "true",
        })
        assert exported.status_code == 200
        assert "数据修订" in exported.text and "复核完成" in exported.text
        for color in ((255, 0, 0, 255), (0, 0, 255, 255)):
            assert "data:image/png;base64," + base64.b64encode(png(color)).decode("ascii") in exported.text
        assert "15" in exported.text and "12" in exported.text
        assert "<table>" in exported.text and "changed-cell" in exported.text
        markdown_export = client.get(f"/api/jobs/{report_id}/versions/export.md", headers=workspace, params={
            "left": by_name["数据修订"], "right": by_name["复核完成"], "changes_only": "true",
        })
        assert markdown_export.status_code == 200
        assert markdown_export.headers["content-type"] == "text/markdown; charset=utf-8"
        summary = markdown_export.content.decode("utf-8")
        assert summary == markdown_export.text
        assert "较早版本：`数据修订`" in summary
        assert "较新版本：`复核完成`" in summary
        assert "保存时间：" in summary
        assert "持续" in summary and "快速" in summary
        assert "旧值：`12`" in summary and "新值：`15`" in summary
        assert markdown_export.headers["content-disposition"] == (
            f'attachment; filename="report-change-summary-{report_id[:8]}.md"'
        )
        docx_export = client.get(
            f"/api/jobs/{report_id}/versions/{by_name['数据修订']}/export.docx",
            headers=workspace,
        )
        assert docx_export.status_code == 200
        assert docx_export.headers["content-type"] == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        assert docx_export.headers["content-disposition"] == (
            f'attachment; filename="report-version-{report_id[:8]}-{by_name["数据修订"]}.docx"'
        )
        saved_version = next(version for version in versions if version["id"] == by_name["数据修订"])
        assert docx_export.headers["x-report-version-id"] == saved_version["id"]
        assert docx_export.headers["x-report-version-saved-at"] == saved_version["saved_at"]
        document = Document(BytesIO(docx_export.content))
        exported_text = "\n".join(
            [paragraph.text for paragraph in document.paragraphs]
            + [cell.text for table in document.tables for row in table.rows for cell in row.cells]
        )
        assert "数据修订" in exported_text
        assert saved_version["saved_at"] in exported_text
        assert saved_version["id"] in exported_text
        assert "持续扩大" in exported_text and "快速扩大" not in exported_text
        table_cell_text = [
            cell.text for table in document.tables for row in table.rows for cell in row.cells
        ]
        assert "12" in table_cell_text and "15" not in table_cell_text
        assert "旧版趋势图" in exported_text and "新版趋势图" not in exported_text
        assert "旧版核对项" in exported_text and "新版核对项" not in exported_text
        assert document.tables[0].rows[1].cells[1].text == "12"
        assert any(table.rows[1].cells[0].text == "旧版渠道" for table in document.tables)
        assert len(document.inline_shapes) == 1
        image_part = next(iter(document.part.package.image_parts))
        with Image.open(BytesIO(image_part.blob)) as exported_image:
            assert exported_image.convert("RGB").getpixel((0, 0)) == (255, 0, 0)
        assert client.get(
            f"/api/jobs/{report_id}/versions/{uuid4()}/export.docx", headers=workspace,
        ).status_code == 404
        current_after = client.get(f"/api/jobs/{report_id}", headers=workspace).json()
        assert current_after == current_before
        assert current_after["markdown"] == third
        assert client.get(f"/api/jobs/{report_id}/versions", headers=workspace).json()["versions"] == versions
        for endpoint in ("versions", "compare", "versions/export.html", "versions/export.md"):
            response = client.get(f"/api/jobs/{report_id}/{endpoint}",
                                  headers={"X-Workspace-Id": str(uuid4())},
                                  params={"left": by_name["数据修订"], "right": by_name["复核完成"]})
            assert response.status_code == 404
        wrong_workspace = client.get(
            f"/api/jobs/{report_id}/versions/{by_name['数据修订']}/export.docx",
            headers={"X-Workspace-Id": str(uuid4())},
        )
        assert wrong_workspace.status_code == 404
        assert first != second


def test_restore_saved_report_version_restores_fields_and_archived_resources(tmp_path):
    workspace_id = str(uuid4())
    workspace = {"X-Workspace-Id": workspace_id}
    with TestClient(create_app(tmp_path)) as client:
        created = client.post("/api/jobs", headers=workspace, json={
            "title": "恢复 API 冒烟报告", "mode": "rules",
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

        def upload_image(color):
            response = client.post(
                f"/api/jobs/{report_id}/resources", headers=workspace,
                files={"file": ("版本图片.png", png(color), "image/png")},
            )
            assert response.status_code == 201, response.text
            return re.search(r"\(([^)]+)\)", response.json()["markdown"]).group(1)

        def save(name, title, markdown, chart_title, checklist_text, completed):
            response = client.patch(f"/api/jobs/{report_id}", headers=workspace, json={
                "title": title,
                "markdown": markdown,
                "chart_blocks": [{
                    "chart_type": "bar", "title": chart_title,
                    "category_column": "渠道", "value_column": "销售额",
                    "aggregation": "sum",
                    "rows": [{"category": "线上", "value": "12", "count": 1}],
                }],
                "section_checklists": [{
                    "section": "结论",
                    "items": [{"text": checklist_text, "completed": completed}],
                }],
                "version_name": name,
            })
            assert response.status_code == 200, response.text
            return response.json()

        old_image = upload_image((255, 0, 0, 255))
        target_markdown = f"# 历史报告\n\n![历史图片]({old_image})\n"
        target_report = save("历史版本", "历史标题", target_markdown, "历史趋势图", "历史核对项", True)
        new_image = upload_image((0, 0, 255, 255))
        current_markdown = f"# 当前报告\n\n![当前图片]({new_image})\n"
        current = save("当前版本", "当前标题", current_markdown, "当前趋势图", "当前核对项", False)

        versions = client.get(f"/api/jobs/{report_id}/versions", headers=workspace).json()["versions"]
        target = next(version for version in versions if version["name"] == "历史版本")
        store = client.app.state.store
        target_snapshot = store.report_version(report_id, workspace_id, target["id"])
        old_resource_id = re.search(r"/resources/([^/?#]+)", old_image).group(1)
        with store.connect() as conn:
            removed = conn.execute(
                "DELETE FROM report_resources WHERE id=? AND report_id=? AND workspace=?",
                (old_resource_id, report_id, workspace_id),
            )
            assert removed.rowcount == 1
        assert client.get(old_image).status_code == 404
        current_resources = store.report_resources(report_id, workspace_id)

        restored_response = client.post(
            f"/api/jobs/{report_id}/versions/{target['id']}/restore", headers=workspace,
        )
        assert restored_response.status_code == 200, restored_response.text
        restored = restored_response.json()
        report_fields = ("title", "markdown", "chart_blocks", "section_checklists")
        for field in report_fields:
            assert restored[field] == target_report[field]
        for field in current.keys() - set(report_fields) - {"updated_at"}:
            assert restored[field] == current[field]
        assert restored["updated_at"] > current["updated_at"]
        assert client.get(f"/api/jobs/{report_id}", headers=workspace).json() == restored

        history = client.get(f"/api/jobs/{report_id}/versions", headers=workspace).json()["versions"]
        assert history[:-2] == versions
        before_restore, after_restore = history[-2:]
        assert before_restore["name"] == "恢复前快照"
        assert after_restore["name"] == "恢复：历史版本"
        before_snapshot = client.get(
            f"/api/jobs/{report_id}/versions/{before_restore['id']}", headers=workspace,
        )
        assert before_snapshot.status_code == 200
        after_snapshot = store.report_version(report_id, workspace_id, after_restore["id"])
        for field in report_fields:
            assert before_snapshot.json()[field] == current[field]
            assert after_snapshot[field] == target_report[field]
        archived_before = store.report_version(report_id, workspace_id, before_restore["id"])
        assert archived_before["resources"] == current_resources
        assert after_snapshot["resources"] == target_snapshot["resources"]
        assert store.report_resources(report_id, workspace_id) == target_snapshot["resources"]
        assert store.report_version(report_id, workspace_id, target["id"]) == target_snapshot

        old_resource = client.get(old_image)
        assert old_resource.status_code == 200
        assert old_resource.content == png((255, 0, 0, 255))
        assert client.get(new_image).status_code == 404

        round_trip = client.post(
            f"/api/jobs/{report_id}/versions/{before_restore['id']}/restore", headers=workspace,
        )
        assert round_trip.status_code == 200, round_trip.text
        for field in report_fields:
            assert round_trip.json()[field] == current[field]
        assert client.get(new_image).content == png((0, 0, 255, 255))
        assert client.get(old_image).status_code == 404
        round_trip_history = client.get(
            f"/api/jobs/{report_id}/versions", headers=workspace,
        ).json()["versions"]
        assert round_trip_history[:-2] == history
        assert [version["name"] for version in round_trip_history[-2:]] == [
            "恢复前快照", "恢复：恢复前快照",
        ]


def test_restore_saved_report_version_rejects_foreign_versions_and_unfinished_reports(tmp_path):
    workspace_id, other_workspace_id = str(uuid4()), str(uuid4())
    report_id, other_report_id, foreign_report_id, unfinished_report_id = (
        str(uuid4()) for _ in range(4)
    )
    reports = (
        (report_id, workspace_id),
        (other_report_id, workspace_id),
        (foreign_report_id, other_workspace_id),
    )
    with TestClient(create_app(tmp_path)) as client:
        store = client.app.state.store
        for completed_report_id, completed_workspace_id in reports:
            store.create(completed_report_id, completed_workspace_id, "工作区报告", "rules", [])
            resource_id = str(uuid4())
            store.save_report_resource(completed_report_id, completed_workspace_id, {
                "id": resource_id, "filename": "归档图片.png", "media_type": "image/png",
                "content": png((255, 0, 0, 255)),
            })
            image_url = (
                f"/api/jobs/{completed_report_id}/resources/{resource_id}"
                f"?workspace={completed_workspace_id}"
            )
            store.update(completed_report_id, status="completed", stage="报告已完成", progress=100,
                         markdown=f"## 工作区报告\n\n![归档图片]({image_url})\n")
        store.create(unfinished_report_id, workspace_id, "未完成报告", "rules", [])
        reports += ((unfinished_report_id, workspace_id),)

        def snapshot(saved_report_id, saved_workspace_id):
            return (
                store.get(saved_report_id, saved_workspace_id),
                store.report_versions(saved_report_id, saved_workspace_id),
                store.report_resources(saved_report_id, saved_workspace_id),
            )

        before = {saved_report_id: snapshot(saved_report_id, saved_workspace_id)
                  for saved_report_id, saved_workspace_id in reports}
        target_version_id = before[report_id][1][0]["id"]
        other_version_id = before[other_report_id][1][0]["id"]
        foreign_version_id = before[foreign_report_id][1][0]["id"]
        for requested_report_id, version_id, requested_workspace_id, expected_status in (
            (report_id, str(uuid4()), workspace_id, 404),
            (report_id, other_version_id, workspace_id, 404),
            (report_id, foreign_version_id, workspace_id, 404),
            (report_id, target_version_id, other_workspace_id, 404),
            (foreign_report_id, foreign_version_id, workspace_id, 404),
            (str(uuid4()), target_version_id, workspace_id, 404),
            (unfinished_report_id, target_version_id, workspace_id, 409),
        ):
            rejected = client.post(
                f"/api/jobs/{requested_report_id}/versions/{version_id}/restore",
                headers={"X-Workspace-Id": requested_workspace_id},
            )
            assert rejected.status_code == expected_status, rejected.text
            for saved_report_id, saved_workspace_id in reports:
                assert snapshot(saved_report_id, saved_workspace_id) == before[saved_report_id]
