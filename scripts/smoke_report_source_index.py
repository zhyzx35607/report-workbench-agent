#!/usr/bin/env python3
"""通过真实 rules 报告验证按章节导出来源清单。"""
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
SOURCES = [
    {
        "name": "第一份材料",
        "url": "https://example.org/source-one",
        "kind": "md",
        "content": "这段资料只用于验证第一章来源归属，引用第一份来源 [^source-1]。",
    },
    {
        "name": "第二份材料",
        "url": "https://example.org/source-two",
        "kind": "md",
        "content": "这段资料只用于验证第二章来源归属，引用第二份来源 [^source-2]。",
    },
]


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
        [
            python,
            "-m",
            "uvicorn",
            "report_workbench.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "error",
        ],
        cwd=ROOT,
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )


def wait_for_server(process: subprocess.Popen, base_url: str) -> None:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            _, stderr = process.communicate()
            raise RuntimeError(f"本地报告应用启动失败：{stderr.strip() or '未输出错误信息'}")
        try:
            response = httpx.get(base_url, timeout=1)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise RuntimeError("等待本地报告应用启动超时")


def stop_server(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def wait_for_report(client: httpx.Client, report_id: str) -> dict:
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{report_id}")
        response.raise_for_status()
        report = response.json()
        if report["status"] in {"completed", "failed", "cancelled"}:
            if report["status"] != "completed":
                raise RuntimeError(
                    f"规则报告生成失败：{report.get('error') or report['status']}"
                )
            return report
        time.sleep(0.2)
    raise RuntimeError("等待规则报告生成超时")


def main() -> None:
    workspace = str(uuid4())
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"

    # tempfile.gettempdir() honors TMPDIR when it names a usable directory.
    with tempfile.TemporaryDirectory(prefix="report-source-index-smoke-") as temporary:
        data_dir = Path(temporary) / "data"
        server = start_server(data_dir, port)
        try:
            wait_for_server(server, base_url)
            with httpx.Client(
                base_url=base_url,
                headers={"X-Workspace-Id": workspace},
                timeout=httpx.Timeout(30, connect=5),
            ) as client:
                created = client.post(
                    "/api/jobs",
                    json={
                        "title": "来源清单章节归属实跑验证",
                        "mode": "rules",
                        "template": "study",
                        "sources": SOURCES,
                    },
                )
                assert created.status_code == 202, created.text
                report_id = created.json()["id"]
                report = wait_for_report(client, report_id)
                report_markdown = report["markdown"]
                assert "[^source-1]" in report_markdown
                assert "[^source-2]" in report_markdown

                index_response = client.get(f"/api/jobs/{report_id}/source-index")
                index_response.raise_for_status()
                source_index = index_response.json()
                assert source_index["report_id"] == report_id
                assert source_index["title"] == report["title"]

                first_section_title = "输入 1：第一份材料"
                second_section_title = "输入 2：第二份材料"
                sections = {
                    section.get("title"): section
                    for section in source_index["sections"]
                }
                assert first_section_title in sections, sections.keys()
                assert second_section_title in sections, sections.keys()
                assert sections[first_section_title]["sources"] == [
                    {
                        "source_index": 1,
                        "name": "第一份材料",
                        "url": "https://example.org/source-one",
                    }
                ]
                assert sections[second_section_title]["sources"] == [
                    {
                        "source_index": 2,
                        "name": "第二份材料",
                        "url": "https://example.org/source-two",
                    }
                ]

                markdown_response = client.get(
                    f"/api/jobs/{report_id}/source-index.md"
                )
                markdown_response.raise_for_status()
                assert "text/markdown" in markdown_response.headers["content-type"]
                assert "attachment;" in markdown_response.headers["content-disposition"]
                index_markdown = markdown_response.text

                expected_lines = [
                    f"## {first_section_title}",
                    "- 来源 1：[第一份材料](<https://example.org/source-one>)",
                    f"## {second_section_title}",
                    "- 来源 2：[第二份材料](<https://example.org/source-two>)",
                ]
                markdown_lines = index_markdown.splitlines()
                positions = [markdown_lines.index(line) for line in expected_lines]
                assert positions == sorted(positions), expected_lines
                assert index_markdown.count("https://example.org/source-one") == 1
                assert index_markdown.count("https://example.org/source-two") == 1
        finally:
            stop_server(server)

    print("命令：python scripts/smoke_report_source_index.py")
    print(
        "报告来源清单实跑冒烟通过：rules 报告的两章来源归属正确，"
        "Markdown 下载与 JSON 一致且原始来源链接正确。"
    )


if __name__ == "__main__":
    main()
