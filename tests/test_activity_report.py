from __future__ import annotations

import csv
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from report_workbench_agent.activity_report.core import build_activity_report


ROOT = Path(__file__).resolve().parents[1]
CSV_FIELDS = [
    "date_range", "start_date", "end_date", "commit_count", "author_count",
    "active_days", "status", "sha", "committed_at", "author", "subject",
]
COMMIT_DATA = {
    "before": ("范围之前的提交", "2026-06-09T23:59:59+00:00", "范围外作者", "outside@example.com"),
    "start": ("开始日零点提交", "2026-06-10T00:00:00+14:00", "张三", "first@example.com"),
    "middle": ('修复 <script>alert("unsafe")</script> & 核验', "2026-06-10T12:34:56+00:00", "张三", "second@example.com"),
    "end": ("结束日最后一秒提交", "2026-06-11T23:59:59-12:00", "李四", "other@example.com"),
    "after": ("范围之后的提交", "2026-06-12T00:00:00+00:00", "范围外作者", "outside@example.com"),
}


def _git(repository: Path, *arguments: str, environment=None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=environment,
    )
    return result.stdout.strip()


def _commit(
    repository: Path,
    subject: str,
    committed_at: str,
    author: str = "测试作者",
    email: str = "test@example.com",
    authored_at: str = "2001-01-01T00:00:00+00:00",
) -> str:
    environment = os.environ.copy()
    environment.update({
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_AUTHOR_DATE": authored_at,
        "GIT_COMMITTER_NAME": "固定提交者",
        "GIT_COMMITTER_EMAIL": "committer@example.com",
        "GIT_COMMITTER_DATE": committed_at,
    })
    _git(repository, "commit", "--allow-empty", "--quiet", "-m", subject, environment=environment)
    return _git(repository, "rev-parse", "HEAD")


def _run_cli(*arguments: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, (str(ROOT), environment.get("PYTHONPATH", "")))
    )
    return subprocess.run(
        [sys.executable, "-m", "report_workbench", *arguments],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=environment,
    )


