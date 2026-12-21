from __future__ import annotations

import csv
import re
import subprocess
import sys
from pathlib import Path

import pytest


_REPORT_WORKBENCH_ROOT = Path(__file__).resolve().parents[1]
_REPORT_WITH_TABLES = """# 经营报告

## 收入

表1：营收表

| 年份 | 金额 |
| --- | ---: |
| 2025 | 12 |

## 支出

表2：支出表

| 部门 | 金额 |
| --- | ---: |
| 运营 | 5 |
"""
_REPORT_WITH_SECTIONS = """# 经营报告

## 概况

经营情况稳定。

### 收入

收入有所增长。

## 风险

暂无重大风险。
"""


def _run_report_workbench(*arguments):
    return subprocess.run(
        [sys.executable, "-m", "report_workbench", *arguments],
        check=False,
        capture_output=True,
        text=True,
        cwd=_REPORT_WORKBENCH_ROOT,
    )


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
    assert "远程图片不会打包" in result.stdout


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


def test_report_tables_cli_lists_tables_in_document_order(tmp_path):
    source = tmp_path / "经营报告.md"
    source.write_text(_REPORT_WITH_TABLES, encoding="utf-8")

    result = _run_report_workbench("report-tables", str(source))

    assert result.returncode == 0, result.stderr
    assert result.stdout.index("第 1 张表：营收表") < result.stdout.index("第 2 张表：支出表")
    assert "章节：经营报告 / 收入" in result.stdout
    assert "表头：年份 | 金额" in result.stdout
    assert "数据行：1" in result.stdout


def test_report_tables_cli_reports_no_tables_without_error(tmp_path):
    source = tmp_path / "无表格.md"
    source.write_text("# 经营报告\n\n只有正文。\n", encoding="utf-8")

    result = _run_report_workbench("report-tables", str(source))

    assert result.returncode == 0
    assert "报告中没有可导出的 Markdown 表格" in result.stdout
    assert "Traceback" not in result.stderr


def test_export_table_csv_cli_exports_one_selected_table(tmp_path):
    source = tmp_path / "经营报告.md"
    output = tmp_path / "csv" / "支出.csv"
    source.write_text(_REPORT_WITH_TABLES, encoding="utf-8")

    result = _run_report_workbench(
        "export-table-csv", str(source), "--table", "2", "--output", str(output)
    )

    assert result.returncode == 0, result.stderr
    assert "已导出第 2 张表为 CSV" in result.stdout
    with output.open(encoding="utf-8-sig", newline="") as exported:
        assert list(csv.reader(exported)) == [["部门", "金额"], ["运营", "5"]]


def test_export_table_csv_cli_exports_all_tables(tmp_path):
    source = tmp_path / "经营报告.md"
    output_dir = tmp_path / "csv"
    source.write_text(_REPORT_WITH_TABLES, encoding="utf-8")

    result = _run_report_workbench(
        "export-table-csv", str(source), "--all", "--output-dir", str(output_dir)
    )

    assert result.returncode == 0, result.stderr
    assert "已导出 2 张表为 CSV" in result.stdout
    exported_files = sorted(output_dir.glob("*.csv"))
    assert len(exported_files) == 2
    with exported_files[0].open(encoding="utf-8-sig", newline="") as exported:
        assert list(csv.reader(exported)) == [["年份", "金额"], ["2025", "12"]]
    with exported_files[1].open(encoding="utf-8-sig", newline="") as exported:
        assert list(csv.reader(exported)) == [["部门", "金额"], ["运营", "5"]]


def test_export_table_csv_cli_rejects_missing_tables_and_invalid_number(tmp_path):
    source = tmp_path / "无表格.md"
    source.write_text("# 经营报告\n\n只有正文。\n", encoding="utf-8")

    no_tables = _run_report_workbench(
        "export-table-csv", str(source), "--table", "1", "--output", str(tmp_path / "1.csv")
    )
    assert no_tables.returncode == 2
    assert "报告中没有可导出的 Markdown 表格" in no_tables.stderr
    assert "Traceback" not in no_tables.stderr

    source.write_text(_REPORT_WITH_TABLES, encoding="utf-8")
    invalid_number = _run_report_workbench(
        "export-table-csv", str(source), "--table", "3", "--output", str(tmp_path / "3.csv")
    )
    assert invalid_number.returncode == 2
    assert "表格序号无效：3" in invalid_number.stderr
    assert "Traceback" not in invalid_number.stderr
    assert not (tmp_path / "3.csv").exists()


