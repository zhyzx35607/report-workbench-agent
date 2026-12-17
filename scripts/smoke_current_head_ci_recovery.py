#!/usr/bin/env python3
"""Generate a variance brief through the real CLI using isolated sample CSVs."""
from __future__ import annotations

import csv
from decimal import Decimal
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    temporary_parent = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    temporary_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="current-head-ci-recovery-", dir=temporary_parent) as temporary:
        workdir = Path(temporary)
        baseline = workdir / "baseline.csv"
        current = workdir / "current.csv"
        output = workdir / "report"
        baseline.write_text("region,revenue\nEast,100\nWest,200\n", encoding="utf-8")
        current.write_text("region,revenue\nEast,130\nWest,190\n", encoding="utf-8")

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "report_workbench_agent.variance_brief",
                "compare",
                str(baseline),
                str(current),
                "--metric",
                "revenue",
                "--group-by",
                "region",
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
            raise RuntimeError(f"Real report CLI failed ({result.returncode}):\n{result.stderr}")

        html_path = output / "brief.html"
        markdown_path = output / "brief.md"
        csv_path = output / "contributions.csv"
        missing = [path.name for path in (html_path, markdown_path, csv_path) if not path.is_file()]
        if missing:
            raise AssertionError(f"Report artifacts missing: {', '.join(missing)}")

        with csv_path.open(encoding="utf-8", newline="") as report_file:
            rows = {row["segment"]: row for row in csv.DictReader(report_file)}
        if set(rows) != {"East", "West"}:
            raise AssertionError(f"Unexpected contribution rows: {sorted(rows)}")
        expected = {
            "baseline_total": Decimal("300"),
            "current_total": Decimal("320"),
            "change": Decimal("20"),
            "East": Decimal("30"),
            "West": Decimal("-10"),
        }
        for segment, row in rows.items():
            for field in ("baseline_total", "current_total", "change"):
                if Decimal(row[field]) != expected[field]:
                    raise AssertionError(f"Unexpected {field} for {segment}: {row[field]}")
            if Decimal(row["contribution"]) != expected[segment]:
                raise AssertionError(f"Unexpected contribution for {segment}: {row['contribution']}")

        if "变化：20（" not in result.stdout or "贡献合计：20（与总变化核对一致）" not in result.stdout:
            raise AssertionError(f"CLI summary did not reconcile the generated report:\n{result.stdout}")

        markdown = markdown_path.read_text(encoding="utf-8")
        html = html_path.read_text(encoding="utf-8")
        for label, content, required in (
            ("Markdown", markdown, ("# Variance Brief", "## Period comparison", "## Segment contributions", "East", "West", "300", "320", "+20")),
            ("HTML", html, ("<title>Variance Brief</title>", "Period comparison", "Segment contributions", "East", "West", "300", "320", "+20")),
        ):
            missing_text = [text for text in required if text not in content]
            if missing_text:
                raise AssertionError(f"{label} report is missing key content: {', '.join(missing_text)}")

        print("Current HEAD real report CLI smoke passed")
        print("Generated and checked HTML, Markdown, and contribution CSV artifacts (300 → 320; +20).")


if __name__ == "__main__":
    main()
