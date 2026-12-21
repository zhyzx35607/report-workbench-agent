"""Convert a rendered report document into a self-contained offline HTML file."""

from __future__ import annotations

import base64
import hashlib
import html
import re

from ._search import SEARCH_CSS, SEARCH_SCRIPT, SEARCH_TOOLBAR


_IMAGE_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_IMAGE_SOURCE = re.compile(
    r"\ssrc\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.IGNORECASE
)
_IMAGE_ALT = re.compile(
    r"\salt\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", re.IGNORECASE
)
_DATA_IMAGE = re.compile(
    r"^data:image/(?:png|jpeg|gif|webp|bmp);base64,[A-Za-z0-9+/]*={0,2}$",
    re.IGNORECASE,
)
_CSP_META = re.compile(
    r"<meta\b(?=[^>]*\bhttp-equiv\s*=\s*([\"'])content-security-policy\1)[^>]*>",
    re.IGNORECASE,
)
_SCRIPT_HASH = base64.b64encode(hashlib.sha256(SEARCH_SCRIPT.encode("utf-8")).digest()).decode("ascii")
_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    f"script-src 'sha256-{_SCRIPT_HASH}'; script-src-attr 'none'; "
    "base-uri 'none'; form-action 'none'; object-src 'none'"
)
_CSP_TAG = f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">'
_SEARCH_SCRIPT_TAG = f'<script id="report-search-script">{SEARCH_SCRIPT}</script>'
_OFFLINE_CSS = """
body{font-family:"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",system-ui,sans-serif;overflow-wrap:anywhere}
img,svg{max-width:100%;height:auto}
@media print{
 @page{size:A4;margin:20mm 16mm}
 html,body{background:#fff;color:#000}
 body{max-width:none!important;margin:0!important;padding:0!important;font-size:11pt;line-height:1.6}
 .report-toc{display:none!important}
 .print-layout-header,.print-layout-footer,.report-brand-footer{position:static;inset:auto}
 article{overflow:visible}
 h1,h2,h3,h4,h5,h6{break-after:avoid;page-break-after:avoid}
 p,li{orphans:3;widows:3}
 table{display:table;table-layout:fixed;width:100%;overflow:visible;font-size:9pt}
 thead{display:table-header-group}
 tr,figure,.data-chart,.report-chart-block{break-inside:avoid;page-break-inside:avoid}
 td,th,pre,code{overflow-wrap:anywhere}
 pre{white-space:pre-wrap}
}
""" + SEARCH_CSS


def _attribute_value(match: re.Match[str]) -> str:
    return next((value for value in match.groups() if value is not None), "")


def _offline_image(match: re.Match[str]) -> str:
    tag = match.group()
    source_match = _IMAGE_SOURCE.search(tag)
    if source_match is None:
        source = ""
    else:
        source = html.unescape(_attribute_value(source_match))
    if _DATA_IMAGE.fullmatch(source):
        return tag

    alt_match = _IMAGE_ALT.search(tag)
    alt = html.unescape(_attribute_value(alt_match)) if alt_match else ""
    description = "图片未内嵌到离线文件"
    if alt:
        description += f"（{html.escape(alt)}）"
    if source and not source.lower().startswith("data:"):
        description += f"。原图 {html.escape(source)}"
    return f'<span class="offline-image-placeholder">{description}</span>'


def export_offline_html(document_html: str) -> str:
    """Convert safe report-renderer output, retaining embedded assets and links."""
    if not isinstance(document_html, str):
        raise TypeError("document_html must be a string")

    document_html = _IMAGE_TAG.sub(_offline_image, document_html)
    metadata = ""
    if _OFFLINE_CSS not in document_html:
        styles = list(re.finditer(r"</style\s*>", document_html, re.IGNORECASE))
        if styles:
            position = styles[-1].start()
            document_html = document_html[:position] + _OFFLINE_CSS + document_html[position:]
        else:
            metadata = f"<style>{_OFFLINE_CSS}</style>"
    if _CSP_META.search(document_html):
        document_html = _CSP_META.sub(_CSP_TAG, document_html)
    else:
        metadata = _CSP_TAG + metadata
    if metadata:
        opening = re.search(r"<head\b[^>]*>", document_html, re.IGNORECASE)
        if opening is None:
            opening = re.search(r"<html\b[^>]*>", document_html, re.IGNORECASE)
        if opening:
            document_html = document_html[:opening.end()] + metadata + document_html[opening.end():]
        else:
            document_html = metadata + document_html

    if SEARCH_TOOLBAR not in document_html:
        opening = re.search(r"<body\b[^>]*>", document_html, re.IGNORECASE)
        if opening is None:
            opening = re.search(r"</head\s*>", document_html, re.IGNORECASE)
        if opening is None:
            styles = list(re.finditer(r"</style\s*>", document_html, re.IGNORECASE))
            opening = styles[-1] if styles else None
        position = opening.end() if opening else 0
        document_html = document_html[:position] + SEARCH_TOOLBAR + document_html[position:]

    if _SEARCH_SCRIPT_TAG not in document_html:
        closing = re.search(r"</body\s*>", document_html, re.IGNORECASE)
        if closing is None:
            closing = re.search(r"</html\s*>", document_html, re.IGNORECASE)
        position = closing.start() if closing else len(document_html)
        document_html = document_html[:position] + _SEARCH_SCRIPT_TAG + document_html[position:]
    return document_html
