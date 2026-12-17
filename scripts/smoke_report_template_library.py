#!/usr/bin/env python3
"""Verify the report template library CLI with isolated real subprocesses."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_NAME = "季度经营复盘模板"
SECTION_TITLE = "客户交付质量"
INSTRUCTIONS = "先引用可核验的交付记录，再说明风险、责任人和下一步验证方式。"


def run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "report_workbench", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def output_of(result: subprocess.CompletedProcess[str]) -> str:
    return f"{result.stdout}\n{result.stderr}"


def require_success(result: subprocess.CompletedProcess[str], action: str) -> None:
    if result.returncode != 0:
        raise RuntimeError(f"{action}失败（退出码 {result.returncode}）：\n{output_of(result)}")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="report-template-library-") as temporary_directory:
        workspace = Path(temporary_directory)
        template_directory = workspace / "templates"
        report_directory = workspace / "reports"
        template_directory.mkdir()
        report_directory.mkdir()
        output_path = report_directory / "quarterly-review.md"

        created = run_cli(
            "template",
            "create",
            TEMPLATE_NAME,
            "--section",
            SECTION_TITLE,
            "--instructions",
            INSTRUCTIONS,
            "--directory",
            str(template_directory),
        )
        require_success(created, "创建模板")

        listed = run_cli("template", "list", "--directory", str(template_directory))
        require_success(listed, "列出模板")
        if TEMPLATE_NAME not in output_of(listed):
            raise RuntimeError(f"模板列表没有显示 {TEMPLATE_NAME!r}：\n{output_of(listed)}")

        applied = run_cli(
            "template",
            "apply",
            TEMPLATE_NAME,
            "--output",
            str(output_path),
            "--directory",
            str(template_directory),
        )
        require_success(applied, "应用模板")
        if not output_path.is_file():
            raise RuntimeError(f"应用模板未生成报告：{output_path}")
        report = output_path.read_text(encoding="utf-8")
        for expected in (SECTION_TITLE, INSTRUCTIONS):
            if expected not in report:
                raise RuntimeError(f"生成报告缺少定制内容 {expected!r}：\n{report}")

        missing = run_cli(
            "template",
            "apply",
            "不存在的模板",
            "--output",
            str(report_directory / "missing.md"),
            "--directory",
            str(template_directory),
        )
        missing_output = output_of(missing)
        if missing.returncode == 0:
            raise RuntimeError("应用不存在的模板应以非零状态退出。")
        if "模板" not in missing_output or not any(
            phrase in missing_output for phrase in ("不存在", "未找到", "找不到")
        ):
            raise RuntimeError(f"不存在模板的错误提示不够明确或不是简体中文：\n{missing_output}")

    print("成功：真实 CLI 完成 create → list → apply，定制章节与写作要求均已写入报告；不存在模板返回简体中文错误和非零退出码。")


if __name__ == "__main__":
    main()
