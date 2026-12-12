#!/usr/bin/env python3
"""用 Chromium 验证从报告表格生成图表、保存重开、联动刷新和 HTML、PPTX 导出。"""
from __future__ import annotations

import os
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import cairosvg
import httpx
from PIL import Image
from playwright.sync_api import Locator, Page, expect, sync_playwright
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from report_workbench_agent.cli_i18n import ChineseArgumentParser
from scripts.smoke_report_chart_blocks import free_port, start_server, stop_server, wait_for_server


EXAMPLE = ROOT / "examples" / "report-table-chart" / "示例-区域经营月报.md"


@dataclass(frozen=True)
class Chart:
    title: str
    column: str
    unit: str
    chart_type: str
    sort_order: str
    rows: dict[str, str | None]


SALES = Chart(
    "各区域销售额", "销售额（万元）", "万元", "bar", "value_desc",
    {"华东": "182.4", "华南": "146.8", "华北": "119.6", "西南": "88.2", "东北": "64.7", "西北": "53.1"},
)
CUSTOMERS = Chart(
    "各区域新增客户", "新增客户（人）", "人", "line", "source",
    {"华东": "81", "华南": "73", "华北": "56", "东北": None, "西南": "42", "西北": "29"},
)


def create_report(client: httpx.Client) -> None:
    title = "区域经营月报"
    template = client.post("/api/report-templates/import", json={"template": {
        "name": title,
        "sections": [{"id": "regions", "title": title, "markdown": EXAMPLE.read_text(encoding="utf-8")}],
    }}).raise_for_status().json()
    client.post(f"/api/report-templates/{template['id']}/reports", json={"title": title}).raise_for_status()


@contextmanager
def local_app(data_dir: Path, workspace: str):
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    server = start_server(data_dir, port)
    try:
        wait_for_server(server, base_url)
        with httpx.Client(
            base_url=base_url, headers={"X-Workspace-Id": workspace}, timeout=30, trust_env=False,
        ) as client:
            create_report(client)
        yield base_url
    finally:
        stop_server(server)


def check_gap(svg: Locator) -> None:
    expect(svg.locator("circle")).to_have_count(5)
    segments = svg.locator("polyline").evaluate_all("lines => lines.map(line => line.points.numberOfItems)")
    assert segments == [3, 2], f"东北缺失处应断开为 3 点、2 点两段，实际为 {segments}"


def check_editor_chart(container: Locator, chart: Chart) -> None:
    expect(container.locator("h4")).to_have_text(chart.title)
    table = container.locator("details table")
    expect(table.locator("thead th")).to_have_text(["区域", chart.column])
    expect(table.locator("tbody tr")).to_have_count(len(chart.rows))
    expect(table.locator("tbody td")).to_have_text([
        cell for region, value in chart.rows.items() for cell in (region, value if value is not None else "—")
    ])
    details = container.locator("details")
    if details.get_attribute("open") is None:
        details.locator("summary").click()
    expect(table).to_be_visible()
    svg = container.locator("svg")
    expect(svg).to_be_visible()
    expect(svg.locator("text.chart-block-label")).to_have_text(list(chart.rows))
    expect(svg.locator("text.chart-block-unit")).to_have_text(chart.unit)
    if chart.chart_type == "bar":
        expect(svg.locator("rect.chart-block-bar")).to_have_count(6)
    else:
        check_gap(svg)


def insert_chart(page: Page, chart: Chart) -> str:
    table = page.locator("#report-tables-list .report-table-item")
    expect(table).to_contain_text("区域经营数据")
    button = table.locator(".report-table-create-chart")
    expect(button).to_have_text("生成图表")
    button.click()
    expect(page.locator("#report-editor[open]")).to_be_visible()
    editor = page.locator("#report-chart-block-editor")
    source = editor.get_by_role("combobox", name="报告中的表格", exact=True)
    expect(source.locator("option:checked")).to_contain_text("区域经营数据")
    source_id = source.input_value()
    assert source_id and f"<!-- report-table:{source_id} -->" in page.locator("#report-markdown-editor").input_value()
    expect(editor.get_by_role("combobox", name="数值列", exact=True).locator("option")).to_have_text([
        "销售额（万元）", "订单量（单）", "退货率（%）", "新增客户（人）",
    ])
    for label, value in (
        ("分类列", "区域"), ("数值列", chart.column), ("汇总方式", "sum"),
        ("排序", chart.sort_order), ("图表类型", chart.chart_type),
    ):
        editor.get_by_role("combobox", name=label, exact=True).select_option(value)
    editor.get_by_label("图表标题", exact=True).fill(chart.title)
    editor.get_by_label("单位", exact=True).fill(chart.unit)
    insert = editor.get_by_role("button", name="插入当前报告")
    expect(insert).to_be_enabled()
    check_editor_chart(editor.locator(".chart-block-form"), chart)
    insert.click()
    expect(editor.locator(".chart-block-saved").get_by_role("heading", name=chart.title, exact=True)).to_be_visible()
    return source_id


