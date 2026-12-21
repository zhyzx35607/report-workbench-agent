#!/usr/bin/env python3
"""通过已安装的 report-workbench CLI 验证章节清单和节选导出。"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
from typing import TextIO


REPORT = Path(__file__).resolve().parents[1] / "examples" / "selected_chapters" / "report.md"
EXPECTED_SECTIONS = [
    "- 1. 试点概况",
    "- 1.1. 统计口径",
    "- 1.1.1. 复核样例",
    "- 2. 复盘记录",
    "- 3. 资料归档",
    "- 4. 复盘记录",
]
SELECTED_TEXT = (
    "本月完成 3 场公益服务活动",
    "各场次分别登记",
    "代码中的标题样例",
    "第二轮复盘确认登记表已核对完毕",
)
OMITTED_TEXT = (
    "本报告中的活动、记录和数据均为虚构",
    "首轮复盘发现纸质记录仍需补录",
    "资料归档",
    "旧版登记表已经归档",
)
TABLE = """| 项目 | 数量 | 说明 |
| --- | ---: | --- |
| 服务场次 | 3 | 现场活动 |
| 登记人次 | 42 | 按场次累计 |"""
CODE_BLOCK = '''```python
# 代码中的标题样例
def review_status():
    return "待复核"
```'''


def run_cli(command: list[str], directory: Path, log: TextIO) -> str:
    log.write(f"$ {shlex.join(command)}\n")
    log.flush()
    environment = os.environ.copy()
    project_path = str(Path(__file__).resolve().parents[1])
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = os.pathsep.join(
        path for path in (project_path, existing_pythonpath) if path
    )
    result = subprocess.run(
        command,
        cwd=directory,
        env={**environment, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    log.write(f"{result.stdout}{result.stderr}退出码 {result.returncode}\n\n")
    if result.returncode:
        details = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{command[1]} 退出码为 {result.returncode}。{details}")
    return result.stdout


def check_selection(document: str, format_name: str) -> None:
    for marker in SELECTED_TEXT:
        assert document.count(marker) == 1, f"{format_name} 应只保留一处 {marker!r}"
    positions = [document.index(marker) for marker in SELECTED_TEXT]
    assert positions == sorted(positions), f"{format_name} 的章节顺序与源报告不符"
    for marker in OMITTED_TEXT:
        assert marker not in document, f"{format_name} 含有未选内容 {marker!r}"


def run_smoke(cli: str, directory: Path, log: TextIO) -> None:
    original = REPORT.read_bytes()
    listing = run_cli([cli, "report-sections", str(REPORT)], directory, log)
    sections = [line for line in listing.splitlines() if line.startswith("- ")]
    assert sections == EXPECTED_SECTIONS, f"章节编号或标题不符。实际清单为 {sections!r}"

    export = [
        cli, "export-sections", str(REPORT),
        "--section", "4", "--section", "1.1", "--section", "1", "--section", "1",
    ]
    markdown_path = directory / "selected-report.md"
    run_cli([*export, "--output", str(markdown_path)], directory, log)
    markdown = markdown_path.read_text(encoding="utf-8")
    check_selection(markdown, "Markdown")
    assert TABLE in markdown, "Markdown 表格与源报告不符"
    assert CODE_BLOCK in markdown, "Markdown 代码块与源报告不符"

    html_path = directory / "selected-report.offline.html"
    run_cli([*export, "--format", "offline-html", "--output", str(html_path)], directory, log)
    html = html_path.read_text(encoding="utf-8")
    check_selection(html, "离线 HTML")
    assert '<nav class="report-toc"' in html, "离线 HTML 缺少章节目录"
    assert "<table>" in html and "<pre><code" in html, "离线 HTML 缺少表格或代码块"
    assert REPORT.read_bytes() == original, "CLI 修改了输入报告"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="存放本次验证子目录的路径")
    args = parser.parse_args()
    cli = shutil.which("report-workbench")
    if cli is None:
        parser.error("未找到 report-workbench。请在当前 Python 环境执行 python -m pip install -e .")

    output_dir = args.output_dir
    if output_dir is not None:
        output_dir = output_dir.expanduser().resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="report-selected-chapters-", dir=output_dir))
    print(f"验证产物保存在 {directory}", flush=True)
    with (directory / "smoke-output.log").open("w", encoding="utf-8") as log:
        try:
            run_smoke(cli, directory, log)
        except (AssertionError, OSError, RuntimeError) as exc:
            log.write(f"验证失败。{exc}\n")
            parser.exit(1, f"验证失败。{exc}\n")
        message = "章节编号、节选顺序、去重及两种导出格式均通过验证。源报告字节保持一致。"
        log.write(f"{message}\n")
        print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
