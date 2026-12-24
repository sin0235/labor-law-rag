"""Bản đọc HTML từ artifact nguồn đã kiểm chứng, loại bỏ nội dung thực thi."""

from __future__ import annotations

import hashlib
import json
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import quote

from bs4 import BeautifulSoup, Comment


def read_source(root: Path, record: dict) -> str:
    """Đọc đúng artifact đã ràng buộc với identity; không truy cập URL bên ngoài."""
    raw_root = (root / "data/raw").resolve()
    path = (root / record["storage_path"]).resolve()
    if not path.is_relative_to(raw_root):
        raise ValueError("Nguồn nằm ngoài vùng lưu trữ cho phép")
    payload = path.read_bytes()
    if (
        len(payload) != record["raw_artifact_byte_size"]
        or hashlib.sha256(payload).hexdigest() != record["raw_artifact_sha256"]
    ):
        raise ValueError("Nội dung nguồn không khớp bản đã kiểm chứng")
    data = json.loads(payload)["data"]
    if str(data["id"]) != str(record["external_id"]):
        raise ValueError("Định danh nguồn không khớp văn bản")
    content = data["documentContent"]["content"]
    if (
        not isinstance(content, str)
        or hashlib.sha256(content.encode()).hexdigest() != record["raw_content_sha256"]
    ):
        raise ValueError("Toàn văn nguồn không khớp bản đã kiểm chứng")
    return sanitize_source(content)


def sanitize_source(content: str) -> str:
    """Giữ đoạn, tiêu đề, bảng và định dạng chữ; không giữ script, URL hoặc CSS nguồn."""
    soup = BeautifulSoup(content, "html.parser")
    for node in soup.find_all(
        ["script", "style", "head", "iframe", "object", "embed", "svg", "math", "template", "form"]
    ):
        node.decompose()
    for node in soup.find_all(string=lambda value: isinstance(value, Comment)):
        node.extract()
    allowed = {
        "p",
        "div",
        "span",
        "br",
        "b",
        "strong",
        "i",
        "em",
        "u",
        "sup",
        "sub",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "th",
        "td",
        "ul",
        "ol",
        "li",
        "blockquote",
        "hr",
    }
    for node in list(soup.find_all(True)):
        if node.name not in allowed:
            node.unwrap()
            continue
        align = str(node.get("align", "")).lower()
        for rule in str(node.get("style", "")).split(";"):
            key, _, value = rule.partition(":")
            if key.strip().lower() == "text-align":
                align = value.strip().lower()
        attrs = {}
        if align in {"left", "right", "center", "justify"}:
            attrs["class"] = f"source-align-{align}"
        if node.name in {"td", "th"}:
            for key in ("colspan", "rowspan"):
                value = str(node.get(key, ""))
                if value.isdigit() and 1 <= int(value) <= 100:
                    attrs[key] = value
        node.attrs = attrs
    return str(soup)


