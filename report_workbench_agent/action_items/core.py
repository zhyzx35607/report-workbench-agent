"""Extract report action items while retaining their source locations."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

from markdown_it import MarkdownIt
from markdown_it.token import Token


@dataclass(frozen=True)
class ActionItem:
    text: str
    section: str | None
    line: int
    owner: str | None = None
    due_date: str | None = None


_CHECKBOX = re.compile(r"^[ \t]*\[(?P<checked>[ xX])\](?:[ \t]+|$)")
_FIELD_LABEL = re.compile(
    r"(?:(?P<owner>负责人|责任人|\bowner\b)|"
    r"(?P<due_date>截止(?:日期|时间)?|截至|期限|\bdue(?:\s+date)?\b|\bdeadline\b))\s*[:：]\s*",
    re.IGNORECASE,
)
_OWNER_MENTION = re.compile(r"(?<![\w])@([\w\u4e00-\u9fff.-]+)")
_DATE = re.compile(
    r"(?<!\d)(?:"
    r"\d{4}(?:年|[-/.])\d{1,2}(?:月|[-/.])\d{1,2}日?"
    r"|\d{1,2}月\d{1,2}日?"
    r"|(?:本周|下周)[一二三四五六日天]"
    r"|(?:本月底|下月底|月底)"
    r")(?!\d)"
)
_REQUEST = re.compile(
    r"需要|需(?=完成|提交|确认|核实|处理|更新|补充|跟进)|应当|必须|尽快"
    r"|(?:^|[\s，,；;。.!！?？])请|\b(?:please|must|should)\b|\bneeds?\s+to\b",
    re.IGNORECASE,
)
_TASK_MARKER = re.compile(
    r"待办|行动项|下一步|待(?:跟进|确认|处理|提交|核实|补充|完成)"
    r"|\btodo\b|\baction items?\b|\bfollow[ -]?up\b",
    re.IGNORECASE,
)
_IMPERATIVE = re.compile(
    r"^(?:跟进|推进|完成|提交|修复|更新|确认|核实|整理|制定|联系|处理|补充|收集|评估|执行|交付|部署"
    r"|撰写|输出|检查|复查|发布|落实|通知|建立|优化|完善|对接|验证|汇总|审阅|安排|计划"
    r"|(?:review|update|submit|fix|check|confirm|prepare|contact|collect|deliver|deploy)\b)",
    re.IGNORECASE,
)
_COMPLETED = re.compile(
    r"(?:已|已经)(?:完成|提交|解决|确认|发布|交付|更新|修复)|完成了|解决了"
    r"|\b(?:completed|done|finished)\b",
    re.IGNORECASE,
)
_NO_VALUE = {
    "", "待定", "未定", "未注明", "未指定", "待分配", "待确认", "暂无", "无", "—", "-",
    "tbd", "tba", "n/a", "none",
}


def _inline_text(token: Token, *, heading: bool = False) -> str:
    parts: list[str] = []
    for child in token.children or []:
        if child.type == "text" or heading and child.type in {"code_inline", "image"}:
            parts.append(child.content)
        elif child.type in {"softbreak", "hardbreak"}:
            parts.append("\n")
    return "".join(parts)


def _fields(text: str) -> dict[str, str | None]:
    text = re.sub(r"\*\*|__|~~", "", text)
    matches = list(_FIELD_LABEL.finditer(text))
    fields: dict[str, str | None] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        value = re.split(r"[，,；;|\n]", text[match.end():end], maxsplit=1)[0]
        value = value.strip().strip(".。")
        field = "owner" if match.group("owner") else "due_date"
        fields.setdefault(field, None if value.casefold() in _NO_VALUE else value)
    return fields


def _is_completed(text: str) -> bool:
    completion = _COMPLETED.search(text)
    if completion is None or _REQUEST.search(text):
        return False
    imperative = _IMPERATIVE.match(text)
    return not (
        imperative
        and imperative.end() <= completion.start()
        and text[completion.end():].strip(" \t。.!！?？")
        and not re.search(r"[，,；;。.!！?？]", text[:completion.start()])
    )


def _paragraph_items(token: Token, section: str | None, *, unchecked: bool) -> list[ActionItem]:
    raw_lines = token.content.split("\n")
    plain_lines = _inline_text(token).split("\n")
    if len(raw_lines) != len(plain_lines):
        raw_lines, plain_lines = [token.content], [_inline_text(token)]
    groups: list[tuple[list[str], list[str], int]] = []
    active: tuple[list[str], list[str], int] | None = None
    for offset, (raw, plain) in enumerate(zip(raw_lines, plain_lines)):
        if unchecked and offset == 0:
            raw = _CHECKBOX.sub("", raw, count=1)
            plain = _CHECKBOX.sub("", plain, count=1)
        raw, plain = raw.strip(), plain.strip()
        is_unchecked_task = unchecked and offset == 0
        if _is_completed(plain) and not is_unchecked_task:
            active = None
            continue
        if active and _FIELD_LABEL.match(plain):
            active[0].append(raw)
            active[1].append(plain)
        elif plain and (
            is_unchecked_task
            or _OWNER_MENTION.match(plain)
            or _fields(plain)
            or _REQUEST.search(plain)
            or _TASK_MARKER.search(plain)
            or _IMPERATIVE.match(plain)
        ):
            active = ([raw], [plain], (token.map or [0])[0] + offset + 1)
            groups.append(active)
        elif active:
            active[0].append(raw)
            active[1].append(plain)

    items: list[ActionItem] = []
    for raw_parts, plain_parts, line in groups:
        plain = "\n".join(plain_parts)
        fields = _fields(plain)
        mention = _OWNER_MENTION.search(plain)
        owner = fields.get("owner") if "owner" in fields else mention.group(1) if mention else None
        due_date = fields.get("due_date")
        date = _DATE.search(due_date or "") if "due_date" in fields else _DATE.search(plain)
        if date:
            due_date = date.group(0)
        items.append(ActionItem("\n".join(raw_parts), section, line, owner, due_date))
    return items


def extract_action_items(markdown: str) -> list[ActionItem]:
    """Return unfinished action-like lines with one-based source line numbers.

    Tasks are recognized from unchecked Markdown checkboxes, clear action
    language, or owner/deadline fields. Markdown source maps retain locations;
    code blocks and checked checkboxes are ignored.
    """
    if not isinstance(markdown, str):
        raise TypeError("报告内容必须是 Markdown 文本")

    items: list[ActionItem] = []
    headings: list[tuple[int, str]] = []
    list_states: list[bool | None] = []
    tokens = MarkdownIt("commonmark", {"html": True, "linkify": False}).enable("table").parse(markdown)
    for index, token in enumerate(tokens):
        if token.type == "list_item_open":
            list_states.append(None)
        elif token.type == "list_item_close":
            list_states.pop()
        elif token.type == "heading_open":
            level = int(token.tag[1:])
            title = " ".join(_inline_text(tokens[index + 1], heading=True).split())
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, title))
        elif token.type == "inline" and tokens[index - 1].type == "paragraph_open":
            checkbox = None
            if list_states and list_states[-1] is None:
                checkbox = _CHECKBOX.match(token.content)
                list_states[-1] = bool(checkbox and checkbox.group("checked").lower() == "x")
            if not list_states or not list_states[-1]:
                section = " / ".join(title for _, title in headings) or None
                items.extend(_paragraph_items(token, section, unchecked=checkbox is not None))
    return items


def render_action_items_markdown(
    items: Iterable[ActionItem],
    *,
    source: str | None = None,
) -> str:
    """Render action items as a checkbox list, including missing metadata."""
    action_items = list(items)
    lines = ["# 待办清单", ""]
    if source:
        lines.extend((f"> 来源报告：`{source}`", ""))
    if not action_items:
        lines.extend(("未在报告中识别到待办项。", ""))
        return "\n".join(lines)

    lines.append(f"共识别到 {len(action_items)} 项待办：")
    for index, item in enumerate(action_items, start=1):
        section = item.section or "未分章"
        lines.extend(
            (
                "",
                f"## {index}. {section}",
                "",
                "- [ ] " + item.text.replace("\n", "\n  "),
                f"  - 负责人：{item.owner or '未注明'}",
                f"  - 截止日期：{item.due_date or '未注明'}",
                f"  - 原文位置：{section}，第 {item.line} 行",
            )
        )
    lines.append("")
    return "\n".join(lines)