def test_export_table_csv_cli_never_overwrites_source_report(tmp_path):
    source = tmp_path / "报告.md"
    original = _REPORT_WITH_TABLES
    source.write_text(original, encoding="utf-8")

    result = _run_report_workbench(
        "export-table-csv", str(source), "--table", "1", "--output", str(source)
    )

    assert result.returncode == 2
    assert "不能覆盖输入 Markdown 报告" in result.stderr
    assert source.read_text(encoding="utf-8") == original


def test_export_all_table_csv_cli_never_overwrites_source_report(tmp_path):
    source = tmp_path / "表格-01.csv"
    original = _REPORT_WITH_TABLES
    source.write_text(original, encoding="utf-8")

    result = _run_report_workbench(
        "export-table-csv", str(source), "--all", "--output-dir", str(tmp_path)
    )

    assert result.returncode == 2
    assert "不能覆盖输入 Markdown 报告" in result.stderr
    assert source.read_text(encoding="utf-8") == original


def test_export_table_csv_cli_help_uses_chinese_argument_parser():
    result = _run_report_workbench("export-table-csv", "--help")

    assert result.returncode == 0
    assert "用法：report-workbench export-table-csv" in result.stdout
    assert "位置参数" in result.stdout
    assert "--table N" in result.stdout
    assert "--output-dir DIR" in result.stdout


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_report_sections_cli_lists_section_numbers_and_titles(tmp_path, encoding):
    source = tmp_path / "经营报告.md"
    source.write_text(_REPORT_WITH_SECTIONS, encoding=encoding)

    result = _run_report_workbench("report-sections", str(source))

    assert result.returncode == 0, result.stderr
    assert "报告：" in result.stdout
    assert result.stdout.index("1. 概况") < result.stdout.index("1.1. 收入")
    assert result.stdout.index("1.1. 收入") < result.stdout.index("2. 风险")


@pytest.mark.parametrize("command", ["report-sections", "export-sections"])
def test_selected_sections_cli_help_is_chinese(command):
    result = _run_report_workbench(command, "--help")

    assert result.returncode == 0
    assert f"用法：report-workbench {command}" in result.stdout
    assert "位置参数" in result.stdout
    assert "选项" in result.stdout
    if command == "export-sections":
        assert "--format {markdown,offline-html}" in result.stdout
        assert "--no-toc" in result.stdout
        assert "选择父章节时包含其子章节" in result.stdout
        assert "不会自动识别或删除所选章节内部的敏感信息" in result.stdout


def test_export_sections_cli_exports_selected_sections_and_reports_path(tmp_path):
    source = tmp_path / "经营报告.md"
    output = tmp_path / "导出" / "选定章节.md"
    source.write_text(_REPORT_WITH_SECTIONS, encoding="utf-8")

    result = _run_report_workbench(
        "export-sections",
        str(source),
        "--section",
        "1",
        "--section",
        "1.1",
        "--output",
        str(output),
    )

    assert result.returncode == 0, result.stderr
    assert "1. 概况" in result.stdout
    assert "1.1. 收入" in result.stdout
    assert f"导出路径：{output}" in result.stdout
    assert "不会自动识别或删除所选章节内部的敏感信息" in result.stdout
    exported = output.read_text(encoding="utf-8")
    assert "# 经营报告" in exported
    assert "**目录**" in exported
    assert "[概况](#概况)" in exported
    assert "[收入](#收入)" in exported
    assert exported.count("经营情况稳定。") == 1
    assert exported.count("收入有所增长。") == 1
    assert "风险" not in exported