def check_cards(page: Page, sales: Chart, customers: Chart) -> None:
    cards = page.locator("#report-chart-block-editor .chart-block-saved")
    expect(cards).to_have_count(2)
    for index, chart in enumerate((sales, customers)):
        card = cards.nth(index)
        expect(card.locator(".chart-block-source")).to_contain_text("区域经营数据")
        check_editor_chart(card, chart)


def save_report(page: Page) -> None:
    page.locator("#save-report-edits").click()
    expect(page.locator("#report-editor-status")).to_have_text("报告已保存。")


def check_report(article: Locator, sales: Chart, customers: Chart) -> None:
    figures = article.locator("figure.report-chart-block")
    expect(figures).to_have_count(2)
    order = article.locator("h1, h2, h3, h4, h5, h6, table:not(figure table), figure.report-chart-block")
    expect(order).to_contain_text(["区域经营数据", sales.column, sales.title, customers.title, "图表核对"])
    for index, chart in enumerate((sales, customers)):
        figure = figures.nth(index)
        svg = figure.locator("svg")
        expect(svg).to_be_visible()
        expect(svg).to_have_attribute("aria-label", chart.title)
        labels = svg.locator("text").all_text_contents()
        for region, value in chart.rows.items():
            assert region in labels and (value + chart.unit if value is not None else "缺失") in labels, labels
        shape = "rect" if chart.chart_type == "bar" else "circle"
        expect(svg.locator(f"{shape} > title")).to_have_text([
            f"{region}：{value}{chart.unit}" for region, value in chart.rows.items() if value is not None
        ])
        table = figure.locator("details[open] table")
        expect(table).to_be_visible()
        expect(table.locator("tbody tr")).to_have_count(len(chart.rows))
        expect(table.locator("tbody td")).to_have_text([
            cell for region, value in chart.rows.items()
            for cell in ((region, value + chart.unit, "1") if value is not None else (region, "缺失", "0"))
        ])
        if chart.chart_type == "line":
            expect(svg).to_contain_text("东北")
            expect(svg).to_contain_text("缺失值未补零")
            check_gap(svg)


def confirm_download(page: Page, path: Path) -> None:
    with page.expect_download() as download:
        page.locator("#citation-check-continue").click()
    download.value.save_as(path)


