#!/usr/bin/env python3
"""Run the report comparison CLI against isolated Markdown reports."""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
OLD_REPORT = """# 冒烟测试报告

## 删除章节
旧章节正文需要从新版本移除。

## 修改章节
旧版提醒：需复核下降趋势和成本。

## 保留章节
这个章节在两个版本中保持不变。
"""
NEW_REPORT = """# 冒烟测试报告

## 修改章节
新版结论：增长稳定，应扩大投入。

## 新增章节
这是新增章节的正文内容。

## 保留章节
这个章节在两个版本中保持不变。
"""
EXPECTED_OUTPUT = (
    "新增章节",
    "删除章节",
    "修改章节",
    "这是新增章节的正文内容。",
    "旧章节正文需要从新版本移除。",
    "旧版提醒",
    "新版结论",
)


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="report-comparison-smoke-", dir=temporary_parent
    ) as temporary:
        temporary_dir = Path(temporary)
        old_path = temporary_dir / "旧报告.md"
        new_path = temporary_dir / "新报告.md"
        old_path.write_text(OLD_REPORT, encoding="utf-8")
        new_path.write_text(NEW_REPORT, encoding="utf-8")

        command = [
            sys.executable,
            "-m",
            "report_workbench",
            "compare-report",
            str(old_path),
            str(new_path),
        ]
        result = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

        print(f"实际命令：{shlex.join(command)}")
        print(f"退出码：{result.returncode}")
        if result.stdout:
            print("标准输出：")
            print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
        if result.stderr:
            print("标准错误：", file=sys.stderr)
            print(result.stderr, end="" if result.stderr.endswith("\n") else "\n", file=sys.stderr)

        assert result.returncode == 0, (
            f"compare-report 退出码应为 0，实际为 {result.returncode}；"
            f"标准错误：{result.stderr.strip()}"
        )
        missing = [value for value in EXPECTED_OUTPUT if value not in result.stdout]
        assert not missing, f"比较结果缺少预期中文内容：{', '.join(missing)}"
        print("结果摘要：通过；新增、删除、修改章节及对应正文均出现在 CLI 输出中。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
