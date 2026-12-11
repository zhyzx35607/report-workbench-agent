from __future__ import annotations


def normalize_style_name(value: object) -> str:
    """Return a trimmed name suitable for a workspace's saved print styles."""
    if not isinstance(value, str):
        raise ValueError("样式名称不能为空")
    name = value.strip()
    if not name:
        raise ValueError("样式名称不能为空")
    if len(name) > 120:
        raise ValueError("样式名称不能超过 120 个字符")
    return name
