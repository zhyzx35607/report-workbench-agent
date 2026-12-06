from decimal import Decimal

import pytest

from report_workbench_agent.chart_blocks import (
    aggregate_csv,
    chart_block_html,
    chart_block_markdown,
    inspect_csv,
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
