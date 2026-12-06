from __future__ import annotations

import json
from collections.abc import Sequence
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from report_workbench_agent.cli_i18n import ChineseArgumentParser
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
        raise ValueError("生成的 .eml 必须包含多部分替代正文")
    plain_parts = [part for part in message.walk() if part.get_content_type() == "text/plain"]
    html_parts = [part for part in message.walk() if part.get_content_type() == "text/html"]
    if not plain_parts or not html_parts:
        raise ValueError("生成的 .eml 必须同时包含纯文本和 HTML 正文")

    plain_text = plain_parts[0].get_content()
    html_text = html_parts[0].get_content()
    if not plain_text.strip() or not html_text.strip():
        raise ValueError("生成的 .eml 正文不能为空")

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
        raise ValueError(f"生成的 HTML 缺少来源或报告链接：{', '.join(missing_links)}")
    missing_plain_links = [link for link in expected_links if link not in plain_text]
    if missing_plain_links:
        raise ValueError(f"生成的纯文本正文缺少来源或报告链接：{', '.join(missing_plain_links)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="生成并检查高管邮件摘要 .eml 文件。")
    parser.add_argument("--report", type=Path, default=FIXTURE, help="输入报告 JSON，默认使用项目自带样例")
    parser.add_argument("--output", type=Path, default=Path("email-digest.eml"), help="生成的 .eml 文件路径")
    parser.add_argument("--theme", choices=sorted(THEMES), default="evergreen", help="品牌主题")
    parser.add_argument("--section", action="append", choices=DEFAULT_SECTIONS,
                        help="选择要包含的内容区块，可重复传入以选择多个区块")
    parser.add_argument("--recipient", action="append", default=[], help="收件人邮箱，可重复传入")
    parser.add_argument("--scheduled-at", help="可选发送时间元数据，使用 ISO 8601 格式")
    args = parser.parse_args()

    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise TypeError("报告 JSON 须为对象")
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
            raise TypeError("渲染器未返回有效的 .eml 邮件")
        _inspect_message(message_bytes, report, sections)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(message_bytes)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))

    print(f"已验证邮件摘要：{args.output}")
    print("已检查 HTML/纯文本正文及来源、报告链接。")


if __name__ == "__main__":
    main()
