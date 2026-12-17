#!/usr/bin/env python3
"""用隔离 Git 仓库和真实 CLI 核验日期范围活动报告。"""
from __future__ import annotations

import csv
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FIELDS = [
    "date_range", "start_date", "end_date", "commit_count", "author_count",
    "active_days", "status", "sha", "committed_at", "author", "subject",
]
NO_ACTIVITY = "所选日期范围内暂无活动记录"
FIXTURES = (
    ("范围之前的提交", "2026-11-30T23:59:59-12:00", "Before Only"),
    ("开始日零点的提交", "2026-12-01T00:00:00+14:00", "Boundary Author"),
    ("范围内的首次提交", "2026-12-08T12:00:00+00:00", "Inside Author"),
    ("范围内的再次提交", "2026-12-08T13:00:00+00:00", "Boundary Author"),
    ("结束日最后一秒的提交", "2026-12-15T23:59:59-12:00", "Inside Author"),
    ("范围之后的提交", "2026-12-16T00:00:00+14:00", "After Only"),
    ("当前分支不可达的提交", "2026-12-08T14:00:00+00:00", "Hidden Only"),
)


def run(command: list[str], environment: dict[str, str], *, announce: bool = False,
        success: bool = True) -> subprocess.CompletedProcess[str]:
    if announce:
        print("$ " + shlex.join(command), flush=True)
    result = subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True,
        encoding="utf-8", timeout=30, check=False,
    )
    if success and result.returncode:
        raise RuntimeError(f"命令失败（{result.returncode}）：{shlex.join(command)}\n"
                           f"{result.stdout}{result.stderr}")
    return result


def check_report(prefix: list[str], repository: Path, output: Path,
                 environment: dict[str, str], fixtures: list[dict[str, str]],
                 indexes: tuple[int, ...], start: str | None, end: str | None) -> None:
    command = prefix + ["--repo", str(repository), "--out", str(output)]
    if start is not None:
        command += ["--start-date", start]
    if end is not None:
        command += ["--end-date", end]
    result = run(command, environment, announce=True)
    paths = [output / f"activity.{suffix}" for suffix in ("html", "md", "csv")]
    assert all(path.is_file() for path in paths), f"缺少报告文件：{output}"
    documents = [path.read_text(encoding="utf-8") for path in paths[:2]]
    with paths[2].open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        assert reader.fieldnames == FIELDS, reader.fieldnames
        rows = list(reader)

    expected = [fixtures[index] for index in indexes]
    expected_by_sha = {commit["sha"]: commit for commit in expected}
    actual_by_sha = {row["sha"]: row for row in rows if row["sha"]}
    assert actual_by_sha.keys() == expected_by_sha.keys(), rows
    assert len(rows) == max(1, len(expected)), rows
    counts = {
        "commit_count": len(expected),
        "author_count": len({commit["author"] for commit in expected}),
        "active_days": len({commit["committed_at"][:10] for commit in expected}),
    }
    labels = {"commit_count": "提交数", "author_count": "作者数", "active_days": "活动天数"}
    period = f"{start or '不限'} 至 {end or '不限'}" if start or end else "全部日期"
    for row in rows:
        assert row["date_range"] == period, row
        assert row["start_date"] == (start or ""), row
        assert row["end_date"] == (end or ""), row
        for field, count in counts.items():
            assert row[field] == str(count), (field, row)
    for field, count in counts.items():
        summary = f"{labels[field]}：{count}"
        assert summary in result.stdout, result.stdout
        assert all(summary in content for content in documents), summary
    assert period in result.stdout, result.stdout
    assert all(period in content for content in documents), period
    for fixture in fixtures:
        included = fixture["sha"] in expected_by_sha
        for content in documents:
            assert (fixture["subject"] in content) == included, fixture
            assert (fixture["sha"] in content) == included, fixture
        if included:
            row = actual_by_sha[fixture["sha"]]
            for field in ("committed_at", "author", "subject"):
                assert row[field] == fixture[field], (field, row, fixture)
    if not expected:
        assert rows[0]["status"] == NO_ACTIVITY, rows[0]
        assert all(rows[0][field] == "" for field in ("sha", "committed_at", "author", "subject"))
        assert NO_ACTIVITY in result.stdout, result.stdout
        assert all(NO_ACTIVITY in content for content in documents)
    print(f"  {output.name}: 提交数={counts['commit_count']}，作者数={counts['author_count']}，"
          f"活动天数={counts['active_days']}；HTML/Markdown/CSV 已核对")