def check_presentation(page: Page, path: Path) -> list[bytes]:
    titles = [SALES.title, CUSTOMERS.title]
    page.locator("#export-pptx").click()
    expect(page.locator("#presentation-dialog[open]")).to_be_visible()
    expect(page.locator("#presentation-items [data-kind='chart']")).to_have_count(2)
    for item in page.locator("#presentation-items .presentation-item").all():
        item.get_by_role("checkbox").set_checked(item.get_attribute("data-kind") == "chart")
    preview = page.locator("#presentation-preview-list")
    expect(preview.locator("strong")).to_have_text(titles)
    expect(preview.locator(".presentation-chart-image")).to_have_text(["图表以图片呈现"] * 2)
    page.locator("#presentation-download").click()
    confirm_download(page, path)

    slides = Presentation(path).slides
    assert len(slides) == 2
    images = []
    for slide, title in zip(slides, titles):
        assert any(shape.has_text_frame and shape.text == title for shape in slide.shapes), title
        assert not any(shape.has_chart for shape in slide.shapes), title
        pictures = [shape for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
        assert len(pictures) == 1 and pictures[0].image.blob.startswith(b"\x89PNG\r\n\x1a\n"), title
        images.append(pictures[0].image.blob)
    return images


def exercise_report(page: Page, base_url: str, export_file: Path) -> None:
    page.goto(base_url)
    history = page.locator("#history .history-item")
    history.click()
    editor = page.locator("#report-chart-block-editor")
    source = editor.locator('select[aria-label="报告中的表格"]')
    region_table = source.locator("option").filter(has_text="区域经营数据")
    expect(region_table).to_have_count(1)
    expect(page.locator("#report-editor-status")).not_to_contain_text("有未保存编辑")
    page.locator("#report-editor > summary").click()
    markdown = page.locator("#report-markdown-editor")
    original = markdown.input_value()
    markdown.fill("| 商品 | 件数 |\n| --- | --- |\n| 样品 | 2 |\n\n" + original)
    source_id = insert_chart(page, SALES)
    markdown.fill(original)
    assert insert_chart(page, CUSTOMERS) == source_id
    check_cards(page, SALES, CUSTOMERS)
    save_report(page)
    print("已从同一张表生成销售额降序柱状图和新增客户原序折线图，并保存报告。", flush=True)

    page.reload()
    history.click()
    page.locator("#report-editor > summary").click()
    check_cards(page, SALES, CUSTOMERS)
    original = markdown.input_value()
    assert f"<!-- report-table:{source_id} -->" in original
    old_row = "| 华东 | 182.4 | 964 | 2.1 | 81 |"
    assert original.count(old_row) == 1
    markdown.fill(original.replace(old_row, "| 华东 | 192.4 | 964 | 2.1 | 91 |"))
    sales = replace(SALES, rows={**SALES.rows, "华东": "192.4"})
    customers = replace(CUSTOMERS, rows={**CUSTOMERS.rows, "华东": "91"})
    check_cards(page, sales, customers)
    save_report(page)
    check_report(page.frame_locator("#preview").locator("article"), sales, customers)
    print("已从历史重开并修改来源表，报告预览已更新为华东 192.4 万元、91 人。", flush=True)

    cards = editor.locator(".chart-block-saved")
    markdown.fill(markdown.input_value().replace(f"<!-- report-table:{source_id} -->", ""))
    expect(cards.locator(".chart-block-source-error")).to_have_count(2)
    expect(cards.locator("svg")).to_have_count(0)
    new_id = region_table.get_attribute("value")
    assert new_id and new_id != source_id
    for index, chart in enumerate((sales, customers)):
        card = cards.nth(index)
        block_id = card.get_attribute("data-block-id")
        card.get_by_role("button", name="编辑", exact=True).click()
        source.select_option(new_id)
        check_editor_chart(editor.locator(".chart-block-form"), chart)
        editor.get_by_role("button", name="保存图表修改").click()
        expect(cards).to_have_count(2)
        expect(card).to_have_attribute("data-block-id", block_id)
        expect(card.locator(".chart-block-source-error")).to_have_count(0)
    save_report(page)
    page.reload()
    history.click()
    check_report(page.frame_locator("#preview").locator("article"), sales, customers)
    print("已验证：前插表格不会错选来源；重新关联后仍是原来的两张图，保存重开后配置和数据完整。", flush=True)

    images = check_presentation(page, export_file.with_suffix(".pptx"))
    page.locator("#export-html").click()
    confirm_download(page, export_file)
    page.goto(export_file.as_uri())
    check_report(page.locator("article"), sales, customers)
    for svg, image in zip(page.locator("figure.report-chart-block svg").all(), images, strict=True):
        markup = svg.evaluate("node => node.outerHTML")
        expected = cairosvg.svg2png(bytestring=markup.encode(), scale=2)
        with Image.open(BytesIO(image)) as actual, Image.open(BytesIO(expected)) as reference:
            assert actual == reference, f"PPTX 图片与 HTML 图表不一致：{svg.get_attribute('aria-label')}"


def main() -> None:
    parser = ChineseArgumentParser(description=__doc__)
    parser.add_argument("--browser-path", help="Chromium 可执行文件路径，默认使用 Playwright 安装的浏览器")
    args = parser.parse_args()
    workspace = str(uuid4())
    with tempfile.TemporaryDirectory(prefix="smoke-report-table-chart-", dir=os.getenv("TMPDIR")) as temporary:
        root = Path(temporary)
        with local_app(root / "data", workspace) as base_url, sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, executable_path=args.browser_path)
            try:
                context = browser.new_context(accept_downloads=True, storage_state={
                    "cookies": [], "origins": [{
                        "origin": base_url, "localStorage": [{"name": "report-workspace", "value": workspace}],
                    }],
                })
                page = context.new_page()
                errors = []
                page.on("console", lambda message: errors.append(f"{message.text} {message.location}")
                        if message.type == "error" else None)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("response", lambda response: errors.append(f"{response.status} {response.url}")
                        if response.status >= 500 else None)
                exercise_report(page, base_url, root / "区域经营月报.html")
                context.close()
                assert not errors, "浏览器或服务器报错：\n" + "\n".join(errors)
            finally:
                browser.close()
    print("通过：重开 HTML，来源章节内两张图的中文标签及数值完整，东北缺失处保持断线；重开 PPTX，两页静态图片与 HTML 图表逐像素一致。")


if __name__ == "__main__":
    main()
