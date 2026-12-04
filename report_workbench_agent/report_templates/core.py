from __future__ import annotations

import copy
import json
import re
from datetime import date
from typing import Any


_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_FIELD_MARKER = re.compile(r"\{\{field:([a-z][a-z0-9_]{0,39})\}\}")
_HEADING = re.compile(r"^##\s+(.+?)\s*$")
_EXCLUDED_HEADING = re.compile(
    r"attachment|appendix|data output|output file|raw data|source files|"
    r"附件|附录|导出文件|输出文件|原始数据|客户数据文件",
    re.IGNORECASE,
)
_FILE_LINK = re.compile(
    r"!?\[[^\]]*\]\([^)]*\.(?:csv|xlsx?|zip|pdf|docx?|pptx|sqlite3?|db|png|jpe?g|gif)(?:[?#][^)]*)?\)",
    re.IGNORECASE,
)


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "section"


def _clean_section(markdown: str) -> str:
    """Keep reusable prose while dropping file attachments and generated data links."""
    lines = []
    for line in markdown.splitlines():
        if _FILE_LINK.search(line):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def capture_sections(markdown: str, selected_ids: list[str] | None = None) -> list[dict[str, str]]:
    """Split report Markdown into selectable H2 sections, omitting asset sections."""
    if not isinstance(markdown, str) or len(markdown) > 30000:
        raise ValueError("Report Markdown must be text no longer than 30,000 characters")
    chunks: list[tuple[str, str]] = []
    heading = "Overview"
    content: list[str] = []
    in_fence = False
    has_heading = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match:
            if content:
                chunks.append((heading, "\n".join(content).strip()))
            heading = match.group(1).strip()
            content = [line]
            has_heading = True
        else:
            content.append(line)
    if content:
        chunks.append((heading, "\n".join(content).strip()))

    if not has_heading:
        chunks = [("Report", markdown.strip())]

    sections: list[dict[str, str]] = []
    occurrences: dict[str, int] = {}
    for title, body in chunks:
        if _EXCLUDED_HEADING.search(title):
            continue
        cleaned = _clean_section(body)
        if not cleaned:
            continue
        base_id = _slug(title)
        occurrences[base_id] = occurrences.get(base_id, 0) + 1
        section_id = base_id if occurrences[base_id] == 1 else f"{base_id}-{occurrences[base_id]}"
        sections.append({"id": section_id, "title": title, "markdown": cleaned})

    if selected_ids is None:
        return sections
    selected = set(selected_ids)
    unknown = selected.difference(section["id"] for section in sections)
    if unknown:
        raise ValueError(f"Unknown report section: {sorted(unknown)[0]}")
    return [section for section in sections if section["id"] in selected]