@pytest.mark.parametrize("output_format", ["markdown", "offline-html"])
@pytest.mark.parametrize("include_toc", [True, False])
def test_export_sections_cli_preserves_order_content_and_optional_deep_toc(
    tmp_path, output_format, include_toc
):
    source = tmp_path / "经营报告.md"
    output = tmp_path / "导出" / ("精简.md" if output_format == "markdown" else "精简.html")
    markdown = """# 经营报告

导言不可随节选导出。

## 概况

概况正文仅保留一次。

- 完成经营复盘

| 区域 | 收入 |
| --- | ---: |
| 华南 | 20 |

```markdown
## 代码中的伪标题
```

### 收入

收入正文仅保留一次。

#### 地区

地区正文。

##### 城市

城市正文。

###### 明细

明细正文。

## 风险

未选中的风险正文。

## 结语

结语正文仅保留一次。
"""
    source.write_text(markdown, encoding="utf-8-sig")
    original = source.read_bytes()
    options = [] if include_toc else ["--no-toc"]

    result = _run_report_workbench(
        "export-sections", str(source),
        "--section", "3", "--section", "1.1", "--section", "1", "--section", "1",
        "--format", output_format, "--output", str(output), *options,
    )

    assert result.returncode == 0, result.stderr
    assert not result.stderr
    assert source.read_bytes() == original
    exported = output.read_text(encoding="utf-8")
    assert "导言不可随节选导出" not in exported
    assert "未选中的风险正文" not in exported
    assert "风险" not in exported
    assert "[代码中的伪标题]" not in exported
    for text in ("概况正文仅保留一次。", "收入正文仅保留一次。", "结语正文仅保留一次。"):
        assert exported.count(text) == 1
    assert exported.index("概况正文仅保留一次。") < exported.index("收入正文仅保留一次。")
    assert exported.index("收入正文仅保留一次。") < exported.index("结语正文仅保留一次。")
    assert "1.1.1.1.1. 明细" in result.stdout
    assert result.stdout.index("1. 概况") < result.stdout.index("3. 结语")
    assert "2. 风险" not in result.stdout
    titles = ["概况", "收入", "地区", "城市", "明细", "结语"]
    if output_format == "markdown":
        assert "# 经营报告" in exported
        assert "- 完成经营复盘" in exported
        assert "| 华南 | 20 |" in exported
        assert "```markdown\n## 代码中的伪标题\n```" in exported
        assert ("**目录**" in exported) is include_toc
        if include_toc:
            for title in titles:
                assert f"[{title}](#{title})" in exported
    else:
        assert exported.lower().startswith("<!doctype html>")
        assert "<title>经营报告</title>" in exported
        assert '<h1 id="经营报告">经营报告</h1>' in exported
        assert "<table>" in exported and "<td>华南</td>" in exported
        assert "<li>完成经营复盘</li>" in exported
        assert '<code class="language-markdown">## 代码中的伪标题' in exported
        assert 'id="report-search-input"' in exported
        assert 'id="report-search-script"' in exported
        toc = re.search(r'<nav class="report-toc".*?</nav>', exported, flags=re.DOTALL)
        assert (toc is not None) is include_toc
        if include_toc:
            targets = re.findall(r'href="#([^"]+)"', toc.group())
            assert targets == titles
            heading_ids = re.findall(r'<h[1-6] id="([^"]+)"', exported)
            assert set(targets).issubset(heading_ids)


@pytest.mark.parametrize(
    ("option", "message"),
    [
        ("--section", "章节编号"),
        ("--output", "输出路径"),
        ("--format", "导出格式"),
    ],
)
def test_export_sections_cli_missing_option_values_use_chinese(tmp_path, option, message):
    result = _run_report_workbench(
        "export-sections", "报告.md", "--section", "1", "--output", str(tmp_path / "精简.md"), option
    )

    assert result.returncode == 2
    assert f"选项 {option} 需要提供{message}" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout


def test_export_sections_cli_rejects_unknown_format_in_chinese(tmp_path):
    result = _run_report_workbench(
        "export-sections", "报告.md", "--section", "1", "--output", str(tmp_path / "精简.pdf"),
        "--format", "pdf",
    )

    assert result.returncode == 2
    assert "导出格式无效，请选择 markdown 或 offline-html" in result.stderr
    assert "invalid choice" not in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout


