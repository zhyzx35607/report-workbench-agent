from decimal import Decimal

import pytest

from report_workbench_agent.chart_blocks import (
    aggregate_csv,
    aggregate_report_table,
    chart_block_html,
    chart_block_markdown,
    inspect_csv,
    inspect_report_tables,
    ensure_report_table_ids,
    refresh_chart_blocks,
    strip_report_table_ids,
    render_chart_block_svg,
    validate_chart_block,
)


CSV = "category,revenue\nNorth,10.15\nSouth,8\nNorth,2.35\nSouth,\n"


def test_inspect_and_aggregate_exact_sum_count_and_sorting():
    inspected = inspect_csv(CSV.encode())
    assert inspected["columns"] == ["category", "revenue"]
    assert inspected["row_count"] == 4
    assert inspected["preview"][0] == {"category": "North", "revenue": "10.15"}

    summed = aggregate_csv(CSV, "category", "revenue", "sum", "value_desc", "../sales.csv")
    assert summed["source_name"] == "sales.csv"
    assert summed["rows"] == [
        {"category": "North", "value": "12.5", "count": 2},
        {"category": "South", "value": "8", "count": 1},
    ]
    counted = aggregate_csv(CSV, "category", "revenue", "count", "category_asc")
    assert [row["value"] for row in counted["rows"]] == ["2", "1"]
    html = chart_block_html({**counted, "id": "count", "title": "订单数", "chart_type": "line", "unit": "万元"})
    assert "有效记录数（条）" in html and "North：2条" in html
    assert "万元" not in html and "折线在缺失处断开" not in html
    reversed_categories = aggregate_csv(CSV, "category", "revenue", "sum", "category_desc")
    assert [row["category"] for row in reversed_categories["rows"]] == ["South", "North"]


def test_input_validation_rejects_bad_csv_and_numeric_values():
    with pytest.raises(ValueError, match="列数"):
        inspect_csv("a,b\n1\n")
    with pytest.raises(ValueError, match="有效数值"):
        aggregate_csv("category,value\nA,not-a-number\n", "category", "value")
    with pytest.raises(ValueError, match="分类列"):
        aggregate_csv(CSV, "unknown", "revenue")


def test_chart_renders_both_types_and_exports_escaped_complete_table():
    data = aggregate_csv("group,value\nA<& ,2\nB,-1\n", "group", "value", source_name="sales.csv")
    block = validate_chart_block({
        **data,
        "id": "chart-1",
        "chart_type": "bar",
        "title": "区域 <销售>",
        "unit": "元",
        "description": "说明 <script>alert(1)</script>",
    })
    assert block["id"] == "chart-1"
    svg = render_chart_block_svg(block)
    assert "区域 &lt;销售&gt;" in svg
    assert "<script" not in svg
    assert "chart-1" not in svg
    block["chart_type"] = "line"
    assert "<polyline" in render_chart_block_svg(block)

    markdown = chart_block_markdown(block)
    assert "| A&lt;&amp; | 2 |" in markdown
    assert "数值预览" in markdown and "有效值数" in markdown
    html = chart_block_html(block)
    assert "<details open>" in html and "<table>" in html
    assert "<script>alert" not in html
    assert "来源：sales.csv" in html


def test_block_validation_rejects_unsupported_configuration():
    with pytest.raises(ValueError, match="图表类型"):
        validate_chart_block({"chart_type": "pie", "rows": []})
    with pytest.raises(ValueError, match="不能重复"):
        validate_chart_block({"rows": [{"category": "A", "value": "1"}, {"category": "A", "value": "2"}]})


def test_large_chart_draws_a_readable_sample_and_keeps_the_full_table():
    data = aggregate_csv(
        "group,value\n" + "".join(f"C{i},{i}\n" for i in range(35)),
        "group", "value", "sum", "category_asc",
    )
    block = {**data, "chart_type": "bar", "title": "分类", "unit": "个", "description": "完整汇总"}
    svg = render_chart_block_svg(block)
    assert "图中显示前 30 项，共 35 项" in svg
    report_html = chart_block_html(block)
    assert "下表保留完整汇总数据" in report_html
    assert report_html.count("<tr><td>") == 35


REPORT = """# 区域经营月报

## 销售

表格一：经营数据

| 区域 | 收入 | 成本 |
| --- | ---: | ---: |
| 华东 | 120 | 80 |
| 华南 | — | 60 |
| 华北 | 0 | |
| 西南 | 90 | 50 |
"""


