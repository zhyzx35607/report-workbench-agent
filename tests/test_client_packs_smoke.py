from __future__ import annotations

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient

from report_workbench.app import create_app


def test_uploaded_client_packs_preview_and_zip_keep_each_clients_rows(tmp_path):
    root = Path(__file__).resolve().parents[1]
    csv_data = (root / "examples/client_packs/status.csv").read_bytes()
    expected_projects = {
        "Juniper Goods": {"Inventory sync", "Order notifications"},
        "Northstar Studio": {"Website refresh", "Analytics setup"},
        "Riverbank Labs": {"Data migration"},
    }
    form = {
        "client_column": "client",
        "project_column": "project",
        "status_column": "status",
        "note_column": "note",
        "due_column": "due_date",
        "introduction": "This brief reflects the supplied project records.",
    }

    with TestClient(create_app(tmp_path)) as client:
        page = client.get("/")
        assert page.status_code == 200 and 'id="client-packs"' in page.text

        columns = client.post(
            "/api/client-packs/columns",
            files={"file": ("status.csv", csv_data, "text/csv")},
        )
        assert columns.status_code == 200
        assert columns.json()["columns"] == ["client", "project", "status", "note", "due_date"]
        assert columns.json()["row_count"] == 5
        assert [row["source_row"] for row in columns.json()["preview"]] == [2, 3, 4, 5, 6]

        preview = client.post(
            "/api/client-packs/preview",
            data=form,
            files={"file": ("status.csv", csv_data, "text/csv")},
        )
        assert preview.status_code == 200, preview.text
        packs = {pack["client"]: pack for pack in preview.json()["clients"]}
        assert set(packs) == set(expected_projects)
        assert "contenteditable=\"true\"" in packs["Juniper Goods"]["html"]
        assert form["introduction"] in packs["Juniper Goods"]["html"]
        assert packs["Juniper Goods"]["rows"][0]["values"]["note"] == ""
        assert "| Inventory sync | In progress | — | 2026-12-20 |" in packs["Juniper Goods"]["markdown"]

        download = client.post(
            "/api/client-packs/export.zip",
            data=form,
            files={"file": ("status.csv", csv_data, "text/csv")},
        )
        assert download.status_code == 200, download.text
        assert download.headers["content-type"].startswith("application/zip")

    with ZipFile(BytesIO(download.content)) as archive:
        names = archive.namelist()
        expected_names = {
            f"client-{slug}.{extension}"
            for slug in ("juniper-goods", "northstar-studio", "riverbank-labs")
            for extension in ("html", "md")
        }
        assert set(names) == expected_names
        for client_name, projects in expected_projects.items():
            slug = client_name.casefold().replace(" ", "-")
            for extension in ("html", "md"):
                content = archive.read(f"client-{slug}.{extension}").decode("utf-8")
                assert client_name in content
                for own_project in projects:
                    assert own_project in content
                for other_projects in expected_projects.values():
                    for other_project in other_projects - projects:
                        assert other_project not in content
