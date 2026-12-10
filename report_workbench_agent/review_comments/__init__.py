"""持久化报告审阅意见。"""

from __future__ import annotations

import html
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from urllib.parse import quote
from uuid import uuid4


class ReviewCommentNotFound(LookupError):
    """报告或审阅意见不属于当前工作区，或已不存在。"""


def _now() -> str:
    # Preserve edit ordering when several actions happen within one second.
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _text(value: str, field: str, maximum: int, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field}必须是文本")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{field}不能为空")
    if len(value) > maximum:
        raise ValueError(f"{field}不得超过 {maximum} 个字符")
    return value


def _section_anchor_ids(markdown: str) -> set[str]:
    """生成编辑器锚点，并兼容唯一标题原文作为锚点的旧调用。"""
    anchors = {"section:0"}
    occurrences: dict[str, int] = {}
    labels: dict[str, int] = {}
    for match in re.finditer(r"^#{1,6}\s+(.+?)\s*#*\s*$", markdown, re.MULTILINE):
        label = match.group(1).strip()
        labels[label] = labels.get(label, 0) + 1
        normalized = unicodedata.normalize("NFKC", label).lower()
        slug_parts: list[str] = []
        separated = False
        for character in normalized:
            if unicodedata.category(character)[0] in {"L", "N"}:
                if separated and slug_parts:
                    slug_parts.append("-")
                slug_parts.append(character)
                separated = False
            else:
                separated = True
        slug = "".join(slug_parts) or quote(normalized, safe="-_.!~*'()")
        occurrence = occurrences.get(slug, 0) + 1
        occurrences[slug] = occurrence
        suffix = f"-{occurrence}" if occurrence > 1 else ""
        anchors.add(f"section:heading:{slug}{suffix}")
    anchors.update(label for label, count in labels.items() if count == 1)
    return anchors


