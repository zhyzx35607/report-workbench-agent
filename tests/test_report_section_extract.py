import pytest

from report_workbench_agent.section_extract import (
    ReportSection,
    export_selected_sections,
    extract_selected_sections,
    list_report_sections,
)


REPORT = """# Annual Report

Preface text is not part of a selectable section.

## Overview
Overview text.

### Highlights
- First item
- Second item

```markdown
## This is an example, not a heading
```

#### Detail
```python
print("original fence")
```

## Results
Results text.
"""


def test_list_report_sections_numbers_heading_tree_and_source_lines():
    sections = list_report_sections(REPORT)
    assert sections == [
        ReportSection("1", "Overview", 2, 5, 20),
        ReportSection("1.1", "Highlights", 3, 8, 20),
        ReportSection("1.1.1", "Detail", 4, 16, 20),
        ReportSection("2", "Results", 2, 21, 22),
    ]


def test_extract_parent_and_child_once_preserving_original_markdown():
    exported, selected = extract_selected_sections(REPORT, ["1.1", "1", "1"])
    assert [section.number for section in selected] == ["1", "1.1", "1.1.1"]
    assert exported == REPORT[REPORT.index("## Overview\n") : REPORT.index("## Results\n")]
    assert "- First item\n- Second item" in exported
    assert "```markdown\n## This is an example, not a heading\n```" in exported
    assert exported.count("## Overview") == 1
    assert "Preface text" not in exported


def test_extract_disjoint_sections_in_document_order_without_reformatting():
    markdown = "## A\r\n\r\n- item\r\n\r\n## B\r\n\r\nbody\r\n\r\n## C\r\n\r\n```txt\r\nraw\r\n```"
    exported, selected = extract_selected_sections(markdown, ["2", "1", "2"])
    assert [section.number for section in selected] == ["1", "2"]
    assert exported == markdown[: markdown.index("## C\r\n")]


@pytest.mark.parametrize("number", ["0", "1.2", "1..1", "unknown", 1])
def test_unknown_section_number_raises_value_error(number):
    with pytest.raises(ValueError):
        extract_selected_sections("## Only section", [number])


def test_empty_selection_and_heading_free_markdown():
    assert list_report_sections("# Title\n\nBody") == []
    assert extract_selected_sections("# Title\n\nBody", []) == ("", [])
    assert list_report_sections("Plain text") == []


def test_export_selected_sections_rebuilds_deep_toc_and_keeps_title_only():
    exported, selected = export_selected_sections(REPORT, ["1"])

    assert [section.number for section in selected] == ["1", "1.1", "1.1.1"]
    assert exported.startswith("**目录**\n\n- [Overview](#overview)")
    assert "  - [Highlights](#highlights)" in exported
    assert "    - [Detail](#detail)" in exported
    assert "# Annual Report" in exported
    assert "Preface text" not in exported
    assert "## Results" not in exported
    assert "```python\nprint(\"original fence\")\n```" in exported
    assert "|" not in exported or "```" in exported


def test_export_selected_sections_preserves_reference_assets_without_unselected_body():
    markdown = (
        "# Report\n\n"
        "[diagram]: assets/diagram.svg \"Diagram\"\n\n"
        "## Keep\n![diagram][diagram]\n\n"
        "| Name | Value |\n| --- | --- |\n| one | 1 |\n\n"
        "## Drop\nThis body must stay out.\n"
    )

    exported, _ = export_selected_sections(markdown, ["1"], include_toc=False)

    assert "# Report" in exported
    assert "## Keep\n![diagram][diagram]" in exported
    assert "| Name | Value |\n| --- | --- |\n| one | 1 |" in exported
    assert '[diagram]: assets/diagram.svg "Diagram"' in exported
    assert "This body must stay out" not in exported


def test_export_selected_sections_separates_appended_reference_definition():
    markdown = (
        "# Report\n\n"
        "[diagram]: assets/diagram.svg\n\n"
        "## Keep\n"
        "![diagram][diagram]"
    )

    exported, _ = export_selected_sections(markdown, ["1"], include_toc=False)

    assert "![diagram][diagram]\n[diagram]: assets/diagram.svg\n" in exported
    assert "![diagram][diagram][diagram]:" not in exported


def test_export_selected_sections_keeps_setext_title_but_drops_preface():
    markdown = "Report title\n============\n\nPreface\n\n## Keep\nBody\n"

    exported, _ = export_selected_sections(markdown, ["1"], include_toc=False)

    assert exported.startswith("Report title\n============\n\n## Keep\n")
    assert "Preface" not in exported


def test_export_selected_sections_distinguishes_duplicate_heading_anchors():
    markdown = (
        "# Report\n\n"
        "## First\n### Detail\nfirst\n\n"
        "## Second\n### Detail\nsecond\n"
    )

    exported, _ = export_selected_sections(markdown, ["1", "2"])

    assert "- [Detail](#detail)" in exported
    assert "- [Detail](#detail-2)" in exported
    assert exported.count('<a id="detail"></a>') == 1
    assert exported.count('<a id="detail-2"></a>') == 1
