import csv
import io
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from report_workbench.app import create_app


WORKSPACE_HEADERS = {"X-Workspace-Id": "c01a3ae6-27e3-4ce2-bd5f-5346390eb148"}
BASELINE_CSV = (
    "区域,收入,订单号,旧备注\n"
    "华东,100,SH-001,excluded-baseline\n"
    "华南,80.00,SH-002,baseline-a\n"
    "华南,120.0,SH-003,baseline-b\n"
)
CURRENT_CSV = (
    "区域,收入,订单号,新备注\n"
    "华南,90.00,SH-101,current-a\n"
    "华东,110,SH-102,excluded-current\n"
    "华南,130.0,SH-103,current-b\n"
)
COMMENTARY = "UNFILTERED_ANALYST_COMMENTARY: 华东及其他分组的整体分析。"


class _Document(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.elements = defaultdict(list)
        self.text = []
        self.rows = []
        self.current_row = None
        self.current_cell = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.elements[tag].append(dict(attrs))
        if tag == "tr":
            self.current_row = []
        elif tag in {"td", "th"} and self.current_row is not None:
            self.current_cell = []

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.current_cell is not None:
            self.current_row.append("".join(self.current_cell).strip())
            self.current_cell = None
        elif tag == "tr" and self.current_row is not None:
            self.rows.append(self.current_row)
            self.current_row = None

    def handle_data(self, data):
        if data.strip():
            self.text.append(data.strip())
        if self.current_cell is not None:
            self.current_cell.append(data)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        yield client


def _create_report(client, baseline=BASELINE_CSV, current=CURRENT_CSV,
                   aggregation="sum", metric="收入", group_by="区域"):
    response = client.post(
        "/api/variance-brief/compare",
        data={
            "baseline_metric": metric,
            "baseline_group": group_by,
            "current_metric": metric,
            "current_group": group_by,
            "aggregation": aggregation,
            "commentary": COMMENTARY,
        },
        files={
            "baseline_file": ("baseline.csv", baseline.encode("utf-8"), "text/csv"),
            "current_file": ("current.csv", current.encode("utf-8"), "text/csv"),
        },
        headers=WORKSPACE_HEADERS,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _export(client, report_id, group):
    response = client.get(
        f"/api/variance-brief/{report_id}/source-rows.html",
        params={"group": group},
        headers=WORKSPACE_HEADERS,
    )
    assert response.status_code == 200, response.text
    return response, _Document(response.text)


def _numbers(document):
    numbers = set()
    for text in document.text:
        try:
            numbers.add(Decimal(text.replace(",", "").replace("−", "-")))
        except InvalidOperation:
            pass
    return numbers


def _csv_text(rows):
    stream = io.StringIO(newline="")
    csv.writer(stream).writerows(rows)
    return stream.getvalue()


def test_filtered_report_download_is_a_standalone_html_file(client):
    report = _create_report(client)
    response, document = _export(client, report["id"], "华南")

    assert response.headers["content-type"].startswith("text/html; charset=utf-8")
    disposition = response.headers["content-disposition"]
    assert "attachment" in disposition.lower() and disposition.endswith('.html"')
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.text.lstrip().lower().startswith("<!doctype html>")
    assert document.elements["html"] and document.elements["title"] and document.elements["h1"]
    assert "KPI 差异简报" in document.text
    assert {"华南", "收入", "区域", "求和", "对总体变化的贡献"}.issubset(document.text)
    assert {Decimal("200"), Decimal("220"), Decimal("20")}.issubset(_numbers(document))
    visible = " ".join(document.text)
    assert "基准期间来源行" in visible and "当前期间来源行" in visible
    assert {"CSV 行", "分组", "指标原值", "区域", "收入", "旧备注", "新备注"}.issubset(document.text)

    expected_rows = [
        {"3", "华南", "80", "80.00", "SH-002", "baseline-a"},
        {"4", "华南", "120", "120.0", "SH-003", "baseline-b"},
        {"2", "华南", "90", "90.00", "SH-101", "current-a"},
        {"4", "华南", "130", "130.0", "SH-103", "current-b"},
    ]
    for expected in expected_rows:
        assert any(expected.issubset(row) for row in document.rows), document.rows
    for excluded in ("华东", "SH-001", "SH-102", "excluded-baseline", "excluded-current", COMMENTARY):
        assert excluded not in response.text
    assert Decimal("300") not in _numbers(document)
    assert Decimal("330") not in _numbers(document)

    policy = next(
        attrs["content"] for attrs in document.elements["meta"]
        if attrs.get("http-equiv", "").lower() == "content-security-policy"
    )
    assert "default-src 'none'" in policy
    assert document.elements["style"]
    assert not {"script", "link", "iframe", "object", "embed"}.intersection(document.elements)
    for elements in document.elements.values():
        for attrs in elements:
            assert not {"src", "href", "srcset"}.intersection(attrs)


def test_filtered_html_escapes_group_columns_and_source_values(client):
    group = '华南 & "A" + <img src=x onerror=alert("group")>'
    metric = '收入 <script>alert("metric")</script>'
    group_by = '区域 & <svg onload=alert("field")>'
    note_column = '备注 <img src=x onerror=alert("header")>'
    note = '</td><script>alert("cell")</script><a href="https://example.invalid">A&B</a>'
    baseline = _csv_text([[group_by, metric, note_column], [group, "10.00", note]])
    current = _csv_text([[group_by, metric, note_column], [group, "12.00", note]])
    report = _create_report(client, baseline, current, metric=metric, group_by=group_by)

    response, document = _export(client, report["id"], group)

    visible = " ".join(document.text)
    for value in (group, metric, group_by, note_column, note):
        assert value in visible
    assert "&lt;script&gt;" in response.text and "&amp;" in response.text
    assert not {"script", "img", "svg", "a", "iframe", "object"}.intersection(document.elements)
    assert not any(
        name.startswith("on")
        for elements in document.elements.values()
        for attrs in elements
        for name in attrs
    )


def test_unknown_group_returns_an_empty_standalone_report(client):
    report = _create_report(client)
    response, document = _export(client, report["id"], "不存在的分组")

    visible = " ".join(document.text)
    assert "当前筛选无结果" in visible
    assert "不存在的分组" in visible
    assert visible.count("此期间没有该分组的记录。") == 2
    assert "基准期间" in visible and "当前期间" in visible
    assert not any("SH-" in cell for row in document.rows for cell in row)
    assert "华南" not in response.text and "华东" not in response.text
    assert COMMENTARY not in response.text


@pytest.mark.parametrize(
    ("aggregation", "label", "baseline_value", "current_value", "contribution"),
    [("average", "平均值", "15", "40", "12.5"), ("count", "记录数", "2", "1", "-1")],
)
def test_filtered_html_uses_selected_segment_aggregation_and_contribution(
    client, aggregation, label, baseline_value, current_value, contribution
):
    baseline = "区域,收入\nA,10\nA,20\nB,60\nB,90\n"
    current = "区域,收入\nA,40\nB,100\n"
    report = _create_report(client, baseline, current, aggregation=aggregation)

    _, document = _export(client, report["id"], "A")

    assert label in document.text
    assert "对总体变化的贡献" in document.text
    assert {Decimal(baseline_value), Decimal(current_value), Decimal(contribution)}.issubset(_numbers(document))
    assert "B" not in document.text
    assert COMMENTARY not in " ".join(document.text)


@pytest.mark.parametrize(("group", "included", "excluded"), [
    ("新增", "new-only", "old-only"),
    ("消失", "old-only", "new-only"),
])
def test_filtered_html_handles_a_group_missing_from_one_period(client, group, included, excluded):
    baseline = "区域,收入,订单号\n存量,1,old-common\n消失,0,old-only\n"
    current = "区域,收入,订单号\n存量,2,new-common\n新增,5,new-only\n"
    report = _create_report(client, baseline, current)

    response, document = _export(client, report["id"], group)

    visible = " ".join(document.text)
    assert visible.count("此期间没有该分组的记录。") == 1
    assert "当前筛选无结果" not in visible
    assert included in response.text and excluded not in response.text
    assert "old-common" not in response.text and "new-common" not in response.text


def test_filtered_html_requires_workspace_access_and_a_group(client):
    report = _create_report(client)
    resource = f"/api/variance-brief/{report['id']}/source-rows.html"
    denied_requests = [
        ({}, 400),
        ({"X-Workspace-Id": "invalid"}, 400),
        ({"X-Workspace-Id": "b01a3ae6-27e3-4ce2-bd5f-5346390eb148"}, 404),
    ]
    for headers, status in denied_requests:
        response = client.get(resource, params={"group": "华南"}, headers=headers)
        assert response.status_code == status, response.text
        assert "SH-002" not in response.text

    missing = client.get(
        f"/api/variance-brief/{uuid4()}/source-rows.html",
        params={"group": "华南"},
        headers=WORKSPACE_HEADERS,
    )
    assert missing.status_code == 404
    assert client.get(resource, headers=WORKSPACE_HEADERS).status_code == 422