class ReviewComments:
    """使用工作台数据库保存报告意见与回复。"""

    def __init__(self, store):
        self.store = store
        with self.store.connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS report_review_comments (
                id TEXT PRIMARY KEY,
                report_id TEXT NOT NULL,
                workspace TEXT NOT NULL,
                anchor_type TEXT NOT NULL,
                anchor_id TEXT NOT NULL,
                anchor_label TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL,
                author TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                resolved_at TEXT
            )""")
            conn.execute("""CREATE INDEX IF NOT EXISTS report_review_comments_report
                ON report_review_comments(report_id, workspace, created_at)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS report_review_replies (
                id TEXT PRIMARY KEY,
                comment_id TEXT NOT NULL,
                report_id TEXT NOT NULL,
                workspace TEXT NOT NULL,
                body TEXT NOT NULL,
                author TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""")
            conn.execute("""CREATE INDEX IF NOT EXISTS report_review_replies_comment
                ON report_review_replies(comment_id, report_id, workspace, created_at)""")

    @staticmethod
    def _ensure_report(conn: sqlite3.Connection, report_id: str, workspace: str) -> str:
        row = conn.execute(
            "SELECT markdown FROM jobs WHERE id=? AND workspace=? AND status='completed'",
            (report_id, workspace),
        ).fetchone()
        if row is None:
            raise ReviewCommentNotFound("报告不存在")
        return row["markdown"]

    @staticmethod
    def _row(conn: sqlite3.Connection, report_id: str, workspace: str, comment_id: str):
        return conn.execute(
            """SELECT * FROM report_review_comments
               WHERE id=? AND report_id=? AND workspace=?""",
            (comment_id, report_id, workspace),
        ).fetchone()

    @staticmethod
    def _comment_dict(row) -> dict:
        return {
            "id": row["id"],
            "report_id": row["report_id"],
            "anchor_type": row["anchor_type"],
            "anchor_id": row["anchor_id"],
            "anchor_label": row["anchor_label"],
            "body": row["body"],
            "author": row["author"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "resolved_at": row["resolved_at"],
            "resolved": row["resolved_at"] is not None,
            "status": "resolved" if row["resolved_at"] is not None else "open",
        }

    @staticmethod
    def _replies(conn: sqlite3.Connection, report_id: str, workspace: str, comment_id: str) -> list[dict]:
        rows = conn.execute(
            """SELECT id,body,author,created_at,updated_at FROM report_review_replies
               WHERE comment_id=? AND report_id=? AND workspace=? ORDER BY created_at,rowid""",
            (comment_id, report_id, workspace),
        ).fetchall()
        return [dict(row) for row in rows]

    def get(self, report_id: str, workspace: str, comment_id: str) -> dict:
        with self.store.connect() as conn:
            self._ensure_report(conn, report_id, workspace)
            row = self._row(conn, report_id, workspace, comment_id)
            if row is None:
                raise ReviewCommentNotFound("审阅意见不存在")
            comment = self._comment_dict(row)
            comment["replies"] = self._replies(conn, report_id, workspace, comment_id)
            return comment

    def list(self, report_id: str, workspace: str, unresolved_only: bool = False) -> list[dict]:
        with self.store.connect() as conn:
            self._ensure_report(conn, report_id, workspace)
            condition = " AND resolved_at IS NULL" if unresolved_only else ""
            rows = conn.execute(
                f"""SELECT * FROM report_review_comments
                    WHERE report_id=? AND workspace=?{condition}
                    ORDER BY created_at,rowid""",
                (report_id, workspace),
            ).fetchall()
            comments = []
            for row in rows:
                comment = self._comment_dict(row)
                comment["replies"] = self._replies(conn, report_id, workspace, row["id"])
                comments.append(comment)
            return comments

    def create(
        self,
        report_id: str,
        workspace: str,
        anchor_type: str,
        anchor_id: str,
        anchor_label: str,
        body: str,
        author: str,
    ) -> dict:
        anchor_type = _text(anchor_type, "意见位置类型", 20)
        if anchor_type not in {"section", "block"}:
            raise ValueError("意见位置类型必须是 section 或 block")
        anchor_id = _text(anchor_id, "意见位置", 200)
        anchor_label = _text(anchor_label or "", "位置名称", 300, required=False)
        body = _text(body, "意见", 10000)
        author = _text(author, "作者", 120)
        comment_id = str(uuid4())
        timestamp = _now()
        with self.store.connect() as conn:
            markdown = self._ensure_report(conn, report_id, workspace)
            if anchor_type == "section" and anchor_id not in _section_anchor_ids(markdown):
                raise ValueError("意见章节不存在或已变化，请刷新报告后重试")
            conn.execute(
                """INSERT INTO report_review_comments(
                    id,report_id,workspace,anchor_type,anchor_id,anchor_label,body,author,
                    created_at,updated_at,resolved_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,NULL)""",
                (comment_id, report_id, workspace, anchor_type, anchor_id, anchor_label, body, author, timestamp, timestamp),
            )
        return self.get(report_id, workspace, comment_id)

    def reply(self, report_id: str, workspace: str, comment_id: str, body: str, author: str) -> dict:
        body = _text(body, "回复", 10000)
        author = _text(author, "作者", 120)
        reply_id = str(uuid4())
        timestamp = _now()
        with self.store.connect() as conn:
            self._ensure_report(conn, report_id, workspace)
            if self._row(conn, report_id, workspace, comment_id) is None:
                raise ReviewCommentNotFound("审阅意见不存在")
            conn.execute(
                """INSERT INTO report_review_replies(
                    id,comment_id,report_id,workspace,body,author,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?)""",
                (reply_id, comment_id, report_id, workspace, body, author, timestamp, timestamp),
            )
        return self.get(report_id, workspace, comment_id)

    def edit(self, report_id: str, workspace: str, comment_id: str, body: str) -> dict:
        body = _text(body, "意见", 10000)
        with self.store.connect() as conn:
            self._ensure_report(conn, report_id, workspace)
            cursor = conn.execute(
                """UPDATE report_review_comments SET body=?,updated_at=?
                   WHERE id=? AND report_id=? AND workspace=?""",
                (body, _now(), comment_id, report_id, workspace),
            )
            if cursor.rowcount != 1:
                raise ReviewCommentNotFound("审阅意见不存在")
        return self.get(report_id, workspace, comment_id)

    def edit_reply(self, report_id: str, workspace: str, comment_id: str, reply_id: str, body: str) -> dict:
        body = _text(body, "回复", 10000)
        with self.store.connect() as conn:
            self._ensure_report(conn, report_id, workspace)
            if self._row(conn, report_id, workspace, comment_id) is None:
                raise ReviewCommentNotFound("审阅意见不存在")
            cursor = conn.execute(
                """UPDATE report_review_replies SET body=?,updated_at=?
                   WHERE id=? AND comment_id=? AND report_id=? AND workspace=?""",
                (body, _now(), reply_id, comment_id, report_id, workspace),
            )
            if cursor.rowcount != 1:
                raise ReviewCommentNotFound("回复不存在")
        return self.get(report_id, workspace, comment_id)

    def set_resolved(self, report_id: str, workspace: str, comment_id: str, resolved: bool) -> dict:
        if not isinstance(resolved, bool):
            raise ValueError("处理状态必须是布尔值")
        with self.store.connect() as conn:
            self._ensure_report(conn, report_id, workspace)
            cursor = conn.execute(
                """UPDATE report_review_comments SET resolved_at=?,updated_at=?
                   WHERE id=? AND report_id=? AND workspace=?""",
                (_now() if resolved else None, _now(), comment_id, report_id, workspace),
            )
            if cursor.rowcount != 1:
                raise ReviewCommentNotFound("审阅意见不存在")
        return self.get(report_id, workspace, comment_id)

    def summary(self, report_id: str, workspace: str) -> dict:
        with self.store.connect() as conn:
            self._ensure_report(conn, report_id, workspace)
            row = conn.execute(
                """SELECT COUNT(*) AS total,
                          SUM(CASE WHEN resolved_at IS NULL THEN 1 ELSE 0 END) AS unresolved
                   FROM report_review_comments WHERE report_id=? AND workspace=?""",
                (report_id, workspace),
            ).fetchone()
        total = row["total"]
        unresolved = row["unresolved"] or 0
        resolved = total - unresolved
        return {
            "total": total,
            "unresolved": unresolved,
            "resolved": resolved,
            "progress_percent": round(resolved * 100 / total) if total else 100,
            "all_resolved": unresolved == 0,
        }

    def appendix(self, report_id: str, workspace: str) -> str:
        comments = self.list(report_id, workspace)
        if not comments:
            return ""
        lines = ["## 审阅意见", ""]
        for comment in comments:
            status = "已处理" if comment["resolved"] else "未处理"
            target = comment["anchor_label"] or comment["anchor_id"]
            if comment["anchor_type"] == "block":
                target = f"内容块 · {target}"
            else:
                target = f"章节 · {target}"
            lines.extend([
                f"### {html.escape(target)}（{status}）",
                f"{html.escape(comment['author'])} · {comment['created_at']}",
            ])
            lines.extend(["", html.escape(comment["body"]), ""])
            for reply in comment["replies"]:
                lines.extend([
                    f"**{html.escape(reply['author'])} · {reply['created_at']}**",
                    "",
                    html.escape(reply["body"]),
                    "",
                ])
        return "\n".join(lines).rstrip() + "\n"


__all__ = ["ReviewComments", "ReviewCommentNotFound"]
