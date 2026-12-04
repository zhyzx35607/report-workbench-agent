from __future__ import annotations

import html
import math
import re
from collections.abc import Mapping, Sequence
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from typing import Any
from urllib.parse import urlsplit

DEFAULT_SECTIONS = ("summary", "kpis", "chart", "sources", "report_link")
THEMES = {
    "evergreen": {"accent": "#176a61", "soft": "#eaf3f0", "ink": "#18312d"},
    "ocean": {"accent": "#1769aa", "soft": "#eaf2fa", "ink": "#183047"},
    "plum": {"accent": "#7652a2", "soft": "#f2edf8", "ink": "#30243d"},
}


def _plain(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _header_value(value: str, label: str) -> str:
    if "\r" in value or "\n" in value:
        raise ValueError(f"{label} must not contain line breaks")
    return value


def _title(report: Mapping[str, Any]) -> str:
    title = _plain(report.get("title"))
    if title:
        return title
    current = report.get("current_period")
    if isinstance(current, Mapping):
        return f"Weekly Business Brief · {_plain(current.get('start'))}"
    markdown = _plain(report.get("markdown"))
    heading = re.search(r"^#\s+(.+)$", markdown, re.MULTILINE)
    return heading.group(1).strip() if heading else "Executive Report"


def _summary(report: Mapping[str, Any]) -> str:
    for key in ("narrative", "summary", "commentary"):
        value = _plain(report.get(key))
        if value:
            return value
    markdown = str(report.get("markdown") or "").strip()
    if not markdown:
        return ""
    sections = re.findall(
        r"(?ms)^##\s+([^\n]+)\s*\n(.*?)(?=^##\s+|\Z)",
        markdown,
    )
    preferred_headings = {"模型辅助解读", "Executive summary", "执行摘要"}
    omitted_headings = {"输入来源", "图表数据与口径", "数值忠实度", "Agent 执行记录"}
    content = next((body for heading, body in sections if heading.strip() in preferred_headings), "")
    if not content:
        content = next(
            (body for heading, body in sections if heading.strip() not in omitted_headings),
            markdown,
        )
    markdown = content.strip()
    # Generic saved reports have Markdown rather than a separate summary field.
    # Keep a single report section readable and bounded in mail.
    markdown = re.sub(r"(?m)^#{1,6}\s*", "", markdown)
    markdown = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", markdown)
    markdown = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", markdown)
    markdown = re.sub(r"[`*_~]", "", markdown)
    markdown = re.sub(r"(?m)^\s*\|[-| :]+\|\s*$", "", markdown)
    markdown = markdown.replace("|", " · ")
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()
    if len(markdown) > 1200:
        markdown = markdown[:1197].rsplit(" ", 1)[0].rstrip() + "…"
    return markdown


def _kpis(report: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    explicit = report.get("kpis")
    if isinstance(explicit, Mapping):
        result = []
        for label, value in explicit.items():
            detail = ""
            if isinstance(value, Mapping):
                detail = _plain(value.get("detail"))
                value = value.get("value", "")
            if value is not None:
                result.append((_plain(label), _plain(value), detail))
        if result:
            return result
    if isinstance(explicit, Sequence) and not isinstance(explicit, (str, bytes)):
        result = []
        for item in explicit:
            if isinstance(item, Mapping):
                label, value = _plain(item.get("label")), _plain(item.get("value"))
                if label and value:
                    result.append((label, value, _plain(item.get("detail"))))
        if result:
            return result

    current = report.get("current_period")
    previous = report.get("previous_period")
    if not isinstance(current, Mapping):
        return []
    result = [("Current total", _plain(current.get("total")), "")]
    if isinstance(previous, Mapping):
        result.append(("Previous total", _plain(previous.get("total")), ""))
    if report.get("change") is not None:
        change = _plain(report.get("change"))
        change_percent = report.get("change_percent")
        if change_percent is not None:
            change += f" ({_plain(change_percent)}%)"
        result.append(("Change", change, ""))
    if current.get("rows") is not None:
        result.append(("Rows", _plain(current.get("rows")), ""))
    return [(label, value, detail) for label, value, detail in result if value]


def _rankings(report: Mapping[str, Any]) -> list[tuple[str, str, float]]:
    raw = report.get("rankings")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    values: list[tuple[str, str, float]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        label = _plain(item.get("category", item.get("label", "")))
        total = item.get("total", item.get("value"))
        if not label or total is None:
            continue
        try:
            numeric = float(total)
        except (TypeError, ValueError, OverflowError):
            numeric = 0.0
        if not math.isfinite(numeric):
            numeric = 0.0
        values.append((label, _plain(total), numeric))
    return values


def _source_rows(report: Mapping[str, Any], notes: Sequence[str]) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    raw_sources = report.get("sources", [])
    if isinstance(raw_sources, Sequence) and not isinstance(raw_sources, (str, bytes)):
        for source in raw_sources:
            if isinstance(source, Mapping):
                label = _plain(source.get("name") or source.get("title") or source.get("filename"))
                url = _safe_url(source.get("url") or source.get("href") or source.get("link") or "")
                note = _plain(source.get("note") or source.get("kind") or "")
            else:
                label, url, note = _plain(source), "", ""
            if label:
                rows.append((label, url, note))
    if not rows and report.get("source_name"):
        rows.append((_plain(report.get("source_name")), "", ""))
    rows.extend((_plain(note), "", "") for note in notes if _plain(note))
    return rows


def _safe_url(value: Any) -> str:
    url = _plain(value)
    if not url or any(char.isspace() or ord(char) < 32 for char in url) or "\\" in url:
        return ""
    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        if scheme in {"http", "https"}:
            if not parsed.netloc or not parsed.hostname or parsed.username or parsed.password:
                return ""
            port = parsed.port
            if port is not None and not 1 <= port <= 65535:
                return ""
        elif scheme == "mailto":
            if parsed.netloc or not parsed.path or "@" not in parsed.path:
                return ""
        else:
            return ""
    except ValueError:
        return ""
    return url


def _section_html(
    report: Mapping[str, Any],
    selected: set[str],
    theme: Mapping[str, str],
    report_url: str,
    source_notes: Sequence[str],
) -> tuple[str, list[str]]:
    chunks: list[str] = []
    text_parts: list[str] = []
    accent, soft, ink = theme["accent"], theme["soft"], theme["ink"]

    summary = _summary(report)
    if "summary" in selected and summary:
        chunks.append(
            '<tr><td style="padding:22px 24px;border-bottom:1px solid #e5e9ec">'
            f'<h2 style="margin:0 0 10px;color:{ink};font-size:18px">Executive summary</h2>'
            f'<div style="color:#34434c;line-height:1.6;white-space:pre-line">{html.escape(summary)}</div>'
            "</td></tr>"
        )
        text_parts.extend(["Executive summary", summary])

    kpis = _kpis(report)
    if "kpis" in selected and kpis:
        cards = []
        for label, value, detail in kpis:
            detail_html = (
                f'<div style="margin-top:4px;font-size:12px;color:#53636c">{html.escape(detail)}</div>'
                if detail else ""
            )
            cards.append(
                '<td class="digest-kpi-card" style="padding:12px 14px;background:' + soft + ';border-radius:6px;vertical-align:top">'
                f'<div style="font-size:12px;color:#53636c">{html.escape(label)}</div>'
                f'<strong style="display:block;margin-top:5px;color:{ink};font-size:20px">{html.escape(value)}</strong>'
                f'{detail_html}</td>'
            )
        rendered_cards = "".join(cards)
        chunks.append(
            '<tr><td style="padding:18px 24px;border-bottom:1px solid #e5e9ec">'
            f'<h2 style="margin:0 0 12px;color:{ink};font-size:18px">Highlights</h2>'
            f'<table role="presentation" width="100%" cellspacing="8" cellpadding="0"><tr>{rendered_cards}</tr></table>'
            "</td></tr>"
        )
        text_parts.extend([
            "Highlights",
            *[f"{label}: {value}" + (f" — {detail}" if detail else "")
              for label, value, detail in kpis],
        ])

    rankings = _rankings(report)
    if "chart" in selected and rankings:
        largest = max((abs(amount) for _, _, amount in rankings), default=0.0) or 1.0
        chart_rows = []
        for label, value, amount in rankings:
            width = min(50, abs(amount) / largest * 50)
            direction = "right:50%" if amount < 0 else "left:50%"
            bar_color = "#b85b48" if amount < 0 else accent
            chart_rows.append(
                '<tr><td style="padding:6px 10px 6px 0;width:34%;color:#34434c">'
                f'{html.escape(label)}</td><td style="padding:6px 0;width:48%">'
                f'<div style="position:relative;height:12px;background:{soft};border-radius:6px">'
                '<div style="position:absolute;left:50%;top:0;bottom:0;width:1px;background:#98a6a8"></div>'
                f'<div style="position:absolute;top:0;{direction};height:12px;width:{width:.1f}%;'
                f'background:{bar_color};border-radius:6px"></div></div>'
                f'</td><td style="padding:6px 0 6px 10px;text-align:right;color:{ink};white-space:nowrap">'
                f'{html.escape(value)}</td></tr>'
            )
        chunks.append(
            '<tr><td style="padding:18px 24px;border-bottom:1px solid #e5e9ec">'
            f'<h2 style="margin:0 0 8px;color:{ink};font-size:18px">Chart · category ranking</h2>'
            '<p style="margin:0 0 8px;color:#53636c;font-size:13px">Current-period totals</p>'
            '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'
            + "".join(chart_rows)
            + "</table></td></tr>"
        )
        text_parts.extend(["Chart · category ranking", *[f"{label}: {value}" for label, value, _ in rankings]])

    sources = _source_rows(report, source_notes)
    if "sources" in selected and sources:
        source_items = []
        plain_items = []
        for label, url, note in sources:
            if url:
                source_items.append(
                    f'<li style="margin:5px 0"><a href="{html.escape(url, quote=True)}" '
                    f'style="color:{accent}">{html.escape(label)}</a>'
                    f'{" · " + html.escape(note) if note else ""}</li>'
                )
                plain_items.append(f"{label} ({url})" + (f" · {note}" if note else ""))
            else:
                source_items.append(f'<li style="margin:5px 0">{html.escape(label)}{(" · " + html.escape(note)) if note else ""}</li>')
                plain_items.append(label + (f" · {note}" if note else ""))
        chunks.append(
            '<tr><td style="padding:18px 24px;border-bottom:1px solid #e5e9ec">'
            f'<h2 style="margin:0 0 8px;color:{ink};font-size:18px">Sources</h2>'
            '<ul style="margin:0;padding-left:20px;color:#34434c">'
            + "".join(source_items)
            + "</ul></td></tr>"
        )
        text_parts.extend(["Sources", *plain_items])

    if "report_link" in selected and report_url:
        url = _safe_url(report_url)
        if url:
            chunks.append(
                '<tr><td style="padding:20px 24px;text-align:center">'
                f'<a href="{html.escape(url, quote=True)}" style="display:inline-block;padding:12px 18px;'
                f'background:{accent};color:#fff;text-decoration:none;border-radius:5px;font-weight:bold">'
                'Open full report</a></td></tr>'
            )
            text_parts.extend(["Full report", url])
    return "".join(chunks), text_parts


def render_digest(
    report: Mapping[str, Any],
    *,
    sections: Sequence[str] = DEFAULT_SECTIONS,
    theme: str = "evergreen",
    report_url: str = "",
    recipients: Sequence[str] = (),
    scheduled_at: str | None = None,
    source_notes: Sequence[str] = (),
    sender: str = "Report Workbench <reports@localhost>",
) -> dict[str, str | bytes | tuple[str, ...]]:
    """Render responsive email alternatives and an RFC 5322 ``.eml`` message."""
    if not isinstance(report, Mapping):
        raise TypeError("report must be a mapping")
    if theme not in THEMES:
        raise ValueError(f"Unknown theme: {theme}")
    selected = tuple(dict.fromkeys(section for section in sections if section in {
        "summary", "kpis", "chart", "sources", "report_link"
    }))
    theme_colors = THEMES[theme]
    title = _title(report)
    subject = _header_value(f"Report digest · {title}", "subject")
    safe_report_url = _safe_url(report_url)
    chunks, plain_parts = _section_html(report, set(selected), theme_colors, safe_report_url, source_notes)
    accent, soft, ink = theme_colors["accent"], theme_colors["soft"], theme_colors["ink"]
    email_html = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title></head>
<body style="margin:0;padding:0;background:#f1f4f5;font-family:Arial,Helvetica,sans-serif;color:{ink}">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f1f4f5;padding:20px 8px">
<tr><td align="center"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:680px;background:#fff;border:1px solid #e1e7e9;border-radius:8px;overflow:hidden">
<tr><td style="padding:22px 24px;background:{soft};border-top:5px solid {accent}">
<div style="font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:{accent}">Report Workbench</div>
<h1 style="margin:7px 0 0;font-size:24px;line-height:1.25;color:{ink}">{html.escape(title)}</h1>
</td></tr>{chunks}
<tr><td style="padding:14px 24px;background:#f8fafb;color:#66757c;font-size:12px">Prepared as an executive report digest.</td></tr>
</table></td></tr></table>
<style>@media only screen and (max-width:600px) {{ table[role="presentation"] {{ width:100% !important; }} td {{ box-sizing:border-box; }} td.digest-kpi-card {{ display:block !important;width:100% !important;margin:0 0 8px !important; }} }}</style>
</body></html>'''
    plain_text = "\n\n".join([title, *plain_parts]).strip()

    clean_recipients: list[str] = []
    for recipient in recipients:
        value = _header_value(_plain(recipient), "recipient")
        if not value:
            continue
        if any(char.isspace() for char in value) or "," in value or ";" in value:
            raise ValueError(f"Invalid recipient address: {value}")
        try:
            clean_recipients.append(str(Address(addr_spec=value)))
        except ValueError as exc:
            raise ValueError(f"Invalid recipient address: {value}") from exc

    message = EmailMessage(policy=SMTP)
    message["Subject"] = subject
    message["From"] = _header_value(sender, "sender")
    if clean_recipients:
        message["To"] = ", ".join(clean_recipients)
    if scheduled_at:
        message["X-Report-Workbench-Scheduled-At"] = _header_value(scheduled_at, "scheduled_at")
    message.set_content(plain_text)
    message.add_alternative(email_html, subtype="html")
    return {
        "subject": subject,
        "html": email_html,
        "text": plain_text,
        "eml": message.as_bytes(policy=SMTP),
        "sections": selected,
        "theme": theme,
        "scheduled_at": scheduled_at or "",
    }
