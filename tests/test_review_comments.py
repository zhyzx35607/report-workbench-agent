from uuid import uuid4

from report_workbench.store import Store
from report_workbench_agent.review_comments import ReviewComments


def test_report_review_thread_persists_and_can_be_reopened(tmp_path):
    store = Store(tmp_path)
    report_id, workspace = str(uuid4()), str(uuid4())
    store.create(report_id, workspace, "春季销售复盘", "rules", [])
    store.update(report_id, status="completed", stage="报告已完成", progress=100, markdown="# 春季销售复盘")

    comments = ReviewComments(store)
    comment = comments.create(report_id, workspace, "section", "结论", "结论", "请补充同比口径", "林编辑")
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

    restored = ReviewComments(Store(tmp_path))
    reopened = restored.set_resolved(report_id, workspace, comment["id"], False)
    assert reopened["status"] == "open"
    assert restored.list(report_id, workspace, unresolved_only=True)[0]["replies"][0]["body"].endswith("口径说明")
    assert restored.summary(report_id, workspace)["unresolved"] == 1
