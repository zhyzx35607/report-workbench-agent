#!/usr/bin/env python3
"""通过正式 CLI 核对中文报告表格清单和单表 CSV 导出。"""

from __future__ import annotations

import argparse
from codecs import BOM_UTF8
import csv
import io
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "report_tables" / "脱敏中文多章节示例.md"
REPORT_TITLE = "脱敏中文经营分析报告"
TABLES = (
    (
        "试点记录",
        "第一章｜经营概览 / 汇总指标",
        [
            ["记录编号", "金额", "备注", "备注"],
            ["00123", "12.50", '华东,含"试点"', "'=SUM(1,2)"],
            ["00124", "-3.00", "A|B", ""],
            ["00125", "-001.20", "'+SUM(1,2)", "'-SUM(1,2)"],
        ],
    ),
    (
        "复核记录",
        "第二章｜渠道复核 / 渠道记录",
        [
            ["记录编号", "金额", "备注", "备注"],
            ["00201", "+7.50", "", "待核对"],
            ["00202", "0.00", "已复核", "'@SUM(1,2)"],
            ["00203", "+002.50", "已登记", ""],
            ["00204", "1e3", "例行抽查", "待核对"],
        ],
    ),
    (
        "待办清单",
        "第三章｜跟进事项",
        [["事项", "状态"], ["复核汇总", "待完成"]],
    ),
)


def run_cli(log_path: Path, *arguments: str, expected_error: str | None = None) -> str:
    command = [sys.executable, "-m", "report_workbench", *arguments]
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "utf-8"
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"$ {shlex.join(command)}\n")
        log.flush()
        result = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        log.write(f"退出码：{result.returncode}\n")
        for label, stream in (("标准输出", result.stdout), ("标准错误", result.stderr)):
            log.write(f"{label}：\n{stream}")
            if stream and not stream.endswith("\n"):
                log.write("\n")
        log.write("\n")
    if expected_error is None and result.returncode != 0:
        raise AssertionError(f"{arguments[0]} 退出码为 {result.returncode}：{result.stderr}")
    if expected_error is not None and (
        result.returncode == 0 or expected_error not in result.stderr
    ):
        raise AssertionError(
            f"预期 CLI 拒绝导出并提示 {expected_error!r}，"
            f"实际退出码为 {result.returncode}，标准错误为 {result.stderr!r}"
        )
    return result.stdout


def check_listing(report_path: Path, output: str) -> None:
    expected = [
        f"报告：{report_path}",
        f"共找到 {len(TABLES)} 张表格（按文档顺序编号）：",
    ]
    for number, (caption, section, rows) in enumerate(TABLES, 1):
        expected.extend(
            [
                f"{number}. 第 {number} 张表：{caption}",
                f"   章节：{REPORT_TITLE} / {section}",
                f"   表头：{' | '.join(rows[0])}",
                f"   数据行：{len(rows) - 1}",
            ]
        )
    if output.splitlines() != expected:
        raise AssertionError(f"表格清单不符。\n期望：\n" + "\n".join(expected) + f"\n实际：\n{output}")


def check_csv(csv_path: Path, expected: list[list[str]]) -> None:
    raw = csv_path.read_bytes()
    if not raw.startswith(BOM_UTF8):
        raise AssertionError(f"CSV 缺少 UTF-8 BOM：{csv_path}")
    actual = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True))
    if actual != expected:
        raise AssertionError(f"{csv_path} 单元格不符。\n期望：{expected!r}\n实际：{actual!r}")


def check_rejected_export(
    log_path: Path, report_path: Path, number: int, csv_path: Path, error: str
) -> None:
    run_cli(
        log_path,
        "export-table-csv",
        str(report_path),
        "--table",
        str(number),
        "--output",
        str(csv_path),
        expected_error=error,
    )
    if csv_path.exists():
        raise AssertionError(f"CLI 拒绝导出后仍生成了 CSV：{csv_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="每次运行在此目录下新建子目录，保存输入、CSV 和日志。默认使用系统临时目录。",
    )
    output_parent = parser.parse_args().output_dir
    if output_parent is not None:
        output_parent = output_parent.expanduser().resolve()
        output_parent.mkdir(parents=True, exist_ok=True)
    output_dir = Path(tempfile.mkdtemp(prefix="report-table-csv-export-", dir=output_parent))
    print(f"冒烟验证产物目录：{output_dir}", flush=True)

    report_path = output_dir / "input-report.md"
    report_bytes = FIXTURE.read_bytes()
    report_path.write_bytes(report_bytes)
    no_tables_path = output_dir / "no-tables.md"
    no_tables_bytes = "# 无表格报告\n\n只有正文。\n".encode("utf-8")
    no_tables_path.write_bytes(no_tables_bytes)
    log_path = output_dir / "cli.log"

    listing = run_cli(log_path, "report-tables", str(report_path))
    check_listing(report_path, listing)

    for number, (_, _, rows) in enumerate(TABLES[:2], 1):
        csv_path = output_dir / f"table-{number}.csv"
        run_cli(
            log_path,
            "export-table-csv",
            str(report_path),
            "--table",
            str(number),
            "--output",
            str(csv_path),
        )
        check_csv(csv_path, rows)

    invalid_number = len(TABLES) + 1
    check_rejected_export(
        log_path,
        report_path,
        invalid_number,
        output_dir / "invalid-table.csv",
        f"表格序号无效：{invalid_number}",
    )
    check_rejected_export(
        log_path,
        no_tables_path,
        1,
        output_dir / "no-tables.csv",
        "报告中没有可导出的 Markdown 表格",
    )

    for path, original_bytes in ((report_path, report_bytes), (no_tables_path, no_tables_bytes)):
        if path.read_bytes() != original_bytes:
            raise AssertionError(f"CLI 修改了原始 Markdown 报告：{path}")

    print(f"报告表格 CSV 导出冒烟通过。完整 CLI 日志见 {log_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