def main() -> None:
    temporary_parent = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    temporary_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="report-date-range-", dir=temporary_parent) as temporary:
        workdir = Path(temporary)
        hooks = workdir / "hooks"
        hooks.mkdir()
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment.update({
            "HOME": str(workdir / "home"),
            "XDG_CONFIG_HOME": str(workdir / "config"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "core.hooksPath",
            "GIT_CONFIG_VALUE_0": str(hooks),
            "GIT_CONFIG_KEY_1": "commit.gpgSign",
            "GIT_CONFIG_VALUE_1": "false",
            "GIT_TERMINAL_PROMPT": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": os.pathsep.join(
                filter(None, (str(ROOT), os.environ.get("PYTHONPATH", "")))
            ),
        })
        repository = workdir / "repository"
        run(["git", "init", "--quiet", "--initial-branch=main", "--template=", str(repository)], environment)
        fixtures = []
        for subject, committed_at, author in FIXTURES:
            commit_environment = {
                **environment,
                "GIT_AUTHOR_NAME": author,
                "GIT_AUTHOR_EMAIL": author.replace(" ", ".").lower() + "@example.invalid",
                "GIT_AUTHOR_DATE": "2024-01-01T12:00:00+00:00",
                "GIT_COMMITTER_NAME": "Isolated Smoke",
                "GIT_COMMITTER_EMAIL": "smoke@example.invalid",
                "GIT_COMMITTER_DATE": committed_at,
            }
            run(["git", "-C", str(repository), "commit", "--quiet", "--allow-empty", "-m", subject],
                commit_environment)
            sha = run(["git", "-C", str(repository), "rev-parse", "HEAD"], environment).stdout.strip()
            fixtures.append({"sha": sha, "committed_at": committed_at, "author": author, "subject": subject})
        run(["git", "-C", str(repository), "checkout", "--quiet", "--detach", fixtures[-2]["sha"]], environment)
        print("隔离 Git fixture：6 条 HEAD 可达提交，1 条其他分支提交；作者日期全部固定为 2024-01-01")
        prefix = [sys.executable, "-m", "report_workbench", "activity"]
        cases = (
            ("range", "2026-12-01", "2026-12-15", (1, 2, 3, 4)),
            ("empty", "2027-01-01", "2027-01-02", ()),
            ("start-day", "2026-12-01", "2026-12-01", (1,)),
            ("end-day", "2026-12-15", "2026-12-15", (4,)),
            ("start-only", "2026-12-01", None, (1, 2, 3, 4, 5)),
            ("end-only", None, "2026-12-15", (0, 1, 2, 3, 4)),
            ("unbounded", None, None, (0, 1, 2, 3, 4, 5)),
        )
        for name, start, end, indexes in cases:
            check_report(prefix, repository, workdir / name, environment, fixtures, indexes, start, end)
        installed = shutil.which("report-workbench")
        if installed:
            check_report([installed, "activity"], repository, workdir / "installed-entrypoint",
                         environment, fixtures, (1, 2, 3, 4), "2026-12-01", "2026-12-15")
        for name, arguments in (
            ("invalid-date", ["--start-date", "2026-02-30"]),
            ("reversed-range", ["--start-date", "2026-12-15", "--end-date", "2026-12-01"]),
        ):
            output = workdir / name
            result = run(prefix + ["--repo", str(repository), "--out", str(output)] + arguments,
                         environment, announce=True, success=False)
            assert result.returncode != 0, result.stdout
            assert not output.exists(), f"无效日期产生了输出：{output}"
            print(f"  {name}: 正确拒绝，退出码={result.returncode}，无报告产物")
    print("日期范围活动报告真实 CLI 冒烟通过；隔离仓库与报告产物已自动清理")


if __name__ == "__main__":
    main()
