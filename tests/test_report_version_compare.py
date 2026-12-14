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
