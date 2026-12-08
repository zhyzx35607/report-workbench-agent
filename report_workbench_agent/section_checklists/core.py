"""Small domain helpers for report section checklists."""

from __future__ import annotations

from uuid import NAMESPACE_URL, uuid5


def normalize_section_checklists(value: object) -> list[dict]:
    """Return checklist groups in the persisted report shape.

    Missing IDs are deterministic for the same section, item position, and text,
    so reading a legacy payload does not create a new ID on every load.
    """
    if not isinstance(value, list):
        return []

    result = []
    for group_index, group in enumerate(value):
        if not isinstance(group, dict):
            continue
        section = group.get("section")
        if not isinstance(section, str) or not section.strip():
            continue
        section = " ".join(section.split())
        raw_items = group.get("items")
        if not isinstance(raw_items, list):
            continue

        items = []
        for index, item in enumerate(raw_items):
            if not isinstance(item, dict):
                continue
            text = item.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            text = " ".join(text.split())
            item_id = item.get("id")
            if not isinstance(item_id, str) or not item_id.strip():
                item_id = uuid5(NAMESPACE_URL, f"report-checklist:{group_index}:{section}:{index}:{text}").hex
            else:
                item_id = item_id.strip()
            items.append({
                "id": item_id,
                "text": text,
                "completed": item.get("completed") is True,
            })
        if items:
            result.append({"section": section, "items": items})
    return result


def section_checklists_markdown(value: object) -> str:
    """Render the checklist as a compact Markdown appendix for report exports."""
    checklists = normalize_section_checklists(value)
    if not checklists:
        return ""

    lines = ["## 章节核对清单"]
    for group in checklists:
        items = group["items"]
        completed = sum(item["completed"] for item in items)
        lines.extend(("", f"### {group['section']}（完成 {completed}/{len(items)}）"))
        lines.extend(
            f"- [{'x' if item['completed'] else ' '}] {item['text']}"
            for item in items
        )
    return "\n".join(lines)
