#!/usr/bin/env python3
"""通过真实 CLI 验证报告表格清单、CSV 导出和离线 HTML 导出。"""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
REPORT = """# 表格 CSV 冒烟报告

## 第一部分：经营情况

### 收入明细

| 地区 | 收入（万元） | 说明 |
| --- | ---: | --- |
| 华东 | 1,234.5 | 含逗号和引号：\"重点\" |
| 华南 |  | 保留竖线：A \\| B |

### 订单明细

| 月份 | 订单数 |
| --- | ---: |
| 一月 | 42 |
| 二月 | 37 |

## 第二部分：项目进展

### 项目明细

| 项目 | 状态 | 备注 |
| --- | --- | --- |
| 中文项目 | 完成 | 本季度数据，已核对 |
"""
EXPECTED_TABLES = [
    (
        ["地区", "收入（万元）", "说明"],
        [
            ["华东", "1,234.5", '含逗号和引号："重点"'],
            ["华南", "", "保留竖线：A | B"],
        ],
    ),
    (["月份", "订单数"], [["一月", "42"], ["二月", "37"]]),
    (["项目", "状态", "备注"], [["中文项目", "完成", "本季度数据，已核对"]]),
]
SECTION_TITLES = ("第一部分：经营情况", "第二部分：项目进展")
TABLE_TITLES = ("收入明细", "订单明细", "项目明细")


def run_cli(*arguments: str, expected_status: int = 0) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "report_workbench", *arguments]
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith("REPORT_MODEL_")
    }
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), environment.get("PYTHONPATH")) if part
    )
    result = subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    print(f"$ {shlex.join(command)}")
    print(f"退出码：{result.returncode}")
    if result.stdout:
        print(result.stdout.rstrip())
    if result.stderr:
        print("标准错误：")
        print(result.stderr.rstrip())
    if result.returncode != expected_status:
        raise AssertionError(
            f"CLI 退出码应为 {expected_status}，实际为 {result.returncode}："
            f"{shlex.join(command)}"
        )
    return result


def read_csv(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), f"CSV 缺少 UTF-8 BOM：{path}"
    return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def assert_csv(path: Path, table: tuple[list[str], list[list[str]]]) -> None:
    actual_rows = read_csv(path)
    headers, rows = table
    assert actual_rows == [headers, *rows], (
        f"CSV 内容与 Markdown 表格不符：{path}\n"
        f"期望：{[headers, *rows]!r}\n实际：{actual_rows!r}"
    )


def assert_chinese_error(
    result: subprocess.CompletedProcess[str], subject: str, markers: tuple[str, ...]
) -> None:
    output = result.stdout + result.stderr
    assert "表格" in output, f"{subject}错误缺少表格说明：{output!r}"
    assert any(marker in output for marker in markers), f"{subject}错误消息不清楚：{output!r}"
    assert any("\u4e00" <= character <= "\u9fff" for character in output), (
        f"{subject}错误没有中文提示：{output!r}"
    )


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="report-table-csv-smoke-") as temporary:
        temporary_path = Path(temporary)
        report_path = temporary_path / "表格冒烟报告.md"
        report_path.write_bytes(REPORT.encode("utf-8"))
        original_bytes = report_path.read_bytes()

        listing = run_cli("report-tables", str(report_path))
        listed_text = listing.stdout
        ordered_labels = (
            SECTION_TITLES[0],
            *TABLE_TITLES[:2],
            SECTION_TITLES[1],
            TABLE_TITLES[2],
        )
        positions = [listed_text.find(label) for label in ordered_labels]
        assert all(position >= 0 for position in positions), (
            f"表格清单缺少章节或表格标题：{ordered_labels!r}\n{listed_text}"
        )
        assert positions == sorted(positions), f"表格清单顺序错误：{ordered_labels!r}"
        expected_sections = (
            SECTION_TITLES[0],
            SECTION_TITLES[0],
            SECTION_TITLES[1],
        )
        for number, ((headers, rows), section, title) in enumerate(
            zip(EXPECTED_TABLES, expected_sections, TABLE_TITLES, strict=True), 1
        ):
            expected_listing = (
                f"{number}. 第 {number} 张表：未命名表格\n"
                f"   章节：表格 CSV 冒烟报告 / {section} / {title}\n"
                f"   表头：{' | '.join(headers)}\n"
                f"   数据行：{len(rows)}"
            )
            assert expected_listing in listed_text, (
                f"第 {number} 张表的章节、表头或数据行数不符："
                f"期望 {expected_listing!r}\n实际：{listed_text}"
            )

        single_csv = temporary_path / "单表导出.csv"
        run_cli(
            "export-table-csv",
            str(report_path),
            "--table",
            "1",
            "--output",
            str(single_csv),
        )
        assert_csv(single_csv, EXPECTED_TABLES[0])
        print("通过：单表 CSV 保留 BOM、原始表头、行顺序和特殊单元格。")

        all_directory = temporary_path / "全部表格"
        run_cli(
            "export-table-csv",
            str(report_path),
            "--all",
            "--output-dir",
            str(all_directory),
        )
        all_csvs = [all_directory / f"表格-{index:02}.csv" for index in range(1, 4)]
        for path, expected in zip(all_csvs, EXPECTED_TABLES, strict=True):
            assert path.is_file(), f"缺少按顺序编号的表格 CSV：{path}"
            assert_csv(path, expected)
        print("通过：全部表格按文档顺序导出为 3 个 UTF-8 BOM CSV。")

        no_table_path = temporary_path / "无表格报告.md"
        no_table_path.write_text("# 无表格报告\n\n## 说明\n\n本报告没有数据表。\n", encoding="utf-8")
        no_table = run_cli("report-tables", str(no_table_path))
        assert no_table.stdout.strip() == "报告中没有可导出的 Markdown 表格。", (
            f"无表格清单提示不符：{no_table.stdout!r}"
        )
        assert not no_table.stderr, f"无表格清单意外写入标准错误：{no_table.stderr!r}"
        print("通过：无表格清单以退出码 0 给出预期提示。")

        empty_export = run_cli(
            "export-table-csv",
            str(no_table_path),
            "--all",
            "--output-dir",
            str(temporary_path / "空表格导出"),
            expected_status=2,
        )
        assert_chinese_error(
            empty_export, "无表格 CSV 导出", ("没有可导出的 Markdown 表格",)
        )
        print("通过：无表格 CSV 导出以退出码 2 给出中文错误提示。")

        missing_table = run_cli(
            "export-table-csv",
            str(report_path),
            "--table",
            "99",
            "--output",
            str(temporary_path / "不存在.csv"),
            expected_status=2,
        )
        assert_chinese_error(
            missing_table, "不存在的表格编号", ("编号", "序号", "范围", "不存在", "未找到")
        )
        print("通过：缺失表格编号以退出码 2 给出中文错误提示。")

        html_path = temporary_path / "报告.offline.html"
        run_cli(
            "export-report",
            str(report_path),
            "--format",
            "offline-html",
            "--output",
            str(html_path),
        )
        html = html_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in html or "<html" in html.lower(), "离线 HTML 缺少文档结构"
        assert "表格 CSV 冒烟报告" in html, "离线 HTML 缺少报告标题"
        print("通过：现有离线 HTML CLI 生成包含报告标题的 HTML 文件。")

        assert report_path.read_bytes() == original_bytes, "CLI 导出期间修改了原始 Markdown 文件"
        print("通过：所有 CLI 操作前后原始 Markdown 字节完全一致。")

    print("报告表格 CSV 冒烟通过：清单、单表/全部导出、错误路径和离线 HTML 均已实跑验证。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
