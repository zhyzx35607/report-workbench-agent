#!/usr/bin/env python3
"""通过已安装的正式命令行入口验证本地报告修订对比。"""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sysconfig
import tempfile


OLD_REPORT = """# 北区运营报告
## 摘要
北区本周完成 120 单，收入为 48,000 元。
## 服务质量
本周 120 笔配送中有 12 笔延迟。
## 重点事项
每周核对一次配送异常。
## 重点事项
旧稿中的第二条同名章节，仍需每周核对。
## 已结束活动
春季优惠活动已结束，共兑换 240 次。
"""
NEW_REPORT = """# 北区运营报告
## 摘要
北区本周完成 150 单，收入为 60,000 元。
## 服务质量
本周 150 笔配送中有 9 笔延迟。
## 重点事项
每周核对一次配送异常。
## 重点事项
新稿中的第二条同名章节，改为每周核对两次。
## 新增区域
南区新增 25 个客户，仍需人工复核。
"""
HIERARCHY_OLD = """# 报告
## 部门甲
甲部门正文。
## 部门乙
乙部门正文。
### 目标
乙部门原目标。
"""
HIERARCHY_NEW = """# 报告
## 部门甲
甲部门正文。
### 目标
甲部门新增目标。
## 部门乙
乙部门正文。
### 目标
乙部门原目标。
"""


def _run_cli(
    executable: str,
    temporary_directory: Path,
    arguments: list[str | Path],
    expected_output: Path,
) -> str:
    command = [executable, "compare-report", *map(str, arguments)]
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        command,
        cwd=temporary_directory,
        env=environment,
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
        print("标准错误：")
        print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")
    assert result.returncode == 0, f"正式命令失败：{result.stderr.strip()}"
    assert expected_output.is_file(), f"未生成预期审阅稿：{expected_output.name}"
    review = expected_output.read_text(encoding="utf-8")
    assert result.stdout == review, "终端结果与导出的 Markdown 审阅稿不一致"
    return review


def main() -> int:
    script_name = "report-workbench.exe" if os.name == "nt" else "report-workbench"
    environment_executable = Path(sysconfig.get_path("scripts")) / script_name
    executable = (
        str(environment_executable)
        if environment_executable.is_file()
        else shutil.which("report-workbench")
    )
    assert executable, "未找到已安装的 report-workbench 命令，请先执行 python -m pip install -e ."
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="report-revision-comparison-", dir=temporary_parent) as temporary:
        temp_dir = Path(temporary)
        old_path = temp_dir / "旧稿.md"
        new_path = temp_dir / "新稿.md"
        hierarchy_old_path = temp_dir / "层级旧稿.md"
        hierarchy_new_path = temp_dir / "层级新稿.md"
        review_path = temp_dir / "修订清单.md"
        identical_review_path = temp_dir / "相同稿清单.md"
        hierarchy_review_path = temp_dir / "层级清单.md"

        old_path.write_text(OLD_REPORT, encoding="utf-8")
        new_path.write_text(NEW_REPORT, encoding="utf-8")
        hierarchy_old_path.write_text(HIERARCHY_OLD, encoding="utf-8")
        hierarchy_new_path.write_text(HIERARCHY_NEW, encoding="utf-8")
        input_paths = (old_path, new_path, hierarchy_old_path, hierarchy_new_path)
        original_inputs = {path: path.read_bytes() for path in input_paths}

        review = _run_cli(
            executable,
            temp_dir,
            [old_path, new_path, "--output", review_path],
            review_path,
        )
        for expected in (
            "新增章节：1",
            "删除章节：1",
            "修改章节：3",
            "未变化章节：2",
            "## 新增章节（1）",
            "## 删除章节（1）",
            "## 修改章节（3）",
            "## 未变化章节（2）",
            "章节位置：`北区运营报告` / `新增区域`",
            "南区新增 25 个客户，仍需人工复核。",
            "章节位置：`北区运营报告` / `已结束活动`",
            "春季优惠活动已结束，共兑换 240 次。",
            "章节位置：`北区运营报告` / `服务质量`",
            "本周 120 笔配送中有 12 笔延迟。",
            "本周 150 笔配送中有 9 笔延迟。",
            "章节位置：`北区运营报告` / `重点事项`（第 2 个同级章节）",
            "旧稿中的第二条同名章节，仍需每周核对。",
            "新稿中的第二条同名章节，改为每周核对两次。",
            "章节位置：`北区运营报告` / `重点事项`\n正文未变化。",
            "北区本周完成 120 单，收入为 48,000 元。",
            "北区本周完成 150 单，收入为 60,000 元。",
        ):
            assert expected in review, f"修订清单缺少预期内容：{expected}"

        identical_review = _run_cli(
            executable,
            temp_dir,
            [old_path, old_path, "--output", identical_review_path],
            identical_review_path,
        )
        assert "两份报告的章节及正文内容相同，未发现变化。" in identical_review
        assert "未变化章节（6）" in identical_review
        assert "新增章节：0" in identical_review
        assert "删除章节：0" in identical_review
        assert "修改章节：0" in identical_review

        hierarchy_review = _run_cli(
            executable,
            temp_dir,
            [
                hierarchy_old_path,
                hierarchy_new_path,
                "--output",
                hierarchy_review_path,
            ],
            hierarchy_review_path,
        )
        assert "新增章节：1" in hierarchy_review
        assert "未变化章节：4" in hierarchy_review
        assert "章节位置：`报告` / `部门甲` / `目标`" in hierarchy_review
        assert "章节位置：`报告` / `部门乙` / `目标`" in hierarchy_review
        assert "甲部门新增目标。" in hierarchy_review
        assert "正文未变化。" in hierarchy_review

        for path, original in original_inputs.items():
            assert path.read_bytes() == original, f"输入报告被修改：{path.name}"

        print("结果摘要：通过；新增、删除、修改、未变化、重复标题、层级定位、同文件比较及输入不变均已验证。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
