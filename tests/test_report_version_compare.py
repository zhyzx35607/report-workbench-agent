import base64
import re
import struct
import time
import zlib
from uuid import uuid4

from fastapi.testclient import TestClient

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

        def save(name, text, amount, image_url=""):
            markdown = ("# 销售复盘\n\n## 结论\n市场{0}\n\n## 明细\n"
                        "| 项目 | 数量 |\n| --- | ---: |\n| 订单 | {1} |\n\n"
                        "## 图片\n{2}\n\n## 附录\n保留内容\n").format(text, amount, image_url)
            response = client.patch(f"/api/jobs/{report_id}", headers=workspace, json={
                "title": "版本对比冒烟报告", "markdown": markdown,
                "chart_blocks": [], "version_name": name,
            })
            assert response.status_code == 200, response.text
            return markdown

        first = save("初稿", "有所扩大", 10)
        old_image = photo((255, 0, 0, 255))
        second = save("数据修订", "持续扩大", 12, f"![现场照片]({old_image})")
        new_image = photo((0, 0, 255, 255))
        third = save("复核完成", "快速扩大", 15, f"![现场照片]({new_image})")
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
        current_after = client.get(f"/api/jobs/{report_id}", headers=workspace).json()
        assert current_after == current_before
        assert current_after["markdown"] == third
        assert client.get(f"/api/jobs/{report_id}/versions", headers=workspace).json()["versions"] == versions
        for endpoint in ("versions", "compare", "versions/export.html", "versions/export.md"):
            response = client.get(f"/api/jobs/{report_id}/{endpoint}",
                                  headers={"X-Workspace-Id": str(uuid4())},
                                  params={"left": by_name["数据修订"], "right": by_name["复核完成"]})
            assert response.status_code == 404
        assert first != second
