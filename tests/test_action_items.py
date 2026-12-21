import pytest

from report_workbench_agent.action_items import (
    extract_action_items,
    render_action_items_markdown,
)


def test_extract_action_items_preserves_section_line_and_optional_fields():
    markdown = """# 月报

## 经营复盘

- [ ] 更新华东销售计划；负责人：陈敏；截止日期：2026-12-28
- [ ] 核实南区库存
李敏需要在本月底前提交风险汇总
- [x] 已完成审阅
```md
- [ ] 代码示例中的待办需要确认
```
"""

    items = extract_action_items(markdown)

    assert [(item.text, item.section, item.line) for item in items] == [
        ("更新华东销售计划；负责人：陈敏；截止日期：2026-12-28", "月报 / 经营复盘", 5),
        ("核实南区库存", "月报 / 经营复盘", 6),
        ("李敏需要在本月底前提交风险汇总", "月报 / 经营复盘", 7),
    ]
    assert [(item.owner, item.due_date) for item in items] == [
        ("陈敏", "2026-12-28"),
        (None, None),
        (None, "本月底"),
    ]

    checklist = render_action_items_markdown(items, source="月报.md")
    assert "负责人：陈敏" in checklist
    assert "截止日期：2026-12-28" in checklist
    assert "负责人：未注明" in checklist
    assert "截止日期：未注明" in checklist
    assert "原文位置：月报 / 经营复盘，第 7 行" in checklist


def test_render_action_items_markdown_explains_when_no_items_are_found():
    markdown = "# 经营报告\n\n本季度收入增长。\n"

    checklist = render_action_items_markdown(
        extract_action_items(markdown), source="经营报告.md"
    )

    assert "来源报告：`经营报告.md`" in checklist
    assert "未在报告中识别到待办项。" in checklist
    assert "- [ ]" not in checklist


def test_extract_action_items_keeps_missing_and_undecided_metadata():
    markdown = """- [ ] 核实预算
- [ ] 汇总风险；负责人：待定；截止日期：待定
- [ ] 收集反馈；负责人：陈敏
- [ ] 更新计划；截止日期：2026-12-28
"""

    items = extract_action_items(markdown)

    assert len(items) == 4
    assert [(item.owner, item.due_date) for item in items] == [
        (None, None),
        (None, None),
        ("陈敏", None),
        (None, "2026-12-28"),
    ]
    assert [(item.section, item.line) for item in items] == [
        (None, 1),
        (None, 2),
        (None, 3),
        (None, 4),
    ]

    checklist = render_action_items_markdown(items)

    assert "共识别到 4 项待办" in checklist
    assert checklist.count("  - 负责人：未注明") == 3
    assert checklist.count("  - 截止日期：未注明") == 3
    assert "原文位置：未分章，第 1 行" in checklist


@pytest.mark.parametrize(
    "metadata",
    [
        "负责人：陈敏；截止日期：2026-12-28",
        "**负责人**：陈敏；**截止日期**：2026-12-28",
        "**负责人：**陈敏 **截止日期：**2026-12-28",
        "负责人：陈敏截止日期：2026-12-28",
    ],
)
def test_extract_action_items_recognizes_formatted_or_adjacent_fields(metadata):
    items = extract_action_items(f"供应商评审；{metadata}\n")

    assert len(items) == 1
    assert items[0].owner == "陈敏"
    assert items[0].due_date == "2026-12-28"
    assert items[0].line == 1


def test_extract_action_items_recognizes_owner_mentions_and_explicit_dates():
    items = extract_action_items("- 请 @陈敏 在2026年12月30日前核实库存\n")

    assert len(items) == 1
    assert items[0].text == "请 @陈敏 在2026年12月30日前核实库存"
    assert items[0].owner == "陈敏"
    assert items[0].due_date == "2026年12月30日"
    assert items[0].line == 1


def test_extract_action_items_uses_leading_owner_mentions_and_keeps_unchecked_review_tasks():
    markdown = """# 后续安排

- @陈敏 下周五反馈预算差异

普通正文提到 @陈敏，但没有行动要求。

- [ ] 复查本周行动项是否已完成

已完成销售复盘；负责人：王华；截止日期：2026-12-20
"""

    items = extract_action_items(markdown)

    assert [(item.text, item.section, item.line) for item in items] == [
        ("@陈敏 下周五反馈预算差异", "后续安排", 3),
        ("复查本周行动项是否已完成", "后续安排", 7),
    ]
    assert [(item.owner, item.due_date) for item in items] == [
        ("陈敏", "下周五"),
        (None, None),
    ]


def test_extract_action_items_preserves_setext_sections_and_nested_source_lines():
    markdown = """月报
====

经营复盘
--------

### 库存
- 常规说明
  - [ ] 核实库存

> - [ ] 联系供应商

## 后续
- [ ] 更新销售计划
"""

    items = extract_action_items(markdown)

    assert [(item.text, item.section, item.line) for item in items] == [
        ("核实库存", "月报 / 经营复盘 / 库存", 9),
        ("联系供应商", "月报 / 经营复盘 / 库存", 11),
        ("更新销售计划", "月报 / 后续", 14),
    ]


def test_extract_action_items_ignores_code_and_completed_tasks_not_review_requests():
    markdown = """# 月报

```md
## 代码中的章节
- [ ] 更新代码示例
```

    ## 缩进代码中的章节
    - [ ] 核实缩进代码

- [x] 请联系供应商
- [X] 请更新销售计划
- 已完成库存核实
- 已经提交风险报告

请复查已完成任务

- [ ] 核实真实库存
"""

    items = extract_action_items(markdown)

    assert [(item.text, item.section, item.line) for item in items] == [
        ("请复查已完成任务", "月报", 16),
        ("核实真实库存", "月报", 18),
    ]
