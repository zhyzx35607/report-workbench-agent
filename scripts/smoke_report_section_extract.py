#!/usr/bin/env python3
"""Exercise numbered report-section listing and selected-section export via the CLI."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
REPORT_NAME = "源报告.md"
OUTPUT_NAME = "精简报告.md"
REPORT = """# 章节导出冒烟报告

导言不应作为所选章节正文导出。

## 结论

结论正文标记。

- 列表项目标记

```python
# 代码围栏里的伪标题
print("保留代码标记")
```

### 细节

嵌套正文标记。

## 同名章节

重复章节第一份标记。

## 同名章节

重复章节第二份标记。

## 收尾

收尾正文标记。
"""

NUMBERED_SECTION = re.compile(
    r"^\s*(?:[-*+]\s*)?(\d+(?:\.\d+)*)(?:[.)])?\s+(.+?)\s*$"
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_cli(temporary_path: Path, arguments: list[str]) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "report_workbench", *arguments]
    environment = os.environ.copy()
    pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(ROOT), pythonpath) if part
    )
    result = subprocess.run(
        command,
        cwd=temporary_path,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    print(f"[{temporary_path.name}] $ {shlex.join(command)}")
    print(f"退出码：{result.returncode}")
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode:
        details = result.stderr.strip() or result.stdout.strip() or "无错误详情"
        details = details.replace(str(ROOT), "<仓库>")
        raise RuntimeError(f"CLI 命令失败（退出码 {result.returncode}）：{details}")
    return result


def parse_sections(listing: str) -> list[tuple[str, str]]:
    sections = []
    for line in listing.splitlines():
        match = NUMBERED_SECTION.match(line)
        if match:
            sections.append((match.group(1), match.group(2)))
    return sections


def check_section_listing(listing: str) -> None:
    sections = parse_sections(listing)
    expected = [
        ("1", "结论"),
        ("1.1", "细节"),
        ("2", "同名章节"),
        ("3", "同名章节"),
        ("4", "收尾"),
    ]
    assert sections == expected, f"章节编号或顺序错误：{sections!r}"
    assert all(title != "代码围栏里的伪标题" for _, title in sections), (
        "代码围栏中的井号不应被识别为章节标题"
    )


def check_export(markdown: str) -> None:
    expected_headings = ["## 结论", "### 细节", "## 同名章节", "## 收尾"]
    heading_positions = [markdown.index(heading) for heading in expected_headings]
    assert heading_positions == sorted(heading_positions), (
        f"导出章节顺序错误：{heading_positions}"
    )
    assert markdown.count("### 细节") == 1, "父子章节同时选择时，子章节不应重复导出"
    assert markdown.count("嵌套正文标记") == 1, "嵌套章节正文不应重复导出"

    selected_markers = [
        "结论正文标记",
        "嵌套正文标记",
        "重复章节第二份标记",
        "收尾正文标记",
    ]
    marker_positions = [markdown.index(marker) for marker in selected_markers]
    assert marker_positions == sorted(marker_positions), (
        f"选择结果未按源稿顺序导出：{marker_positions}"
    )
    assert "重复章节第一份标记" not in markdown, "未选择的同名章节不应出现在导出稿中"
    assert "导言不应作为所选章节正文导出" not in markdown, "未选择的导言不应出现在导出稿中"
    assert "- 列表项目标记" in markdown, "所选章节中的列表未保留"
    assert "```python\n# 代码围栏里的伪标题\nprint(\"保留代码标记\")\n```" in markdown, (
        "所选章节中的代码围栏未原样保留"
    )


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="report-section-smoke-") as temporary:
        temporary_path = Path(temporary)
        report_path = temporary_path / REPORT_NAME
        output_path = temporary_path / OUTPUT_NAME
        report_path.write_text(REPORT, encoding="utf-8")
        original_digest = digest(report_path)

        listing = run_cli(
            temporary_path,
            ["report-sections", REPORT_NAME],
        )
        check_section_listing(listing.stdout)
        assert digest(report_path) == original_digest, "章节清单命令修改了源稿"

        run_cli(
            temporary_path,
            [
                "export-sections",
                REPORT_NAME,
                "--section",
                "3",
                "--section",
                "1.1",
                "--section",
                "1",
                "--section",
                "4",
                "--output",
                OUTPUT_NAME,
            ],
        )
        assert output_path.is_file(), "CLI 未生成章节导出 Markdown 文件"
        markdown = output_path.read_text(encoding="utf-8")
        check_export(markdown)
        assert digest(report_path) == original_digest, "章节导出命令修改了源稿"

        print(f"临时工作目录：{temporary_path.name}")
        print(f"源稿 SHA-256 未变化：{original_digest}")
        print("导出 Markdown 样例：")
        print("---")
        print(markdown.rstrip())
        print("---")
    print("通过：编号区分、层级去重、所选内容和顺序均正确，源稿保持不变。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