@pytest.mark.parametrize(
    ("command", "arguments", "message"),
    [
        ("report-sections", (), "请提供要查看章节的 Markdown 报告文件"),
        (
            "export-sections",
            (),
            "请提供要导出的 Markdown 报告文件、至少一个 --section 章节和 --output 输出路径",
        ),
    ],
)
def test_selected_sections_cli_missing_required_arguments_use_chinese(
    command, arguments, message
):
    result = _run_report_workbench(command, *arguments)

    assert result.returncode == 2
    assert message in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    ("command", "extra_arguments"),
    [
        ("report-sections", ()),
        ("export-sections", ("--section", "1", "--output", "unused.md")),
    ],
)
def test_selected_sections_cli_reports_missing_source_file(tmp_path, command, extra_arguments):
    missing_source = tmp_path / "不存在.md"

    result = _run_report_workbench(command, str(missing_source), *extra_arguments)

    assert result.returncode == 2
    assert "报告文件不存在或不是普通文件" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    ("command", "extra_arguments"),
    [
        ("report-sections", ()),
        ("export-sections", ("--section", "1", "--output", "unused.md")),
    ],
)
def test_selected_sections_cli_rejects_empty_report(tmp_path, command, extra_arguments):
    source = tmp_path / "空报告.md"
    source.write_text(" \t\n\u3000\r\n", encoding="utf-8")

    result = _run_report_workbench(command, str(source), *extra_arguments)

    assert result.returncode == 2
    assert "报告内容为空" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("output_format", ["markdown", "offline-html"])
def test_export_sections_cli_reports_invalid_section_without_writing(tmp_path, output_format):
    source = tmp_path / "经营报告.md"
    output = tmp_path / "invalid.md"
    source.write_text(_REPORT_WITH_SECTIONS, encoding="utf-8")

    result = _run_report_workbench(
        "export-sections", str(source), "--section", "9", "--output", str(output),
        "--format", output_format,
    )

    assert result.returncode == 2
    assert "无法导出所选章节" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


@pytest.mark.parametrize("output_format", ["markdown", "offline-html"])
def test_export_sections_cli_reports_output_write_failure(tmp_path, output_format):
    source = tmp_path / "经营报告.md"
    output = tmp_path / "输出.md"
    source.write_text(_REPORT_WITH_SECTIONS, encoding="utf-8")
    output.mkdir()

    result = _run_report_workbench(
        "export-sections", str(source), "--section", "1", "--output", str(output),
        "--format", output_format,
    )

    assert result.returncode == 2
    assert "无法导出所选章节" in result.stderr
    assert "Traceback" not in result.stderr
    assert output.is_dir()
    assert not list(output.iterdir())


@pytest.mark.parametrize("output_format", ["markdown", "offline-html"])
@pytest.mark.parametrize("output_kind", ["same-path", "symlink", "hardlink"])
def test_export_sections_cli_never_overwrites_source_or_its_links(
    tmp_path, output_format, output_kind
):
    source = tmp_path / "报告.md"
    original = _REPORT_WITH_SECTIONS.encode("utf-8")
    source.write_bytes(original)
    output = source if output_kind == "same-path" else tmp_path / "精简.md"
    if output_kind == "symlink":
        output.symlink_to(source)
    elif output_kind == "hardlink":
        output.hardlink_to(source)

    result = _run_report_workbench(
        "export-sections", str(source), "--section", "1", "--output", str(output),
        "--format", output_format,
    )

    assert result.returncode == 2
    assert "不能覆盖输入 Markdown 报告" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
    assert source.read_bytes() == original
    assert output.read_bytes() == original
    assert output.samefile(source)


@pytest.mark.parametrize(
    ("encoding", "output_option"), [("utf-8", "--output"), ("utf-8-sig", "-o")]
)
def test_export_action_items_cli_exports_checklist_and_preserves_source(
    tmp_path, encoding, output_option
):
    source = tmp_path / "经营报告.md"
    output = tmp_path / "导出" / "待办清单.md"
    original = (
        "# 月报\n\n## 经营复盘\n\n"
        "- [ ] 更新销售计划；负责人：陈敏；截止日期：2026-12-28\n"
        "- [ ] 核实库存\n"
    )
    original_bytes = original.encode(encoding)
    source.write_bytes(original_bytes)

    viewed = _run_report_workbench("export-action-items", str(source))

    assert viewed.returncode == 0, viewed.stderr
    assert not viewed.stderr
    assert viewed.stdout.startswith("# 待办清单\n")
    assert not output.parent.exists()
    assert source.read_bytes() == original_bytes

    result = _run_report_workbench(
        "export-action-items", str(source), output_option, str(output)
    )

    assert result.returncode == 0, result.stderr
    assert not result.stderr
    assert "已识别 2 项待办并导出 Markdown 清单" in result.stdout
    assert str(output) in result.stdout
    checklist = output.read_text(encoding="utf-8")
    assert viewed.stdout == checklist
    assert "> 来源报告：`经营报告.md`" in checklist
    assert "- [ ] 更新销售计划；负责人：陈敏；截止日期：2026-12-28" in checklist
    assert "- [ ] 核实库存" in checklist
    assert "负责人：陈敏" in checklist
    assert "截止日期：2026-12-28" in checklist
    assert "负责人：未注明" in checklist
    assert "截止日期：未注明" in checklist
    assert "原文位置：月报 / 经营复盘，第 5 行" in checklist
    assert "原文位置：月报 / 经营复盘，第 6 行" in checklist
    assert source.read_bytes() == original_bytes


