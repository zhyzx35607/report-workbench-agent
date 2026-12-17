from __future__ import annotations

import re
import subprocess
from datetime import date
from pathlib import Path


def _parse_date(value: str | None, label: str) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(f"{label}必须是有效的 YYYY-MM-DD 日期")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label}必须是有效的 YYYY-MM-DD 日期") from exc


def _git(repository: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", str(repository), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:
        raise ValueError("未找到 Git，请先安装 Git 后重试") from exc
    except OSError as exc:
        raise ValueError("无法运行 Git 读取仓库") from exc


def build_activity_report(
    repo: Path,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    start = _parse_date(start_date, "开始日期")
    end = _parse_date(end_date, "结束日期")
    if start is not None and end is not None and start > end:
        raise ValueError("开始日期不能晚于结束日期")
    start_key = (start.year, start.month, start.day) if start is not None else None
    end_key = (end.year, end.month, end.day) if end is not None else None

    repository = Path(repo).resolve()
    if _git(repository, "rev-parse", "--git-dir").returncode:
        raise ValueError(f"指定路径不是有效的 Git 仓库：{repository}")

    head = _git(repository, "rev-parse", "--verify", "--quiet", "HEAD")
    commits = []
    active_days = set()
    if head.returncode not in (0, 1):
        raise ValueError("无法读取 Git 仓库的 HEAD")
    if head.returncode == 0:
        history = _git(
            repository,
            "log",
            "--no-color",
            "--no-decorate",
            "--no-show-signature",
            "-z",
            "--format=%H%x00%cI%x00%an%x00%s",
            "HEAD",
            "--",
        )
        if history.returncode:
            raise ValueError("无法读取 Git 仓库的提交记录")
        fields = history.stdout.removesuffix("\0").split("\0")
        for index in range(0, len(fields), 4):
            sha, committed_at, author, subject = fields[index:index + 4]
            committed_day = tuple(
                int(part) for part in committed_at.partition("T")[0].split("-")
            )
            if start_key is not None and committed_day < start_key:
                continue
            if end_key is not None and committed_day > end_key:
                continue
            commits.append({
                "sha": sha,
                "committed_at": committed_at,
                "author": author,
                "subject": subject,
            })
            active_days.add(committed_day)

    period_label = (
        f"{start_date or '不限'} 至 {end_date or '不限'}"
        if start_date is not None or end_date is not None else "全部日期"
    )
    return {
        "repository": str(repository),
        "start_date": start_date,
        "end_date": end_date,
        "period_label": period_label,
        "commit_count": len(commits),
        "author_count": len({commit["author"] for commit in commits}),
        "active_days": len(active_days),
        "commits": commits,
    }
