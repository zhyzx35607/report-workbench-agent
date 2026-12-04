from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .core import DEFAULT_SECTIONS, THEMES, _safe_url, render_digest

FIXTURE = Path(__file__).resolve().parents[2] / "examples" / "email-digest-report.json"


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.links.update(value for name, value in attrs if name == "href" and value)


def _inspect_message(message_bytes: bytes, report: dict[str, Any], sections: Sequence[str]) -> None:
    message = BytesParser(policy=policy.default).parsebytes(message_bytes)
    if not message.is_multipart() or message.get_content_subtype() != "alternative":
        raise ValueError("Generated .eml must be a multipart/alternative message")
    plain_parts = [part for part in message.walk() if part.get_content_type() == "text/plain"]
    html_parts = [part for part in message.walk() if part.get_content_type() == "text/html"]
    if not plain_parts or not html_parts:
        raise ValueError("Generated .eml must contain plain-text and HTML alternatives")

    plain_text = plain_parts[0].get_content()
    html_text = html_parts[0].get_content()
    if not plain_text.strip() or not html_text.strip():
        raise ValueError("Generated .eml contains an empty alternative")

    parser = _LinkParser()
    parser.feed(html_text)
    expected_links: list[str] = []
    if "sources" in sections:
        expected_links = [
            link
            for source in report.get("sources", [])
            if isinstance(source, dict)
            for link in [_safe_url(source.get("url") or source.get("href") or source.get("link"))]
            if link
        ]
    report_url = report.get("report_url")
    if report_url and "report_link" in sections:
        safe_report_url = _safe_url(report_url)
        if safe_report_url:
            expected_links.append(safe_report_url)
    missing_links = [link for link in expected_links if link not in parser.links]
    if missing_links:
        raise ValueError(f"Generated HTML is missing source or report link(s): {', '.join(missing_links)}")
    missing_plain_links = [link for link in expected_links if link not in plain_text]
    if missing_plain_links:
        raise ValueError(f"Generated plain text is missing source or report link(s): {', '.join(missing_plain_links)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render and inspect an executive email digest .eml file.")
    parser.add_argument("--report", type=Path, default=FIXTURE, help="JSON report to digest (defaults to the included fixture)")
    parser.add_argument("--output", type=Path, default=Path("email-digest.eml"), help="Generated .eml output path")
    parser.add_argument("--theme", choices=sorted(THEMES), default="evergreen", help="Brand theme")
    parser.add_argument("--section", action="append", choices=DEFAULT_SECTIONS,
                        help="Include a section; repeat to select multiple sections")
    parser.add_argument("--recipient", action="append", default=[], help="Recipient email address; may be repeated")
    parser.add_argument("--scheduled-at", help="Optional scheduled-send metadata in ISO 8601 format")
    args = parser.parse_args()

    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise TypeError("Report JSON must contain an object")
        sections = args.section or DEFAULT_SECTIONS
        result = render_digest(
            report,
            sections=sections,
            theme=args.theme,
            report_url=report.get("report_url", ""),
            recipients=args.recipient,
            scheduled_at=args.scheduled_at,
        )
        message_bytes = result["eml"]
        if isinstance(message_bytes, str):
            message_bytes = message_bytes.encode("utf-8")
        if not isinstance(message_bytes, bytes):
            raise TypeError("Renderer did not return an .eml message")
        _inspect_message(message_bytes, report, sections)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(message_bytes)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))

    print(f"Verified email digest: {args.output}")
    print("Checked multipart HTML/plain-text alternatives and source/report links.")


if __name__ == "__main__":
    main()
