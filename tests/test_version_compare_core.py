import pytest

from report_workbench_agent.version_compare import compare_sections


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (
            "## 分析\n第一节\n## 分析\n旧值\n## 分析-2\n尾节\n",
            "## 分析\n第一节\n## 分析\n新值\n## 分析-2\n尾节\n",
            [("分析", "modified", "旧值\n", "新值\n")],
        ),
        (
            "## Foo\n正文\n",
            "## FOO\n正文\n",
            [("Foo", "removed", "正文\n", ""), ("FOO", "added", "", "正文\n")],
        ),
    ],
)
def test_exact_section_titles_survive_slug_collisions_and_case_changes(before, after, expected):
    sections = compare_sections(before, after)
    assert len({section["id"] for section in sections}) == len(sections)
    changed = compare_sections(before, after, changes_only=True)
    assert [
        (section["title"], section["status"], section["before_markdown"], section["after_markdown"])
        for section in changed
    ] == expected
    assert changed == [section for section in sections if section["status"] != "unchanged"]


def test_changes_only_preserves_duplicate_section_occurrence():
    before = "## 重复标题\n未变内容\n## 重复标题\n旧内容\n"
    after = "## 重复标题\n未变内容\n## 重复标题\n新内容\n"

    changed = compare_sections(before, after, changes_only=True)

    assert len(changed) == 1
    assert changed[0]["title"] == "重复标题"
    assert changed[0]["occurrence"] == 2


def test_path_matching_keeps_repeated_titles_under_different_parents_distinct():
    before = """# 报告
## 部门甲
甲部门正文。
## 部门乙
乙部门正文。
### 目标
乙部门原目标。
"""
    after = """# 报告
## 部门甲
甲部门正文。
### 目标
甲部门新增目标。
## 部门乙
乙部门正文。
### 目标
乙部门原目标。
"""

    sections = compare_sections(before, after, match_by_path=True)

    targets = [section for section in sections if section["title"] == "目标"]
    assert [(section["status"], section["after_markdown"].strip()) for section in targets] == [
        ("added", "甲部门新增目标。"),
        ("unchanged", "乙部门原目标。"),
    ]
    assert targets[0]["path"] == [
        {"level": 1, "title": "报告", "occurrence": 1},
        {"level": 2, "title": "部门甲", "occurrence": 1},
        {"level": 3, "title": "目标", "occurrence": 1},
    ]


def test_fenced_examples_and_adjacent_tables_keep_their_section_boundaries():
    before = (
        "# 报告\n\n## 结论\n稳定\n````md\n## 示例\n![示例](/fake.png)\n```\n````\n\n"
        "## 明细\n说明\n项目 | 数量 |\n--- | ---: |\nA\\|B | 12 |\n\n## 附录\n保留\n"
    )
    after = before.replace("12", "15") + "\n## 新章节\n"

    sections = compare_sections(before, after, changes_only=True)
    assert [section["title"] for section in sections] == ["明细", "新章节"]
    table = next(change for change in sections[0]["changes"] if change["type"] == "table")
    assert table["rows_before"][1] == [r"A\|B", "12"]
    assert table["cell_changes"] == [{"row": 1, "column": 1, "before": "12", "after": "15"}]
    assert sections[1]["status"] == "added"


def test_single_column_table_changes_keep_cell_coordinates():
    before = "## 汇总\n| 合计 |\n| --- |\n| 12 |\n"
    after = before.replace("12", "15")

    sections = compare_sections(before, after, changes_only=True)
    assert len(sections) == 1
    assert len(sections[0]["changes"]) == 1
    table = sections[0]["changes"][0]
    assert table["type"] == "table"
    assert table["rows_before"] == [["合计"], ["12"]]
    assert table["rows_after"] == [["合计"], ["15"]]
    assert table["cell_changes"] == [{"row": 1, "column": 0, "before": "12", "after": "15"}]
