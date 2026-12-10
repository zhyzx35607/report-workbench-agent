#!/usr/bin/env python3
"""通过已启动的本地应用验证报告审阅意见的完整流程。"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "weekly-sales.csv"


def _request(base_url: str, path: str, workspace: str, *, method: str = "GET", body=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        base_url + path,
        data=data,
        method=method,
        headers={
            "X-Workspace-Id": workspace,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            content = response.read().decode("utf-8")
            return response.status, content
    except urllib.error.HTTPError as error:
        content = error.read().decode("utf-8")
        return error.code, content


def _json_request(base_url: str, path: str, workspace: str, *, method: str = "GET", body=None):
    status, content = _request(base_url, path, workspace, method=method, body=body)
    if not 200 <= status < 300:
        raise AssertionError(f"{method} {path} 返回 {status}: {content}")
    return json.loads(content)


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _section_anchor(section: str) -> str:
    normalized = unicodedata.normalize("NFKC", section).lower()
    slug = "-".join(part for part in "".join(
        char if char.isalnum() else " " for char in normalized
    ).split())
    return f"section:heading:{slug or section}"


def _start_server(data_dir: Path):
    port = _free_port()
    env = os.environ.copy()
    env["REPORT_DATA_DIR"] = str(data_dir)
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "report_workbench.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("本地应用未能启动")
        try:
            with urllib.request.urlopen(base_url, timeout=1) as response:
                if response.status == 200:
                    return process, base_url
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    raise RuntimeError("等待本地应用启动超时")


def _wait_for_report(base_url: str, workspace: str, report_id: str):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        report = _json_request(base_url, f"/api/jobs/{report_id}", workspace)
        if report["status"] == "completed":
            return report
        if report["status"] in {"failed", "cancelled"}:
            raise AssertionError(f"示例报告生成失败: {report}")
        time.sleep(0.1)
    raise AssertionError("示例报告未能在 30 秒内完成")


def run_smoke() -> None:
    workspace = str(uuid4())
    with tempfile.TemporaryDirectory(prefix="review-comments-smoke-", dir=ROOT) as temporary:
        process, base_url = _start_server(Path(temporary) / "data")
        try:
            with urllib.request.urlopen(base_url, timeout=5) as response:
                page = response.read().decode("utf-8")
            assert 'id="review-anchor-navigator"' in page
            assert "按章节查看意见" in page

            csv_text = EXAMPLE.read_text(encoding="utf-8")
            report_job = _json_request(
                base_url,
                "/api/jobs",
                workspace,
                method="POST",
                body={
                    "title": "每周销售报告审阅冒烟验证",
                    "mode": "rules",
                    "sources": [{"name": EXAMPLE.name, "kind": "csv", "content": csv_text}],
                },
            )
            report = _wait_for_report(base_url, workspace, report_job["id"])
            headings = [
                line[3:].strip().rstrip("#").strip()
                for line in report["markdown"].splitlines()
                if line.startswith("## ")
            ]
            if not headings:
                raise AssertionError("示例报告没有可审阅的二级章节")
            section = headings[0]
            anchor_id = _section_anchor(section)
            base_path = f"/api/jobs/{report['id']}/review-comments"

            created = _json_request(
                base_url,
                base_path,
                workspace,
                method="POST",
                body={
                    "anchor_type": "section",
                    "anchor_id": anchor_id,
                    "anchor_label": section,
                    "body": "请复核本章节的销售汇总。",
                    "author": "审阅人",
                },
            )
            comment_id = created["id"]
            assert created["anchor_type"] == "section"
            assert created["anchor_id"] == anchor_id
            assert created["anchor_label"] == section
            assert created["status"] == "open"

            replied = _json_request(
                base_url,
                f"{base_path}/{comment_id}/replies",
                workspace,
                method="POST",
                body={"body": "已核对示例数据，汇总正确。", "author": "报告作者"},
            )
            assert len(replied["replies"]) == 1
            assert replied["replies"][0]["author"] == "报告作者"

            resolved = _json_request(
                base_url,
                f"{base_path}/{comment_id}",
                workspace,
                method="PATCH",
                body={"status": "resolved"},
            )
            assert resolved["status"] == "resolved"

            open_result = _json_request(base_url, base_path + "?status=open", workspace)
            all_result = _json_request(base_url, base_path + "?status=all", workspace)
            assert comment_id not in {item["id"] for item in open_result["comments"]}
            saved = next(item for item in all_result["comments"] if item["id"] == comment_id)
            assert saved["anchor_label"] == section
            assert saved["status"] == "resolved"
            assert saved["replies"][0]["body"] == "已核对示例数据，汇总正确。"
            print(f"审阅意见冒烟验证通过：报告 {report['title']}，章节「{section}」")
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == "__main__":
    run_smoke()
