from __future__ import annotations

import base64
import binascii
import html
import re
from typing import Any


_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_LOGO_DATA_URL = re.compile(
    r"^data:(image/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/]+={0,2})$"
)
_MAX_LOGO_BYTES = 1024 * 1024


def _text(payload: dict[str, Any], key: str, label: str, limit: int) -> str:
    value = payload.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{label}必须是 {limit} 个字符以内的文本")
    return value.strip()


def _normalize_logo(value: str) -> str:
    if not value:
        return ""
    match = _LOGO_DATA_URL.fullmatch(value)
    if match is None:
        raise ValueError("标识图片必须是 PNG、JPEG、WebP 或 GIF 的 Base64 数据")
    media_type, encoded = match.groups()
    try:
        content = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("标识图片数据无效") from exc
    if not content or len(content) > _MAX_LOGO_BYTES:
        raise ValueError("标识图片必须小于或等于 1 MiB")

    signatures = {
        "image/png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": content.startswith(b"\xff\xd8\xff"),
        "image/webp": content.startswith(b"RIFF") and content[8:12] == b"WEBP",
        "image/gif": content.startswith((b"GIF87a", b"GIF89a")),
    }
    if not signatures[media_type]:
        raise ValueError("标识图片格式与文件内容不一致")
    canonical = base64.b64encode(content).decode("ascii")
    return f"data:{media_type};base64,{canonical}"


def normalize_brand_kit(payload: Any) -> dict[str, Any]:
    """Validate and normalize a reusable team cover and footer style."""
    if not isinstance(payload, dict):
        raise ValueError("团队样式必须是对象")
    version = payload.get("version", 1)
    if version != 1:
        raise ValueError("团队样式版本无效")

    name = _text(payload, "name", "样式名称", 100)
    if not name:
        raise ValueError("请填写样式名称")

    colors = {}
    for field, label, default in (
        ("primary_color", "主色", "#236b60"),
        ("accent_color", "强调色", "#b88a4a"),
    ):
        color = payload.get(field, default)
        if not isinstance(color, str) or not _COLOR.fullmatch(color):
            raise ValueError(f"{label}必须使用六位十六进制颜色")
        colors[field] = color.lower()

    logo_field = "logo_data_url" if "logo_data_url" in payload else "logo_data"
    logo_data_url = _text(payload, logo_field, "标识图片", 1_500_000)
    return {
        "version": 1,
        "name": name,
        "cover_title": _text(payload, "cover_title", "封面标题", 200),
        "cover_subtitle": _text(payload, "cover_subtitle", "封面副标题", 300),
        "cover_text": _text(payload, "cover_text", "封面说明", 1000),
        "logo_text": _text(payload, "logo_text", "标识文字", 100),
        "logo_data_url": _normalize_logo(logo_data_url),
        "footer_text": _text(payload, "footer_text", "页脚信息", 500),
        **colors,
    }


def validate_brand_kit(payload: Any) -> dict[str, Any]:
    """Compatibility name for callers that describe normalization as validation."""
    return normalize_brand_kit(payload)


def _line_breaks(value: str) -> str:
    return html.escape(value, quote=True).replace("\n", "<br>")