@pytest.fixture
def repository(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
    repository_path = tmp_path / "测试仓库"
    repository_path.mkdir()
    _git(repository_path, "init", "--quiet")
    _git(repository_path, "config", "commit.gpgSign", "false")
    _git(repository_path, "config", "core.hooksPath", str(tmp_path / "disabled-hooks"))
    return repository_path


@pytest.fixture
def activity_history(repository):
    commits = {
        name: _commit(repository, *details)
        for name, details in COMMIT_DATA.items()
    }
    return repository, commits


def test_inclusive_range_uses_committer_local_dates_and_author_names(activity_history):
    repository_path, commits = activity_history

    report = build_activity_report(repository_path, "2026-06-10", "2026-06-11")

    assert report["repository"] == str(repository_path.resolve())
    assert report["start_date"] == "2026-06-10"
    assert report["end_date"] == "2026-06-11"
    assert "2026-06-10" in report["period_label"]
    assert "2026-06-11" in report["period_label"]
    assert report["commit_count"] == 3
    assert report["author_count"] == 2
    assert report["active_days"] == 2
    actual_commits = {commit["sha"]: commit for commit in report["commits"]}
    assert set(actual_commits) == {commits[name] for name in ("start", "middle", "end")}
    for name in ("start", "middle", "end"):
        subject, committed_at, author, _email = COMMIT_DATA[name]
        actual_commit = actual_commits[commits[name]]
        assert actual_commit["subject"] == subject
        assert actual_commit["author"] == author
        actual_time = datetime.fromisoformat(actual_commit["committed_at"])
        expected_time = datetime.fromisoformat(committed_at)
        assert actual_time == expected_time
        assert actual_time.date() == expected_time.date()
        assert actual_time.utcoffset() == expected_time.utcoffset()


@pytest.mark.parametrize(
    ("start_date", "end_date", "expected_names", "author_count", "active_days"),
    [
        (None, None, set(COMMIT_DATA), 3, 4),
        ("2026-06-10", None, {"start", "middle", "end", "after"}, 3, 3),
        (None, "2026-06-11", {"before", "start", "middle", "end"}, 3, 3),
        ("2026-06-10", "2026-06-10", {"start", "middle"}, 1, 1),
    ],
)
def test_optional_and_same_day_ranges(
    activity_history, start_date, end_date, expected_names, author_count, active_days,
):
    repository_path, commits = activity_history

    report = build_activity_report(repository_path, start_date, end_date)

    assert report["start_date"] == start_date
    assert report["end_date"] == end_date
    assert report["period_label"]
    assert {commit["sha"] for commit in report["commits"]} == {
        commits[name] for name in expected_names
    }
    assert report["commit_count"] == len(expected_names)
    assert report["author_count"] == author_count
    assert report["active_days"] == active_days


@pytest.mark.parametrize(
    ("start_date", "end_date"),
    [
        ("2026-6-10", None),
        ("2026-02-29", None),
        ("2026-06-10T00:00:00", None),
        ("", None),
        (None, "2026-06-31"),
        ("2026-06-11", "2026-06-10"),
    ],
)
def test_invalid_dates_and_reversed_ranges_are_rejected(repository, start_date, end_date):
    with pytest.raises(ValueError):
        build_activity_report(repository, start_date, end_date)


def test_empty_repository_has_zero_activity(repository):
    report = build_activity_report(repository, "2026-06-10", "2026-06-11")

    assert report["commits"] == []
    assert report["commit_count"] == 0
    assert report["author_count"] == 0
    assert report["active_days"] == 0


def test_commit_dates_beyond_datetime_range_are_reported_and_filtered(repository):
    _commit(repository, "公元一万年的提交", "@253402300800 +0000")

    complete_report = build_activity_report(repository)
    bounded_report = build_activity_report(repository, end_date="9999-12-31")

    assert complete_report["commit_count"] == 1
    assert complete_report["active_days"] == 1
    assert complete_report["commits"][0]["committed_at"].startswith("10000-01-01T")
    assert bounded_report["commits"] == []
    assert bounded_report["commit_count"] == 0


def test_non_git_directory_is_rejected(repository, tmp_path):
    non_git = tmp_path / "普通目录"
    non_git.mkdir()

    with pytest.raises(ValueError, match="Git"):
        build_activity_report(non_git)


def test_old_dated_child_does_not_hide_in_range_ancestors(repository):
    oldest = _commit(repository, "范围内祖先", "2026-06-10T10:00:00+00:00")
    _commit(repository, "时间回退的子提交", "2026-01-01T10:00:00+00:00")
    newest = _commit(repository, "范围内最新提交", "2026-06-11T10:00:00+00:00")

    report = build_activity_report(repository, "2026-06-10", "2026-06-11")

    assert {commit["sha"] for commit in report["commits"]} == {oldest, newest}
    assert report["commit_count"] == 2
    assert report["active_days"] == 2


def test_only_head_reachable_commits_are_included(repository):
    original = _commit(repository, "HEAD 可达提交", "2026-06-10T10:00:00+00:00")
    _git(repository, "checkout", "--quiet", "-b", "other-history")
    _commit(repository, "仅其他分支可达", "2026-06-11T10:00:00+00:00")
    _git(repository, "checkout", "--quiet", "--detach", original)

    report = build_activity_report(repository, "2026-06-10", "2026-06-11")

    assert [commit["sha"] for commit in report["commits"]] == [original]
    assert report["commit_count"] == 1


def test_cli_exports_matching_activity_in_all_formats(activity_history, tmp_path):
    repository_path, commits = activity_history
    output = tmp_path / "导出结果"

    result = _run_cli(
        "activity", "--repo", str(repository_path), "--start-date", "2026-06-10",
        "--end-date", "2026-06-11", "--out", str(output),
    )

    assert result.returncode == 0, result.stderr
    assert "2026-06-10" in result.stdout and "2026-06-11" in result.stdout
    assert "提交数：3" in result.stdout
    assert "作者数：2" in result.stdout
    assert "活动天数：2" in result.stdout
    markdown = (output / "activity.md").read_text(encoding="utf-8")
    html = (output / "activity.html").read_text(encoding="utf-8")
    for document in (markdown, html):
        assert "2026-06-10" in document and "2026-06-11" in document
        assert "提交数：3" in document
        assert "作者数：2" in document
        assert "活动天数：2" in document
        assert COMMIT_DATA["start"][0] in document
        assert COMMIT_DATA["end"][0] in document
        assert COMMIT_DATA["before"][0] not in document
        assert COMMIT_DATA["after"][0] not in document
    assert "<html" in html and "</html>" in html
    assert '<script>alert("unsafe")</script>' not in html
    assert "&lt;script&gt;" in html
    with (output / "activity.csv").open(encoding="utf-8-sig", newline="") as report_file:
        reader = csv.DictReader(report_file)
        assert reader.fieldnames == CSV_FIELDS
        rows = list(reader)
    assert len(rows) == 3
    by_sha = {row["sha"]: row for row in rows}
    assert set(by_sha) == {commits[name] for name in ("start", "middle", "end")}
    for name in ("start", "middle", "end"):
        subject, committed_at, author, _email = COMMIT_DATA[name]
        row = by_sha[commits[name]]
        assert row["date_range"] and "2026-06-10" in row["date_range"]
        assert "2026-06-11" in row["date_range"]
        assert row["start_date"] == "2026-06-10"
        assert row["end_date"] == "2026-06-11"
        assert (row["commit_count"], row["author_count"], row["active_days"]) == ("3", "2", "2")
        assert row["status"]
        assert row["committed_at"] == committed_at
        assert row["author"] == author
        assert row["subject"] == subject


def test_cli_uses_current_repository_and_default_output_directory(activity_history):
    repository_path, commits = activity_history

    result = _run_cli("activity", cwd=repository_path)

    output = repository_path / "activity-report"
    assert result.returncode == 0, result.stderr
    assert "日期范围：全部日期" in result.stdout
    assert "提交数：5" in result.stdout
    assert "作者数：3" in result.stdout
    assert "活动天数：4" in result.stdout
    assert all((output / f"activity.{suffix}").is_file() for suffix in ("html", "md", "csv"))
    with (output / "activity.csv").open(encoding="utf-8-sig", newline="") as report_file:
        rows = list(csv.DictReader(report_file))
    assert {row["sha"] for row in rows} == set(commits.values())
    assert all(row["date_range"] == "全部日期" for row in rows)


@pytest.mark.parametrize(
    ("date_arguments", "start_date", "end_date", "count"),
    [
        ([], "", "", "5"),
        (["--start-date", "2026-06-10"], "2026-06-10", "", "4"),
        (["--end-date", "2026-06-11"], "", "2026-06-11", "4"),
    ],
)
def test_cli_accepts_optional_date_bounds(activity_history, tmp_path, date_arguments, start_date, end_date, count):
    repository_path, _commits = activity_history
    output = tmp_path / "optional-bounds"

    result = _run_cli("activity", "--repo", str(repository_path), "--out", str(output), *date_arguments)

    assert result.returncode == 0, result.stderr
    with (output / "activity.csv").open(encoding="utf-8-sig", newline="") as report_file:
        rows = list(csv.DictReader(report_file))
    assert len(rows) == int(count)
    assert all(row["start_date"] == start_date for row in rows)
    assert all(row["end_date"] == end_date for row in rows)
    assert all(row["commit_count"] == count for row in rows)


def test_cli_empty_range_exports_summary_and_friendly_message(activity_history, tmp_path):
    repository_path, _commits = activity_history
    output = tmp_path / "empty-range"

    result = _run_cli(
        "activity", "--repo", str(repository_path), "--start-date", "2027-01-01",
        "--end-date", "2027-01-03", "--out", str(output),
    )

    assert result.returncode == 0, result.stderr
    for content in (
        result.stdout,
        (output / "activity.md").read_text(encoding="utf-8"),
        (output / "activity.html").read_text(encoding="utf-8"),
    ):
        assert "2027-01-01" in content and "2027-01-03" in content
        assert "暂无活动记录" in content
        assert "提交数：0" in content
        assert "作者数：0" in content
        assert "活动天数：0" in content
    with (output / "activity.csv").open(encoding="utf-8-sig", newline="") as report_file:
        rows = list(csv.DictReader(report_file))
    assert len(rows) == 1
    assert rows[0]["start_date"] == "2027-01-01"
    assert rows[0]["end_date"] == "2027-01-03"
    assert all(rows[0][field] == "0" for field in ("commit_count", "author_count", "active_days"))
    assert all(rows[0][field] == "" for field in ("sha", "committed_at", "author", "subject"))
    assert "暂无活动记录" in rows[0]["status"]


@pytest.mark.parametrize(
    "date_arguments",
    [
        ["--start-date", "2026-6-10"],
        ["--end-date", "2026-06-31"],
        ["--start-date", "2026-06-11", "--end-date", "2026-06-10"],
    ],
)
def test_cli_rejects_bad_dates_without_writing_reports(repository, tmp_path, date_arguments):
    output = tmp_path / "invalid-range"

    result = _run_cli("activity", "--repo", str(repository), "--out", str(output), *date_arguments)

    assert result.returncode != 0
    assert "日期" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


@pytest.mark.parametrize(
    ("arguments", "expected_options"),
    [
        (["--help"], ["--host", "--port", "activity"]),
        (["activity", "--help"], ["--repo", "--start-date", "--end-date", "--out"]),
    ],
)
def test_workbench_and_activity_help_are_available(arguments, expected_options):
    result = _run_cli(*arguments)

    assert result.returncode == 0, result.stderr
    assert "用法：" in result.stdout
    assert all(option in result.stdout for option in expected_options)
