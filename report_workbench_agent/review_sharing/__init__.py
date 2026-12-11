"""Share links for read-only report reviews."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone


class ReviewShareNotFound(LookupError):
    """The share link does not exist or has been revoked."""


class ReviewSharing:
    """Persist revocable, unguessable review links in the workbench database."""

    def __init__(self, store):
        self.store = store
        with self.store.connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS report_review_shares (
                report_id TEXT NOT NULL,
                workspace TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                PRIMARY KEY(report_id, workspace)
            )""")

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create(self, report_id: str, workspace: str) -> str:
        token = secrets.token_urlsafe(32)
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.store.connect() as conn:
            report = conn.execute(
                "SELECT 1 FROM jobs WHERE id=? AND workspace=? AND status='completed'",
                (report_id, workspace),
            ).fetchone()
            if report is None:
                raise ReviewShareNotFound("报告不存在")
            conn.execute("""INSERT INTO report_review_shares(report_id,workspace,token_hash,created_at)
                VALUES(?,?,?,?) ON CONFLICT(report_id,workspace) DO UPDATE SET
                token_hash=excluded.token_hash,created_at=excluded.created_at""",
                (report_id, workspace, self._hash(token), created_at),
            )
        return token

    def revoke(self, report_id: str, workspace: str) -> bool:
        with self.store.connect() as conn:
            cursor = conn.execute(
                "DELETE FROM report_review_shares WHERE report_id=? AND workspace=?",
                (report_id, workspace),
            )
        return cursor.rowcount == 1

    def active(self, report_id: str, workspace: str) -> bool:
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM report_review_shares WHERE report_id=? AND workspace=?",
                (report_id, workspace),
            ).fetchone()
        return row is not None

    def resolve(self, token: str) -> tuple[str, str]:
        if not isinstance(token, str) or not token or len(token) > 100:
            raise ReviewShareNotFound("审阅链接无效或已撤销")
        with self.store.connect() as conn:
            row = conn.execute(
                "SELECT report_id,workspace FROM report_review_shares WHERE token_hash=?",
                (self._hash(token),),
            ).fetchone()
        if row is None:
            raise ReviewShareNotFound("审阅链接无效或已撤销")
        return row["report_id"], row["workspace"]