def brand_kit_markup(brand_kit: Any, report_title: str) -> dict[str, str]:
    """Return safe CSS, cover markup, and footer markup for report rendering."""
    kit = normalize_brand_kit(brand_kit)
    title = html.escape((kit["cover_title"] or report_title).strip(), quote=True)
    logo = ""
    if kit["logo_data_url"]:
        logo = (
            f'<img class="report-brand-logo-image" src="{kit["logo_data_url"]}" '
            f'alt="{html.escape(kit["logo_text"] or kit["name"], quote=True)}">'
        )
    elif kit["logo_text"]:
        logo = f'<span class="report-brand-logo-text">{html.escape(kit["logo_text"], quote=True)}</span>'

    identity = html.escape(kit["name"], quote=True)
    subtitle = (
        f'<p class="report-brand-subtitle">{_line_breaks(kit["cover_subtitle"])}</p>'
        if kit["cover_subtitle"] else ""
    )
    cover_text = (
        f'<p class="report-brand-cover-text">{_line_breaks(kit["cover_text"])}</p>'
        if kit["cover_text"] else ""
    )
    cover = (
        '<header class="report-brand-cover">'
        f'<div class="report-brand-identity">{logo}<span>{identity}</span></div>'
        f'<h1>{title}</h1>{subtitle}{cover_text}'
        '</header>'
    )
    footer = (
        f'<footer class="report-brand-footer">{_line_breaks(kit["footer_text"])}</footer>'
        if kit["footer_text"] else ""
    )
    css = f"""
:root{{--report-brand-primary:{kit['primary_color']};--report-brand-accent:{kit['accent_color']}}}
.report-brand-cover{{min-height:70vh;box-sizing:border-box;display:flex;flex-direction:column;justify-content:center;align-items:flex-start;padding:56px 8%;margin:0 0 36px;border-top:8px solid var(--report-brand-primary);border-bottom:1px solid #dce5df;color:#172a35;break-after:page;page-break-after:always}}
.report-brand-identity{{display:flex;align-items:center;gap:12px;color:var(--report-brand-primary);font-size:13px;font-weight:650;letter-spacing:.08em;text-transform:uppercase}}
.report-brand-logo-image{{display:block;max-width:150px;max-height:64px;object-fit:contain}}
.report-brand-logo-text{{display:inline-flex;min-width:42px;min-height:42px;align-items:center;justify-content:center;padding:0 10px;border-radius:8px;background:var(--report-brand-primary);color:#fff;font-size:15px;letter-spacing:0}}
.report-brand-cover h1{{max-width:760px;margin:46px 0 12px;font-size:clamp(2.2rem,6vw,4rem);line-height:1.12;font-weight:650;letter-spacing:-.035em}}
.report-brand-subtitle{{max-width:680px;margin:0;color:#50616a;font-size:1.2rem;line-height:1.6}}
.report-brand-cover-text{{max-width:650px;margin:30px 0 0;padding-left:16px;border-left:3px solid var(--report-brand-accent);color:#53636a;line-height:1.75;white-space:normal}}
.report-brand-footer{{margin:48px 0 0;padding:12px 0;border-top:1px solid #dce5df;color:#66756e;font-size:.82rem;line-height:1.5;text-align:center}}
@page{{margin:12mm 18mm 22mm}}
@media print{{.report-brand-cover{{min-height:calc(100vh - 34mm);margin:0;padding:10vh 8%;break-after:page;page-break-after:always}}.report-brand-footer{{position:fixed;left:18mm;right:18mm;bottom:5mm;margin:0;padding:3mm 0 0;box-sizing:border-box;background:#fff;break-inside:avoid;page-break-inside:avoid}}}}
""".strip()
    return {"css": css, "cover_html": cover, "footer_html": footer}


def preview_brand_kit_html(brand_kit: Any) -> str:
    """Render a standalone preview using the same cover and footer as reports."""
    kit = normalize_brand_kit(brand_kit)
    markup = brand_kit_markup(kit, kit["cover_title"] or "报告标题")
    name = html.escape(kit["name"], quote=True)
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<title>{name} · 团队样式预览</title>
<style>body{{font-family:system-ui,-apple-system,sans-serif;max-width:960px;margin:0 auto;padding:32px 24px;color:#172a35;line-height:1.75}}{markup['css']}.preview-body{{max-width:760px;margin:0 auto;padding:0 8%}}@media print{{body{{max-width:none;padding:0}}}}</style>
<body>{markup['cover_html']}<article class="preview-body"><h2>报告内容</h2><p>团队封面样式会显示在报告首页，页脚信息会保留在报告末尾。报告正文仍可逐项编辑。</p></article>{markup['footer_html']}</body></html>"""
