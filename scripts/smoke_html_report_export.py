#!/usr/bin/env python3
"""Exercise the grouped CSV standalone HTML export over real HTTP."""
from __future__ import annotations

from html.parser import HTMLParser
import os
from pathlib import Path
import re
import sys
import tempfile

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from smoke_grouped_csv_comparison import (
    _available_port,
    _start_server,
    _stop_server,
    _wait_for_server,
)
from report_workbench_agent.offline_html._search import SEARCH_SCRIPT


GROUP = '<script>alert("x")</script> & 华东'
CSV_CONTENT = f"区域,金额\n{GROUP},10\n{GROUP},20\n华南,6\n"
FORM_FIELDS = {"group_column": "区域", "metric_column": "金额"}


class _HtmlInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text_parts: list[str] = []
        self.rows: list[list[str]] = []
        self._row_parts: list[str] | None = None
        self._cell_parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._row_parts = []
        elif tag in {"td", "th"} and self._row_parts is not None:
            self._cell_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self._row_parts is not None and self._cell_parts is not None:
            self._row_parts.append(" ".join(self._cell_parts))
            self._cell_parts = None
        if tag == "tr" and self._row_parts is not None:
            row = [" ".join(cell.split()) for cell in self._row_parts]
            if any(row):
                self.rows.append(row)
            self._row_parts = None

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.text_parts.append(data.strip())
            if self._cell_parts is not None:
                self._cell_parts.append(data.strip())


def _upload(client: httpx.Client, csv_path: Path) -> httpx.Response:
    with csv_path.open("rb") as source:
        return client.post(
            "/api/grouped-csv-summary/export.html",
            data=FORM_FIELDS,
            files={"file": (csv_path.name, source, "text/csv; charset=utf-8")},
        )


def _assert_document(document: str) -> None:
    assert document.lstrip().lower().startswith("<!doctype html>"), "导出内容不是完整 HTML 文档"
    assert '<html lang="zh-CN">' in document, "HTML 文档缺少中文语言声明"
    assert "<title>CSV 分组汇总报告</title>" in document, "HTML 文档缺少标题"
    assert re.search(r"<h1\b[^>]*>CSV 分组汇总报告</h1>", document), "HTML 正文缺少报告标题"
    assert "<style>" in document, "HTML 文档缺少内嵌样式"
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; 华东" in document
    scripts = re.findall(r"<script\b[^>]*>.*?</script\s*>", document, re.IGNORECASE | re.DOTALL)
    assert scripts == [f'<script id="report-search-script">{SEARCH_SCRIPT}</script>'], (
        "HTML 包含非受信脚本"
    )
    assert not re.search(r"<(?:link|iframe|object|embed|img)\b", document, re.IGNORECASE)
    assert not re.search(
        r"(?:src|href)\s*=\s*[\"']?https?://|url\(\s*[\"']?https?://",
        document,
        re.IGNORECASE,
    ), "独立 HTML 引用了外部 HTTP(S) 资源"

    inspector = _HtmlInspector()
    inspector.feed(document)
    visible_text = " ".join(inspector.text_parts)
    assert GROUP in visible_text, "转义后的分组值无法作为可读文本显示"

    expected_rows = {
        (GROUP, "2", "30", "15"),
        ("华南", "1", "6", "6"),
        ("总计", "3", "36", "12"),
    }
    actual_rows = {tuple(row) for row in inspector.rows}
    assert expected_rows <= actual_rows, (expected_rows, actual_rows)


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="grouped-html-export-smoke-", dir=temporary_parent
    ) as temporary:
        temporary_dir = Path(temporary)
        csv_path = temporary_dir / "分组汇总冒烟.csv"
        csv_path.write_text(CSV_CONTENT, encoding="utf-8", newline="")
        data_dir = temporary_dir / "report-data"
        log_path = temporary_dir / "uvicorn.log"
        downloaded_path = temporary_dir / "分组汇总下载.html"
        port = _available_port()
        base_url = f"http://127.0.0.1:{port}"
        process = _start_server(data_dir, log_path, port)
        try:
            _wait_for_server(process, base_url, log_path)
            with httpx.Client(
                base_url=base_url,
                timeout=httpx.Timeout(30, connect=5),
                trust_env=False,
            ) as client:
                page = client.get("/")
                page.raise_for_status()
                assert 'id="grouped-summary-export-html"' in page.text, "页面缺少独立 HTML 导出入口"

                exported = _upload(client, csv_path)
                exported.raise_for_status()
                assert exported.headers.get("content-type", "").startswith("text/html"), (
                    exported.headers
                )
                disposition = exported.headers.get("content-disposition", "")
                assert "attachment" in disposition.lower() and ".html" in disposition.lower(), (
                    disposition
                )
                assert 'filename="grouped-summary.html"' in disposition, disposition

                downloaded_path.write_bytes(exported.content)
                document = downloaded_path.read_text(encoding="utf-8")
                assert downloaded_path.read_bytes() == exported.content, "HTML 下载文件回读不一致"
                _assert_document(document)
        finally:
            _stop_server(process)

    print(
        "分组汇总独立 HTML 冒烟成功：已验证真实 HTTP 附件下载、脚本转义、"
        "分组与总计、以及无外部 HTTP(S) 资源。"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"分组汇总独立 HTML 冒烟失败：{exc}", file=sys.stderr)
        raise
