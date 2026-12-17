from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path


def test_variance_brief_cli_compares_csv_files(tmp_path):
    baseline = tmp_path / "基准.csv"
    current = tmp_path / "当前.csv"
    output = tmp_path / "结果"
    baseline.write_text("区域,收入\n华东,10\n华南,20\n", encoding="utf-8")
    current.write_text("区域,收入\n华东,15\n华南,18\n", encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench_agent.variance_brief",
            "compare",
            str(baseline),
            str(current),
            "--metric",
            "收入",
            "--group-by",
            "区域",
            "--out",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )

    assert result.returncode == 0, result.stderr
    assert "变化：3（10%）" in result.stdout
    assert (output / "brief.html").is_file()
    assert (output / "brief.md").is_file()
    assert (output / "contributions.csv").is_file()

    markdown = (output / "brief.md").read_text(encoding="utf-8")
    html = (output / "brief.html").read_text(encoding="utf-8")
    assert "| Baseline · 基准.csv | 30 | 2 |" in markdown
    assert "| Current · 当前.csv | 33 | 2 |" in markdown
    assert "| Change | +3 (10%) | — |" in markdown
    assert "**Reconciliation:** contributions total +3; KPI change is +3." in markdown
    assert "Variance Brief" in html
    assert "Period comparison" in html
    assert "Segment contributions" in html
    assert "华东" in html

    with (output / "contributions.csv").open(encoding="utf-8", newline="") as report_file:
        contributions = list(csv.DictReader(report_file))
    assert len(contributions) == 2
    assert {row["segment"]: row["contribution"] for row in contributions} == {"华东": "5", "华南": "-2"}


def test_variance_brief_help_uses_chinese_argument_parser():
    result = subprocess.run(
        [sys.executable, "-m", "report_workbench_agent.variance_brief", "--help"],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )

    assert result.returncode == 0
    assert "用法：" in result.stdout
    assert "位置参数" in result.stdout
