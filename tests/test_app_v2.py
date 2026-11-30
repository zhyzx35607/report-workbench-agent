from __future__ import annotations

import base64
import json
import sqlite3
import time
from uuid import uuid4
from zipfile import ZipFile
from io import BytesIO

import pytest

from report_workbench import engine
from report_workbench.app import create_app
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        yield client


@pytest.fixture
def workspace():
    return {"X-Workspace-Id": str(uuid4())}


def payload(kind="csv", content="x,y\na,1\nb,2", **options):
    return {"title": "synthetic test", "mode": "rules",
            "sources": [{"name": "sample." + kind, "kind": kind, "content": content}], **options}


def complete(client, headers, job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}", headers=headers).json()
        if job["status"] in {"completed", "failed", "cancelled"}:
            return job
        time.sleep(.01)
    pytest.fail("job did not reach a terminal state")


def test_config_advertises_all_templates_and_bounds():
    with TestClient(create_app()) as client:
        response = client.get("/api/config")
        assert response.status_code == 200
        assert response.json()["version"] == "2.0.0"
        assert set(response.json()["templates"]) == {"study", "comparison", "overview", "finance", "ab", "risk"}


@pytest.mark.parametrize(("suffix", "content", "kind"), [
    ("json", '[{"x":1}]', "json"),
    ("jsonl", '{"x":1}', "jsonl"),
    ("sheets", '{"One":"x,y\\na,1"}', "sheets"),
])
def test_upload_accepts_tabular_sources(app_client, workspace, suffix, content, kind):
    response = app_client.post("/api/uploads", headers=workspace, files={"file": (f"test.{suffix}", content.encode())})
    assert response.status_code == 200, response.text
    assert response.json()["kind"] == kind


def test_upload_accepts_readonly_sqlite_snapshot(app_client, workspace, tmp_path):
    path = tmp_path / "snapshot.db"
    with sqlite3.connect(path) as db:
        db.execute("create table sample (id integer, amount text)")
        db.execute("insert into sample values (1,'0.10')")
    response = app_client.post("/api/uploads", headers=workspace, files={"file": ("snapshot.sqlite", path.read_bytes())})
    assert response.status_code == 200
    assert response.json()["kind"] == "sqlite"


@pytest.mark.parametrize("name,content", [
    ("bad.json", b'{"bad":'),
    ("bad.jsonl", b'not json'),
    ("bad.sheets", b'[]'),
    ("bad.sqlite", b'not sqlite'),
])
def test_upload_rejects_invalid_structured_source(app_client, workspace, name, content):
    response = app_client.post("/api/uploads", headers=workspace, files={"file": (name, content)})
    assert response.status_code == 422


def test_report_persists_numeric_faithfulness_for_model(monkeypatch, tmp_path, workspace):
    monkeypatch.setenv("REPORT_MODEL_BASE_URL", "http://local.invalid/v1")
    monkeypatch.setenv("REPORT_MODEL_NAME", "fixture")
    from report_workbench import engine
    async def model(*args):
        return "共有 3 条记录，金额为 99。"
    monkeypatch.setattr(engine, "call_model", model)
    with TestClient(create_app(tmp_path)) as client:
        request = payload(content="amount\n3\n", mode="model")
        job_id = client.post("/api/jobs", headers=workspace, json=request).json()["id"]
        job = complete(client, workspace, job_id)
        assert job["status"] == "completed"
        assert job["faithfulness"]["verified"] >= 1
        assert job["faithfulness"]["unverified"] >= 1
        assert "数值忠实度" in job["markdown"]


def test_retry_creates_linked_new_report(app_client, workspace):
    job_id = app_client.post("/api/jobs", headers=workspace, json=payload(content="x,y\na")).json()["id"]
    assert complete(app_client, workspace, job_id)["status"] == "failed"
    result = app_client.post(f"/api/jobs/{job_id}/retry", headers=workspace)
    assert result.status_code == 202
    retry_id = result.json()["id"]
    retried = complete(app_client, workspace, retry_id)
    assert retried["retry_of"] == job_id
    assert retried["status"] == "failed"


def test_retry_is_workspace_scoped(app_client, workspace):
    job_id = app_client.post("/api/jobs", headers=workspace, json=payload(content="x,y\na")).json()["id"]
    complete(app_client, workspace, job_id)
    assert app_client.post(f"/api/jobs/{job_id}/retry", headers={"X-Workspace-Id": str(uuid4())}).status_code == 404


def test_retry_limit_rejected():
    with pytest.raises(Exception):
        engine.ReportRequest(**payload(retries=3))


def test_batch_dependency_cycle_rejected():
    with pytest.raises(Exception):
        engine.BatchRequest(**payload(templates=["study", "comparison"],
            dependencies={"study": ["comparison"], "comparison": ["study"]}))


def test_batch_dependency_unknown_template_rejected():
    with pytest.raises(Exception):
        engine.BatchRequest(**payload(templates=["study"], dependencies={"study": ["risk"]}))


def test_batch_dependency_orders_dependent_job(app_client, workspace):
    request = payload(templates=["risk", "study"], dependencies={"risk": ["study"]})
    response = app_client.post("/api/batches", headers=workspace, json=request)
    assert response.status_code == 202, response.text
    batch = app_client.get(f"/api/batches/{response.json()['id']}", headers=workspace).json()
    jobs = batch["jobs"]
    study = next(j for j in jobs if j["template"] == "study")
    risk = next(j for j in jobs if j["template"] == "risk")
    assert risk["dependencies"] == [study["id"]]
    assert complete(app_client, workspace, study["id"])["status"] == "completed"
    assert complete(app_client, workspace, risk["id"])["status"] == "completed"


def test_six_template_batch_accepted(app_client, workspace):
    response = app_client.post("/api/batches", headers=workspace, json=payload(templates=["study", "comparison", "overview", "finance", "ab", "risk"]))
    assert response.status_code == 202, response.text


def test_independent_chart_catalog_and_svg_endpoint(app_client, workspace):
    job_id = app_client.post("/api/jobs", headers=workspace, json=payload()).json()["id"]
    job = complete(app_client, workspace, job_id)
    assert job["status"] == "completed"
    charts = app_client.get(f"/api/jobs/{job_id}/charts", headers=workspace).json()
    assert charts
    response = app_client.get(f"/api/jobs/{job_id}/charts/{charts[0]['id']}.svg?theme=dark", headers=workspace)
    assert response.status_code == 200 and response.headers["content-type"].startswith("image/svg+xml")
    assert 'data-theme="dark"' in response.text


def test_chart_download_rejects_invalid_theme_and_workspace(app_client, workspace):
    job_id = app_client.post("/api/jobs", headers=workspace, json=payload()).json()["id"]
    complete(app_client, workspace, job_id)
    assert app_client.get(f"/api/jobs/{job_id}/charts/1.svg?theme=sepia", headers=workspace).status_code == 422
    assert app_client.get(f"/api/jobs/{job_id}/charts/1.svg", headers={"X-Workspace-Id": str(uuid4())}).status_code == 404


def test_history_exposes_retry_and_attempt_metadata(app_client, workspace):
    job_id = app_client.post("/api/jobs", headers=workspace, json=payload()).json()["id"]
    complete(app_client, workspace, job_id)
    item = next(row for row in app_client.get("/api/jobs", headers=workspace).json() if row["id"] == job_id)
    assert item["attempt"] == 1 and item["retry_of"] is None
