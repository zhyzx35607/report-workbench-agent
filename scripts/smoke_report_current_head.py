#!/usr/bin/env python3
"""用最小本地 CSV 通过真实方差简报 CLI 核验报告产物。"""
from __future__ import annotations

import csv
import os
from decimal import Decimal, localcontext
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    temporary_parent = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    temporary_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="report-current-head-", dir=temporary_parent) as temporary:
        workdir = Path(temporary)
        baseline = workdir / "基准.csv"
        current = workdir / "当前.csv"
        output = workdir / "结果"
        baseline.write_text("区域,收入\n华东,1e38\n", encoding="utf-8")
        current.write_text("区域,收入\n华东,1e38\n华东,1e-38\n", encoding="utf-8")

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
            encoding="utf-8",
            cwd=ROOT,
        )
        if result.returncode:
            raise RuntimeError(f"真实报告 CLI 执行失败（退出码 {result.returncode}）：\n{result.stderr}")

        html_path = output / "brief.html"
        markdown_path = output / "brief.md"
        csv_path = output / "contributions.csv"
        missing = [path.name for path in (html_path, markdown_path, csv_path) if not path.is_file()]
        if missing:
            raise AssertionError(f"报告缺少输出文件：{', '.join(missing)}")

        with csv_path.open(encoding="utf-8", newline="") as report_file:
            rows = list(csv.DictReader(report_file))
        if len(rows) != 1:
            raise AssertionError(f"贡献 CSV 应有一条分组记录，实际为 {len(rows)} 条")
        row = rows[0]
        expected_baseline = Decimal("1e38")
        expected_change = Decimal("1e-38")
        with localcontext() as context:
            context.prec = 80
            expected_current = expected_baseline + expected_change
        actual_values = {
            "基准总额": Decimal(row["baseline_total"]),
            "当前总额": Decimal(row["current_total"]),
            "总变化": Decimal(row["change"]),
            "华东贡献": Decimal(row["contribution"]),
        }
        expected_values = {
            "基准总额": expected_baseline,
            "当前总额": expected_current,
            "总变化": expected_change,
            "华东贡献": expected_change,
        }
        if row["segment"] != "华东":
            raise AssertionError(f"分组名称不符：{row['segment']!r}")
        for label, expected in expected_values.items():
            actual = actual_values[label]
            if actual != expected:
                raise AssertionError(f"{label}不符：期望 {expected}，实际 {actual}")

        expected_display = format(expected_change, "f")
        if f"变化：{expected_display}（" not in result.stdout:
            raise AssertionError(f"CLI 摘要未呈现实际变化值：\n{result.stdout}")
        if f"贡献合计：{expected_display}（与总变化核对一致）" not in result.stdout:
            raise AssertionError(f"CLI 摘要未核对贡献合计：\n{result.stdout}")

        markdown = markdown_path.read_text(encoding="utf-8")
        html = html_path.read_text(encoding="utf-8")
        for text in ("## Period comparison", "## Segment contributions", "华东", "Reconciliation"):
            if text not in markdown:
                raise AssertionError(f"Markdown 报告缺少关键内容：{text}")
        for text in ("Variance Brief", "Period comparison", "Segment contributions", "华东"):
            if text not in html:
                raise AssertionError(f"HTML 报告缺少关键内容：{text}")

        rendered_values = {
            "基准总额": format(expected_baseline, ",f"),
            "当前总额": format(expected_current, ",f"),
            "华东贡献": f"+{format(expected_change, 'f')}",
        }
        for format_name, content in (("Markdown", markdown), ("HTML", html)):
            for label, expected in rendered_values.items():
                if expected not in content:
                    raise AssertionError(f"{format_name} 报告中的{label}不符，未找到 {expected}")

        print("方差简报真实 CLI 冒烟通过")
        print(f"基准总额：{actual_values['基准总额']}")
        print(f"当前总额：{actual_values['当前总额']}")
        print(f"总变化：{actual_values['总变化']}；华东贡献：{actual_values['华东贡献']}")
        print("已核对 HTML、Markdown 与贡献 CSV 的关键文字、汇总值和输出文件")


if __name__ == "__main__":
    main()
