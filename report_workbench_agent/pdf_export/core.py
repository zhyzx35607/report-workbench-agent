"""Render prepared report HTML as a PDF document."""

from weasyprint import HTML
from weasyprint.urls import URLFetchingError, default_url_fetcher


def _safe_url_fetcher(url: str) -> dict:
    if url.startswith("data:"):
        return default_url_fetcher(url)
    raise URLFetchingError("PDF export only loads embedded report resources")


def export_pdf(document_html: str) -> bytes:
    """Render report HTML without fetching external or local resources."""
    return HTML(string=document_html, url_fetcher=_safe_url_fetcher).write_pdf()
