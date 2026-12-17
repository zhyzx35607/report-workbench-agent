from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from .core import capture_sections, create_template, render_template, validate_template


def _storage_directory(directory: str | Path | None = None) -> Path:
    if directory is not None:
        return Path(directory).expanduser()
    config_home = os.environ.get("XDG_CONFIG_HOME")
    root = Path(config_home).expanduser() if config_home else Path.home() / ".config"
    return root / "report-workbench" / "templates"


def _canonical_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        raise ValueError("模板名称需为 1 到 120 个字符。")
    return name.strip()


def _template_path(name: str, directory: str | Path | None = None) -> Path:
    digest = hashlib.sha256(name.casefold().encode("utf-8")).hexdigest()
    return _storage_directory(directory) / f"{digest}.json"


def _read_template(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"本地模板 JSON 已损坏：{path.name}") from exc
    try:
        return validate_template(payload)
    except ValueError as exc:
        raise ValueError(f"本地模板格式无效：{path.name}") from exc


def _section_id(title: str, used_ids: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "section"
    section_id = base
    suffix = 2
    while section_id in used_ids:
        section_id = f"{base}-{suffix}"
        suffix += 1
    used_ids.add(section_id)
    return section_id


def create_local_template(
    name: str,
    source_markdown: str | None = None,
    section_titles: list[str] | None = None,
    instructions: str | None = None,
    directory: str | Path | None = None,
) -> dict[str, Any]:
    template_name = _canonical_name(name)
    sections: list[dict[str, str]] = []
    if source_markdown is not None:
        try:
            sections.extend(capture_sections(source_markdown))
        except ValueError as exc:
            raise ValueError("源 Markdown 无效，无法提取模板章节。") from exc

    if section_titles is not None:
        if not isinstance(section_titles, list):
            raise ValueError("章节标题需为列表。")
        used_ids = {section["id"] for section in sections}
        for title in section_titles:
            if not isinstance(title, str) or not title.strip() or len(title) > 200 or "\n" in title or "\r" in title:
                raise ValueError("章节标题需为 1 到 200 个字符，且不能换行。")
            clean_title = title.strip()
            sections.append({
                "id": _section_id(clean_title, used_ids),
                "title": clean_title,
                "markdown": f"## {clean_title}",
            })

    if instructions is not None:
        if not isinstance(instructions, str):
            raise ValueError("写作要求需为文本。")
        if instructions.strip():
            used_ids = {section["id"] for section in sections}
            sections.append({
                "id": _section_id("写作要求", used_ids),
                "title": "写作要求",
                "markdown": f"## 写作要求\n\n{instructions.strip()}",
            })

    try:
        template = create_template(template_name, sections)
    except ValueError as exc:
        raise ValueError("模板内容无效，请检查名称和章节数量或内容。") from exc

    path = _template_path(template_name, directory)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError("无法保存本地模板。") from exc
    try:
        with path.open("x", encoding="utf-8") as stream:
            json.dump(template, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except FileExistsError as exc:
        raise ValueError(f"本地模板已存在：{template_name}") from exc
    except OSError as exc:
        raise ValueError("无法保存本地模板。") from exc
    return template


def list_local_templates(directory: str | Path | None = None) -> list[dict[str, Any]]:
    root = _storage_directory(directory)
    if not root.exists():
        return []
    if not root.is_dir():
        raise ValueError("本地模板存储位置不是目录。")
    try:
        templates = [_read_template(path) for path in root.glob("*.json") if path.is_file()]
    except OSError as exc:
        raise ValueError("无法读取本地模板目录。") from exc
    return sorted(templates, key=lambda template: template["name"].casefold())


def get_local_template(name: str, directory: str | Path | None = None) -> dict[str, Any]:
    template_name = _canonical_name(name)
    path = _template_path(template_name, directory)
    if not path.exists():
        raise ValueError(f"找不到本地模板：{template_name}")
    template = _read_template(path)
    if template["name"].casefold() != template_name.casefold():
        raise ValueError(f"找不到本地模板：{template_name}")
    return template


def render_local_template(
    name: str,
    values: dict[str, Any] | None = None,
    directory: str | Path | None = None,
) -> dict[str, Any]:
    template = get_local_template(name, directory)
    try:
        return render_template(template, values)
    except ValueError as exc:
        raise ValueError("模板渲染失败，请检查填充值。") from exc
