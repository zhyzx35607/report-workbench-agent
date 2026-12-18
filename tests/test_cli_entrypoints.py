from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("output_format", ["html", "offline-html"])
@pytest.mark.parametrize("markdown", ["", " \t\n\u3000\r\n"])
def test_export_report_cli_rejects_empty_report(tmp_path, output_format, markdown):
    source = tmp_path / "空报告.md"
    output = tmp_path / "导出" / "空报告.html"
    source.write_text(markdown, encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench",
            "export-report",
            str(source),
            "--format",
            output_format,
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )

    assert result.returncode == 2
    assert "报告内容为空，请填写 Markdown 报告后再导出" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
    assert not output.parent.exists()


@pytest.mark.parametrize("output_format", ["html", "offline-html"])
def test_export_report_cli_reports_output_write_failure(tmp_path, output_format):
    source = tmp_path / "报告.md"
    output = tmp_path / "输出.html"
    source.write_text("# 报告\n\n报告正文。\n", encoding="utf-8")
    output.mkdir()

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "report_workbench",
            "export-report",
            str(source),
            "--format",
            output_format,
            "--output",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )

    assert result.returncode == 2
    assert "无法导出报告" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
    assert output.is_dir()
    assert not list(output.iterdir())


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


def test_report_export_help_has_one_chinese_usage_prefix():
    result = subprocess.run(
        [sys.executable, "-m", "report_workbench", "export-report", "--help"],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )

    assert result.returncode == 0
    assert result.stdout.startswith("用法：report-workbench export-report ")
    assert "用法：用法：" not in result.stdout
    assert "--format {html,offline-html}" in result.stdout


def test_report_workbench_template_cli_create_list_and_apply(tmp_path):
    source = tmp_path / "source.md"
    templates = tmp_path / "templates"
    output = tmp_path / "rendered.md"
    source.write_text("# 季度报告\n\n## 经营概况\n\n收入保持增长。\n", encoding="utf-8")

    def run(*arguments):
        return subprocess.run(
            [sys.executable, "-m", "report_workbench", *arguments],
            check=False,
            capture_output=True,
            text=True,
            cwd=Path(__file__).resolve().parents[1],
        )

    created = run("template", "create", "季度经营", "--source", str(source), "--directory", str(templates))
    assert created.returncode == 0, created.stderr
    assert "已创建本地模板：季度经营" in created.stdout

    listed = run("template", "list", "--directory", str(templates))
    assert listed.returncode == 0, listed.stderr
    assert "季度经营" in listed.stdout

    applied = run("template", "apply", "季度经营", "--directory", str(templates))
    assert applied.returncode == 0, applied.stderr
    assert "## 经营概况" in applied.stdout
    assert "收入保持增长。" in applied.stdout

    written = run(
        "template", "apply", "季度经营", "--output", str(output), "--directory", str(templates)
    )
    assert written.returncode == 0, written.stderr
    assert "已生成 Markdown 报告" in written.stdout
    written_report = output.read_text(encoding="utf-8")
    assert written_report.startswith("# 季度报告")
    assert "## 经营概况" in written_report


def test_report_workbench_template_cli_errors_are_actionable_chinese(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "report_workbench", "template", "apply"],
        check=False,
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    )

    assert result.returncode == 2
    assert "请提供模板名称" in result.stderr
    assert "template list" in result.stderr
