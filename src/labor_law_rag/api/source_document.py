"""Bản đọc HTML từ artifact nguồn đã kiểm chứng, loại bỏ nội dung thực thi."""

from __future__ import annotations

import hashlib
import json
from html import escape
from pathlib import Path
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