def test_export_action_items_cli_reports_no_items_consistently(tmp_path):
    source = tmp_path / "报告.md"
    original = "# 报告\n\n本季度收入增长。\n"
    source.write_text(original, encoding="utf-8")
    output = tmp_path / "无待办.md"

    viewed = _run_report_workbench("export-action-items", str(source))
    result = _run_report_workbench(
        "export-action-items", str(source), "--output", str(output)
    )

    assert viewed.returncode == 0, viewed.stderr
    assert result.returncode == 0, result.stderr
    assert not viewed.stderr
    assert not result.stderr
    assert "已识别 0 项待办" in result.stdout
    assert viewed.stdout == output.read_text(encoding="utf-8")
    assert "未在报告中识别到待办项。" in viewed.stdout
    assert source.read_text(encoding="utf-8") == original


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ((), "请提供要提取待办的 Markdown 报告文件"),
        (("--output",), "需要提供清单输出路径"),
        (("-o",), "需要提供清单输出路径"),
    ],
)
def test_export_action_items_cli_argument_errors_are_chinese(arguments, message):
    result = _run_report_workbench("export-action-items", *arguments)

    assert result.returncode == 2
    assert message in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout


@pytest.mark.parametrize(
    ("source_kind", "message"),
    [
        ("missing", "报告文件不存在或不是普通文件"),
        ("directory", "报告文件不存在或不是普通文件"),
        ("invalid-utf8", "请确认文件使用 UTF-8 或 UTF-8-SIG 编码"),
    ],
)
def test_export_action_items_cli_rejects_invalid_source_without_writing(
    tmp_path, source_kind, message
):
    source = tmp_path / "报告.md"
    output = tmp_path / "导出" / "待办.md"
    if source_kind == "directory":
        source.mkdir()
    elif source_kind == "invalid-utf8":
        source.write_bytes(b"\xff\xfe\x00invalid Markdown")

    result = _run_report_workbench(
        "export-action-items", str(source), "--output", str(output)
    )

    assert result.returncode == 2
    assert message in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
    assert not output.parent.exists()
    if source_kind == "invalid-utf8":
        assert source.read_bytes() == b"\xff\xfe\x00invalid Markdown"


def test_export_action_items_cli_reports_output_directory_without_modifying_source(tmp_path):
    source = tmp_path / "报告.md"
    output = tmp_path / "待办.md"
    original = "# 报告\n\n- [ ] 核实库存\n".encode("utf-8")
    source.write_bytes(original)
    output.mkdir()

    result = _run_report_workbench(
        "export-action-items", str(source), "--output", str(output)
    )

    assert result.returncode == 2
    assert "无法提取或导出报告待办" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
    assert source.read_bytes() == original
    assert output.is_dir()
    assert not list(output.iterdir())


@pytest.mark.parametrize("output_kind", ["same-path", "symlink", "hardlink"])
def test_export_action_items_cli_never_overwrites_source_or_its_links(tmp_path, output_kind):
    source = tmp_path / "报告.md"
    original = "# 报告\n\n- [ ] 核实库存\n".encode("utf-8")
    source.write_bytes(original)
    output = source if output_kind == "same-path" else tmp_path / "待办.md"
    if output_kind == "symlink":
        output.symlink_to(source)
    elif output_kind == "hardlink":
        output.hardlink_to(source)

    result = _run_report_workbench(
        "export-action-items", str(source), "--output", str(output)
    )

    assert result.returncode == 2
    assert "不能覆盖输入 Markdown 报告" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
    assert source.read_bytes() == original
    assert output.read_bytes() == original
    assert output.samefile(source)
    if output_kind == "symlink":
        assert output.is_symlink()
