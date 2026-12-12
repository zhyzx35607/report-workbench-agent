#!/usr/bin/env python3
"""通过已启动的本地应用验证 CSV 图表从上传、保存到导出的完整流程。"""
from __future__ import annotations

from io import BytesIO
import os
import socket
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from uuid import uuid4

import httpx
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from report_workbench_agent.cli_i18n import ChineseArgumentParser


CSV_PATH = ROOT / "examples" / "report-chart-blocks" / "synthetic-sales.csv"


class ChartExportReader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.charts: list[dict] = []
        self.chart: dict | None = None
        self.table: list[list[str]] | None = None
        self.row: list[str] | None = None
        self.cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "figure" and "report-chart-block" in attributes.get("class", "").split():
            self.chart = {"tables": [], "svg": False}
            self.charts.append(self.chart)
        elif self.chart is not None and tag == "svg":
            self.chart["svg"] = True
        elif self.chart is not None and tag == "table":
            self.table = []
        elif self.table is not None and tag == "tr":
            self.row = []
        elif self.row is not None and tag in {"th", "td"}:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"th", "td"} and self.cell is not None and self.row is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None and self.chart is not None:
            self.chart["tables"].append(self.table)
            self.table = None
        elif tag == "figure":
            self.chart = None


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def start_server(data_dir: Path, port: int) -> subprocess.Popen:
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith("REPORT_MODEL_")
    }
    environment["REPORT_DATA_DIR"] = str(data_dir)
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "report_workbench.app:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "error"],
        cwd=ROOT, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )


def wait_for_server(process: subprocess.Popen, base_url: str):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("本地应用未能启动")
        try:
            response = httpx.get(base_url, timeout=1)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise RuntimeError("等待本地应用启动超时")


def stop_server(process: subprocess.Popen):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def upload_chart(client: httpx.Client, content: bytes, **settings) -> dict:
    response = client.post(
        "/api/chart-blocks/preview",
        files={"file": (CSV_PATH.name, content, "text/csv")},
        data=settings,
    )
    response.raise_for_status()
    result = response.json()
    assert result["row_count"] == 10
    assert result["columns"] == ["日期", "区域", "销售额", "订单数"]
    assert result["block"] and "<svg" in result["svg"]
    return result["block"]


def main():
    parser = ChineseArgumentParser(description="启动本地报告应用，验证 CSV 图表上传、保存、重开与导出。")
    parser.parse_args()
    csv_content = CSV_PATH.read_bytes()
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory(prefix=".smoke-report-chart-blocks-", dir=ROOT) as temporary:
        temporary_path = Path(temporary)
        data_dir = temporary_path / "data"
        exported_html_path = temporary_path / "导出报告.html"
        server = start_server(data_dir, port)
        try:
            wait_for_server(server, base_url)
            workspace = str(uuid4())
            headers = {"X-Workspace-Id": workspace}
            with httpx.Client(base_url=base_url, headers=headers, timeout=30) as client:
                page = client.get("/").text
                assert "/static/chart-blocks.js" in page and "report-chart-block-editor" in page

                created = client.post("/api/jobs", json={
                    "title": "合成销售报告",
                    "mode": "rules",
                    "instruction": "整理合成销售数据。",
                    "sources": [{
                        "name": "合成销售说明.md", "kind": "md",
                        "content": "# 合成销售数据\n\n此报告用于验证 CSV 图表区块保存和导出。",
                    }],
                })
                created.raise_for_status()
                report_id = created.json()["id"]
                deadline = time.monotonic() + 30
                report = None
                while time.monotonic() < deadline:
                    report = client.get(f"/api/jobs/{report_id}").json()
                    if report["status"] in {"completed", "failed", "cancelled"}:
                        break
                    time.sleep(0.2)
                assert report and report["status"] == "completed", report

                sales = upload_chart(
                    client, csv_content, category_column="区域", value_column="销售额",
                    aggregation="sum", sort_order="value_desc", chart_type="bar",
                    title="各区域销售额", unit="元", description="按区域求和，单位为元。",
                )
                counts = upload_chart(
                    client, csv_content, category_column="区域", value_column="销售额",
                    aggregation="count", sort_order="value_desc", chart_type="line",
                    title="各区域销售记录数", unit="笔", description="按区域统计有销售额的记录数。",
                )
                expected_sales = {"华南": "4100", "华东": "3470", "华北": "2200"}
                expected_counts = {"华南": "4", "华东": "3", "华北": "3"}
                assert {row["category"]: row["value"] for row in sales["rows"]} == expected_sales
                assert {row["category"]: row["value"] for row in counts["rows"]} == expected_counts

                sales["title"] = "十月各区域销售额"
                counts["title"] = "十月各区域销售记录数"
                edited = client.patch(f"/api/jobs/{report_id}", json={
                    "title": "合成销售报告",
                    "markdown": report["markdown"],
                    "chart_blocks": [sales, counts],
                })
                edited.raise_for_status()
                assert len(edited.json()["chart_blocks"]) == 2

            stop_server(server)
            server = start_server(data_dir, port)
            wait_for_server(server, base_url)
            with httpx.Client(base_url=base_url, headers=headers, timeout=30) as client:
                reopened = client.get(f"/api/jobs/{report_id}")
                reopened.raise_for_status()
                saved = reopened.json()
                assert [block["title"] for block in saved["chart_blocks"]] == [
                    "十月各区域销售额", "十月各区域销售记录数",
                ]

                html_response = client.get(f"/api/jobs/{report_id}/export/html")
                html_response.raise_for_status()
                exported_html_path.write_text(html_response.text, encoding="utf-8")
                opened_html = exported_html_path.read_text(encoding="utf-8")
                reader = ChartExportReader()
                reader.feed(opened_html)
                assert len(reader.charts) == 2
                assert all(chart["svg"] and chart["tables"] for chart in reader.charts)
                exported_sales = {
                    row[0]: row[1] for row in reader.charts[0]["tables"][0][1:]
                }
                exported_counts = {
                    row[0]: row[1] for row in reader.charts[1]["tables"][0][1:]
                }
                assert exported_sales == {key: value + "元" for key, value in expected_sales.items()}
                assert exported_counts == {key: value + "笔" for key, value in expected_counts.items()}
                assert "按区域求和，单位为元。" in opened_html
                assert "按区域统计有销售额的记录数。" in opened_html

                markdown = client.get(f"/api/jobs/{report_id}/export/md").text
                assert "十月各区域销售额" in markdown and "| 华南 | 4100 |" in markdown
                presentation = client.get(f"/api/jobs/{report_id}/export/pptx")
                presentation.raise_for_status()
                deck = Presentation(BytesIO(presentation.content))
                chart_titles = [
                    shape.text for slide in deck.slides for shape in slide.shapes
                    if getattr(shape, "has_text_frame", False)
                ]
                assert "十月各区域销售额" in chart_titles
                assert "十月各区域销售记录数" in chart_titles

        finally:
            stop_server(server)

    print("通过：应用已启动，CSV 求和柱状图和计数折线图已保存并在重启后重开。")
    print("通过：真实 HTML、Markdown 与 PowerPoint 导出包含正确汇总值和数据说明。")


if __name__ == "__main__":
    main()
