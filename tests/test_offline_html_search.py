import html
import re
from urllib.parse import unquote
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from report_workbench.__main__ import main
from report_workbench.app import create_app, export_html
from report_workbench_agent.offline_html import export_offline_html
from report_workbench_agent.offline_html._search import SEARCH_SCRIPT, SEARCH_TOOLBAR


MARKDOWN = """# 中文离线检索报告

## 增长分析

正文增长，重复增长与 **重点**增长，另有 `行内代码增长`。

[跳到后续安排](#后续安排)

| 指标 | 结果 |
| --- | --- |
| 表格增长 | 120 |

```python
print("代码块增长")
```

## 后续安排

原文、表格、代码与章节导航均需保留。
"""


def _article(document):
    return re.search(r"<article\b[^>]*>.*?</article>", document, re.DOTALL).group()


def _export_documents(entrypoint, tmp_path, include_toc):
    if entrypoint == "cli":
        source = tmp_path / "中文报告.md"
        source.write_text(MARKDOWN, encoding="utf-8")
        documents = []
        for output_format in ("html", "offline-html"):
            output = tmp_path / f"报告.{output_format}.html"
            arguments = ["export-report", str(source), "--format", output_format, "--output", str(output)]
            if not include_toc:
                arguments.append("--no-toc")
            main(arguments)
            documents.append(output.read_text(encoding="utf-8"))
        assert source.read_text(encoding="utf-8") == MARKDOWN
        return documents

    workspace, report_id = str(uuid4()), str(uuid4())
    with TestClient(create_app(tmp_path), headers={"X-Workspace-Id": workspace}) as client:
        client.app.state.store.create_template_report(
            report_id, workspace, "中文离线检索报告", MARKDOWN, "offline-search"
        )
        return [
            client.get(
                f"/api/jobs/{report_id}/export/{output_format}",
                params={"include_toc": include_toc},
            ).raise_for_status().text
            for output_format in ("html", "offline-html")
        ]


@pytest.mark.parametrize("entrypoint", ["cli", "api"])
@pytest.mark.parametrize("include_toc", [True, False])
def test_official_exports_add_search_without_changing_report(entrypoint, tmp_path, include_toc):
    regular, offline = _export_documents(entrypoint, tmp_path, include_toc)

    assert SEARCH_TOOLBAR in offline and SEARCH_TOOLBAR not in regular
    for identifier in ("input", "status", "prev", "next", "clear"):
        assert offline.count(f'id="report-search-{identifier}"') == 1
    assert offline.count('<script id="report-search-script">') == 1
    assert "<script" not in regular
    assert _article(offline) == _article(regular)
    for text in ("正文增长", "表格增长", "行内代码增长", "代码块增长"):
        assert text in _article(offline)
    assert 'id="增长分析"' in offline and 'href="#后续安排"' in unquote(offline)
    assert ('class="report-toc"' in offline) == include_toc
    assert export_offline_html(offline) == offline


def test_report_cannot_spoof_or_interpolate_the_trusted_search_script():
    payload = (
        '</script><script id="report-search-script" src="https://example.invalid/evil.js">'
        'window.__unsafe_report_script = true</script>'
    )
    regular = export_html(f"# 安全报告\n\n{payload}\n\n```html\n{payload}\n```", payload)
    offline = export_offline_html(regular)

    scripts = re.findall(r"<script\b[^>]*>(.*?)</script\s*>", offline, re.IGNORECASE | re.DOTALL)
    assert scripts == [SEARCH_SCRIPT]
    assert html.escape(payload) in offline
    assert "__unsafe_report_script" not in scripts[0]
    assert _article(offline) == _article(regular)
    assert export_offline_html(offline) == offline