def validate_template(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Template must be an object")
    name = payload.get("name")
    sections = payload.get("sections")
    fields = payload.get("fields", [])
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        raise ValueError("Template name must contain 1 to 120 characters")
    if not isinstance(sections, list) or not sections or len(sections) > 40:
        raise ValueError("Template must contain 1 to 40 sections")
    if not isinstance(fields, list) or len(fields) > 40:
        raise ValueError("Template can contain at most 40 fields")

    normalized_sections = []
    section_ids = set()
    markdown_size = 0
    for section in sections:
        if not isinstance(section, dict):
            raise ValueError("Template sections must be objects")
        section_id = section.get("id")
        title = section.get("title")
        body = section.get("markdown")
        if not isinstance(section_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", section_id):
            raise ValueError("Template section has an invalid id")
        if section_id in section_ids:
            raise ValueError("Template section ids must be unique")
        section_ids.add(section_id)
        if not isinstance(title, str) or not title.strip() or len(title) > 200:
            raise ValueError("Template section has an invalid title")
        if not isinstance(body, str) or len(body) > 30000:
            raise ValueError("Template section Markdown must be text no longer than 30,000 characters")
        markdown_size += len(body)
        if markdown_size > 30000:
            raise ValueError("Template Markdown must total no more than 30,000 characters")
        normalized_sections.append({"id": section_id, "title": title.strip(), "markdown": body})

    normalized_fields = []
    names = set()
    for field in fields:
        if not isinstance(field, dict):
            raise ValueError("Template fields must be objects")
        field_name = field.get("name")
        label = field.get("label")
        kind = field.get("type")
        required = field.get("required", False)
        default = field.get("default", "")
        choices = field.get("choices", [])
        if not isinstance(field_name, str) or not _FIELD_NAME.fullmatch(field_name) or field_name in names:
            raise ValueError("Field names must be unique lowercase identifiers")
        names.add(field_name)
        if not isinstance(label, str) or not label.strip() or len(label) > 100:
            raise ValueError(f"Field {field_name} needs a label")
        if kind not in {"text", "date", "choice"}:
            raise ValueError(f"Field {field_name} must be text, date, or choice")
        if not isinstance(required, bool):
            raise ValueError(f"Field {field_name} required must be true or false")
        if not isinstance(default, str) or len(default) > 500:
            raise ValueError(f"Field {field_name} has an invalid default")
        if kind == "date" and default:
            try:
                date.fromisoformat(default)
            except ValueError as exc:
                raise ValueError(f"Field {field_name} default must be an ISO date") from exc
        if kind == "choice":
            if not isinstance(choices, list) or not 1 <= len(choices) <= 40:
                raise ValueError(f"Choice field {field_name} needs 1 to 40 choices")
            if any(not isinstance(choice, str) or not choice.strip() or len(choice) > 160 for choice in choices):
                raise ValueError(f"Choice field {field_name} contains an invalid choice")
            choices = list(dict.fromkeys(choice.strip() for choice in choices))
            if default and default not in choices:
                raise ValueError(f"Field {field_name} default must be one of its choices")
        elif choices:
            raise ValueError(f"Only choice fields may define choices")
        normalized_fields.append({
            "name": field_name,
            "label": label.strip(),
            "type": kind,
            "required": required,
            "default": default,
            "choices": choices,
        })

    return {
        "version": 1,
        "name": name.strip(),
        "sections": normalized_sections,
        "fields": normalized_fields,
    }


def create_template(name: str, sections: list[dict[str, str]], fields: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return validate_template({"version": 1, "name": name, "sections": sections, "fields": fields or []})


def render_template(template: Any, values: dict[str, Any] | None = None) -> dict[str, Any]:
    normalized = validate_template(template)
    supplied = values or {}
    if not isinstance(supplied, dict):
        raise ValueError("Template values must be an object")
    field_map = {field["name"]: field for field in normalized["fields"]}
    rendered_values: dict[str, str] = {}
    missing = []
    for field in normalized["fields"]:
        name = field["name"]
        raw_value = supplied.get(name, field["default"])
        if raw_value is None:
            raw_value = ""
        if not isinstance(raw_value, str):
            raise ValueError(f"Field {name} must be text")
        value = raw_value.strip()
        if len(value) > 500:
            raise ValueError(f"Field {name} must be no longer than 500 characters")
        if field["type"] == "date" and value:
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"Field {name} must be an ISO date") from exc
        if field["type"] == "choice" and value and value not in field["choices"]:
            raise ValueError(f"Field {name} must be one of the available choices")
        if not value and field["required"]:
            missing.append({"name": name, "label": field["label"]})
        rendered_values[name] = value or (f"[{field['label']}]" if field["required"] else "")

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in field_map:
            return match.group(0)
        return rendered_values[name]

    markdown = "\n\n".join(section["markdown"] for section in normalized["sections"])
    markdown = _FIELD_MARKER.sub(replace, markdown)
    if len(markdown) > 30000:
        raise ValueError("Filled report Markdown must be no longer than 30,000 characters")
    return {"markdown": markdown, "missing": missing}


def export_template(template: Any) -> str:
    return json.dumps(validate_template(template), ensure_ascii=False, indent=2) + "\n"


def import_template(raw: str | bytes) -> dict[str, Any]:
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("Template file must be UTF-8 JSON") from exc
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > 1_000_000:
        raise ValueError("Template file must be no larger than 1 MiB")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("Template file is not valid JSON") from exc
    if isinstance(payload, dict) and payload.get("version", 1) != 1:
        raise ValueError("Unsupported template version")
    return validate_template(payload)


def built_in_templates() -> list[dict[str, Any]]:
    templates = [
        {
            "version": 1,
            "name": "Client project status",
            "fields": [
                {"name": "client", "label": "Client", "type": "text", "required": True},
                {"name": "project", "label": "Project", "type": "text", "required": True},
                {"name": "reporting_period", "label": "Reporting period", "type": "date", "required": True},
                {"name": "status", "label": "Overall status", "type": "choice", "choices": ["On track", "At risk", "Needs attention"], "required": True},
            ],
            "sections": [
                {"id": "overview", "title": "Overview", "markdown": "# {{field:project}} status | {{field:client}}\n\nReporting date: {{field:reporting_period}}\n\nOverall status: {{field:status}}"},
                {"id": "progress", "title": "Progress and next steps", "markdown": "## Progress and next steps\n\n### Progress\n- [Add the latest completed work for {{field:project}}.]\n\n### Next steps\n- [Add the next action, owner, and target date.]"},
                {"id": "risks", "title": "Risks and decisions", "markdown": "## Risks and decisions\n\n- **Risk:** [Describe an open risk for {{field:client}}.]\n- **Decision needed:** [State the decision and due date, if any.]"},
            ],
        },
        {
            "version": 1,
            "name": "Client KPI review",
            "fields": [
                {"name": "client", "label": "Client", "type": "text", "required": True},
                {"name": "reporting_period", "label": "Reporting period", "type": "text", "required": True},
                {"name": "project", "label": "Project or service", "type": "text", "required": False},
                {"name": "review_type", "label": "Review type", "type": "choice", "choices": ["Monthly", "Quarterly", "Close-out"], "required": True},
            ],
            "sections": [
                {"id": "overview", "title": "Overview", "markdown": "# {{field:client}} KPI review\n\n**Period:** {{field:reporting_period}}  \n**Project / service:** {{field:project}}  \n**Review:** {{field:review_type}}"},
                {"id": "performance", "title": "Performance summary", "markdown": "## Performance summary\n\n| Measure | Target | Actual | Status |\n| --- | ---: | ---: | --- |\n| [KPI] | [Target] | [Actual] | [Status] |\n\n### Interpretation\n[Summarize the result for {{field:client}} during {{field:reporting_period}}.]"},
                {"id": "actions", "title": "Actions", "markdown": "## Actions\n\n| Action | Owner | Due date |\n| --- | --- | --- |\n| [Next action] | [Owner] | [Date] |"},
            ],
        },
    ]
    return [validate_template(copy.deepcopy(template)) for template in templates]
