#!/usr/bin/env python3
"""启动本地应用，验证章节核对清单保存、重开和打印导出。"""
from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

import httpx


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "weekly-sales.csv"
COMPLETED = "已完成项：核对销售汇总"
PENDING = "未完成项：复核来源记录"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def start_server(data_dir: Path, port: int) -> subprocess.Popen:
    environment = os.environ.copy()
    environment["REPORT_DATA_DIR"] = str(data_dir)
    runtime_python = Path(environment.get("TMPDIR", tempfile.gettempdir())) / "venv" / "bin" / "python"
    python = str(runtime_python) if runtime_python.is_file() else sys.executable
    return subprocess.Popen(
        [python, "-m", "uvicorn", "report_workbench.app:app", "--host",
         "127.0.0.1", "--port", str(port), "--log-level", "error"],
        cwd=ROOT, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )


def wait_for_server(process: subprocess.Popen, base_url: str) -> None:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("本地报告应用未能启动")
        try:
            if httpx.get(base_url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise RuntimeError("等待本地报告应用启动超时")


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def main() -> None:
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    workspace = str(uuid4())
    headers = {"X-Workspace-Id": workspace}

    # Keep the temporary database inside the checkout and share it across the restart.
    with tempfile.TemporaryDirectory(prefix=".smoke-report-section-checklist-", dir=ROOT) as temporary:
        data_dir = Path(temporary) / "data"
        server = start_server(data_dir, port)
        try:
            wait_for_server(server, base_url)
            editor = httpx.get(base_url, timeout=10)
            editor.raise_for_status()
            assert 'id="report-checklists"' in editor.text
            assert 'id="report-checklist-filter"' in editor.text
            assert "仅未完成" in editor.text
            app_script = httpx.get(f"{base_url}/static/app.js", timeout=10)
            app_script.raise_for_status()
            assert "function addReportChecklistItem()" in app_script.text

            with httpx.Client(base_url=base_url, headers=headers, timeout=30) as client:
                created = client.post("/api/jobs", json={
                    "title": "每周销售报告",
                    "mode": "rules",
                    "sources": [{
                        "name": EXAMPLE.name,
                        "kind": "csv",
                        "content": EXAMPLE.read_text(encoding="utf-8"),
                    }],
                })
                created.raise_for_status()
                report_id = created.json()["id"]
                deadline = time.monotonic() + 120
                report = None
                while time.monotonic() < deadline:
                    response = client.get(f"/api/jobs/{report_id}")
                    response.raise_for_status()
                    report = response.json()
                    if report["status"] in {"completed", "failed", "cancelled"}:
                        break
                    time.sleep(0.2)
                assert report and report["status"] == "completed", report

                sections = [
                    line.removeprefix("## ").strip()
                    for line in report["markdown"].splitlines()
                    if line.startswith("## ")
                ]
                assert sections, "示例报告没有章节标题"
                checklists = [{"section": sections[0], "items": [
                    {"id": "sales-reviewed", "text": COMPLETED, "completed": True},
                    {"id": "source-checked", "text": PENDING, "completed": False},
                ]}]
                saved = client.patch(f"/api/jobs/{report_id}", json={
                    "title": report["title"],
                    "markdown": report["markdown"],
                    "chart_blocks": report.get("chart_blocks", []),
                    "section_checklists": checklists,
                })
                saved.raise_for_status()
                assert saved.json()["section_checklists"] == checklists

            stop_server(server)
            server = start_server(data_dir, port)
            wait_for_server(server, base_url)
            with httpx.Client(base_url=base_url, headers=headers, timeout=30) as client:
                reopened = client.get(f"/api/jobs/{report_id}")
                reopened.raise_for_status()
                assert reopened.json()["section_checklists"] == checklists

                markdown = client.get(f"/api/jobs/{report_id}/export/md")
                html = client.get(f"/api/jobs/{report_id}/export/html")
                preview = client.get(
                    f"/api/jobs/{report_id}/preview", params={"workspace": workspace}
                )
                print_preview = client.get(
                    f"/api/jobs/{report_id}/print-preview",
                    params={"workspace": workspace},
                )
                for response in (markdown, html, preview, print_preview):
                    response.raise_for_status()
                    assert COMPLETED in response.text and PENDING in response.text
                    assert "完成 1/2" in response.text
                assert "[x] " + COMPLETED in markdown.text
                assert "[ ] " + PENDING in markdown.text
        finally:
            stop_server(server)

    print("章节核对清单实跑冒烟通过：创建、保存、重开、Markdown/HTML 导出和打印预览。")


if __name__ == "__main__":
    main()
