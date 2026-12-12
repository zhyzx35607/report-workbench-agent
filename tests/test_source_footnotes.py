from report_workbench_agent.source_footnotes import (
    prepare_source_footnotes,
    source_footnotes_html,
    source_footnotes_markdown,
)


def test_source_markers_are_deduplicated_and_numbered_by_first_use():
    markdown = "先看[^source-2]，再次引用[^source-2]，再看[^source-1]，无效[^source-8]。"
    sources = [
        {"name": "来源 A", "url": "https://example.org/a"},
        {"name": "来源 B", "url": "https://example.org/b"},
    ]

    prepared, footnotes = prepare_source_footnotes(markdown, sources)

    assert prepared == (
        '先看<a id="source-2-ref"></a>[1](#source-2)，再次引用[1](#source-2)，'
        '再看<a id="source-1-ref"></a>[2](#source-1)，无效[^source-8]。'
    )
    assert footnotes == [
        {"id": "source-2", "number": 1, "name": "来源 B", "url": "https://example.org/b"},
        {"id": "source-1", "number": 2, "name": "来源 A", "url": "https://example.org/a"},
    ]


def test_markers_in_code_and_escaped_markers_are_left_alone():
    markdown = (
        "行内 `[^source-1]` 和转义 \\[^source-1]。\n\n"
        "```markdown\n[^source-1]\n```\n\n正文[^source-1]。"
    )

    prepared, footnotes = prepare_source_footnotes(markdown, [{"name": "来源", "url": ""}])

    assert prepared == (
        "行内 `[^source-1]` 和转义 \\[^source-1]。\n\n"
        "```markdown\n[^source-1]\n```\n\n"
        '正文<a id="source-1-ref"></a>[1](#source-1)。'
    )
    assert len(footnotes) == 1
    assert footnotes[0]["url"] == ""


def test_marker_in_multiline_inline_code_is_left_alone():
    markdown = "跨行 `代码\n[^source-1]\n仍是代码`，正文[^source-1]。"

    prepared, footnotes = prepare_source_footnotes(markdown, [{"name": "来源", "url": ""}])

    assert prepared == "跨行 `代码\n[^source-1]\n仍是代码`，正文<a id=\"source-1-ref\"></a>[1](#source-1)。"
    assert len(footnotes) == 1


def test_marker_for_invalid_source_entry_is_left_alone():
    markdown = "正文[^source-1]。"

    prepared, footnotes = prepare_source_footnotes(markdown, [None])

    assert prepared == markdown
    assert footnotes == []


def test_markdown_and_html_render_safe_linked_sources():
    footnotes = [
        {
            "id": 'source-1" onmouseover="alert(1)',
            "number": 1,
            "name": '<img src=x onerror="alert(1)">',
            "url": 'https://example.org/?q="quoted"&x=1',
        },
        {"id": "source-2", "number": 2, "name": "危险来源", "url": "javascript:alert(1)"},
    ]

    markdown = source_footnotes_markdown(footnotes)
    rendered = source_footnotes_html(footnotes)

    assert markdown.startswith("## 资料来源\n")
    assert "[↩](#source-2-ref)" in markdown
    assert "<img" not in markdown
    assert "javascript:" not in markdown
    assert "&lt;img" in rendered
    assert "onmouseover=&quot;" in rendered
    assert 'https://example.org/?q=&quot;' in rendered
    assert "javascript:" not in rendered
    assert '<li id="source-2">' in rendered
