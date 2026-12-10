from uuid import uuid4

import pytest

from report_workbench.store import Store
from report_workbench_agent.review_comments import ReviewCommentNotFound, ReviewComments


def test_report_review_thread_persists_and_can_be_reopened(tmp_path):
    store = Store(tmp_path)
    report_id, workspace = str(uuid4()), str(uuid4())
    store.create(report_id, workspace, "春季销售复盘", "rules", [])
    store.update(report_id, status="completed", stage="报告已完成", progress=100, markdown="## 春季销售复盘")

    comments = ReviewComments(store)
    comment = comments.create(
        report_id, workspace, "section", "section:heading:春季销售复盘", "春季销售复盘",
        "请补充同比口径", "林编辑",
    )
    legacy_title_comment = comments.create(
        report_id, workspace, "section", "春季销售复盘", "春季销售复盘",
        "请确认标题原文锚点仍可使用", "审阅人",
    )
    assert legacy_title_comment["anchor_id"] == "春季销售复盘"
    comments.set_resolved(report_id, workspace, legacy_title_comment["id"], True)
    comment = comments.reply(report_id, workspace, comment["id"], "已补上去年同期数据", "周作者")
    reply_id = comment["replies"][0]["id"]
    comment = comments.edit_reply(report_id, workspace, comment["id"], reply_id, "已补上去年同期数据及口径说明")
    previous_update = comment["updated_at"]
    comment = comments.edit(report_id, workspace, comment["id"], "请保留同比口径说明")
    assert comment["updated_at"] > previous_update
    comment = comments.set_resolved(report_id, workspace, comment["id"], True)

    assert comment["status"] == "resolved"
    assert comment["replies"][0]["body"] == "已补上去年同期数据及口径说明"
    assert comments.summary(report_id, workspace)["progress_percent"] == 100
    assert "请保留同比口径说明" in comments.appendix(report_id, workspace)

    # Older reports can retain legacy positional IDs and remain manageable.
    with store.connect() as conn:
        conn.execute(
            "UPDATE report_review_comments SET anchor_id=? WHERE id=?",
            ("section:7", comment["id"]),
        )
    restored = ReviewComments(Store(tmp_path))
    reopened = restored.set_resolved(report_id, workspace, comment["id"], False)
    assert reopened["status"] == "open"
    assert restored.list(report_id, workspace, unresolved_only=True)[0]["replies"][0]["body"].endswith("口径说明")
    assert restored.summary(report_id, workspace)["unresolved"] == 1


def test_review_comments_are_scoped_to_report_and_workspace(tmp_path):
    store = Store(tmp_path)
    workspace, other_workspace = str(uuid4()), str(uuid4())
    report_id, other_report_id = str(uuid4()), str(uuid4())
    for report_id_to_complete, workspace_id in (
        (report_id, workspace),
        (other_report_id, workspace),
    ):
        store.create(report_id_to_complete, workspace_id, "周报", "rules", [])
        store.update(
            report_id_to_complete,
            status="completed",
            stage="报告已完成",
            progress=100,
            markdown="## 结论\n## 结论\n",
        )

    comments = ReviewComments(store)
    with pytest.raises(ValueError, match="意见章节不存在"):
        comments.create(
            other_report_id, workspace, "section", "结论", "结论", "重复标题不能按原文定位", "审阅人"
        )
    first = comments.create(
        report_id, workspace, "section", "section:heading:结论", "结论", "核对第一份报告", "审阅人"
    )
    second = comments.create(
        other_report_id, workspace, "section", "section:heading:结论-2", "结论", "核对第二份报告", "审阅人"
    )

    with pytest.raises(ValueError, match="意见章节不存在"):
        comments.create(
            report_id, workspace, "section", "section:heading:已删除章节", "已删除章节", "孤儿意见", "审阅人"
        )

    assert [item["id"] for item in comments.list(report_id, workspace)] == [first["id"]]
    assert [item["id"] for item in comments.list(other_report_id, workspace)] == [second["id"]]
    assert comments.summary(report_id, workspace)["total"] == 1
    with pytest.raises(ReviewCommentNotFound):
        comments.get(report_id, workspace, second["id"])
    with pytest.raises(ReviewCommentNotFound):
        comments.list(report_id, other_workspace)
