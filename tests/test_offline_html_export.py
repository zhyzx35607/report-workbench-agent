import base64
from collections import defaultdict
from html.parser import HTMLParser
import json
from urllib.parse import unquote
from uuid import uuid4

from fastapi.testclient import TestClient

from report_workbench.app import create_app


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMQz0oEAAF+AOMqWyPTAAAAAElFTkSuQmCC"
)


class _Document(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.elements = defaultdict(list)
        self.text_parts = []
        self.feed(content)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.elements[tag].append(dict(attrs))

    def handle_data(self, data):
        self.text_parts.append(data)

    @property
    def text(self):
        return "".join(self.text_parts)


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
        response = client.get(
            f"/api/jobs/{report_id}/export/offline-html", params={"include_toc": True}
        )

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
    assert not {"script", "iframe", "img"}.intersection(document.elements)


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
