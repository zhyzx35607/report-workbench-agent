import base64
from collections import defaultdict
import hashlib
from html.parser import HTMLParser
import json
from urllib.parse import unquote
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from report_workbench.app import create_app, export_html
from report_workbench_agent.offline_html import export_offline_html
from report_workbench_agent.offline_html._search import SEARCH_SCRIPT
from report_workbench_agent.print_layout import apply_print_layout


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMQz0oEAAF+AOMqWyPTAAAAAElFTkSuQmCC"
)


class _Document(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.elements = defaultdict(list)
        self.text_parts = []
        self.scripts = []
        self.current_script = None
        self.feed(content)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.elements[tag].append(dict(attrs))
        if tag == "script":
            self.scripts.append("")
            self.current_script = len(self.scripts) - 1

    def handle_endtag(self, tag):
        if tag == "script":
            self.current_script = None

    def handle_data(self, data):
        self.text_parts.append(data)
        if self.current_script is not None:
            self.scripts[self.current_script] += data

    @property
    def text(self):
        return "".join(self.text_parts)


def _assert_trusted_search_script(document):
    assert document.elements["script"] == [{"id": "report-search-script"}]
    assert document.scripts == [SEARCH_SCRIPT]
    digest = base64.b64encode(hashlib.sha256(SEARCH_SCRIPT.encode("utf-8")).digest()).decode("ascii")
    policies = [
        meta["content"] for meta in document.elements["meta"]
        if meta.get("http-equiv", "").lower() == "content-security-policy"
    ]
    assert len(policies) == 1
    directives = [directive.strip() for directive in policies[0].split(";") if directive.strip()]
    expected = {
        "default-src 'none'", f"script-src 'sha256-{digest}'", "script-src-attr 'none'",
        "style-src 'unsafe-inline'", "img-src data:", "base-uri 'none'",
        "form-action 'none'", "object-src 'none'",
    }
    assert len(directives) == len(expected)
    assert set(directives) == expected


def test_offline_export_keeps_complete_report_and_chinese_print_styles():
    title = "中文离线报告"
    markdown = f"""# {title}

## 详细结论

完整正文含有 **重点内容**、*补充说明* 与 `代码片段`。

- 第一项行动
- 第二项行动

1. 首先复核
2. 随后发布

| 区域 | 金额 |
| --- | ---: |
| 华东 | 120 |

```text
多行代码内容
```

文末唯一标记。
"""
    rendered = export_html(markdown, title, include_toc=True)
    content = export_offline_html(rendered)
    document = _Document(content)

    assert content.lower().startswith("<!doctype html>")
    assert document.elements["html"] == [{"lang": "zh-CN"}]
    assert {"charset": "utf-8"} in document.elements["meta"]
    assert title in document.text
    for text in ("完整正文", "重点内容", "补充说明", "代码片段", "第二项行动", "随后发布", "华东", "120", "多行代码内容", "文末唯一标记。"):
        assert text in document.text
    for tag in ("article", "p", "strong", "em", "ul", "ol", "li", "table", "pre", "code"):
        assert document.elements[tag]
    assert len(document.elements["style"]) == len(_Document(rendered).elements["style"])
    assert '"Noto Sans CJK SC","PingFang SC","Microsoft YaHei"' in content
    assert "@media print{" in content
    assert ".report-toc{display:none!important}" in content
    assert "table{display:table;table-layout:fixed;width:100%;overflow:visible" in content
    assert "pre{white-space:pre-wrap}" in content
    assert "break-after:avoid;page-break-after:avoid" in content
    assert "position:fixed" not in content
    assert not {"link", "iframe", "object", "embed"}.intersection(document.elements)
    _assert_trusted_search_script(document)


def test_offline_export_retains_unique_chinese_and_colliding_heading_anchors():
    markdown = """# 章节报告

## 结论

第一节正文。

## 结论

第二节正文。

## 结论-2

第三节正文。

## 结论

最后一节正文。
"""
    content = export_offline_html(export_html(markdown, "章节报告", include_toc=True))
    document = _Document(content)
    anchors = [heading["id"] for heading in document.elements["h2"]]
    hrefs = [unquote(link["href"]) for link in document.elements["a"]]

    assert anchors == ["结论", "结论-2", "结论-2-2", "结论-3"]
    assert len(anchors) == len(set(anchors))
    assert hrefs == [f"#{anchor}" for anchor in anchors]
    for text in ("第一节正文。", "第二节正文。", "第三节正文。", "最后一节正文。"):
        assert text in document.text


@pytest.mark.parametrize("dangerous_url", [
    "javascript:alert(1)", "JaVaScRiPt:alert(1)", "java&#x73;cript:alert(1)",
    "data:text/html,unsafe", "data:image/svg+xml,unsafe", "vbscript:unsafe", "file:///tmp/report",
])
def test_offline_export_keeps_dangerous_markdown_and_raw_html_inert(dangerous_url):
    title = '</title><script>alert("title")</script>'
    raw_html = '<script>alert("body")</script><iframe src="https://example.org"></iframe>'
    markdown = f"""# 安全正文

{raw_html}

[危险链接]({dangerous_url})

[安全链接](https://example.org/report?a=1&b=2)

[章节链接](#安全正文)

正文末尾仍然保留。
"""
    content = export_offline_html(export_html(markdown, title))
    document = _Document(content)

    assert title in document.text
    assert raw_html in document.text
    assert "危险链接" in document.text
    assert "正文末尾仍然保留。" in document.text
    assert [unquote(link["href"]) for link in document.elements["a"]] == [
        "https://example.org/report?a=1&b=2", "#安全正文",
    ]
    assert not {"iframe", "object", "embed"}.intersection(document.elements)
    _assert_trusted_search_script(document)
    assert all(
        attribute.lower() != "srcdoc" and not attribute.lower().startswith("on")
        for elements in document.elements.values()
        for element in elements
        for attribute in element
    )
    policies = [
        meta["content"] for meta in document.elements["meta"]
        if meta.get("http-equiv", "").lower() == "content-security-policy"
    ]
    assert len(policies) == 1
    assert "default-src 'none'" in policies[0]


def test_offline_export_keeps_print_furniture_in_document_flow():
    rendered = apply_print_layout(
        export_html("# 完整报告\n\n## 正文\n\n不被页眉页脚遮挡的内容。", "完整报告", brand_kit={
            "name": "离线报告样式", "footer_text": "品牌页脚",
        }),
        "完整报告", {"header": "报告页眉", "footer": "报告页脚"},
    )
    content = export_offline_html(rendered)
    document = _Document(content)

    assert "报告页眉" in document.text
    assert "报告页脚" in document.text
    assert "不被页眉页脚遮挡的内容。" in document.text
    reset = ".print-layout-header,.print-layout-footer,.report-brand-footer{position:static;inset:auto}"
    assert content.rfind(reset) > content.rfind("position:fixed")
    assert export_offline_html(content) == content


@pytest.mark.parametrize("rendered", [
    '<!doctype html><html lang="zh-CN"><head><title>报告</title></head><body><p>正文</p></body></html>',
    '<html lang="zh-CN"><body><p>正文</p></body></html>',
    "<p>正文</p>",
])
def test_offline_export_adds_inline_styles_and_policy_without_a_stylesheet(rendered):
    content = export_offline_html(rendered)
    document = _Document(content)

    assert "正文" in document.text
    assert len(document.elements["style"]) == 1
    assert sum(meta.get("http-equiv") == "Content-Security-Policy" for meta in document.elements["meta"]) == 1
    assert ".report-toc{display:none!important}" in content
    assert export_offline_html(content) == content


def test_offline_export_downloads_safe_html_with_report_navigation(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    title = '离线报告 </title><script>标题文字</script>'
    body = '正文 <iframe src="https://example.org/frame"></iframe>'
    sources = [
        {"name": "已引用来源 <script>来源文字</script>", "url": "https://example.org/source"},
        {"name": "未引用来源 <img src=unavailable>", "url": "https://example.org/other?a=1&b=2"},
    ]
    markdown = f"# 离线报告\n\n## 结论\n\n{body}，附来源[^source-1]。\n\n## 后续安排\n\n复核数据。"

    with TestClient(create_app(tmp_path), headers={"X-Workspace-Id": workspace}) as client:
        store = client.app.state.store
        store.create_template_report(report_id, workspace, title, markdown, "offline-html")
        with store.connect() as connection:
            connection.execute(
                "UPDATE jobs SET sources=? WHERE id=? AND workspace=?",
                (json.dumps(sources, ensure_ascii=False), report_id, workspace),
            )
        before_export = client.get(f"/api/jobs/{report_id}").raise_for_status().json()
        response = client.get(
            f"/api/jobs/{report_id}/export/offline-html", params={"include_toc": True}
        )
        after_export = client.get(f"/api/jobs/{report_id}").raise_for_status().json()

    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"] == (
        f'attachment; filename="report-{report_id[:8]}.offline.html"'
    )
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.headers["x-content-type-options"] == "nosniff"

    document = _Document(response.text)
    policies = [
        meta["content"] for meta in document.elements["meta"]
        if meta.get("http-equiv", "").lower() == "content-security-policy"
    ]
    assert len(policies) == 1
    directives = {directive.strip() for directive in policies[0].split(";")}
    assert {"default-src 'none'", "img-src data:"} <= directives
    assert document.elements["style"]
    assert any(nav.get("class") == "report-toc" for nav in document.elements["nav"])

    hrefs = [unquote(link["href"]) for link in document.elements["a"] if "href" in link]
    ids = {element["id"] for elements in document.elements.values() for element in elements if "id" in element}
    for identifier in ("结论", "后续安排", "source-1", "source-1-ref"):
        assert identifier in ids
        assert f"#{identifier}" in hrefs
    for source in sources:
        assert hrefs.count(source["url"]) == 1
        assert source["name"] in document.text
    assert title in document.text
    assert body in document.text
    assert not {"iframe", "img"}.intersection(document.elements)
    _assert_trusted_search_script(document)
    assert after_export == before_export


def test_offline_export_preserves_tables_charts_and_uploaded_images(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    title = "离线资产报告"
    remote_url = "https://example.org/remote-chart.png"
    missing_resource = f"/api/jobs/{report_id}/resources/{uuid4()}?workspace={workspace}"
    markdown = f"""# {title}

## 区域数据

| 区域 | 收入 |
| --- | ---: |
| 华东 | 120 |
| 华北 | 80 |

[![远程图片说明]({remote_url})]({remote_url})

![缺失图片说明]({missing_resource})
"""

    with TestClient(create_app(tmp_path), headers={"X-Workspace-Id": workspace}) as client:
        client.app.state.store.create_template_report(report_id, workspace, title, markdown, "offline-html")
        path = f"/api/jobs/{report_id}"
        uploaded = client.post(f"{path}/resources", files={"file": ("plot.png", PNG, "image/png")})
        assert uploaded.status_code == 201, uploaded.text
        markdown += f"\n{uploaded.json()['markdown']}\n"
        marked = client.post(f"{path}/chart-tables", json={"markdown": markdown}).raise_for_status().json()
        chart = client.post(f"{path}/chart-tables/preview", json={
            "markdown": marked["markdown"],
            "source_table_id": marked["tables"][0]["id"],
            "category_column": "区域",
            "value_column": "收入",
            "title": "地区收入图",
            "chart_type": "bar",
        }).raise_for_status().json()["block"]
        client.patch(path, json={
            "title": title, "markdown": marked["markdown"], "chart_blocks": [chart],
        }).raise_for_status()

        response = client.get(f"{path}/export/offline-html")

    assert response.status_code == 200, response.text
    document = _Document(response.text)
    assert document.elements["table"] and document.elements["svg"]
    assert "地区收入图" in document.text
    assert "华东" in document.text and "120" in document.text
    image, = document.elements["img"]
    prefix, data = image["src"].split(",", 1)
    assert prefix == "data:image/png;base64"
    assert base64.b64decode(data, validate=True) == PNG
    assert "远程图片说明" in document.text
    assert remote_url in document.text
    assert "缺失图片说明" in document.text
    assert sum(link.get("href") == remote_url for link in document.elements["a"]) == 1


def test_offline_export_honors_toc_and_review_comment_options(tmp_path):
    workspace, report_id = str(uuid4()), str(uuid4())
    title = "离线审阅报告"
    comment = "请复核收入总额。"
    path = f"/api/jobs/{report_id}"

    with TestClient(create_app(tmp_path), headers={"X-Workspace-Id": workspace}) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, title, f"# {title}\n\n## 结论\n\n报告正文。", "offline-html"
        )
        posted = client.post(f"{path}/review-comments", json={
            "anchor_type": "section", "anchor_id": "section:heading:结论",
            "anchor_label": "结论", "body": comment, "author": "审阅人",
        })
        assert posted.status_code == 201, posted.text

        for params, toc, comments in (
            ({}, False, False),
            ({"include_toc": True}, True, False),
            ({"include_review_comments": True}, False, True),
            ({"include_toc": True, "include_review_comments": True}, True, True),
        ):
            response = client.get(f"{path}/export/offline-html", params=params)
            assert response.status_code == 200, response.text
            document = _Document(response.text)
            assert any(nav.get("class") == "report-toc" for nav in document.elements["nav"]) == toc
            assert (comment in document.text) == comments


def test_offline_export_checks_workspace_and_report_status(tmp_path):
    workspace, report_id, queued_id = (str(uuid4()) for _ in range(3))
    path = f"/api/jobs/{report_id}/export/offline-html"

    with TestClient(create_app(tmp_path)) as client:
        store = client.app.state.store
        store.create_template_report(report_id, workspace, "已完成报告", "# 已完成报告", "offline-html")
        store.create(queued_id, workspace, "排队中的报告", "rules", [])

        assert client.get(path, headers={"X-Workspace-Id": "invalid"}).status_code == 400
        assert client.get(path, headers={"X-Workspace-Id": str(uuid4())}).status_code == 404
        assert client.get(
            f"/api/jobs/{queued_id}/export/offline-html", headers={"X-Workspace-Id": workspace}
        ).status_code == 409
