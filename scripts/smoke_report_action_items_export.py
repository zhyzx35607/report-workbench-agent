#!/usr/bin/env python3
"""通过正式 CLI 从报告提取待办并验证 Markdown 清单导出。"""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
REPORT = """# 月度经营报告

## 后续安排

- [ ] 更新华东销售计划；负责人：陈敏；截止日期：2026-12-28
- [ ] 核实南区库存

负责人：李雷；需要在本月底前提交风险汇总
- [x] 已完成审阅
已完成销售复盘；负责人：王华；截止日期：2026-12-20
```md
- [ ] 代码示例中的待办需要确认
```
@陈敏 下周五反馈预算差异
- [ ] 复查本周行动项是否已完成
"""


def run_cli(report: Path, output: Path | None = None) -> str:
    command = [
        sys.executable,
        "-m",
        "report_workbench",
        "export-action-items",
        str(report),
    ]
    if output is not None:
        command.extend(("--output", str(output)))
    print(f"$ {shlex.join(command)}", flush=True)
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    print(f"退出码：{result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.returncode != 0:
        raise AssertionError(f"正式 CLI 执行失败：{result.stderr}")
    return result.stdout


def export_and_preview(report: Path, output: Path, item_count: int) -> str:
    original = report.read_bytes()
    export_stdout = run_cli(report, output)
    expected_stdout = f"已识别 {item_count} 项待办并导出 Markdown 清单：{output}\n"
    if export_stdout != expected_stdout:
        raise AssertionError(f"导出结果提示不符：{export_stdout!r}")
    if not output.is_file():
        raise AssertionError(f"CLI 未生成清单：{output}")
    checklist = output.read_text(encoding="utf-8")
    existing_files = set(report.parent.iterdir())
    if run_cli(report) != checklist:
        raise AssertionError("不带 --output 的终端清单与导出文件不一致")
    if set(report.parent.iterdir()) != existing_files:
        raise AssertionError("不带 --output 的终端查看创建了文件")
    if report.read_bytes() != original:
        raise AssertionError("CLI 修改了原始 Markdown 报告")
    print(
        f"观测：{report.name} 的终端清单与导出逐字一致，"
        f"原报告 {len(original)} 字节不变，终端查看未创建文件。"
    )
    return checklist


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="report-action-items-export-", dir=temporary_parent
    ) as temporary_directory:
        workdir = Path(temporary_directory)
        report = workdir / "月度经营报告.md"
        output = workdir / "待办清单.md"
        report.write_text(REPORT, encoding="utf-8")

        checklist = export_and_preview(report, output, item_count=5)
        expected = (
            "来源报告：`月度经营报告.md`",
            "- [ ] 更新华东销售计划；负责人：陈敏；截止日期：2026-12-28\n"
            "  - 负责人：陈敏\n"
            "  - 截止日期：2026-12-28\n"
            "  - 原文位置：月度经营报告 / 后续安排，第 5 行",
            "- [ ] 核实南区库存\n"
            "  - 负责人：未注明\n"
            "  - 截止日期：未注明\n"
            "  - 原文位置：月度经营报告 / 后续安排，第 6 行",
            "- [ ] 负责人：李雷；需要在本月底前提交风险汇总\n"
            "  - 负责人：李雷\n"
            "  - 截止日期：本月底\n"
            "  - 原文位置：月度经营报告 / 后续安排，第 8 行",
            "- [ ] @陈敏 下周五反馈预算差异\n"
            "  - 负责人：陈敏\n"
            "  - 截止日期：下周五\n"
            "  - 原文位置：月度经营报告 / 后续安排，第 14 行",
            "- [ ] 复查本周行动项是否已完成\n"
            "  - 负责人：未注明\n"
            "  - 截止日期：未注明\n"
            "  - 原文位置：月度经营报告 / 后续安排，第 15 行",
        )
        missing = [value for value in expected if value not in checklist]
        if missing:
            raise AssertionError(f"导出清单缺少预期内容：{missing!r}\n{checklist}")
        excluded = ("已完成审阅", "已完成销售复盘", "代码示例中的待办需要确认")
        if checklist.count("- [ ] ") != 5 or any(value in checklist for value in excluded):
            raise AssertionError(f"已完成任务或代码示例被误导出：{checklist}")
        print("观测：5 项待办的任务、负责人、截止、缺失信息及第 5/6/8/14/15 行来源正确；已完成任务和代码示例未导出。")

        empty_report = workdir / "无待办报告.md"
        empty_output = workdir / "无待办清单.md"
        empty_report.write_text("# 周报\n\n本周收入保持稳定。\n", encoding="utf-8")
        empty_checklist = export_and_preview(empty_report, empty_output, item_count=0)
        if "未在报告中识别到待办项。" not in empty_checklist or "- [ ]" in empty_checklist:
            raise AssertionError(f"空清单状态未说明：{empty_checklist}")
        print("观测：无待办报告显示“未在报告中识别到待办项。”，未生成任何任务。")

    print("报告待办导出冒烟通过；临时报告与清单已自动清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
