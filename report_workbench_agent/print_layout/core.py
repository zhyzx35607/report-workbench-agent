from __future__ import annotations

import html
import re
from collections.abc import Mapping


PRINT_LAYOUT_FIELDS = {
    "cover_title": 200,
    "author": 120,
    "header": 160,
    "footer": 160,
}


def normalize_print_layout(payload: object = None) -> dict[str, str | bool]:
    """Return the small, stable set of values used by the print layout UI."""
    source = payload if isinstance(payload, Mapping) else {}
    settings: dict[str, str | bool] = {
        name: (source.get(name, "").strip()[:limit]
               if isinstance(source.get(name, ""), str) else "")
        for name, limit in PRINT_LAYOUT_FIELDS.items()
    }
    settings["page_break_before_h1"] = source.get("page_break_before_h1") is True
    return settings


def apply_print_layout(document_html: str, report_title: str, settings: object = None) -> str:
    """Add user-supplied print furniture to a rendered report HTML document."""
    layout = normalize_print_layout(settings)
    cover_title = str(layout["cover_title"] or report_title).strip()
    author = str(layout["author"])
    header = str(layout["header"])
    footer = str(layout["footer"])
    has_cover = bool(layout["cover_title"] or author)
    cover = ""
    if has_cover:
        author_html = f'<p class="print-layout-author">{html.escape(author)}</p>' if author else ""
        cover = (
            '<section class="print-layout-cover" aria-label="报告封面">'
            f'<h1>{html.escape(cover_title)}</h1>{author_html}</section>'
        )

    header_html = (
        f'<div class="print-layout-header">{html.escape(header)}</div>' if header else ""
    )
    footer_html = (
        f'<div class="print-layout-footer">{html.escape(footer)}</div>' if footer else ""
    )
    brand_cover = re.search(
        r"(?is)<header\b(?=[^>]*\bclass=[\"'][^\"']*\breport-brand-cover\b[^\"']*[\"'])[^>]*>.*?</header\s*>",
        document_html,
    )
    if has_cover and brand_cover:
        existing_cover = brand_cover.group()
        if layout["cover_title"]:
            existing_cover = re.sub(
                r"(?is)<h1\b[^>]*>.*?</h1\s*>",
                f"<h1>{html.escape(str(layout['cover_title']))}</h1>",
                existing_cover,
                count=1,
            )
        author_match = re.search(
            r"(?is)<p\b(?=[^>]*\bclass=[\"'][^\"']*\bprint-layout-author\b[^\"']*[\"'])[^>]*>.*?</p\s*>",
            existing_cover,
        )
        if author:
            if author_match:
                existing_cover = (
                    existing_cover[:author_match.start()] + author_html
                    + existing_cover[author_match.end():]
                )
            else:
                title_end = re.search(r"(?is)</h1\s*>", existing_cover)
                position = title_end.end() if title_end else existing_cover.find(">") + 1
                existing_cover = existing_cover[:position] + author_html + existing_cover[position:]
        elif author_match:
            existing_cover = (
                existing_cover[:author_match.start()] + existing_cover[author_match.end():]
            )
        document_html = (
            document_html[:brand_cover.start()] + existing_cover + document_html[brand_cover.end():]
        )
        cover = ""

    brand_footer = re.search(
        r"(?is)<footer\b(?=[^>]*\bclass=[\"'][^\"']*\breport-brand-footer\b[^\"']*[\"'])[^>]*>.*?</footer\s*>",
        document_html,
    )
    if footer and brand_footer:
        existing_footer = re.sub(
            r"(?is)(<footer\b[^>]*>).*?(</footer\s*>)",
            lambda match: match.group(1) + html.escape(footer).replace("\n", "<br>") + match.group(2),
            brand_footer.group(),
            count=1,
        )
        document_html = (
            document_html[:brand_footer.start()] + existing_footer + document_html[brand_footer.end():]
        )
        footer_html = ""
    if not (has_cover or header or footer or layout["page_break_before_h1"]):
        return document_html

    page_break_css = (
        "article > h2,article > h1:nth-of-type(n+2){break-before:page;page-break-before:always;}"
        if layout["page_break_before_h1"] else ""
    )
    css = f"""<style>
.print-layout-header,.print-layout-footer{{padding:8px 0;color:#52646b;font-size:12px}}
.print-layout-header{{border-bottom:1px solid #d4dfdf;margin-bottom:24px;text-align:right}}
.print-layout-footer{{border-top:1px solid #d4dfdf;margin-top:32px;text-align:center}}
.print-layout-cover{{box-sizing:border-box;min-height:65vh;margin:0 0 48px;padding:18vh 8% 8vh;border-bottom:1px solid #d4dfdf;display:flex;flex-direction:column;justify-content:center}}
.print-layout-cover h1{{font-size:2.5rem;line-height:1.25;margin:0 0 1.5rem}}
.print-layout-author{{font-size:1.1rem;color:#52646b}}
@media print{{
 @page{{margin:22mm 20mm 20mm}}
 body{{margin:0!important;padding:0!important;max-width:none!important}}
 .print-layout-header,.print-layout-footer{{position:fixed;left:0;right:0;display:block;margin:0;padding:0;font-size:9pt;color:#52646b}}
 .print-layout-header{{top:-14mm;border:0;text-align:right}}
 .print-layout-footer{{bottom:-13mm;border:0;text-align:center}}
 .print-layout-cover{{min-height:220mm;margin:0;padding:45mm 8% 25mm;border:0;break-after:page;page-break-after:always}}
 .print-layout-cover h1{{font-size:30pt}}
 {page_break_css}
}}
</style>"""
    document_html = re.sub(r"(?i)</head\s*>", css + "</head>", document_html, count=1)
    if "</head>" not in document_html.lower():
        document_html = re.sub(r"(?i)<body\b", css + "<body", document_html, count=1)
    opening_body = re.search(r"(?i)<body\b[^>]*>", document_html)
    if opening_body is None:
        return document_html
    document_html = document_html[:opening_body.end()] + header_html + cover + document_html[opening_body.end():]
    if footer_html:
        closing_body = re.search(r"(?i)</body\s*>", document_html)
        if closing_body is not None:
            document_html = document_html[:closing_body.start()] + footer_html + document_html[closing_body.start():]
        else:
            document_html += footer_html
    return document_html
