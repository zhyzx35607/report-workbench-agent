#!/usr/bin/env python3
"""通过正式 CLI 冒烟验证多份 Markdown 报告汇编。"""
from __future__ import annotations

from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]


def _brief(output: str, limit: int = 240) -> str:
    summary = " ".join(output.split())
    if not summary:
        return "（空）"
    if len(summary) > limit:
        return f"{summary[:limit]}…"
    return summary


def main() -> None:
    first_bytes = (
        "# 第一份合成报告\n\n"
        "## 第一份报告章节\n\n"
        "第一份报告正文唯一标记：SMOKE_REPORT_BODY_FIRST。\n"
    ).encode("utf-8")
    second_bytes = (
        "# 第二份合成报告\n\n"
        "## 第二份报告章节\n\n"
        "第二份报告正文唯一标记：SMOKE_REPORT_BODY_SECOND。\n"
    ).encode("utf-8")

    with tempfile.TemporaryDirectory(prefix="report-source-bundle-smoke-") as temporary:
        temporary_path = Path(temporary)
        first_report = temporary_path / "第一份合成报告.md"
        second_report = temporary_path / "第二份合成报告.md"
        output_report = temporary_path / "汇编报告.md"
        first_report.write_bytes(first_bytes)
        second_report.write_bytes(second_bytes)

        command = [
            sys.executable,
            "-m",
            "report_workbench",
            "bundle-reports",
            str(first_report),
            str(second_report),
            "--output",
            str(output_report),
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

        print(f"命令：{shlex.join(command)}")
        print(f"CLI 退出码：{result.returncode}")
        print(f"CLI stdout：{_brief(result.stdout)}")
        print(f"CLI stderr：{_brief(result.stderr)}")

        assert result.returncode == 0, (
            f"报告汇编 CLI 失败（退出码 {result.returncode}）：\n"
            f"stdout：{result.stdout}\nstderr：{result.stderr}"
        )
        assert output_report.is_file(), "CLI 未生成汇编报告文件。"
        bundled = output_report.read_text(encoding="utf-8")

        assert "## 目录" in bundled, "汇编报告缺少目录。"
        assert "## 来源索引" in bundled, "汇编报告缺少来源索引。"
        assert "第一份报告章节" in bundled, "汇编报告缺少第一份报告章节。"
        assert "第二份报告章节" in bundled, "汇编报告缺少第二份报告章节。"
        contents = bundled.split("## 目录\n", 1)[1].split("\n## 来源索引\n", 1)[0]
        assert contents.index("[第一份合成报告](#chapter-1)") < contents.index(
            "[第二份合成报告](#chapter-2)"
        ), "目录章节未按指定输入顺序排列。"
        assert bundled.find("<a id=\"chapter-1\"></a>") < bundled.find(
            "<a id=\"chapter-2\"></a>"
        ), (
            "汇编报告章节未按指定输入顺序排列。"
        )

        first_body = bundled.find("SMOKE_REPORT_BODY_FIRST")
        second_body = bundled.find("SMOKE_REPORT_BODY_SECOND")
        assert first_body >= 0 and second_body >= 0, "汇编报告缺少合成正文标记。"
        assert first_body < second_body, "汇编报告正文未按指定输入顺序排列。"

        source_index = bundled[bundled.find("来源索引") :]
        first_source_line = next(
            (line for line in source_index.splitlines() if first_report.name in line), ""
        )
        second_source_line = next(
            (line for line in source_index.splitlines() if second_report.name in line), ""
        )
        assert first_source_line.startswith("| [第一份合成报告](#chapter-1) | ["), (
            "来源索引未将第一份报告章节映射到正确的输入文件。"
        )
        assert quote(first_report.name, safe="/:@-._~") in first_source_line, (
            "来源索引未正确映射第一份输入文件。"
        )
        assert second_source_line.startswith("| [第二份合成报告](#chapter-2) | ["), (
            "来源索引未将第二份报告章节映射到正确的输入文件。"
        )
        assert quote(second_report.name, safe="/:@-._~") in second_source_line, (
            "来源索引未正确映射第二份输入文件。"
        )
        assert source_index.index(first_source_line) < source_index.index(second_source_line), (
            "来源索引未按指定输入顺序排列。"
        )
        assert first_report.read_bytes() == first_bytes, "第一份原始报告字节发生变化。"
        assert second_report.read_bytes() == second_bytes, "第二份原始报告字节发生变化。"

    print("通过：目录、来源索引、输入顺序、来源文件映射和原稿字节均已验证。")


if __name__ == "__main__":
    main()
