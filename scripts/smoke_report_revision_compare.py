#!/usr/bin/env python3
"""通过正式导入入口和真实 CLI 验证报告修订比较。"""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient

from report_workbench.app import create_app


ROOT = Path(__file__).resolve().parents[1]
OLD_SECTIONS = [
    ("摘要", "北区本周完成 120 单，收入为 48,000 元。"),
    ("服务质量", "本周 120 笔配送中有 12 笔延迟。"),
    ("重点事项", "每周核对一次配送异常。"),
    ("重点事项", "旧稿中的第二条同名章节，仍需每周核对。"),
    ("已结束活动", "春季优惠活动已结束，共兑换 240 次。"),
]
NEW_SECTIONS = [
    ("摘要", "北区本周完成 150 单，收入为 60,000 元。"),
    ("服务质量", "本周 150 笔配送中有 9 笔延迟。"),
    ("重点事项", "每周核对一次配送异常。"),
    ("重点事项", "新稿中的第二条同名章节，改为每周核对两次。"),
    ("新增区域", "南区新增 25 个客户，仍需人工复核。"),
]


def _create_docx(path: Path, title: str, sections: list[tuple[str, str]]) -> None:
    document = Document()
    document.add_heading(title, level=1)
    for heading, body in sections:
        document.add_heading(heading, level=2)
        document.add_paragraph(body)
    document.save(path)


def _import_report(client: TestClient, workspace: str, path: Path) -> dict:
    response = client.post(
        "/api/docx-import",
        headers={"X-Workspace-Id": workspace},
        files={
            "file": (
                path.name,
                path.read_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert response.status_code == 201, f"报告导入失败：{response.status_code} {response.text}"
    return response.json()


def _run_cli(arguments: list[str], expected_output: Path | None = None) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-m", "report_workbench", *map(str, arguments)]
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
    assert result.returncode == 0, f"命令失败：{result.stderr.strip()}"
    if expected_output is not None:
        assert expected_output.is_file(), f"未生成预期文件：{expected_output}"
    return result


def _report_markdown(client: TestClient, report_id: str, workspace: str) -> str:
    response = client.get(
        f"/api/jobs/{report_id}", headers={"X-Workspace-Id": workspace}
    )
    assert response.status_code == 200, f"读取导入报告失败：{response.status_code} {response.text}"
    report = response.json()
    assert report["status"] == "completed", "导入报告应为已完成状态"
    return report["markdown"]


def main() -> int:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    temporary_parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        prefix="report-revision-compare-", dir=temporary_parent
    ) as temporary:
        temp_dir = Path(temporary)
        data_dir = temp_dir / "workbench-data"
        old_docx = temp_dir / "旧稿.docx"
        new_docx = temp_dir / "新稿.docx"
        same_docx = temp_dir / "相同旧稿.docx"
        old_path = temp_dir / "旧稿.md"
        new_path = temp_dir / "新稿.md"
        same_path = temp_dir / "相同旧稿.md"
        review_path = temp_dir / "审阅稿.md"
        identical_review_path = temp_dir / "相同稿审阅.md"
        html_path = temp_dir / "新稿.offline.html"

        _create_docx(old_docx, "北区运营报告", OLD_SECTIONS)
        _create_docx(new_docx, "北区运营报告", NEW_SECTIONS)
        _create_docx(same_docx, "北区运营报告", OLD_SECTIONS)

        workspace = str(uuid4())
        with TestClient(create_app(data_dir)) as client:
            imported = [
                _import_report(client, workspace, path)
                for path in (old_docx, new_docx, same_docx)
            ]
            print("正式报告导入入口：POST /api/docx-import（已导入三份临时样例）")
            report_paths = (old_path, new_path, same_path)
            report_markdowns = [
                _report_markdown(client, report["id"], workspace) for report in imported
            ]
            for path, markdown in zip(report_paths, report_markdowns):
                path.write_text(markdown, encoding="utf-8")
            original_snapshots = [path.read_bytes() for path in report_paths]

            comparison = _run_cli(
                [
                    "compare-report",
                    old_path,
                    new_path,
                    "--output",
                    review_path,
                ],
                review_path,
            )
            review = review_path.read_text(encoding="utf-8")
            assert comparison.stdout == review, "终端结果与 Markdown 审阅稿不一致"
            for expected in (
                "旧稿：",
                "新稿：",
                "新增章节（1）",
                "删除章节（1）",
                "修改章节（3）",
                "未变化章节（2）",
                "新增区域",
                "已结束活动",
                "第 2 个同名章节",
                "旧稿中的第二条同名章节",
                "新稿中的第二条同名章节",
                "-北区本周完成 120 单，收入为 48,000 元。",
                "+北区本周完成 150 单，收入为 60,000 元。",
            ):
                assert expected in review, f"审阅稿缺少预期内容：{expected}"
            print("审阅稿片段：")
            print("\n".join(review.splitlines()[:34]))

            identical = _run_cli(
                [
                    "compare-report",
                    old_path,
                    same_path,
                    "--output",
                    identical_review_path,
                ],
                identical_review_path,
            )
            identical_review = identical_review_path.read_text(encoding="utf-8")
            assert identical.stdout == identical_review, "相同稿终端结果与导出稿不一致"
            assert "两份报告的章节及正文内容相同，未发现变化。" in identical_review
            assert "新增章节：0" in identical_review
            assert "删除章节：0" in identical_review
            assert "修改章节：0" in identical_review
            assert "未变化章节（6）" in identical_review

            exported = _run_cli(
                [
                    "export-report",
                    new_path,
                    "--format",
                    "offline-html",
                    "--output",
                    html_path,
                ],
                html_path,
            )
            html = html_path.read_text(encoding="utf-8")
            assert "<html" in html.lower(), "离线 HTML 文件缺少 HTML 文档标记"
            assert "南区新增 25 个客户" in html, "离线 HTML 未包含报告正文"
            assert "已导出 HTML 报告" in exported.stdout
            heading_start = html.find("<h2")
            print("离线 HTML 产物片段：")
            print(html[heading_start : heading_start + 180])

            for path, original, imported_report in zip(
                report_paths, original_snapshots, imported
            ):
                assert path.read_bytes() == original, f"原报告文件被改写：{path.name}"
                assert (
                    _report_markdown(client, imported_report["id"], workspace)
                    == original.decode("utf-8")
                ), f"工作台中保存的原报告被改写：{path.name}"

        print("结果摘要：通过；新增、删除、逐行修改、重复标题、相同稿、原稿不变及离线 HTML 均已验证。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