def test_report_table_ids_aggregation_and_refresh_survive_cell_edits():
    marked = ensure_report_table_ids(REPORT)
    assert ensure_report_table_ids(marked) == marked
    inspected = inspect_report_tables(marked)
    assert len(inspected) == 1
    table = inspected[0]
    assert table["label"] == "经营数据"
    assert table["columns"] == ["区域", "收入", "成本"]
    assert table["numeric_columns"] == ["收入", "成本"]
    assert table["row_count"] == 4
    assert table["preview"][1]["收入"] == "—"

    income = aggregate_report_table(marked, table["id"], "区域", "收入")
    assert [row["value"] for row in income["rows"]] == ["120", None, "0", "90"]
    assert income["sort_order"] == "source"
    assert "未补零" in income["warnings"][0]
    costs = aggregate_report_table(marked, table["id"], "区域", "成本")
    assert [row["value"] for row in costs["rows"]] == ["80", "60", None, "50"]

    block = validate_chart_block({
        **income, "id": "table-chart", "chart_type": "line", "title": "各区域收入",
        "category_column": "区域", "source_table_id": table["id"],
    })
    svg = render_chart_block_svg(block)
    assert svg.count("<polyline") == 1
    assert svg.count("<circle") == 3
    assert "缺失值未补零" in svg and "华南" in svg
    assert len(svg.split('points="', 1)[1].split('"', 1)[0].split()) == 2
    assert "Noto Sans CJK SC" in svg

    edited = marked.replace("华东 | 120", "华东 | 160")
    assert inspect_report_tables(edited)[0]["id"] == table["id"]
    refreshed = refresh_chart_blocks(edited, [block])[0]
    assert refreshed["rows"][0]["value"] == "160"
    assert "source_error" not in refreshed


def test_report_table_numeric_columns_consider_rows_beyond_the_preview():
    report = (
        "| **区域** | 收入 | 成本 | 备注 |\n"
        "| --- | --- | --- | --- |\n"
        + "| 华东 | — | 10 | |\n" * 8
        + "| 华南 | 0 | 待确认 | N/A |\n"
    )
    marked = ensure_report_table_ids(report)
    table, = inspect_report_tables(marked)
    assert table["row_count"] == 9
    assert len(table["preview"]) == 8
    assert table["numeric_columns"] == ["收入"]
    assert "表格 第 10 行的“成本”不是有效数值" in table["numeric_errors"]["成本"]
    assert "没有可绘制的数值" in table["numeric_errors"]["备注"]
    income = aggregate_report_table(marked, table["id"], "区域", "收入")
    assert income["rows"] == [
        {"category": "华东", "value": None, "count": 0},
        {"category": "华南", "value": "0", "count": 1},
    ]


def test_refresh_follows_table_ids_and_column_names_after_reordering():
    first = ensure_report_table_ids(REPORT)
    second = ensure_report_table_ids(REPORT.replace("华东 | 120", "华中 | 45"))
    report = first + "\n" + second
    tables = inspect_report_tables(report)
    assert [table["label"] for table in tables] == ["经营数据", "经营数据"]
    assert tables[0]["id"] != tables[1]["id"]
    linked = [aggregate_report_table(report, table["id"], "区域", "收入") for table in tables]
    snapshot = validate_chart_block(aggregate_csv(CSV, "category", "revenue"))

    edited = first.replace("收入 | 成本", "成本 | 收入").replace("华东 | 120 | 80", "华东 | 80 | 160")
    reordered = second.replace("华中 | 45", "华中 | 55") + "\n" + edited
    first_chart, second_chart, csv_chart = refresh_chart_blocks(reordered, [*linked, snapshot])
    assert first_chart["rows"][0] == {"category": "华东", "value": "160", "count": 1}
    assert second_chart["rows"][0] == {"category": "华中", "value": "55", "count": 1}
    assert csv_chart == snapshot


def test_duplicated_table_id_invalidates_original_link_and_restamps_both_tables():
    marked = ensure_report_table_ids(REPORT)
    source, = inspect_report_tables(marked)
    block = aggregate_report_table(marked, source["id"], "区域", "收入")
    duplicated = marked.replace("华东 | 120", "华东 | 999") + "\n" + marked
    restamped = ensure_report_table_ids(duplicated)

    first, second = inspect_report_tables(restamped)
    assert len({source["id"], first["id"], second["id"]}) == 3
    assert ensure_report_table_ids(restamped) == restamped
    for markdown in (duplicated, restamped):
        invalid, = refresh_chart_blocks(markdown, [block])
        assert invalid["rows"] == [] and invalid["row_count"] == 0
        assert "重新选择" in invalid["source_error"]


@pytest.mark.parametrize(("column", "error"), [("区域", "分类列"), ("收入", "数值列")])
def test_refresh_clears_stale_rows_and_recovers_when_mapped_column_returns(column, error):
    marked = ensure_report_table_ids(REPORT)
    table, = inspect_report_tables(marked)
    data = aggregate_report_table(marked, table["id"], "区域", "收入", "count", "category_asc")
    block = validate_chart_block({**data, "id": "income-count", "chart_type": "line", "title": "收入记录数"})

    renamed = marked.replace(f"| {column} |", "| 新列名 |")
    invalid, = refresh_chart_blocks(renamed, [block])
    assert error in invalid["source_error"]
    assert invalid["rows"] == [] and invalid["row_count"] == 0
    assert invalid["warnings"] == []
    assert refresh_chart_blocks(marked, [invalid]) == [block]


def test_text_markdown_removes_table_metadata_without_touching_code_examples():
    report = "```markdown\n<!-- report-table:example -->\n```\n\n" + REPORT
    marked = ensure_report_table_ids(report)

    assert "<!-- report-table:" in marked
    assert strip_report_table_ids(marked) == report


