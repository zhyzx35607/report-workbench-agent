from __future__ import annotations

import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from report_workbench.__main__ import main


def test_compare_report_cli_calls_file_comparison_with_paths(tmp_path, monkeypatch, capsys):
    old_report = tmp_path / "旧报告.md"
    new_report = tmp_path / "新报告.md"
    old_report.write_text("# 旧报告\n", encoding="utf-8")
    new_report.write_text("# 新报告\n", encoding="utf-8")
    calls = []

    comparison_module = ModuleType("report_workbench_agent.report_comparison")

    def compare_report_files(old_path, new_path):
        calls.append((old_path, new_path))
        return "比较结果"

    comparison_module.compare_report_files = compare_report_files
    monkeypatch.setitem(sys.modules, comparison_module.__name__, comparison_module)

    main(["compare-report", str(old_report), str(new_report)])

    assert calls == [(old_report, new_report)]
    assert capsys.readouterr().out.strip() == "比较结果"


def test_compare_report_cli_exports_exact_terminal_review(tmp_path, monkeypatch, capsys):
    old_report = tmp_path / "旧报告.md"
    new_report = tmp_path / "新报告.md"
    output = tmp_path / "导出" / "审阅稿.md"
    old_report.write_text("旧稿", encoding="utf-8")
    new_report.write_text("新稿", encoding="utf-8")
    review = "# 报告修订审阅稿\n\n## 修改章节（1）\n"

    comparison_module = ModuleType("report_workbench_agent.report_comparison")
    comparison_module.compare_report_files = lambda *_: review
    monkeypatch.setitem(sys.modules, comparison_module.__name__, comparison_module)

    main(["compare-report", str(old_report), str(new_report), "--output", str(output)])

    captured = capsys.readouterr()
    assert output.read_text(encoding="utf-8") == review
    assert captured.out == review
    assert "已导出 Markdown 审阅稿" in captured.err


def test_compare_report_cli_compares_real_reports_and_exports_markdown(tmp_path, capsys):
    old_report = tmp_path / "旧报告.md"
    new_report = tmp_path / "新报告.md"
    output = tmp_path / "审阅稿.md"
    old_report.write_text("# 报告\n\n## 概述\n旧句。\n", encoding="utf-8")
    new_report.write_text("# 报告\n\n## 概述\n新句。\n", encoding="utf-8")

    main(["compare-report", str(old_report), str(new_report), "--output", str(output)])

    captured = capsys.readouterr()
    exported_markdown = output.read_text(encoding="utf-8")
    assert exported_markdown == captured.out
    assert "# 报告修订审阅稿" in exported_markdown
    assert "-旧句。" in exported_markdown
    assert "+新句。" in exported_markdown
    assert "已导出 Markdown 审阅稿" in captured.err


def test_compare_report_cli_refuses_to_overwrite_an_input(tmp_path, monkeypatch, capsys):
    old_report = tmp_path / "旧报告.md"
    new_report = tmp_path / "新报告.md"
    old_report.write_text("旧稿", encoding="utf-8")
    new_report.write_text("新稿", encoding="utf-8")

    comparison_module = ModuleType("report_workbench_agent.report_comparison")
    comparison_module.compare_report_files = lambda *_: pytest.fail("不得开始比较")
    monkeypatch.setitem(sys.modules, comparison_module.__name__, comparison_module)

    with pytest.raises(SystemExit) as error:
        main(["compare-report", str(old_report), str(new_report), "--output", str(old_report)])

    assert error.value.code == 2
    assert "不能覆盖旧报告或新报告" in capsys.readouterr().err
    assert old_report.read_text(encoding="utf-8") == "旧稿"


def test_compare_report_cli_refuses_to_overwrite_input_hard_link(tmp_path, monkeypatch, capsys):
    old_report = tmp_path / "旧报告.md"
    new_report = tmp_path / "新报告.md"
    output = tmp_path / "旧报告别名.md"
    old_report.write_text("旧稿", encoding="utf-8")
    new_report.write_text("新稿", encoding="utf-8")
    try:
        os.link(old_report, output)
    except OSError as exc:
        pytest.skip(f"当前文件系统不支持硬链接：{exc}")

    comparison_module = ModuleType("report_workbench_agent.report_comparison")
    comparison_module.compare_report_files = lambda *_: pytest.fail("不得开始比较")
    monkeypatch.setitem(sys.modules, comparison_module.__name__, comparison_module)

    with pytest.raises(SystemExit) as error:
        main(["compare-report", str(old_report), str(new_report), "--output", str(output)])

    assert error.value.code == 2
    assert "不能覆盖旧报告或新报告" in capsys.readouterr().err
    assert old_report.read_text(encoding="utf-8") == "旧稿"


