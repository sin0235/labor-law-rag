"""Đọc quy định DOCX kèm theo văn bản gốc, không nhập Điều vào văn bản mẹ."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile

from labor_law_rag.indexing.metadata import normalize_reference_key

from .cohort_sources import checked_bytes, digest
from .source_pdf import _identity, _read

DOCX_SOURCE_FORMAT = "PRIMARY_DOCX_ATTACHMENT"
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def load_docx_source(spec, project_root):
    """Khóa identity văn bản mẹ, tiêu đề và vị trí paragraph từ XML gốc."""
    if (
        spec.get("source_format") != DOCX_SOURCE_FORMAT
        or spec.get("locator") != "word/document.xml"
        or spec.get("document_structure") != "ATTACHED_REGULATION"
    ):
        raise ValueError("DOCX phải khai báo đúng quy định đính kèm và locator XML")
    _read(spec, project_root)
    raw, descriptor = checked_bytes(spec, project_root)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = [i for i in archive.infolist() if i.filename == "word/document.xml"]
        if len(entries) != 1 or entries[0].file_size > 20_000_000 or entries[0].flag_bits & 1:
            raise ValueError("DOCX có XML trùng, mã hóa hoặc vượt giới hạn")
        xml = archive.read(entries[0])
    if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
        raise ValueError("DOCX không nhận DTD hoặc entity")
    root = ET.fromstring(xml)
    body = root.find(_W + "body")
    if root.tag != _W + "document" or len(root.findall(_W + "body")) != 1 or body is None:
        raise ValueError("DOCX thiếu body duy nhất")
    if any(
        root.find(".//" + _W + tag) is not None
        for tag in ("del", "ins", "fldChar", "instrText", "altChunk", "txbxContent")
    ):
        raise ValueError("DOCX có sửa đổi chưa nhận, field hoặc nội dung ngoài XML tĩnh")
    values = []
    for paragraph in body.iter(_W + "p"):
        pieces = []
        for node in paragraph.iter():
            if node.tag == _W + "t":
                pieces.append(node.text or "")
            elif node.tag == _W + "tab":
                pieces.append("\t")
            elif node.tag == _W + "br":
                pieces.append("\n")
        values.append("".join(pieces))
    bounds = spec.get("main_body_paragraphs", {})
    if (
        set(bounds) != {"start", "end"}
        or type(bounds["start"]) is not int
        or type(bounds["end"]) is not int
        or bounds["start"] != 0
        or not 0 <= bounds["end"] < len(values)
    ):
        raise ValueError("DOCX thiếu phạm vi paragraph đã khóa")
    title, identity = spec.get("title_anchor", {}), spec.get("identity_anchor", {})
    for anchor in (title, identity):
        index = anchor.get("paragraph")
        if (
            type(index) is not int
            or not 0 <= index <= bounds["end"]
            or values[index] != anchor.get("quote")
        ):
            raise ValueError("Anchor DOCX khác paragraph gốc")
    if title["quote"].strip().upper() != "QUY ĐỊNH":
        raise ValueError("DOCX thiếu tiêu đề quy định kèm theo")
    number = spec.get("document_number")
    match = re.search(r"\(Kèm theo Quyết định số\s+(\d+/[^\s,)]+)", identity["quote"])
    if not isinstance(number, str) or not match or _identity(number) != _identity(match[1]):
        raise ValueError("DOCX không chứng minh được identity văn bản mẹ")
    selected = values[: bounds["end"] + 1]
    text, offsets, position = "\n".join(selected), [], 0
    for value in selected:
        offsets.append(position)
        position += len(value) + 1
    headings = [
        (match[1].casefold(), offsets[index])
        for index, value in enumerate(selected)
        if (match := re.match(r"\s*Điều\s+(\d+[a-zđ]?)\.\s+", value, re.IGNORECASE))
    ]
    if (
        not headings
        or len({h[0] for h in headings}) != len(headings)
        or not title["paragraph"] < identity["paragraph"]
        or offsets[identity["paragraph"]] >= headings[0][1]
    ):
        raise ValueError("DOCX không xác lập được ranh giới quy định kèm theo")
    return {
        "text": text,
        "source": descriptor,
        "number": normalize_reference_key(number).upper(),
        # Điều của quy định kèm theo không nhận article_key của quyết định mẹ.
        "headings": [],
        "attachment_headings": headings,
        "header_end": headings[0][1],
        "body_end": len(text),
        "source_content_sha256": digest(text.encode()),
        "paragraphs": [
            (offsets[i], offsets[i] + len(value))
            for i, value in enumerate(selected)
            if value.strip() and offsets[i] >= headings[0][1]
        ],
    }


def check_docx_span(source, start, end):
    """Chỉ nhận text trong thân quy định; identity/header không phải căn cứ nội dung."""
    if not source["header_end"] <= start < end <= source["body_end"]:
        raise ValueError("Span DOCX nằm ngoài thân quy định kèm theo")
