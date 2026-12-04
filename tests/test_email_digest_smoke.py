from __future__ import annotations

import subprocess
import sys
from email import policy
from email.parser import BytesParser
from pathlib import Path


def test_fixture_digest_cli_writes_inspected_eml(tmp_path):
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / "digest.eml"
    result = subprocess.run(
        [sys.executable, "-m", "report_workbench_agent.email_digest", "--output", str(output)],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )

    message = BytesParser(policy=policy.default).parsebytes(output.read_bytes())
    assert message.is_multipart()
    assert message.get_content_subtype() == "alternative"
    assert {part.get_content_type() for part in message.walk()} >= {"text/plain", "text/html"}
    assert "Verified email digest" in result.stdout
    html_part = next(part for part in message.walk() if part.get_content_type() == "text/html")
    text_part = next(part for part in message.walk() if part.get_content_type() == "text/plain")
    assert "https://data.example.org/reports/weekly-sales.csv" in html_part.get_content()
    assert "https://reports.example.org/weekly-sales/2027-03-15" in html_part.get_content()
    assert "https://data.example.org/reports/weekly-sales.csv" in text_part.get_content()
    assert "https://reports.example.org/weekly-sales/2027-03-15" in text_part.get_content()
    assert "11 records covering the current and previous reporting weeks." in html_part.get_content()
    assert "11 records covering the current and previous reporting weeks." in text_part.get_content()
    assert "digest-kpi-card" in html_part.get_content()
    assert "display:block !important" in html_part.get_content()