def test_compare_report_cli_reports_missing_input_in_chinese(tmp_path, monkeypatch, capsys):
    old_report = tmp_path / "不存在.md"
    new_report = tmp_path / "新报告.md"
    new_report.write_text("# 新报告\n", encoding="utf-8")

    comparison_module = ModuleType("report_workbench_agent.report_comparison")
    comparison_module.compare_report_files = lambda *_: pytest.fail("比较函数不应接收缺失文件")
    monkeypatch.setitem(sys.modules, comparison_module.__name__, comparison_module)

    with pytest.raises(SystemExit) as error:
        main(["compare-report", str(old_report), str(new_report)])

    assert error.value.code == 2
    assert "旧报告文件不存在" in capsys.readouterr().err


def test_help_uses_chinese_and_lists_compare_command(capsys):
    with pytest.raises(SystemExit) as error:
        main(["--help"])

    assert error.value.code == 0
    help_text = capsys.readouterr().out
    assert "用法：" in help_text
    assert "位置参数" in help_text
    assert "compare-report" in help_text
    assert "比较两份 Markdown 报告" in help_text


def test_compare_report_help_uses_chinese(capsys):
    with pytest.raises(SystemExit) as error:
        main(["compare-report", "--help"])

    assert error.value.code == 0
    help_text = capsys.readouterr().out
    assert "用法：" in help_text
    assert "位置参数" in help_text
    assert "旧稿" in help_text and "新稿" in help_text
    assert "old_report" not in help_text and "new_report" not in help_text
    assert "旧报告 Markdown 文件" in help_text
    assert "新报告 Markdown 文件" in help_text
    assert "--output" in help_text
    assert "导出 Markdown 审阅稿" in help_text
    assert "输出.md" in help_text
    assert "OUTPUT" not in help_text
    assert "原文行号" in help_text


def test_compare_report_missing_paths_uses_chinese_error(capsys):
    with pytest.raises(SystemExit) as error:
        main(["compare-report"])

    assert error.value.code == 2
    assert "请提供旧报告和新报告的文件路径" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--unexpected"], "无法识别的参数：--unexpected"),
        (["--output"], "选项 --output 需要提供输出路径。"),
    ],
)
def test_compare_report_argument_errors_are_chinese(tmp_path, arguments, message, capsys):
    old_report = tmp_path / "旧稿.md"
    new_report = tmp_path / "新稿.md"
    old_report.write_text("旧稿", encoding="utf-8")
    new_report.write_text("新稿", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        main(["compare-report", str(old_report), str(new_report), *arguments])

    assert error.value.code == 2
    assert message in capsys.readouterr().err


def test_compare_csv_cli_generates_report_with_different_column_names(tmp_path, capsys):
    previous_csv = tmp_path / "上期.csv"
    current_csv = tmp_path / "本期.csv"
    output = tmp_path / "reports" / "对比.md"
    previous_csv.write_text("旧键,旧值\n咖啡,10\n", encoding="utf-8-sig")
    current_csv.write_text("新键,新值\n咖啡,15\n", encoding="utf-8")

    main([
        "compare-csv",
        str(previous_csv),
        str(current_csv),
        "--previous-key-column",
        "旧键",
        "--previous-value-column",
        "旧值",
        "--current-key-column",
        "新键",
        "--current-value-column",
        "新值",
        "--output",
        str(output),
    ])

    assert "# 两个期间的数据对比" in output.read_text(encoding="utf-8")
    assert "| 咖啡 | 10 | 15 | 5 | 5 | 50% | 可比较 |" in output.read_text(encoding="utf-8")
    assert "已生成两期 CSV 对比报告" in capsys.readouterr().out


def test_compare_csv_cli_refuses_to_overwrite_an_input(tmp_path, capsys):
    previous_csv = tmp_path / "上期.csv"
    current_csv = tmp_path / "本期.csv"
    previous_csv.write_text("键,值\n咖啡,10\n", encoding="utf-8")
    current_csv.write_text("键,值\n咖啡,15\n", encoding="utf-8")
    original_previous = previous_csv.read_bytes()

    with pytest.raises(SystemExit) as error:
        main([
            "compare-csv",
            str(previous_csv),
            str(current_csv),
            "--previous-key-column",
            "键",
            "--previous-value-column",
            "值",
            "--current-key-column",
            "键",
            "--current-value-column",
            "值",
            "--output",
            str(previous_csv),
        ])

    assert error.value.code == 2
    assert "不能覆盖上期或本期 CSV 文件" in capsys.readouterr().err
    assert previous_csv.read_bytes() == original_previous


def test_existing_server_host_and_port_arguments_are_preserved(monkeypatch):
    calls = []
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=lambda *args, **kwargs: calls.append((args, kwargs))))

    main(["--host", "0.0.0.0", "--port", "9123"])

    assert calls == [(("report_workbench.app:app",), {"host": "0.0.0.0", "port": 9123})]