def sanitize_vbpl_raw_html(content: str) -> str:
    """Làm sạch HTML gốc từ VBPL nhưng bảo toàn đúng định dạng bản giấy & biểu mẫu.

    Phân biệt rõ bảng bố cục không viền (`vbpl-layout-table`: Quốc hiệu, Chữ ký, Nơi nhận)
    với bảng dữ liệu/biểu mẫu có viền (`vbpl-data-table`), giữ `colspan`, `rowspan`, `width`,
    `text-align`, `vertical-align`, `text-indent` và loại bỏ hoàn toàn script/event/URL nguy hiểm.
    """
    import re

    soup = BeautifulSoup(content, "html.parser")
    for node in soup.find_all(
        ["script", "style", "head", "iframe", "object", "embed", "svg", "math", "template", "form"]
    ):
        node.decompose()
    for node in soup.find_all(string=lambda value: isinstance(value, Comment)):
        node.extract()

    allowed_tags = {
        "p",
        "div",
        "span",
        "br",
        "b",
        "strong",
        "i",
        "em",
        "u",
        "sup",
        "sub",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "table",
        "colgroup",
        "col",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "th",
        "td",
        "ul",
        "ol",
        "li",
        "blockquote",
        "hr",
    }

    safe_css_val_re = re.compile(r"^[#a-z0-9\s.,%()\-+/]+$", re.IGNORECASE)
    allowed_style_props = {
        "text-align",
        "vertical-align",
        "text-indent",
        "margin-left",
        "padding-left",
        "font-weight",
        "font-style",
        "text-decoration",
        "width",
    }

    def _parse_style(raw_style: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for part in (raw_style or "").split(";"):
            key, sep, val = part.partition(":")
            if not sep:
                continue
            k = key.strip().lower()
            v = val.strip()
            if k and v and "url(" not in v.lower() and "expression" not in v.lower():
                out[k] = v
        return out

    def _is_layout_table(tbl) -> bool:
        border_attr = str(tbl.get("border") or "").strip()
        style_map = _parse_style(str(tbl.get("style") or ""))
        table_border_css = style_map.get("border", "").lower()
        # 1. Rõ ràng là không viền từ HTML gốc
        if border_attr == "0":
            # Kiểm tra xem các ô td có kẻ viền riêng không (nhiều biểu mẫu Word dùng border="0" trên table nhưng kẻ border trên từng td)
            cells = tbl.find_all(["td", "th"], limit=12)
            has_cell_border = any(
                any(
                    k.startswith("border")
                    and "none" not in v.lower()
                    and not v.lower().startswith("0")
                    for k, v in _parse_style(str(c.get("style") or "")).items()
                )
                for c in cells
            )
            return not has_cell_border
        if "none" in table_border_css:
            cells = tbl.find_all(["td", "th"], limit=12)
            has_cell_border = any(
                any(
                    k.startswith("border")
                    and "none" not in v.lower()
                    and not v.lower().startswith("0")
                    for k, v in _parse_style(str(c.get("style") or "")).items()
                )
                for c in cells
            )
            if not has_cell_border:
                return True
        if border_attr == "" and not table_border_css:
            cells = tbl.find_all(["td", "th"], limit=12)
            has_cell_border = any(
                any(
                    k.startswith("border")
                    and "none" not in v.lower()
                    and not v.lower().startswith("0")
                    for k, v in _parse_style(str(c.get("style") or "")).items()
                )
                for c in cells
            )
            if not has_cell_border:
                return True
        return False

    # Đánh dấu loại bảng trước khi dọn attributes
    table_classes: dict[int, str] = {}
    for tbl in soup.find_all("table"):
        table_classes[id(tbl)] = "vbpl-layout-table" if _is_layout_table(tbl) else "vbpl-data-table"

    for node in list(soup.find_all(True)):
        if node.name not in allowed_tags:
            node.unwrap()
            continue
        style_map = _parse_style(str(node.get("style") or ""))
        align = str(node.get("align") or style_map.get("text-align") or "").strip().lower()
        valign = str(node.get("valign") or style_map.get("vertical-align") or "").strip().lower()

        classes: list[str] = []
        if node.name == "table":
            classes.append(table_classes.get(id(node), "vbpl-data-table"))
        if align in {"left", "right", "center", "justify"}:
            classes.append(f"source-align-{align}")

        kept_styles: list[str] = []
        for prop in allowed_style_props:
            val = style_map.get(prop)
            if not val:
                continue
            if prop == "width" and node.name not in {"td", "th", "col"}:
                continue
            if prop == "text-align" and align in {"left", "right", "center", "justify"}:
                continue
            if safe_css_val_re.match(val) and len(val) <= 48:
                kept_styles.append(f"{prop}: {val}")
        if valign in {"top", "middle", "bottom"} and "vertical-align" not in style_map:
            kept_styles.append(f"vertical-align: {valign}")

        # Với bảng dữ liệu, giữ lại đường viền riêng nếu ô có chỉ định border: none
        if node.name in {"td", "th"}:
            width_attr = str(node.get("width") or "").strip()
            if (
                width_attr
                and "width" not in style_map
                and re.fullmatch(r"\d+(?:\.\d+)?%", width_attr)
            ):
                kept_styles.append(f"width: {width_attr}")

        attrs: dict[str, Any] = {}
        if classes:
            attrs["class"] = " ".join(classes)
        if kept_styles:
            attrs["style"] = "; ".join(kept_styles)
        if node.name in {"td", "th"}:
            for key in ("colspan", "rowspan"):
                val = str(node.get(key) or "").strip()
                if val.isdigit() and 1 <= int(val) <= 100:
                    attrs[key] = val
        node.attrs = attrs

    # Bọc các bảng dữ liệu biểu mẫu trong khung cuộn ngang an toàn để không tràn vỡ giấy
    for tbl in list(soup.find_all("table")):
        if "vbpl-data-table" in (tbl.get("class") or []):
            wrap = soup.new_tag("div", attrs={"class": "vbpl-table-scroll"})
            tbl.wrap(wrap)

    return str(soup)


def source_page(document: dict, content: str) -> str:
    """Bao toàn văn đã làm sạch trong trang đọc cùng nhận diện sản phẩm."""
    title = escape(document["title"])
    url = "/documents/" + quote(document["document_id"], safe="")
    uncertain = document.get("identity_status") != "UNIQUE_NUMBER" or any(
        any(
            marker in str(alias.get(key) or "")
            for marker in ("CONFLICT", "UNKNOWN", "UNRESOLVED")
            for key in ("identity_status", "content_identity_status")
        )
        for alias in document.get("aliases", [])
    )
    notice = (
        '<p class="document-note" role="note">Thông tin nhận diện hoặc nội dung giữa các nguồn '
        "chưa được xác minh thống nhất. Bản đọc dưới đây giữ nội dung của nguồn đã lưu; "
        "cần đối chiếu thông tin văn bản trước khi sử dụng.</p>"
        if uncertain
        else ""
    )
    return f'''<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} — Lexi</title>
<link rel="stylesheet" href="/static/css/fonts.css"><link rel="stylesheet" href="/static/css/document.css">
</head><body><header class="doc-topbar"><a class="wordmark" href="/">Lexi · Thư viện văn bản</a>
<a class="back-link" href="{url}">Điều khoản, phiên bản và mối liên hệ</a></header>
<main class="source-shell"><nav class="breadcrumbs"><a href="/">Tra cứu</a><span>/</span><a href="{url}">{escape(document["document_number"])}</a><span>/ Bản nguồn</span></nav>
<h1>{title}</h1><p class="document-note">Bản đọc từ nội dung VBPL đã lưu. Tình trạng văn bản theo nguồn: {escape(str(document.get("source_status") or "Chưa có thông tin"))}. Định dạng hiển thị đã được chuẩn hóa; nội dung chữ được giữ theo bản nguồn.</p>
{notice}<article class="source-document">{content}</article></main></body></html>'''
