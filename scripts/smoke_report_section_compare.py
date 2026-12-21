#!/usr/bin/env python3
"""通过正式 CLI 验证按章节比较报告及导出审阅稿。"""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sysconfig
import tempfile


ROOT = Path(__file__).resolve().parents[1]
OLD_REPORT = ROOT / "examples" / "report_compare" / "旧稿.md"
NEW_REPORT = ROOT / "examples" / "report_compare" / "新稿.md"


def _run_cli(executable: str, old_report: Path, new_report: Path, output: Path) -> str:
    command = [executable, "compare-report", str(old_report), str(new_report), "--output", str(output)]
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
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
    print(f"实际命令：{shlex.join(command)}")
    print(f"退出码：{result.returncode}")
    print("标准输出：")
    print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print("标准错误：")
        print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")
    if result.returncode != 0:
        raise RuntimeError(f"正式 CLI 执行失败，退出码：{result.returncode}")
    if not output.is_file():
        raise RuntimeError(f"正式 CLI 未生成审阅稿：{output}")
    review = output.read_text(encoding="utf-8")
    if result.stdout != review:
        raise RuntimeError("终端输出与实际读取的 Markdown 审阅稿不一致")
    print(f"已读取生成清单：{output}")
    return review


def main() -> int:
    command_name = "report-workbench.exe" if os.name == "nt" else "report-workbench"
    installed_command = Path(sysconfig.get_path("scripts")) / command_name
    executable = str(installed_command) if installed_command.is_file() else shutil.which("report-workbench")
    if not executable:
        raise RuntimeError("未找到 report-workbench 命令，请先执行 python -m pip install -e '.[test]'")

    original_inputs = {path: path.read_bytes() for path in (OLD_REPORT, NEW_REPORT)}
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="report-section-compare-", dir=temporary_parent) as temporary:
        output_directory = Path(temporary)
        review_path = output_directory / "章节变更清单.md"
        review = _run_cli(executable, OLD_REPORT, NEW_REPORT, review_path)
        for expected in (
            "新增章节：1",
            "删除章节：1",
            "修改章节：1",
            "未变化章节：2",
            "章节位置：`北区运行周报` / `本周改进`",
            "章节位置：`北区运行周报` / `风险跟进`",
            "章节位置：`北区运行周报` / `经营概况`",
            "章节位置：`北区运行周报` / `服务情况`",
            "正文未变化。",
            "段落原文位置：旧稿第 5 行；新稿第 5 行",
            "北区本周完成 120 单，客户满意度为 92%。",
            "北区本周完成 135 单，客户满意度为 94%。",
            "仓储盘点仍有 8 项待复核。",
            "已完成仓储盘点复核，后续每周抽查 2 次。",
        ):
            if expected not in review:
                raise AssertionError(f"章节变更清单缺少预期内容：{expected}")

        identical_path = output_directory / "相同报告清单.md"
        identical_review = _run_cli(executable, OLD_REPORT, OLD_REPORT, identical_path)
        for expected in (
            "两份报告的章节及正文内容相同，未发现变化。",
            "新增章节：0",
            "删除章节：0",
            "修改章节：0",
            "未变化章节（4）",
        ):
            if expected not in identical_review:
                raise AssertionError(f"相同报告清单缺少预期内容：{expected}")

    for path, original in original_inputs.items():
        if path.read_bytes() != original:
            raise AssertionError(f"输入报告字节发生变化：{path}")
    print("结果摘要：通过；新增、删除、修改、未变化、行号、相同报告提示、生成清单读取及输入字节不变均已验证。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
