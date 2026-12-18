#!/usr/bin/env python3
"""通过真实 CLI 冒烟验证报告章节和全文字数统计。"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
COUNT_COMMAND = "report-section-word-count"
SECTION_TITLES = ("概览", "结论", "后续计划")


def run_cli(*arguments: str) -> str:
    """运行本地模块入口，并打印本次冒烟观察到的 CLI 输出。"""
    command = [sys.executable, "-m", "report_workbench", *arguments]
    environment = os.environ.copy()
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), existing_pythonpath) if part
    )
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    print(f"$ {shlex.join(command)}")
    print(f"退出码：{result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print("标准错误：")
        print(result.stderr.rstrip())
    if result.returncode != 0:
        raise AssertionError(
            f"CLI 命令失败（退出码 {result.returncode}）：{shlex.join(command)}"
        )
    return result.stdout


def _numbers_on_line(line: str) -> list[int]:
    return [int(value) for value in re.findall(r"(?<![A-Za-z])[0-9]+", line)]


def section_count(output: str, title: str) -> int:
    """从包含章节标题的输出行提取该章节的最后一个数字。"""
    for line in output.splitlines():
        if title not in line:
            continue
        numbers = _numbers_on_line(line)
        if numbers:
            return numbers[-1]
    raise AssertionError(f"字数统计输出缺少章节“{title}”及其数字：{output!r}")


def total_count(output: str) -> int:
    """提取全文统计行中的数字，兼容中文文本和 JSON 输出。"""
    total_markers = ("全文", "总计", "总字数", "total", "Total")
    for line in output.splitlines():
        if not any(marker in line for marker in total_markers):
            continue
        numbers = _numbers_on_line(line)
        if numbers:
            return numbers[-1]
    raise AssertionError(f"字数统计输出缺少全文总数：{output!r}")


def assert_empty_notice(output: str, subject: str) -> None:
    """确认空内容有面向用户的简体中文提示。"""
    empty_markers = ("空", "无内容", "没有内容", "暂无", "未包含")
    if not any(marker in output for marker in empty_markers):
        raise AssertionError(f"{subject}缺少清晰的空内容提示：{output!r}")
    if not re.search(r"[\u4e00-\u9fff]", output):
        raise AssertionError(f"{subject}提示不是简体中文：{output!r}")


def assert_report_unchanged(path: Path, before: str, subject: str) -> None:
    after = path.read_text(encoding="utf-8")
    if after != before:
        raise AssertionError(f"{subject}修改了 Markdown 正文")


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="report-section-word-count-smoke-", dir=temporary_parent
    ) as temporary:
        temporary_path = Path(temporary)
        template_directory = temporary_path / "templates"

        source_path = temporary_path / "template-source.md"
        source_path.write_text(
            """# 字数统计冒烟报告

## 概览

alpha beta gamma

## 结论

delta epsilon

## 后续计划

zeta eta theta iota
""",
            encoding="utf-8",
        )
        run_cli(
            "template",
            "create",
            "字数统计冒烟模板",
            "--source",
            str(source_path),
            "--directory",
            str(template_directory),
        )

        generated_path = temporary_path / "generated-report.md"
        run_cli(
            "template",
            "apply",
            "字数统计冒烟模板",
            "--directory",
            str(template_directory),
            "--output",
            str(generated_path),
        )
        generated_before = generated_path.read_text(encoding="utf-8")
        generated_output = run_cli(COUNT_COMMAND, str(generated_path))
        generated_counts = [
            section_count(generated_output, title) for title in SECTION_TITLES
        ]
        assert all(count > 0 for count in generated_counts), generated_counts
        assert total_count(generated_output) == sum(generated_counts), generated_output
        assert_report_unchanged(generated_path, generated_before, "多章节报告统计")
        print(
            "通过：template apply 生成的多章节报告包含各章节字数，"
            f"全文总数为 {sum(generated_counts)}。"
        )

        empty_section_path = temporary_path / "empty-section-report.md"
        empty_section_path.write_text(
            """# 含空章节的报告

## 空章节

## 有内容

one two three
""",
            encoding="utf-8",
        )
        empty_section_before = empty_section_path.read_text(encoding="utf-8")
        empty_section_output = run_cli(COUNT_COMMAND, str(empty_section_path))
        assert section_count(empty_section_output, "空章节") == 0
        non_empty_count = section_count(empty_section_output, "有内容")
        assert non_empty_count > 0
        assert total_count(empty_section_output) == non_empty_count
        assert_empty_notice(empty_section_output, "空章节")
        assert_report_unchanged(
            empty_section_path, empty_section_before, "空章节统计"
        )
        print("通过：空章节显示 0 字并给出简体中文提示。")

        empty_report_path = temporary_path / "empty-report.md"
        empty_report_path.write_text("", encoding="utf-8")
        empty_report_before = empty_report_path.read_text(encoding="utf-8")
        empty_report_output = run_cli(COUNT_COMMAND, str(empty_report_path))
        assert total_count(empty_report_output) == 0
        assert_empty_notice(empty_report_output, "空报告")
        assert_report_unchanged(empty_report_path, empty_report_before, "空报告统计")
        print("通过：空报告显示全文 0 字并给出简体中文提示。")

    print("报告章节字数统计冒烟通过：多章节、空章节和空报告均已实跑验证。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
