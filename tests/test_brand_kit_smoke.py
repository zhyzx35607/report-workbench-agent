import base64
from io import BytesIO
import time
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from report_workbench.app import create_app
from report_workbench_agent.chart_blocks import strip_report_table_ids


EXAMPLE = Path(__file__).parents[1] / "examples" / "weekly-sales.csv"


def test_team_brand_kit_can_be_saved_applied_edited_and_exported(tmp_path):
    workspace = {"X-Workspace-Id": str(uuid4())}
    style = {
        "name": "销售分析团队",
        "cover_title": "团队经营报告",
        "cover_subtitle": "每周销售复盘",
        "cover_text": "内部资料 · 供团队讨论",
        "logo_text": "销售部",
        "footer_text": "销售分析团队 · 内部使用",
        "primary_color": "#236b60",
        "accent_color": "#b88a4a",
    }

    with TestClient(create_app(tmp_path)) as client:
        draft_preview = client.post("/api/brand-kits/preview", headers=workspace, json=style)
        assert draft_preview.status_code == 200, draft_preview.text
        assert "团队经营报告" in draft_preview.text
        assert "销售部" in draft_preview.text
        assert "销售分析团队 · 内部使用" in draft_preview.text

        created_style = client.post("/api/brand-kits", headers=workspace, json=style)
        assert created_style.status_code == 201, created_style.text
        brand_kit_id = created_style.json()["id"]

        changed_style = {**style, "name": "销售与经营分析团队"}
        updated_style = client.put(
            f"/api/brand-kits/{brand_kit_id}", headers=workspace, json=changed_style
        )
        assert updated_style.status_code == 200, updated_style.text
        assert updated_style.json()["name"] == changed_style["name"]
        assert any(
            item["id"] == brand_kit_id
            for item in client.get("/api/brand-kits", headers=workspace).json()
        )
        saved_preview = client.get(
            f"/api/brand-kits/{brand_kit_id}/preview", headers=workspace
        )
        assert saved_preview.status_code == 200, saved_preview.text
        assert "销售与经营分析团队" in saved_preview.text

        created_report = client.post("/api/jobs", headers=workspace, json={
            "title": "本地销售数据周报",
            "mode": "rules",
            "template": "overview",
            "brand_kit_id": brand_kit_id,
            "sources": [{
                "name": EXAMPLE.name,
                "kind": "csv",
                "content": EXAMPLE.read_text(encoding="utf-8"),
            }],
        })
        assert created_report.status_code == 202, created_report.text
        report_id = created_report.json()["id"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            report = client.get(f"/api/jobs/{report_id}", headers=workspace).json()
            if report["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.01)
        assert report["status"] == "completed", report
        original_markdown = report["markdown"]
        assert report["brand_kit"]["id"] == brand_kit_id

        applied = client.post(
            f"/api/jobs/{report_id}/brand-kit", headers=workspace,
            json={"brand_kit_id": brand_kit_id},
        )
        assert applied.status_code == 200, applied.text
        assert applied.json()["markdown"] == original_markdown

        edited_markdown = original_markdown + "\n\n团队补充的报告结论。\n"
        edited_report = client.patch(f"/api/jobs/{report_id}", headers=workspace, json={
            "title": report["title"],
            "markdown": edited_markdown,
            "chart_blocks": report.get("chart_blocks", []),
            "section_checklists": report.get("section_checklists", []),
        })
        assert edited_report.status_code == 200, edited_report.text

        report_style = {**changed_style, "footer_text": "销售分析团队 · 2026 · 内部使用"}
        edited_style = client.put(
            f"/api/jobs/{report_id}/brand-kit", headers=workspace, json=report_style
        )
        assert edited_style.status_code == 200, edited_style.text

        preview = client.get(
            f"/api/jobs/{report_id}/preview",
            params={"workspace": workspace["X-Workspace-Id"]},
        )
        exported = client.get(f"/api/jobs/{report_id}/export/html", headers=workspace)
        for response in (preview, exported):
            assert response.status_code == 200, response.text
            assert "团队经营报告" in response.text
            assert "销售部" in response.text
            assert "销售分析团队 · 2026 · 内部使用" in response.text
            assert "团队补充的报告结论。" in response.text
            assert "report-brand-cover" in response.text
        assert "@media print" in preview.text
        assert "break-inside:avoid;page-break-inside:avoid" in preview.text

        markdown_export = client.get(
            f"/api/jobs/{report_id}/export/md", headers=workspace
        )
        assert markdown_export.status_code == 200, markdown_export.text
        for branded_text in (
            "团队经营报告", "销售与经营分析团队", "每周销售复盘",
            "内部资料 · 供团队讨论", "销售分析团队 · 2026 · 内部使用",
            "团队补充的报告结论。",
        ):
            assert branded_text in markdown_export.text
        assert original_markdown in markdown_export.text

        pptx = client.get(f"/api/jobs/{report_id}/export/pptx", headers=workspace)
        assert pptx.status_code == 200, pptx.text
        deck = Presentation(BytesIO(pptx.content))
        deck_text = "\n".join(
            shape.text
            for slide in deck.slides
            for shape in slide.shapes
            if shape.has_text_frame
        )
        assert "团队经营报告" in deck_text
        assert "销售部" in deck_text
        assert "销售分析团队 · 2026 · 内部使用" in deck_text

        presentation = client.get(
            f"/api/jobs/{report_id}/presentation", headers=workspace
        )
        assert presentation.status_code == 200, presentation.text
        sections = presentation.json()["sections"]
        slide_export = client.post(
            f"/api/jobs/{report_id}/presentation/export",
            headers=workspace,
            json={
                "sections": [
                    {
                        "id": section["id"],
                        "included": True,
                        "slide_title": section["title"],
                        "layout": "standard",
                    }
                    for section in sections
                ]
            },
        )
        assert slide_export.status_code == 200, slide_export.text
        slide_deck = Presentation(BytesIO(slide_export.content))
        slide_text = "\n".join(
            shape.text
            for slide in slide_deck.slides
            for shape in slide.shapes
            if shape.has_text_frame
        )
        assert "团队经营报告" in slide_text
        assert "销售部" in slide_text
        assert "销售分析团队 · 2026 · 内部使用" in slide_text
        assert "团队补充的报告结论。" in slide_text

        reopened = client.get(f"/api/jobs/{report_id}", headers=workspace).json()
        assert strip_report_table_ids(reopened["markdown"]) == edited_markdown
        assert reopened["brand_kit"]["footer_text"] == report_style["footer_text"]

        batch_response = client.post("/api/batches", headers=workspace, json={
            "title": "团队样式批次示例",
            "mode": "rules",
            "templates": ["overview"],
            "brand_kit_id": brand_kit_id,
            "sources": [{
                "name": EXAMPLE.name,
                "kind": "csv",
                "content": EXAMPLE.read_text(encoding="utf-8"),
            }],
        })
        assert batch_response.status_code == 202, batch_response.text
        batch = batch_response.json()
        batch_deadline = time.monotonic() + 5
        while time.monotonic() < batch_deadline:
            batch_job = client.get(
                f"/api/jobs/{batch['job_ids'][0]}", headers=workspace
            ).json()
            if batch_job["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.01)
        assert batch_job["status"] == "completed", batch_job
        batch_zip = client.get(
            f"/api/batches/{batch['id']}/export/zip", headers=workspace
        )
        assert batch_zip.status_code == 200, batch_zip.text
        with ZipFile(BytesIO(batch_zip.content)) as archive:
            batch_markdown = archive.read(f"{batch_job['id']}.md").decode("utf-8")
        for branded_text in (
            "团队经营报告", "销售与经营分析团队", "每周销售复盘",
            "内部资料 · 供团队讨论", "销售分析团队 · 内部使用",
        ):
            assert branded_text in batch_markdown
        assert batch_job["markdown"] in batch_markdown

        pixel_png_bytes = bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02"
            "0000000b4944415478da63fcff1f0003030200efbf95f80000000049454e44ae426082"
        )
        pixel_png = base64.b64encode(pixel_png_bytes).decode("ascii")
        image_style = {
            **report_style,
            "logo_data_url": f"data:image/png;base64,{pixel_png}",
        }
        image_kit = client.put(
            f"/api/jobs/{report_id}/brand-kit", headers=workspace, json=image_style
        )
        assert image_kit.status_code == 200, image_kit.text

        image_export = client.get(f"/api/jobs/{report_id}/export/pptx", headers=workspace)
        assert image_export.status_code == 200, image_export.text
        image_deck = Presentation(BytesIO(image_export.content))
        cover = image_deck.slides[0]
        cover_text = "\n".join(
            shape.text for shape in cover.shapes if shape.has_text_frame
        )
        pictures = [
            shape
            for shape in cover.shapes
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
        ]
        assert len(pictures) == 1
        assert pictures[0].image.blob == pixel_png_bytes
        assert "团队经营报告" in cover_text
        assert "销售部" not in cover_text