def test_strip_orphaned_table_markers_preserves_fenced_and_inline_examples():
    marker = "<!-- report-table:deleted -->"
    examples = f"```markdown\n{marker}\n```\n\n示例：`{marker}`\n"
    report = f"# 报告\n\n{marker}\n> - {marker}\n{examples}"
    assert strip_report_table_ids(report) == f"# 报告\n\n{examples}"


def test_strip_report_table_ids_skips_table_parsing_without_markers(monkeypatch):
    from report_workbench_agent.chart_blocks import tables

    monkeypatch.setattr(tables, "_extract", lambda _: pytest.fail("unexpected table parsing"))
    markdown = "# 普通报告\n\n没有表格。\n"
    assert strip_report_table_ids(markdown) == markdown


@pytest.mark.parametrize("value", [None, 123, ["报告"]])
def test_strip_report_table_ids_rejects_non_text_input(value):
    with pytest.raises(ValueError, match="报告内容必须是文本"):
        strip_report_table_ids(value)


def test_report_chart_source_errors_clear_stale_rows_and_render_explicitly():
    marked = ensure_report_table_ids(REPORT)
    table = inspect_report_tables(marked)[0]
    block = {
        **aggregate_report_table(marked, table["id"], "区域", "收入"),
        "source_table_id": table["id"], "title": "收入",
    }
    removed = refresh_chart_blocks("# 已修改\n\n没有表格。", [block])[0]
    assert removed["rows"] == []
    assert removed["source_error"]
    assert "不存在" in removed["source_error"]
    assert "120" not in chart_block_markdown(removed)
    assert "无法绘制图表" in chart_block_html(removed)
    assert "没有可绘制的数值" not in render_chart_block_svg(removed)

    empty = marked.replace("华东 | 120", "华东 | —").replace("华北 | 0", "华北 | N/A").replace("西南 | 90", "西南 | –")
    invalid = refresh_chart_blocks(empty, [block])[0]
    assert invalid["rows"] == []
    assert "没有可绘制的数值" in invalid["source_error"]


def test_missing_csv_values_are_not_zero_and_source_order_is_supported():
    aggregated = aggregate_csv(
        "类别,数值\n甲,N/A\n乙,0\n丙,null\n", "类别", "数值", sort_order="source",
    )
    assert [row["value"] for row in aggregated["rows"]] == [None, "0", None]
    assert "未补零" in aggregated["warnings"][0]


def test_stable_table_markers_preserve_list_structure_and_ignore_code_examples():
    from markdown_it import MarkdownIt

    report = "- 项目\n\n  | 分类 | 值 |\n  | --- | --- |\n  | 甲 | 1 |\n\n```markdown\n| 不是真实 | 表格 |\n| --- | --- |\n| 甲 | 2 |\n```\n"
    stamped = ensure_report_table_ids(report)
    parser = MarkdownIt("commonmark", {"html": True}).enable("table")
    before = [token.type for token in parser.parse(report)]
    after = [token.type for token in parser.parse(stamped) if token.type != "html_block"]
    assert after == before
    assert len(inspect_report_tables(stamped)) == 1
    assert ensure_report_table_ids(stamped) == stamped

    consecutive = "- | 类别 | 值 |\n  | --- | --- |\n  | 甲 | 1 |\n\n- | 类别 | 值 |\n  | --- | --- |\n  | 乙 | 2 |\n"
    stamped = ensure_report_table_ids(consecutive)
    original_lists = [token.type for token in parser.parse(consecutive) if token.type.endswith("list_open")]
    stamped_lists = [token.type for token in parser.parse(stamped) if token.type.endswith("list_open")]
    assert stamped_lists == original_lists == ["bullet_list_open"]
    assert len(inspect_report_tables(stamped)) == 2
    assert strip_report_table_ids(stamped) == consecutive

    ordered = "1. | 类别 | 值 |\n   | --- | --- |\n   | 甲 | 1 |\n"
    quoted = "> - | 类别 | 值 |\n>   | --- | --- |\n>   | 甲 | 1 |\n"
    assert strip_report_table_ids(ensure_report_table_ids(ordered)) == ordered
    assert strip_report_table_ids(ensure_report_table_ids(quoted)) == quoted


@pytest.mark.parametrize("indent", [3, 4])
def test_stripping_table_ids_preserves_indented_list_tables(indent):
    from markdown_it import MarkdownIt

    report = "- | 分类 | 值 |\n  | --- | --- |\n  | 甲 | 1 |\n"
    marked = ensure_report_table_ids(report).replace("\n  |", f"\n{' ' * indent}|")
    exported = strip_report_table_ids(marked)
    tokens = MarkdownIt("commonmark", {"html": True}).enable("table").parse(exported)

    assert "<!-- report-table:" not in exported
    assert [token.type for token in tokens if token.type.endswith("list_open")] == ["bullet_list_open"]
    assert [token.type for token in tokens if token.type == "table_open"] == ["table_open"]
    assert not any(token.type == "code_block" for token in tokens)
