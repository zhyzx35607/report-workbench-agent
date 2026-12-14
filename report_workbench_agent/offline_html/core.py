"""Convert a rendered report document into a self-contained offline HTML file."""

from __future__ import annotations

import html
import re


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
_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "base-uri 'none'; form-action 'none'; object-src 'none'"
)
_CSP_TAG = f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">'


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
    if _CSP_META.search(document_html):
        return _CSP_META.sub(_CSP_TAG, document_html)

    opening = re.search(r"<head\b[^>]*>", document_html, re.IGNORECASE)
    if opening is None:
        opening = re.search(r"<html\b[^>]*>", document_html, re.IGNORECASE)
    if opening:
        return document_html[:opening.end()] + _CSP_TAG + document_html[opening.end():]
    return _CSP_TAG + document_html
