from __future__ import annotations

from email import policy
from email.parser import BytesParser

from report_workbench_agent.email_digest import render_digest


def test_renderer_respects_sections_and_escapes_report_content():
    result = render_digest(
        {
            "title": "Q4 <script>alert(1)</script>",
            "summary": "Revenue <img src=x onerror=alert(1)>",
            "kpis": [{"label": "Revenue", "value": "1,100"}],
            "rankings": [{"category": "Clothing", "total": "450"}],
            "sources": [{"name": "Source CSV", "url": "https://example.org/source.csv"}],
        },
        sections=("summary", "sources"),
        theme="ocean",
        recipients=("owner@example.org",),
        scheduled_at="2026-12-04T09:00:00Z",
    )

    message = BytesParser(policy=policy.default).parsebytes(result["eml"])
    html_part = next(part for part in message.walk() if part.get_content_type() == "text/html")
    plain_part = next(part for part in message.walk() if part.get_content_type() == "text/plain")
    html_body = html_part.get_content()
    plain_body = plain_part.get_content()

    assert message["To"] == "owner@example.org"
    assert message["X-Report-Workbench-Scheduled-At"] == "2026-12-04T09:00:00Z"
    assert "<script>" not in html_body and "&lt;script&gt;" in html_body
    assert "<img" not in html_body and "&lt;img" in html_body
    assert "https://example.org/source.csv" in html_body
    assert "Highlights" not in html_body and "Chart · category ranking" not in plain_body
    assert "Revenue <img src=x onerror=alert(1)>" in plain_body


def test_renderer_omits_malformed_source_and_report_urls():
    result = render_digest(
        {
            "title": "Weekly report",
            "sources": [{"name": "Broken source", "url": "http://["}],
        },
        report_url="http://[",
    )

    assert "Broken source" in result["html"]
    assert 'href="http://["' not in result["html"]
    assert "Open full report" not in result["html"]


def test_saved_markdown_uses_a_report_summary_section():
    result = render_digest(
        {
            "title": "Saved report",
            "markdown": (
                "# Saved report\n\n"
                "## 本次记录概况\n\nShort executive commentary.\n\n"
                "## 输入来源\n\nPrivate source details.\n\n"
                "## 图表数据与口径\n\nLong row-level chart data.\n"
            ),
        },
        sections=("summary",),
    )

    assert "Short executive commentary." in result["text"]
    assert "Private source details." not in result["text"]
    assert "Long row-level chart data." not in result["text"]
