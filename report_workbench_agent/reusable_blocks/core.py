from __future__ import annotations

from collections.abc import Mapping


def normalize_reusable_block(name: str, category: str, body: str) -> tuple[str, str, str]:
    """Normalize snippet metadata while preserving the full body text."""
    if not all(isinstance(value, str) for value in (name, category, body)):
        raise ValueError("片段名称、分类和正文必须是文本")

    name = name.strip()
    category = category.strip() or "通用"
    if not name:
        raise ValueError("片段名称不能为空")
    if len(name) > 120:
        raise ValueError("片段名称不能超过 120 个字符")
    if len(category) > 80:
        raise ValueError("片段分类不能超过 80 个字符")
    if not body.strip():
        raise ValueError("片段正文不能为空")
    if len(body) > 20000:
        raise ValueError("片段正文不能超过 20000 个字符")
    return name, category, body


def matches_reusable_block(block: Mapping[str, object], query: str) -> bool:
    """Return whether a snippet matches a case-insensitive search query."""
    if not isinstance(query, str) or not query.strip():
        return True
    folded_query = query.strip().casefold()
    searchable = " ".join(
        str(block.get(field, "")) for field in ("name", "category", "body")
    ).casefold()
    return folded_query in searchable
