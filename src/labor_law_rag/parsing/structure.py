"""Trích ứng viên cấu trúc bảo thủ từ toàn văn HTML VBPL đã xác minh."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from html import escape
from html.parser import HTMLParser
from itertools import pairwise
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.source_text import (
    SourceTextError,
    extract_pdf_lines,
    pdf_locator,
)
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _text, _verified_artifacts, _write_line


class StructureParsingError(ValueError):
    """Ứng viên đã giải quyết hoặc toàn văn nguồn không thể xác minh."""


_CLASS_TYPES = {
    "prov-part": "PART",
    "prov-chapter": "CHAPTER",
    "prov-section": "SECTION",
    "prov-subsection": "SUBSECTION",
    "prov-article": "ARTICLE",
    "prov-clause": "CLAUSE",
    "prov-point": "POINT",
    "prov-item": "POINT",
    "prov-appendix": "APPENDIX",
}
_RANKS = {
    "APPENDIX": 0,
    "FORM": 1,
    "FORM_PART": 2,
    "PART": 1,
    "CHAPTER": 2,
    "SECTION": 3,
    "SUBSECTION": 4,
    "TABLE": 4,
    "ARTICLE": 5,
    "CLAUSE": 6,
    "FORM_FIELD": 6,
    "LIST_ITEM": 7,
    "FORM_OPTION": 7,
    "POINT": 8,
}
# Giữ các nhãn parser đã hỗ trợ, nhưng đặt Đ sau D thay vì theo mã Unicode.
_POINT_ORDER = "ABCDĐEFGHIJKLMNOPQRSTUVWXYZ"
_HEADING_PATTERNS = {
    "PART": re.compile(r"^PHẦN\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "CHAPTER": re.compile(r"^CH[ƯƢ]ƠNG\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "SECTION": re.compile(r"^MỤC\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "SUBSECTION": re.compile(r"^TIỂU\s+MỤC\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "ARTICLE": re.compile(
        r"^ĐIỀU(?:\s+|(?=\d+[A-ZĐ]?(?:[.:]|$)))(\d+[A-ZĐ]?)\s*[.:]?\s*(.*)$",
        re.IGNORECASE,
    ),
    "CLAUSE": re.compile(
        r"^(\d+[A-ZĐ]?)(?:\s*[.)]\s*|/\s+|\s*-\s*(?=[^\d\s]))(.*)$",
        re.IGNORECASE,
    ),
    "POINT": re.compile(r"^([A-ZĐ])[.)]\s*(.*)$", re.IGNORECASE),
    "APPENDIX": re.compile(r"^PHỤ\s+LỤC\s*(.*)$", re.IGNORECASE),
}
_NORMATIVE_ARTICLE_TRAILING = re.compile(
    r"^(?:(?:Nghị\s+định|Quyết\s+định|Thông\s+tư(?:\s+liên\s+tịch)?|Luật|Bộ\s+luật|"
    r"Nghị\s+quyết(?:\s+liên\s+tịch)?|Pháp\s+lệnh|(?:Bản\s+)?Điều\s+lệ|Quy\s+(?:chế|định)|Văn\s+bản)"
    r"\s+này\b|Bãi\s+bỏ\b|Thay\s+thế\b|Sửa\s+đổi\b)",
    re.IGNORECASE,
)
_MONEY_LINE = re.compile(
    r"^\d{1,3}(?:\.\s*\d{3})+(?:,\d+)?\s*(?:$|đ(?:ồng)?\b|[x×*/:+=−–-])", re.IGNORECASE
)
_DOCUMENT_NUMBER_LINE = re.compile(r"^\d{1,4}\s*-\s*[A-ZĐ]{2,}\b")
_ARTICLE_REFERENCE = re.compile(
    r"^Điều\s*\d+[A-ZĐ]?\s+(?:của|này|được|quy\s+định|và|tại|trong)\b", re.IGNORECASE
)
_SHARED_PARAGRAPH = re.compile(
    r"^(?:Quy định tại\s+)?(?:các|những)\s+(?:điểm|khoản)\s+(?:này|trên)\b",
    re.IGNORECASE,
)
_GAZETTE_HEADER = re.compile(
    r"^(?:\d+\s+)?(?P<header>CÔNG\s+BÁO\s*/\s*Số\s+\d+(?:\s*\+\s*\d+)?"
    r"\s*/\s*Ngày\s+\d{1,2}-\d{1,2}-\d{4})(?:\s+\d+)?$"
)
_LEGACY_HEADING = re.compile(r"^([A-HĐ]|[IVXLCDM]+)\s*[.\-–:]\s*(\S.*)$")
_FORM_HEADING = re.compile(
    r"^(?:M[ẫấ]u(?:\s+biểu)?|Biểu)\s+(?:số\s*:?\s*)?([a-zđ]*\d+[a-zđ]*(?:[/\-][\w-]+)*)(?:[.:]?(?:\s+.*)?)?$",
    re.IGNORECASE,
)


class _HtmlElements(HTMLParser):
    """Chỉ giữ phần tử dạng đoạn và lớp cấu trúc VBPL của chúng."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[dict] = []
        self.current: dict | None = None
        self.parents: list[dict] = []
        self.tables: list[int] = []
        self.table_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        structural = next((item for item in _CLASS_TYPES if item in classes), None)
        if tag == "table":
            self.table_count += 1
            self.tables.append(self.table_count)
        if tag == "br" and self.current is not None:
            current = self.current
            self._finish()
            self.current = current | {
                "index": len(self.elements),
                "classes": set(),
                "html_id": None,
                "pieces": [],
                "table_index": self.tables[-1] if self.tables else None,
            }
            return
        if tag in {"p", "li", "div", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"} or structural:
            parent = self.current
            self._finish()
            if parent is not None and (parent["tag"] != tag or tag not in {"p", "li"}):
                self.parents.append(parent)
            self.current = {
                "index": len(self.elements),
                "tag": tag,
                "classes": classes,
                "html_id": attributes.get("id"),
                "pieces": [],
                "table_index": self.tables[-1] if self.tables else None,
            }

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self.tables:
            self.tables.pop()
        if self.current is not None and tag == self.current["tag"]:
            self._finish()
            if self.parents:
                self.current = self.parents.pop() | {
                    "index": len(self.elements),
                    "classes": set(),
                    "html_id": None,
                    "pieces": [],
                }

    def handle_data(self, data: str) -> None:
        if self.current is not None:
            self.current["pieces"].append(data)

    def close(self) -> None:
        super().close()
        self._finish()

    def _finish(self) -> None:
        if self.current is None:
            return
        text = _text("".join(self.current["pieces"]))
        if text:
            self.elements.append(
                {
                    "index": self.current["index"],
                    "classes": self.current["classes"],
                    "html_id": self.current["html_id"],
                    "text": text,
                    "table_index": self.current.get("table_index"),
                }
            )
        self.current = None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _identity_documents(identity_dir: Path, catalog_sha256: str) -> tuple[dict, list[dict]]:
    run_path = identity_dir / "run.json"
    document_path = identity_dir / "documents.jsonl"
    try:
        run = json.loads(run_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise StructureParsingError(f"invalid identity run: {run_path}") from error
    if not isinstance(run, dict):
        raise StructureParsingError(f"invalid identity run: {run_path}")
    expected_sha256 = run.get("output_sha256", {}).get("documents.jsonl")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not document_path.is_file()
        or _sha256(document_path) != expected_sha256
    ):
        raise StructureParsingError("identity documents are not a verified catalog-matching output")

    documents = []
    with document_path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                document = json.loads(line)
            except json.JSONDecodeError as error:
                raise StructureParsingError(
                    f"invalid identity document JSON at {document_path}:{line_number}"
                ) from error
            if not isinstance(document, dict) or not all(
                isinstance(document.get(field), str)
                for field in ("document_candidate_id", "document_id", "artifact_id")
            ):
                raise StructureParsingError(
                    f"identity document fields are required at {document_path}:{line_number}"
                )
            documents.append(document)
    return run, documents


def _heading(kind: str, text: str) -> tuple[str | None, str | None]:
    if kind == "POINT" and re.match(r"^[a-zđ]\.\d", text, re.IGNORECASE):
        return None, None
    if kind == "ARTICLE" and _ARTICLE_REFERENCE.match(text):
        return None, None
    if kind == "CLAUSE" and (_MONEY_LINE.match(text) or _DOCUMENT_NUMBER_LINE.match(text)):
        return None, None
    if kind == "CLAUSE":
        decimal = re.fullmatch(r"(\d+(?:\.\d+)+)(?:\.\s*|\s+|$)(.*)", text)
        if decimal:
            return re.sub(r"\s+", "", decimal[1]), _text(decimal[2])
    match = _HEADING_PATTERNS[kind].match(text)
    if not match:
        return None, None
    if kind == "APPENDIX":
        numbered = re.fullmatch(
            r"([IVXLCDM]+|\d+)(?:[.:]?\s+(.*))?", match.group(1).strip(), re.IGNORECASE
        )
        if numbered:
            return numbered.group(1).upper(), _text(numbered.group(2))
        return "PHỤ LỤC", _text(match.group(1))
    label = _text(match.group(1))
    trailing = _text(match.group(2))
    if kind == "CHAPTER" and trailing and re.match(r"^(?:của|này)\b", trailing, re.IGNORECASE):
        return None, None
    if kind == "ARTICLE" and trailing:
        trailing = re.sub(r"^[-.:\s]+", "", trailing).strip()
    return label, (trailing or None)


def _legacy_heading(text: str, *, roman_first: bool, declared: str | None = None):
    match = _LEGACY_HEADING.fullmatch(text)
    if match is None:
        return None
    label, title = match.groups()
    if label in "ABCDEFGHĐ":
        kind = "SUBSECTION" if roman_first else "PART"
    else:
        kind = "PART" if declared == "PART" else "SECTION"
    return kind, label, title


def _source_copies(elements: list[dict]) -> tuple[list[dict], dict[int, list[int]]]:
    """Portal có thể nối lại nguyên thân văn bản; chỉ gộp bản sao khớp từng phần tử."""
    starts = [e["index"] for e in elements if _heading("ARTICLE", e["text"])[0] == "1"]
    copies = []
    aliases: dict[int, list[int]] = {}
    texts = [e["text"] for e in elements]
    for first, second in pairwise(starts):
        length = len(elements) - second
        if (
            length >= 3
            and first + length <= second
            and texts[first : first + length] == texts[second:]
        ):
            copies.append({"original_start": first, "copy_start": second, "elements": length})
            for offset in range(length):
                aliases.setdefault(first + offset, []).append(second + offset)
    for first in range(len(elements) - 3):
        labels = [_heading("CLAUSE", texts[i])[0] for i in (first, first + 1)]
        if (
            all(labels)
            and labels[0] != labels[1]
            and texts[first : first + 2] == texts[first + 2 : first + 4]
        ):
            copies.append({"original_start": first, "copy_start": first + 2, "elements": 2})
            for offset in range(2):
                aliases.setdefault(first + offset, []).append(first + 2 + offset)
    return copies, aliases


def _scope_owner(stack: list[dict], text: str) -> tuple[dict, str] | None:
    """Đoạn kết quy định cho Khoản/Điều được gắn về cấp được dẫn chiếu tường minh."""
    if (
        not stack
        or stack[-1]["node_type"] != "POINT"
        or not text[:1].isupper()
        or text.startswith(("-", "+"))
    ):
        return None
    point_scope_text = re.sub(r"\b(?:các|những)\s+điểm\s+này\b", "", text, flags=re.IGNORECASE)
    if re.search(r"\bđiểm\s+(?:[a-zđ]\s+)?này\b", point_scope_text, re.IGNORECASE):
        return None
    point_labels = []
    for match in re.finditer(r"\bđiểm\s+([a-zđ](?:\s*(?:,|và)\s*[a-zđ])*)\b", text, re.IGNORECASE):
        point_labels.extend(re.findall(r"\b[a-zđ]\b", match[1], re.IGNORECASE))
    if point_labels and all(
        label.casefold() == stack[-1]["label_raw"].casefold() for label in point_labels
    ):
        return None
    clause = next((node for node in reversed(stack) if node["node_type"] == "CLAUSE"), None)
    article = next((node for node in reversed(stack) if node["node_type"] == "ARTICLE"), None)
    if clause and re.search(r"\b(?:của\s+)?khoản\s+này\b", text, re.IGNORECASE):
        return clause, "EXPLICIT_CURRENT_CLAUSE_SCOPE"
    if (
        clause
        and clause["label_raw"]
        and re.search(
            rf"\bkhoản\s+{re.escape(clause['label_raw'])}\s*,?\s*(?:của\s+)?điều\s+này\b",
            text,
            re.IGNORECASE,
        )
        and point_labels
        and any(label.lower() != stack[-1]["label_raw"].lower() for label in point_labels)
    ):
        return clause, "EXPLICIT_SIBLING_POINT_SCOPE"
    article_scope = re.search(
        r"\b(?:các\s+)?khoản\s+\d+(?:\s*(?:,|và)\s*(?:khoản\s+)?\d+)*\s*(?:của\s+)?điều\s+này\b",
        text,
        re.IGNORECASE,
    )
    clause_labels = re.findall(r"\d+", article_scope[0]) if article_scope else []
    if article and clause and clause["label_raw"] in clause_labels and len(set(clause_labels)) > 1:
        return article, "EXPLICIT_CURRENT_ARTICLE_SCOPE"
    if clause and len({label.casefold() for label in point_labels}) > 1:
        explicit_clauses = re.findall(r"\bkhoản\s+(\d+[a-zđ]?)\b", text, re.IGNORECASE)
        explicit_articles = re.findall(r"\bđiều\s+(\d+[a-zđ]?)\b", text, re.IGNORECASE)
        if (
            all(label.casefold() == clause["label_raw"].casefold() for label in explicit_clauses)
            and article
            and all(
                label.casefold() == article["label_raw"].casefold() for label in explicit_articles
            )
            and stack[-1]["label_raw"].casefold() in {label.casefold() for label in point_labels}
        ):
            return clause, "EXPLICIT_SIBLING_POINT_SCOPE"
    return None


def _fallback_heading(text: str) -> tuple[str, str | None, str | None] | None:
    for kind in _HEADING_PATTERNS:
        label, trailing = _heading(kind, text)
        if label is not None:
            return kind, label, trailing
    return None


def _class_type(classes: set[str]) -> str | None:
    return next((kind for name, kind in _CLASS_TYPES.items() if name in classes), None)


def _append_content(node: dict, text: str, index: int) -> None:
    node["direct_parts"].append(text)
    node["direct_element_indexes"].append(index)


def _prepend_content(node: dict, text: str, index: int) -> None:
    node["direct_parts"].insert(0, text)
    node["direct_element_indexes"].insert(0, index)


def _ocr_heading_text(text: str) -> str:
    appendix = re.fullmatch(
        r"(?:[\W\d_]{0,8}|(?:SỐ|a)\s+)Ph[ụu]\s+[li][ụu]c\s*([IVXLCDMH]+|\d+)\s*[|.,:;\-–—]*",
        text,
        re.IGNORECASE,
    )
    if appendix:
        return f"Phụ lục {appendix[1]}"
    text = re.sub(r"^(?:[|_~.¬:;]\s*|[Ía]\s+)+(?=(?:Điều|Diéu|Điêu)\s+\d+[a-zđ]?[.:])", "", text)
    text = re.sub(r"^(?:[|_~¬]\s*)+(?=\d+[.,]\s+\D|[a-zđ]\)\s+)", "", text)
    text = re.sub(r"^(\d+),(?=\s+[^\W\d_])", r"\1.", text)
    text = re.sub(r"^[|_~¬\"'ˆ]\s*(?=Ph[ụu]\s+l[ụu]c\b)", "", text)
    text = re.sub(r"^Mau(?=\s+(?:số\s*)?[a-zđ]*\d)", "Mẫu", text, flags=re.IGNORECASE)
    return re.sub(r"^(?:Diéu|Điêu)(?=\s+\d+[a-zđ]?[.:])", "Điều", text)


def _is_element_heading(element: dict, kind: str, *, pdf_ocr: bool) -> bool:
    if _class_type(element["classes"]) == kind:
        return True
    # Nguồn đã đánh dấu nội dung thì không suy heading từ text.
    if "prov-content" in element["classes"]:
        return False
    text = _ocr_heading_text(element["text"]) if pdf_ocr else element["text"]
    return _heading(kind, text)[0] is not None


def _replacement_continuation_indexes(elements: list[dict]) -> set[int]:
    """Giữ nhãn bên trong trích dẫn thay thế khép kín thuộc nội dung hành vi nguồn."""
    text = " ".join(element["text"] for element in elements)
    # Chưa ghép trích dẫn lồng nhau hoặc thiếu dấu đóng vì ranh giới chưa chắc chắn.
    quote = (
        r"""(?:[“"]|'')(?:Điều\s*\d|\d+[a-zđ]?\s*[.)\-]|[a-zđ]\))"""
        r"""(?:(?!'')[^“”"])*(?:[”"]|'')"""
    )
    pattern = re.compile(
        r'(?:sửa\s*đổi|bổ\s*sung|thay\s*thế)[^“”":]{0,400}:\s*'
        + rf"(?P<body>{quote}(?:\s*[;,]?\s*{quote})*)",
        re.IGNORECASE,
    )
    closing_offsets = set()
    offset = 0
    for element in elements:
        closing_offsets.add(offset + len(element["text"].rstrip(" \t\n;,.")))
        offset += len(element["text"]) + 1
    spans = []
    cursor = 0
    while match := pattern.search(text, cursor):
        if match.end("body") in closing_offsets:
            spans.append((match.start("body"), match.end("body")))
            cursor = match.end()
        else:
            # Khối hỏng có thể ăn dấu mở của lệnh kế tiếp; không bỏ qua lệnh đó.
            cursor = match.start() + 1
    next_action = re.compile(
        r"^\d+[a-zđ]?[.\-]\s*(?:(?:sửa\s*đổi|bổ\s*sung|bãi\s*bỏ|thay\s*thế)\b|"
        r"(?:Điều|Khoản)\s*\d+.*\b(?:sửa\s*đổi|bổ\s*sung|bãi\s*bỏ|thay\s*thế)\b)",
        re.IGNORECASE,
    )

    def boundary(element):
        label, title = _heading("ARTICLE", element["text"])
        return next_action.match(element["text"]) or (
            label
            and (
                _class_type(element["classes"]) == "ARTICLE"
                or (title and _NORMATIVE_ARTICLE_TRAILING.match(title))
            )
        )

    indexes = set()
    offset = 0
    for element in elements:
        spans = [
            (start, min(end, offset) if start < offset < end and boundary(element) else end)
            for start, end in spans
        ]
        if any(start < offset < end for start, end in spans):
            indexes.add(element["index"])
        offset += len(element["text"]) + 1
    # Dấu ngoặc kép ASCII bên trong trích dẫn “…” không đóng khối sửa đổi.
    instruction = re.compile(
        r"(?:sửa\s*đổi|bổ\s*sung|thay\s*thế)[^:]{0,500}"
        r"(?:\bnhư\s*sau[.:]|:)\s*(.*)$",
        re.IGNORECASE,
    )
    for position, element in enumerate(elements[:-1]):
        match = instruction.search(element["text"])
        if match is None:
            continue
        first = position if match[1] else position + 1
        opening = match[1] or elements[first]["text"]
        owner_label = _heading("CLAUSE", element["text"])[0]
        nested_label = _heading("CLAUSE", opening)[0]
        nested_actions = (
            owner_label
            and nested_label
            and next_action.match(opening)
            and owner_label.isdecimal()
            and nested_label.isdecimal()
            and int(nested_label) < int(owner_label)
        )
        inserted_list = (
            not match[1]
            and nested_label
            and re.search(
                r"\b(?:khoản|điểm)\s+" + re.escape(nested_label) + r"\b",
                element["text"],
                re.IGNORECASE,
            )
        )
        if nested_actions or inserted_list:
            end = first
            while end < len(elements):
                label = _heading("CLAUSE", elements[end]["text"])[0]
                outer_action = next_action.match(elements[end]["text"]) and (
                    not nested_actions
                    or (
                        label
                        and label.isdecimal()
                        and owner_label is not None
                        and int(label) > int(owner_label)
                    )
                )
                if (end > first and outer_action) or _heading("ARTICLE", elements[end]["text"])[0]:
                    break
                end += 1
            indexes.update(e["index"] for e in elements[first:end])
            continue
        missing_open = bool(
            not match[1]
            and re.match(r"^Điều\s*\d+[.:]?", opening, re.IGNORECASE)
            and re.search(
                r"Điều\s*" + re.escape(_heading("ARTICLE", opening)[0] or "?") + r"\b",
                element["text"],
                re.IGNORECASE,
            )
        )
        if not opening.startswith(("“", '"')) and not missing_open:
            continue
        end = first
        ascii_quotes = 0
        while end < len(elements):
            if end > first and boundary(elements[end]):
                if not missing_open:
                    indexes.update(e["index"] for e in elements[max(position + 1, first) : end])
                break
            ascii_quotes += elements[end]["text"].count('"')
            closed = re.search(r"”[.;,]?\s*$", elements[end]["text"]) or (
                (missing_open or (opening.startswith('"') and ascii_quotes % 2 == 0))
                and re.search(r'"[.;,]?\s*$', elements[end]["text"])
            )
            if closed:
                indexes.update(e["index"] for e in elements[max(position + 1, first) : end + 1])
                break
            end += 1
    return indexes


def _parse_html(document: dict, content: str) -> tuple[list[dict], dict]:
    parser = _HtmlElements()
    parser.feed(content)
    parser.close()
    pdf_ocr = bool(document.get("pdf_ocr"))
    # Văn bản cũ không chia Điều dùng A./B. cho Phần và I./II. cho Mục.
    first_article_index = next(
        (
            element["index"]
            for element in parser.elements
            if _is_element_heading(element, "ARTICLE", pdf_ocr=pdf_ocr)
        ),
        len(parser.elements),
    )
    first_legacy = next(
        (
            _LEGACY_HEADING.fullmatch(e["text"])
            for e in parser.elements
            if _LEGACY_HEADING.fullmatch(e["text"])
        ),
        None,
    )
    roman_first = bool(first_legacy and first_legacy[1] not in "ABCDEFGHĐ")
    first_legacy_index = next(
        (
            element["index"]
            for element in parser.elements
            if _LEGACY_HEADING.fullmatch(element["text"])
        ),
        len(parser.elements),
    )
    legacy_sections = first_legacy_index < first_article_index or first_article_index == len(
        parser.elements
    )
    duplicate_blocks, source_aliases = _source_copies(parser.elements)
    duplicate_indexes = {
        i
        for block in duplicate_blocks
        for i in range(block["copy_start"], block["copy_start"] + block["elements"])
    }
    forms = {}
    appendix_start = -1
    anonymous_appendices = []
    seen_article = False
    for element in parser.elements:
        heading_text = _ocr_heading_text(element["text"]) if pdf_ocr else element["text"]
        if _is_element_heading(element, "ARTICLE", pdf_ocr=pdf_ocr):
            seen_article = True
        if _is_element_heading(element, "APPENDIX", pdf_ocr=pdf_ocr):
            appendix_start = element["index"]
            if _heading("APPENDIX", heading_text)[0] == "PHỤ LỤC":
                anonymous_appendices.append(appendix_start)
        form = _FORM_HEADING.fullmatch(heading_text)
        if form:
            form_tail = element["text"][form.end(1) :].strip(" .:")
            dated_header = re.match(
                r"^Ban hành kèm theo .+\bngày\s+\d+\b", form_tail, re.IGNORECASE
            )
            if appendix_start < 0 and seen_article and form_tail and not dated_header:
                continue
            forms[(appendix_start, form[1].upper())] = element["index"]
    form_indexes = set(forms.values())
    unnumbered_forms = set()
    attachments = set()
    grouped_list_indexes = set()
    chapeaux = []
    within_appendix = False
    for position, element in enumerate(parser.elements):
        text = element["text"]
        if _is_element_heading(element, "APPENDIX", pdf_ocr=pdf_ocr):
            within_appendix = True
        following = []
        for candidate in parser.elements[position + 1 : position + 7]:
            if any(
                _is_element_heading(candidate, kind, pdf_ocr=pdf_ocr)
                for kind in ("PART", "CHAPTER", "SECTION", "SUBSECTION", "ARTICLE", "APPENDIX")
            ):
                break
            following.append(candidate)
        issued_with = any(
            re.match(r"^\s*\(?\s*Ban hành kèm theo\b", e["text"], re.IGNORECASE) for e in following
        )
        if (
            text.isupper()
            and not element.get("table_index")
            and _class_type(element["classes"]) not in {"PART", "CHAPTER", "SECTION", "SUBSECTION"}
            and re.match(r"^(?:HỢP ĐỒNG|HỒ SƠ)\b", text)
            and (issued_with or within_appendix)
        ):
            unnumbered_forms.add(element["index"])
        if (
            text.isupper()
            and re.match(r"^(?:BẢN TIÊU CHUẨN|DANH MỤC)$|^BẢN TIÊU CHUẨN\s", text)
            and (
                issued_with
                or any(
                    re.search(r"Theo quy định tại Thông tư", e["text"], re.IGNORECASE)
                    for e in following
                )
            )
        ):
            attachments.add(element["index"])
        if (
            _is_element_heading(element, "ARTICLE", pdf_ocr=pdf_ocr)
            or position == len(parser.elements) - 1
        ):
            if len(chapeaux) > 1:
                grouped_list_indexes.update(range(chapeaux[0] + 1, position))
            chapeaux = []
        if (
            text.endswith(":")
            and _fallback_heading(text) is None
            and position + 1 < len(parser.elements)
            and _heading("CLAUSE", parser.elements[position + 1]["text"])[0] == "1"
        ):
            chapeaux.append(position)
    stack: list[dict] = []
    nodes: list[dict] = []
    form_article_ids: set[str] = set()
    unattached = 0
    class_nodes = 0
    fallback_nodes = 0
    corrupt_tail_start = None
    decimal_parent = None
    numbered_point_parent = None
    example_owner = None
    parents_with_children = set()
    unresolved_scopes = []
    scope_resolutions = []
    table_nodes = {}
    replacement_continuations = _replacement_continuation_indexes(parser.elements)

    for element in parser.elements:
        if element["index"] in duplicate_indexes:
            continue
        text = element["text"]
        heading_text = _ocr_heading_text(text) if pdf_ocr else text
        if not element.get("table_index"):
            table_parent = next(
                (i for i, node in enumerate(stack) if node["node_type"] == "TABLE"), None
            )
            if table_parent is not None:
                del stack[table_parent:]
        legacy_active = (
            legacy_sections and not any(node["node_type"] == "ARTICLE" for node in stack)
        ) or any(node["node_type"] == "APPENDIX" for node in stack)
        if text.count("�") >= 3 and re.search(r"['\"]>", text[:80]):
            corrupt_tail_start = element["index"]
            break
        if stack and element["index"] in replacement_continuations:
            _append_content(stack[-1], text, element["index"])
            continue
        if stack and element["index"] in grouped_list_indexes:
            article = next((n for n in reversed(stack) if n["node_type"] == "ARTICLE"), None)
            if article:
                del stack[stack.index(article) + 1 :]
                _append_content(article, text, element["index"])
                continue
        decimal = re.match(r"^(\d+)(?:\.\s*\d{1,2})+\.\s+\S", text)
        if decimal:
            parent_index = next(
                (
                    i
                    for i in range(len(stack) - 1, -1, -1)
                    if stack[i]["node_type"] == "CLAUSE"
                    and stack[i]["label_raw"] == decimal[1]
                    and not re.match(r"^\d+\.\d", stack[i]["heading_text"])
                    and stack[i]["node_candidate_id"] not in parents_with_children
                ),
                None,
            )
            if parent_index is not None:
                # Chưa định danh tiểu mục số: giữ cả nhãn và nội dung trong Khoản cha.
                del stack[parent_index + 1 :]
                decimal_parent = stack[-1]
                _append_content(decimal_parent, text, element["index"])
                continue
        kind = _class_type(element["classes"])
        source = "VBPL_HTML_CLASS" if kind else None
        label = trailing = None
        if kind:
            label, trailing = _heading(kind, element["text"])
            if label is None and pdf_ocr:
                label, trailing = _heading(kind, _ocr_heading_text(text))
            if kind == "ARTICLE" and label is None:
                typo = re.fullmatch(r"Điêu\s+(\d+[A-ZĐ]?)[.:]\s*(.*)", text, re.IGNORECASE)
                if typo:
                    label, trailing = typo[1], _text(typo[2])
                    source = "EXPLICIT_ARTICLE_ACCENT_VARIANT"
            # Không dùng class của portal để biến nội dung hoặc số tiền thành quy định giả.
            if (kind in {"ARTICLE", "CLAUSE", "POINT"} and label is None) or (
                kind == "CLAUSE" and _MONEY_LINE.match(text)
            ):
                kind = None
            # Chỉ hiệu chỉnh class sai khi có heading Điều tường minh, không phải dẫn chiếu.
            if label is None and re.match(r"^Điều\s+\d+[A-ZĐ]?[.:]\s", text, re.IGNORECASE):
                kind = "ARTICLE"
                label, trailing = _heading(kind, text)
                source = "TEXT_HEADING_CLASS_CONFLICT"
            class_nodes += 1
        elif "prov-content" not in element["classes"]:
            fallback = _fallback_heading(element["text"])
            if fallback:
                kind, label, trailing = fallback
                source = "TEXT_FALLBACK"
                fallback_nodes += 1

        if (
            legacy_active or kind in {"PART", "CHAPTER", "SECTION", "SUBSECTION"}
        ) and label is None:
            legacy = _legacy_heading(text, roman_first=roman_first, declared=kind)
            if legacy:
                kind, label, trailing = legacy
                source = "LEGACY_OUTLINE_HEADING"
                fallback_nodes += 1
        # Nhãn số tường minh có ưu tiên hơn class cấp Chương/Mục sai của portal.
        if label is None and kind in {"PART", "CHAPTER", "SECTION", "SUBSECTION"}:
            explicit = _fallback_heading(text)
            if explicit:
                kind, label, trailing = explicit
                source = "TEXT_HEADING_CLASS_CONFLICT"
        if kind == "POINT" and legacy_active:
            legacy = _legacy_heading(text, roman_first=roman_first)
            if legacy:
                kind, label, trailing = legacy
                source = "LEGACY_OUTLINE_HEADING"

        # Class nội dung của portal có thể che ranh giới có nhãn và node con rõ ràng.
        if kind is None and "prov-content" in element["classes"] and stack:
            explicit = _fallback_heading(text)
            if (
                explicit
                and explicit[0] in {"PART", "CHAPTER", "SECTION", "SUBSECTION"}
                and (not explicit[2] or explicit[2].strip(" .:").isupper())
            ):
                kind, label, trailing = explicit
                source = "TEXT_HEADING_CLASS_CONFLICT"
            if explicit and explicit[0] in {"ARTICLE", "CLAUSE", "POINT"}:
                candidate, candidate_label, _ = explicit
                previous = next((n for n in reversed(stack) if n["node_type"] == candidate), None)
                following = parser.elements[element["index"] + 1 : element["index"] + 3]
                child = "POINT" if candidate == "CLAUSE" else "CLAUSE"
                candidate_order = _pdf_label_order(candidate_label) if candidate_label else None
                previous_order = (
                    _pdf_label_order(previous["label_raw"])
                    if previous and previous["label_raw"]
                    else None
                )
                if (
                    (
                        previous
                        and candidate_order is not None
                        and previous_order is not None
                        and candidate_order > previous_order
                        and any(_heading(child, e["text"])[0] for e in following)
                    )
                    or (
                        candidate == "ARTICLE"
                        and previous is None
                        and stack[-1]["node_type"] in {"PART", "CHAPTER", "SECTION", "SUBSECTION"}
                        and any(_heading("CLAUSE", e["text"])[0] for e in following)
                    )
                    or (
                        candidate == "POINT"
                        and previous
                        and candidate_label
                        and candidate_label.upper() in _POINT_ORDER
                        and previous["label_raw"].upper() in _POINT_ORDER
                        and _POINT_ORDER.index(candidate_label.upper())
                        > _POINT_ORDER.index(previous["label_raw"].upper())
                    )
                ):
                    kind, label, trailing = explicit
                    source = "TEXT_HEADING_CLASS_CONFLICT"

        point = next((n for n in reversed(stack) if n["node_type"] == "POINT"), None)
        if (
            kind == "CLAUSE"
            and point
            and _class_type(element["classes"]) != "CLAUSE"
            and (
                numbered_point_parent is point
                or (
                    label == "1"
                    and point["direct_parts"]
                    and point["direct_parts"][-1].endswith(":")
                )
            )
        ):
            numbered_point_parent = point
            _append_content(point, text, element["index"])
            continue
        if kind:
            numbered_point_parent = None
        if text.startswith("Ví dụ:") and stack:
            example_owner = next(
                (n for n in reversed(stack) if n["node_type"] == "CLAUSE"), stack[-1]
            )
            del stack[stack.index(example_owner) + 1 :]
            _append_content(example_owner, text, element["index"])
            continue
        if example_owner is not None:
            if kind in {None, "POINT"}:
                _append_content(example_owner, text, element["index"])
                continue
            example_owner = None

        if kind == "PART" and any(n["node_type"] == "FORM" for n in stack):
            kind = "FORM_PART"
        if kind == "SECTION" and text.upper().startswith("MỤC "):
            form_parent = next(
                (
                    i
                    for i, n in enumerate(stack)
                    if n["node_type"] == "FORM" and n["label_raw"] is None
                ),
                None,
            )
            if form_parent is not None:
                del stack[form_parent:]
        if (
            kind == "CLAUSE"
            and not legacy_active
            and stack
            and stack[-1]["node_type"] == "CLAUSE"
            and (
                label == stack[-1]["label_raw"]
                and stack[-1]["direct_parts"]
                and stack[-1]["direct_parts"][-1].endswith(":")
            )
        ):
            _append_content(stack[-1], text, element["index"])
            continue

        if kind == "SECTION" and trailing and not trailing.isupper() and stack:
            section = next((n for n in reversed(stack) if n["node_type"] == "SECTION"), None)
            if (
                section
                and "DANH MỤC" in section["heading_text"].upper()
                and any(n["node_type"] == "APPENDIX" for n in stack)
                and not any(n["node_type"] == "FORM" for n in stack)
            ):
                _append_content(section, text, element["index"])
                continue

        if (
            kind == "SECTION"
            and trailing
            and trailing.isupper()
            and any(element["index"] < index <= element["index"] + 3 for index in form_indexes)
        ):
            # Mục giới thiệu biểu mẫu mới kết thúc phạm vi của biểu mẫu trước.
            form_parent = next(
                (i for i, node in enumerate(stack) if node["node_type"] == "FORM"), None
            )
            if form_parent is not None:
                del stack[form_parent:]

        if element["index"] in unnumbered_forms or element["index"] in attachments:
            appendix_index = next(
                (
                    i
                    for i in range(len(stack) - 1, -1, -1)
                    if stack[i]["node_type"] == "APPENDIX"
                    and stack[i].get("parser") != "EXPLICIT_FORM_HEADING"
                ),
                None,
            )
            if appendix_index is not None and element["index"] in unnumbered_forms:
                del stack[appendix_index + 1 :]
                kind = "FORM"
            else:
                kind = "APPENDIX"
            label, trailing = None, None
            source = (
                "EXPLICIT_FORM_HEADING"
                if element["index"] in unnumbered_forms
                else "EXPLICIT_ATTACHMENT_HEADING"
            )
        elif element["index"] in form_indexes:
            form = _FORM_HEADING.fullmatch(heading_text)
            assert form is not None
            appendix_index = next(
                (
                    i
                    for i in range(len(stack) - 1, -1, -1)
                    if stack[i]["node_type"] == "APPENDIX"
                    and stack[i].get("parser") != "EXPLICIT_FORM_HEADING"
                ),
                None,
            )
            if appendix_index is not None:
                del stack[appendix_index + 1 :]
            kind = "FORM" if appendix_index is not None else "APPENDIX"
            label, trailing, source = f"MẪU-{form[1].upper()}", None, "EXPLICIT_FORM_HEADING"
        elif (
            text.isupper()
            and re.match(r"^(?:HƯỚNG DẪN (?:GHI|ĐIỀN|CÁCH GHI)|CÁCH GHI|XÁC NHẬN CỦA)\b", text)
            and any(node["node_type"] == "APPENDIX" for node in stack)
        ):
            kind, label, trailing, source = "FORM_PART", None, None, "EXPLICIT_FORM_PART_HEADING"
        elif text == "SỔ BẢO HIỂM XÃ HỘI":
            kind, label, trailing, source = "APPENDIX", None, None, "EXPLICIT_FORM_HEADING"
        if kind == "CLAUSE" and any(node["parser"] == "EXPLICIT_FORM_HEADING" for node in stack):
            kind, source = "FORM_FIELD", "POSITIONAL_FORM_FIELD"
        elif kind == "POINT" and any(node["parser"] == "EXPLICIT_FORM_HEADING" for node in stack):
            kind, source = "FORM_OPTION", "POSITIONAL_FORM_FIELD"
        elif kind == "CLAUSE" and legacy_active and label and label.isdecimal() and stack:
            item = next((n for n in reversed(stack) if n["node_type"] == "LIST_ITEM"), None)
            clause = next((n for n in reversed(stack) if n["node_type"] == "CLAUSE"), None)
            if (item and int(label) > int(item["label_raw"])) or (
                item is None
                and label == "1"
                and clause
                and clause["direct_parts"]
                and clause["direct_parts"][-1].endswith(":")
            ):
                kind, source = "LIST_ITEM", "EXPLICIT_NUMBERED_LIST"
        table = element.get("table_index")
        table_key: tuple[str, int] | None = None
        if (
            table
            and element["index"] not in form_indexes
            and any(node["node_type"] == "APPENDIX" for node in stack)
        ):
            container = next(
                node
                for node in reversed(stack)
                if node["node_type"] == "APPENDIX" or node["parser"] == "EXPLICIT_FORM_HEADING"
            )
            table_key = (container["node_candidate_id"], table)
            if table_key in table_nodes:
                _append_content(table_nodes[table_key], text, element["index"])
                continue
            while stack and _RANKS[stack[-1]["node_type"]] >= _RANKS["TABLE"]:
                stack.pop()
            kind, label, trailing, source = "TABLE", str(table), text, "HTML_TABLE_CONTENT"

        if kind == "POINT" and decimal_parent is not None and stack[-1] is decimal_parent:
            _append_content(decimal_parent, text, element["index"])
            continue
        if kind:
            decimal_parent = None
            if (
                kind in {"PART", "CHAPTER", "SECTION", "SUBSECTION", "APPENDIX"}
                and label is None
                and source != "EXPLICIT_FORM_HEADING"
                and stack
                and stack[-1]["node_type"] == kind
            ):
                stack[-1]["heading_text"] = _text(f"{stack[-1]['heading_text']} {element['text']}")
                stack[-1]["source_element_indexes"].append(element["index"])
                continue
            if (
                kind == "APPENDIX"
                and stack
                and stack[-1]["node_type"] == "APPENDIX"
                and stack[-1]["label_raw"] == label
                and isinstance(stack[-1]["heading_text"], str)
                and stack[-1]["heading_text"].casefold() == text.casefold()
            ):
                stack[-1]["source_element_indexes"].append(element["index"])
                stack[-1]["heading_text"] = _text(f"{stack[-1]['heading_text']} {text}")
                continue
            while stack and _RANKS[stack[-1]["node_type"]] >= _RANKS[kind]:
                stack.pop()
            parent = stack[-1] if stack else None
            if parent:
                parents_with_children.add(parent["node_candidate_id"])
            node = {
                "node_candidate_id": _stable_id(
                    "provision-candidate",
                    document["document_id"],
                    document["artifact_id"],
                    document.get("content_sha256"),
                    element["index"],
                    kind,
                ),
                "document_id": document["document_id"],
                "document_candidate_id": document["document_candidate_id"],
                "identity_status": document.get("identity_status"),
                "parent_node_candidate_id": parent["node_candidate_id"] if parent else None,
                "node_type": kind,
                "label_raw": label,
                "heading_text": element["text"],
                "node_order": len(nodes) + 1,
                "structure_path": (parent["structure_path"] if parent else [])
                + [
                    f"{kind}:{label or len(nodes) + 1}"
                    + (
                        f"@{element['index']}"
                        if kind in {"FORM_FIELD", "FORM_OPTION"}
                        or (
                            kind == "APPENDIX"
                            and label == "PHỤ LỤC"
                            and len(anonymous_appendices) > 1
                        )
                        else ""
                    )
                ],
                "artifact_id": document["artifact_id"],
                "source_content_sha256": document.get("content_sha256"),
                "source_locator": (
                    f"{document.get('content_locator')}.html_elements[{element['index']}]"
                ),
                "source_element_indexes": [element["index"]],
                "html_id": element["html_id"],
                "parser": source,
                "verification_status": "CANDIDATE",
                "direct_parts": [],
                "direct_element_indexes": [],
            }
            if kind == "ARTICLE" and any(n["parser"] == "EXPLICIT_FORM_HEADING" for n in stack):
                form_article_ids.add(node["node_candidate_id"])
            if (
                kind in {"CLAUSE", "POINT", "FORM_FIELD", "FORM_OPTION", "LIST_ITEM", "TABLE"}
                and trailing
            ):
                _append_content(node, trailing, element["index"])
            nodes.append(node)
            stack.append(node)
            if kind == "TABLE" and table_key is not None:
                table_nodes[table_key] = node
            continue

        if stack:
            owner = _scope_owner(stack, text)
            if owner:
                parent, reason = owner
                scope_resolutions.append(
                    {
                        "element_index": element["index"],
                        "locator": f"{document.get('content_locator')}.html_elements[{element['index']}]",
                        "reason": reason,
                        "previous_parent_id": stack[-1]["node_candidate_id"],
                        "resolved_parent_id": parent["node_candidate_id"],
                    }
                )
                _append_content(parent, text, element["index"])
                if document.get("content_locator") == "pdf":
                    # PDF được tách theo dòng; các dòng tiếp theo vẫn thuộc đoạn kết chung.
                    del stack[stack.index(parent) + 1 :]
            else:
                if stack[-1]["node_type"] == "POINT" and _SHARED_PARAGRAPH.match(text):
                    unresolved_scopes.append(
                        {
                            "element_index": element["index"],
                            "locator": f"{document.get('content_locator')}.html_elements[{element['index']}]",
                            "reason": "UNNUMBERED_SCOPE_UNRESOLVED",
                            "candidate_parent_ids": [
                                n["node_candidate_id"]
                                for n in stack
                                if n["node_type"] in {"ARTICLE", "CLAUSE", "POINT"}
                            ],
                        }
                    )
                _append_content(stack[-1], element["text"], element["index"])
        else:
            unattached += 1

    output = []
    parents_with_children = {node["parent_node_candidate_id"] for node in nodes}
    for node in nodes:
        # Câu quy phạm/chapeau trong heading vẫn là nội dung dù Điều có node con.
        if node["node_type"] == "ARTICLE":
            heading = (
                _ocr_heading_text(node["heading_text"])
                if document.get("pdf_ocr")
                else node["heading_text"]
            )
            _, trailing = _heading("ARTICLE", heading)
            if (
                trailing
                and (
                    _NORMATIVE_ARTICLE_TRAILING.match(trailing)
                    or re.search(r"\b(?:sau\s+đây|như\s+sau)\s*:$", trailing, re.IGNORECASE)
                    or (
                        trailing.endswith((".", ":"))
                        and re.search(
                            r"\b(?:phải|được|có\s+trách\s+nhiệm|có\s+quyền|công\s+bố|"
                            r"hướng\s+dẫn\s+chi\s+tiết\s+thi\s+hành|là(?=\s*:))\b",
                            trailing,
                            re.IGNORECASE,
                        )
                    )
                    # Điều chỉ có một dòng vẫn phải giữ toàn bộ chữ sau nhãn,
                    # kể cả marker bãi bỏ hoặc chỗ trống của biểu mẫu.
                    or (
                        not node["direct_parts"]
                        and node["node_candidate_id"] not in parents_with_children
                        and (
                            trailing.endswith((".", ":", ";", "!", "?"))
                            or re.search(
                                r"\b(?:phải|có\s+trách\s+nhiệm)\b", trailing, re.IGNORECASE
                            )
                            or re.search(r"\bđược\s+bãi\s+bỏ\b", trailing, re.IGNORECASE)
                            or node["node_candidate_id"] in form_article_ids
                        )
                    )
                )
                and trailing not in node["direct_parts"]
            ):
                _prepend_content(node, trailing, node["source_element_indexes"][0])
        direct_parts = node.pop("direct_parts")
        direct_content = _text(" ".join(direct_parts))
        direct_indexes = node.pop("direct_element_indexes")
        segments = []
        offset = 0
        for part, index in zip(direct_parts, direct_indexes, strict=True):
            source_text = parser.elements[index]["text"]
            source_start = (
                len(source_text) - len(part)
                if source_text.endswith(part)
                else source_text.index(part)
            )
            segments.append(
                {
                    "start": offset,
                    "end": offset + len(part),
                    "element_index": index,
                    "locator": f"{document.get('content_locator')}.html_elements[{index}]",
                    "source_start": source_start,
                    "source_end": source_start + len(part),
                }
            )
            offset += len(part) + 1
        if direct_content is not None and direct_content != " ".join(direct_parts):
            raise StructureParsingError("không thể ánh xạ direct_content về phần tử nguồn")
        output.append(
            node
            | {
                "direct_content": direct_content,
                "direct_content_sha256": hashlib.sha256(direct_content.encode()).hexdigest()
                if direct_content
                else None,
                "direct_content_element_indexes": direct_indexes,
                "direct_content_segments": segments,
            }
        )
        aliases = source_aliases.get(node["source_element_indexes"][0], [])
        if aliases:
            delta = aliases[0] - node["source_element_indexes"][0]
            alias_segments = []
            for segment in segments:
                index = segment["element_index"]
                if index + delta in source_aliases.get(index, []):
                    index += delta
                alias_segments.append(
                    segment
                    | {
                        "element_index": index,
                        "locator": f"{document.get('content_locator')}.html_elements[{index}]",
                    }
                )
            output[-1]["source_aliases"] = [
                {
                    "source_locator": f"{document.get('content_locator')}.html_elements[{aliases[0]}]",
                    "direct_content_segments": alias_segments,
                    "reason": "EXACT_DUPLICATE_SOURCE_BLOCK",
                }
            ]
    status = (
        "PARSED_MIXED"
        if class_nodes and fallback_nodes
        else "PARSED_CLASSIFIED"
        if class_nodes
        else "PARSED_FALLBACK"
        if fallback_nodes
        else "NO_STRUCTURE"
    )
    path_counts = Counter(tuple(node["structure_path"]) for node in output)
    duplicate_paths = [list(path) for path, count in path_counts.items() if count > 1]
    issues = []
    if duplicate_paths:
        issues.append("DUPLICATE_STRUCTURE_PATH")
    if corrupt_tail_start is not None:
        issues.append("CORRUPT_SOURCE_TAIL")
    if unresolved_scopes:
        issues.append("UNNUMBERED_SCOPE_UNRESOLVED")
    ambiguous_parents = {
        parent for scope in unresolved_scopes for parent in scope["candidate_parent_ids"]
    }
    ancestors = {}
    for node in output:
        lineage = ancestors.get(node["parent_node_candidate_id"], set()) | {
            node["node_candidate_id"]
        }
        ancestors[node["node_candidate_id"]] = lineage
        node["structure_issues"] = [
            issue
            for issue in issues
            if issue == "CORRUPT_SOURCE_TAIL"
            or (issue == "UNNUMBERED_SCOPE_UNRESOLVED" and lineage & ambiguous_parents)
            or (
                issue == "DUPLICATE_STRUCTURE_PATH"
                and any(
                    node["structure_path"][: len(path)] == path
                    and (
                        node["structure_path"] == path
                        or any(item.startswith(("ARTICLE:", "CLAUSE:", "POINT:")) for item in path)
                    )
                    for path in duplicate_paths
                )
            )
        ]
    return output, {
        "parse_status": status,
        "elements": len(parser.elements),
        "nodes": len(output),
        "duplicate_structure_paths": duplicate_paths,
        "requires_structure_review": bool(issues),
        "structure_issues": issues,
        "unresolved_content_scopes": unresolved_scopes,
        "content_scope_resolutions": scope_resolutions,
        "duplicate_source_blocks": duplicate_blocks,
        "unattached_elements": unattached,
        "corrupt_tail_start_element": corrupt_tail_start,
        "discarded_corrupt_tail_elements": (
            len(parser.elements) - corrupt_tail_start if corrupt_tail_start is not None else 0
        ),
    }


def _pdf_label_order(label: str) -> tuple[int, str] | None:
    match = re.fullmatch(r"(\d+)([A-ZĐ]?)", label or "", re.IGNORECASE)
    return (int(match.group(1)), match.group(2).upper()) if match else None


def _pdf_heading_kinds(lines: list[dict]) -> list[str | None]:
    """Chỉ nhận heading PDF có dấu hiệu trình bày và thứ tự cấu trúc hợp lệ."""

    stack: list[tuple[str, str]] = []
    last_labels: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[int, str]] = {}
    last_article: tuple[int, str] | None = None
    in_appendix = False
    kinds: list[str | None] = []
    first_article_index = next(
        (
            index
            for index, line in enumerate(lines)
            if re.match(r"^Điều\s+\d+[a-zđ]?[.:]", line["text"], re.IGNORECASE)
            and (
                line.get("bold_ratio", 0) >= 0.5
                or line.get("article_label_bold")
                or line.get("is_ocr")
            )
        ),
        len(lines),
    )
    article_height = (
        lines[first_article_index].get("height") if first_article_index < len(lines) else None
    )
    first_legacy_index = next(
        (index for index, line in enumerate(lines) if _LEGACY_HEADING.fullmatch(line["text"])),
        len(lines),
    )
    legacy_sections = first_legacy_index < first_article_index or first_article_index == len(lines)
    first_legacy = next(
        (
            _LEGACY_HEADING.fullmatch(line["text"])
            for line in lines
            if _LEGACY_HEADING.fullmatch(line["text"])
        ),
        None,
    )
    roman_first = bool(first_legacy and first_legacy[1] not in "ABCDEFGHĐ")
    for line in lines:
        text = _ocr_heading_text(line["text"]) if line.get("is_ocr") else line["text"]
        bold = line.get("bold_ratio", 0.0) >= 0.5
        kind = label = None
        for candidate in ("PART", "CHAPTER", "SECTION", "SUBSECTION", "APPENDIX"):
            label, trailing = _heading(candidate, text)
            if (
                candidate == "APPENDIX"
                and line.get("is_ocr")
                and trailing
                and not trailing.isupper()
            ):
                continue
            isolated_label = candidate != "APPENDIX" and trailing is None
            if label is not None and (bold or line.get("is_ocr") or isolated_label):
                kind = candidate
                break
        if kind is None and legacy_sections:
            legacy = _legacy_heading(text, roman_first=roman_first)
            if legacy:
                kind, label, _ = legacy
        if kind is None:
            article = re.match(r"^ĐIỀU\s+(\d+[A-ZĐ]?)\s*[.:]\s*(.*)$", text, re.IGNORECASE)
            if (
                article is None
                and not _ARTICLE_REFERENCE.match(text)
                and (
                    bold
                    or line.get("article_label_bold")
                    or re.match(r"^Điều\s+\d+[a-zđ]?\s+\((?:được\s+)?bãi bỏ\)", text, re.IGNORECASE)
                )
            ):
                article = re.match(r"^ĐIỀU\s+(\d+[A-ZĐ]?)(?:\s+(.*))?$", text, re.IGNORECASE)
            # Tiêu đề Điều cỡ chữ chú thích không tạo Điều mới trong thân văn bản.
            height = line.get("height")
            if (
                not line.get("is_ocr")
                and isinstance(height, (int, float))
                and isinstance(article_height, (int, float))
                and height < article_height * 0.8
            ):
                article = None
            normative_heading = article is not None and bool(
                _NORMATIVE_ARTICLE_TRAILING.match(article.group(2) or "")
            )
            if article is not None and (
                bold
                or line.get("article_label_bold", False)
                or normative_heading
                or line.get("is_ocr")
            ):
                label = _text(article.group(1))
                order = _pdf_label_order(label or "")
                if (
                    order is not None
                    and not in_appendix
                    and (
                        bold
                        or line.get("article_label_bold")
                        or last_article is None
                        or order > last_article
                    )
                ):
                    kind = "ARTICLE"
                    last_article = order
            elif (
                not in_appendix
                and stack
                and (legacy_sections or any(item[0] == "ARTICLE" for item in stack))
            ):
                for candidate in ("CLAUSE", "POINT"):
                    label, _ = _heading(candidate, text)
                    order = _pdf_label_order(label or "")
                    if order is None and candidate == "POINT":
                        match = re.fullmatch(r"([A-ZĐ])\)\s*.*", text, re.IGNORECASE)
                        point = match.group(1).upper() if match else ""
                        order = (
                            (_POINT_ORDER.index(point), "")
                            if point in _POINT_ORDER and point
                            else None
                        )
                    if order is None:
                        continue
                    context_kind = "ARTICLE" if candidate == "CLAUSE" else "CLAUSE"
                    if candidate == "CLAUSE" and legacy_sections:
                        context_kind = next(
                            (
                                item[0]
                                for item in reversed(stack)
                                if item[0] in {"PART", "SECTION", "SUBSECTION", "CHAPTER"}
                            ),
                            "ARTICLE",
                        )
                    context_index = next(
                        (
                            index
                            for index in range(len(stack) - 1, -1, -1)
                            if stack[index][0] == context_kind
                        ),
                        None,
                    )
                    if context_index is None:
                        continue
                    context = tuple(stack[: context_index + 1])
                    previous = last_labels.get((candidate, context))
                    if previous is None or order > previous:
                        kind = candidate
                        last_labels[(candidate, context)] = order
                    break
        if kind is not None:
            if kind == "APPENDIX":
                in_appendix = True
            rank = _RANKS[kind]
            while stack and _RANKS[stack[-1][0]] >= rank:
                stack.pop()
            stack.append((kind, label or str(len(stack) + 1)))
        kinds.append(kind)
    return kinds


def _reviewed_blank_pages(record: dict, metadata: dict) -> dict:
    observations = record.get("reviewed_blank_pdf_pages", [])
    if not observations:
        return metadata
    ocr = metadata.get("ocr") or {}
    reviewed = []
    for observation in observations:
        page = observation.get("page")
        evidence = Path(observation.get("evidence_path", ""))
        if (
            observation.get("method") != "VISUAL_INSPECTION"
            or observation.get("source_artifact_sha256") != metadata["raw_artifact_sha256"]
            or type(page) is not int
            or page not in ocr.get("empty_pages", [])
            or not evidence.is_file()
            or evidence.stat().st_size != observation.get("evidence_byte_size")
            or _sha256(evidence) != observation.get("evidence_sha256")
        ):
            raise StructureParsingError(
                "blank PDF page review does not match verified source evidence"
            )
        try:
            subprocess.run(
                ["tesseract", str(evidence), "stdout", "-l", "vie+eng", "--psm", "6"],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise StructureParsingError("blank page evidence image cannot be decoded") from error
        reviewed.append(observation)
    return metadata | {"ocr": ocr | {"reviewed_blank_pages": reviewed}}


def _parse_pdf(document: dict, lines: list[dict], metadata: dict, artifact_id: str):
    headers = {}
    header_pages = {}
    for index, line in enumerate(lines):
        match = _GAZETTE_HEADER.fullmatch(_text(line["text"]) or "")
        if match and line["line"] < 6:
            headers[index] = match["header"]
            header_pages.setdefault(match["header"], set()).add(line["page"])
    repeated = {header for header, pages in header_pages.items() if len(pages) > 1}
    excluded = [
        {
            "locator": pdf_locator(lines[i]["page"], lines[i]["line"]),
            "text": lines[i]["text"],
            "reason": "REPEATED_GAZETTE_PAGE_HEADER",
        }
        for i, header in headers.items()
        if header in repeated
    ]
    source_line_count = len(lines)
    lines = [line for i, line in enumerate(lines) if headers.get(i) not in repeated]
    kinds = _pdf_heading_kinds([line | {"is_ocr": bool(metadata.get("ocr"))} for line in lines])
    synthetic_html = "".join(
        f'<p class="prov-{kind.lower() if kind else "content"}">{escape(line["text"])}</p>'
        for line, kind in zip(lines, kinds)
    )
    pdf_document = document | {
        "artifact_id": artifact_id,
        "content_sha256": metadata["source_content_sha256"],
        "content_locator": "pdf",
        "pdf_ocr": bool(metadata.get("ocr")),
    }
    nodes, detail = _parse_html(pdf_document, synthetic_html)
    if kinds.count("ARTICLE") > sum(node["node_type"] == "ARTICLE" for node in nodes):
        detail["requires_structure_review"] = True
        detail["structure_issues"].append("PDF_ARTICLE_HEADING_PARSE_COUNT_MISMATCH")
    for scope in detail["unresolved_content_scopes"]:
        line = lines[scope["element_index"]]
        scope["element_index"] = line.get("global_line", line["line"])
        scope["locator"] = pdf_locator(line["page"], line["line"])
    for scope in detail["content_scope_resolutions"]:
        line = lines[scope["element_index"]]
        scope["element_index"] = line.get("global_line", line["line"])
        scope["locator"] = pdf_locator(line["page"], line["line"])
    for node in nodes:
        element_indexes = node["source_element_indexes"]
        source_lines = [lines[index] for index in element_indexes]
        node["source_element_indexes"] = [
            line.get("global_line", line["line"]) for line in source_lines
        ]
        node["direct_content_element_indexes"] = [
            lines[index].get("global_line", lines[index]["line"])
            for index in node["direct_content_element_indexes"]
        ]
        for segment in node["direct_content_segments"]:
            source_line = lines[segment["element_index"]]
            segment["element_index"] = source_line.get("global_line", source_line["line"])
            segment["locator"] = pdf_locator(source_line["page"], source_line["line"])
        for alias in node.get("source_aliases", []):
            alias_index = int(alias["source_locator"].rsplit("[", 1)[1].rstrip("]"))
            alias_line = lines[alias_index]
            alias["source_locator"] = pdf_locator(alias_line["page"], alias_line["line"])
            for segment in alias["direct_content_segments"]:
                source_line = lines[segment["element_index"]]
                segment["element_index"] = source_line.get("global_line", source_line["line"])
                segment["locator"] = pdf_locator(source_line["page"], source_line["line"])
        heading_line = source_lines[0]
        node["source_locator"] = pdf_locator(heading_line["page"], heading_line["line"])
        node["parser"] = "PDF_XML_LAYOUT"
        node["source_artifact_sha256"] = metadata["raw_artifact_sha256"]
        node["source_content_sha256"] = metadata["source_content_sha256"]
    detail = detail | {
        "parse_status": "PARSED_PDF_FALLBACK" if nodes else "NO_STRUCTURE",
        "pdf_text_status": "TEXT_EXTRACTED" if lines else "NO_TEXT_EXTRACTED",
        "source_line_count": source_line_count,
        "excluded_source_lines": excluded,
        "source_artifact_id": artifact_id,
        "source_artifact_sha256": metadata["raw_artifact_sha256"],
        "source_content_sha256": metadata["source_content_sha256"],
        "extractor": metadata["extractor"],
        "extractor_version": metadata["extractor_version"],
    }
    if metadata.get("ocr"):
        detail["ocr"] = metadata["ocr"]
        reviewed_blank = {item["page"] for item in metadata["ocr"].get("reviewed_blank_pages", [])}
        unresolved_empty = set(metadata["ocr"].get("empty_pages", [])) - reviewed_blank
        detail["ocr"]["unresolved_empty_pages"] = sorted(unresolved_empty)
        if unresolved_empty:
            detail["requires_structure_review"] = True
            detail["structure_issues"].append("OCR_EMPTY_PAGE_UNRESOLVED")
            for node in nodes:
                node["structure_issues"] = detail["structure_issues"]
    return nodes, detail


def parse_structure(
    catalog_path: str | Path,
    manifest_path: str | Path,
    identity_dir: str | Path,
    output_dir: str | Path,
    *,
    official_html_document_ids: set[str] | None = None,
    parent_structure_dir: str | Path | None = None,
) -> dict:
    """Trích ứng viên cấu trúc mà không khẳng định định danh hoặc hiệu lực pháp lý."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    identity_dir = Path(identity_dir)
    identity_run, documents = _identity_documents(identity_dir, catalog_sha256)
    selection = None
    if official_html_document_ids is not None:
        if not official_html_document_ids or parent_structure_dir is None:
            raise StructureParsingError("nguồn Action HTML phải có parent structure đã khóa")
        parent_path = Path(parent_structure_dir) / "run.json"
        parent = json.loads(parent_path.read_text(encoding="utf-8"))
        if (
            parent.get("status") != "SUCCEEDED"
            or parent.get("catalog_sha256") != catalog_sha256
            or parent.get("input_identity_documents_sha256")
            != identity_run["output_sha256"]["documents.jsonl"]
            or not official_html_document_ids <= {row["document_id"] for row in documents}
        ):
            raise StructureParsingError("nguồn Action HTML không khớp parent/identity")
        for name, digest in parent["output_sha256"].items():
            if _sha256(Path(parent_structure_dir) / name) != digest:
                raise StructureParsingError("parent structure checksum không khớp")
        selection = {
            "document_ids": sorted(official_html_document_ids),
            "parent_path": str(parent_structure_dir),
            "parent_run_sha256": _sha256(parent_path),
            "parent_structure_sha256": parent["output_sha256"]["structure_candidates.jsonl"],
        }
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("snapshot_cutoff") != catalog["snapshot_cutoff"]:
        raise StructureParsingError("catalog and manifest snapshot_cutoff differ")
    verified_vbpl = _verified_artifacts(catalog, manifest, catalog_sha256, allow_partial=True)
    records = {record["artifact_id"]: record for _, record in verified_vbpl}
    artifacts_by_manifest_id = {
        record["artifact_id"]: artifact for artifact, record in verified_vbpl
    }
    latest_records = {
        (record.get("artifact_key"), record.get("source_url")): record
        for record in manifest.get("artifacts", [])
    }
    records_by_key = {}
    for artifact in catalog["artifacts"]:
        record = latest_records.get((artifact["artifact_key"], artifact["url"]))
        if (
            record is not None
            and record.get("quality_status") == "PASSED"
            and Path(record.get("storage_path", "")).is_file()
        ):
            records_by_key[artifact["artifact_key"]] = (artifact, record)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    names = ("document_parse_status.jsonl", "structure_candidates.jsonl")
    temporary_paths: dict[str, Path] = {}
    files = {}
    counts = {
        "documents": len(documents),
        "documents_with_embedded_fulltext": 0,
        "documents_parsed": 0,
        "documents_parsed_from_companion_pdf": 0,
        "documents_without_structure": 0,
        "documents_without_embedded_fulltext": 0,
        "structure_candidates": 0,
        "documents_requiring_structure_review": 0,
    }
    started_at = _utc_now()
    structure_run_id = str(uuid.uuid4())

    try:
        for name in names:
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - được đóng trong khối finally
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            files[name] = file
            temporary_paths[name] = Path(file.name)

        seen_document_ids: set[str] = set()
        for document in documents:
            doc_id = document["document_id"]
            # Bỏ qua văn bản trùng lặp không phải canonical để tránh nhân đôi cây cấu trúc và hành động
            if (
                document.get("is_canonical") is False
                and document.get("identity_status") != "CONFLICT_UNRESOLVED"
            ) or doc_id in seen_document_ids:
                status = {
                    "document_id": doc_id,
                    "document_candidate_id": document["document_candidate_id"],
                    "artifact_id": document["artifact_id"],
                    "verification_status": "CANDIDATE",
                    "parse_status": "DUPLICATE_DOCUMENT_SKIPPED",
                }
                _write_line(files["document_parse_status.jsonl"], status)
                continue
            seen_document_ids.add(doc_id)
            record = records.get(document["artifact_id"])
            if not record:
                raise StructureParsingError(
                    f"verified VBPL artifact is missing: {document['artifact_id']}"
                )
            raw_bytes = Path(record["storage_path"]).read_bytes()
            if hashlib.sha256(raw_bytes).hexdigest() != record.get("sha256") or len(
                raw_bytes
            ) != record.get("byte_size"):
                raise StructureParsingError(
                    f"raw artifact checksum or byte_size differs: {document['artifact_id']}"
                )
            has_embedded_fulltext = bool(document.get("has_embedded_fulltext"))
            prefer_html = (
                official_html_document_ids is not None and doc_id in official_html_document_ids
            )
            if prefer_html and not has_embedded_fulltext:
                raise StructureParsingError("văn bản được chọn thiếu raw HTML chính thức")
            nodes = []
            detail = None
            if not has_embedded_fulltext:
                counts["documents_without_embedded_fulltext"] += 1
            else:
                payload = json.loads(raw_bytes)
                content = ((payload.get("data") or {}).get("documentContent") or {}).get("content")
                if not isinstance(content, str) or not content.strip():
                    raise StructureParsingError(
                        f"embedded fulltext changed or is missing: {document['document_id']}"
                    )
                if hashlib.sha256(content.encode()).hexdigest() != document.get("content_sha256"):
                    raise StructureParsingError(
                        f"embedded fulltext hash differs: {document['document_id']}"
                    )
                nodes, detail = _parse_html(document, content)
                if prefer_html:
                    if not nodes:
                        raise StructureParsingError("raw HTML được chọn không dựng được structure")
                    detail["source_selection"] = {
                        "reason": "OFFICIAL_HTML_ACTION_SOURCE",
                        "primary_artifact_id": document["artifact_id"],
                    }
                counts["documents_with_embedded_fulltext"] += 1

            primary_artifact = artifacts_by_manifest_id[document["artifact_id"]]
            companion_key = primary_artifact.get("required_companion_artifact_key")
            if not prefer_html and (not nodes or companion_key):
                if companion_key:
                    embedded_detail = detail
                    companion = records_by_key.get(companion_key)
                    if companion is None:
                        raise StructureParsingError(
                            f"required companion artifact is not verified: {companion_key}"
                        )
                    companion_artifact, companion_record = companion
                    if Path(companion_record["storage_path"]).suffix.lower() in {".doc", ".rtf"}:
                        raw_path = Path(companion_record["storage_path"])
                        if _sha256(raw_path) != companion_record.get("sha256"):
                            raise StructureParsingError(
                                f"original companion checksum differs: {companion_key}"
                            )
                        derived = [
                            record
                            for record in manifest["artifacts"]
                            if record.get("quality_status") == "PASSED"
                            and record.get("media_type") == "application/pdf"
                            and isinstance(record.get("derivation"), dict)
                            and record["derivation"].get("source_artifact_id")
                            == companion_record["artifact_id"]
                            and record["derivation"].get("source_sha256")
                            == companion_record["sha256"]
                        ]
                        if len(derived) != 1:
                            raise StructureParsingError(
                                f"one verified derived companion PDF is required: {companion_key}"
                            )
                        companion_record = derived[0]
                    try:
                        lines, metadata = extract_pdf_lines(
                            Path(companion_record["storage_path"]),
                            expected_sha256=companion_record.get("sha256"),
                        )
                        metadata = _reviewed_blank_pages(companion_record, metadata)
                        nodes, detail = _parse_pdf(
                            document, lines, metadata, companion_record["artifact_id"]
                        )
                    except (KeyError, SourceTextError) as error:
                        raise StructureParsingError(
                            f"cannot parse companion artifact: {companion_artifact['artifact_key']}"
                        ) from error
                    if nodes:
                        counts["documents_parsed_from_companion_pdf"] += 1
                    detail["source_selection"] = {
                        "reason": "CATALOG_FULLTEXT_COMPANION",
                        "primary_artifact_id": document["artifact_id"],
                        "companion_artifact_key": companion_key,
                        "companion_source": companion_artifact["source"],
                        "companion_source_role": companion_artifact.get(
                            "source_role", companion_artifact.get("role")
                        ),
                        "companion_selection_status": companion_artifact.get(
                            "selection_verification_status"
                        ),
                        "embedded_parse_status": embedded_detail["parse_status"]
                        if embedded_detail
                        else "NO_EMBEDDED_FULLTEXT",
                        "embedded_structure_issues": embedded_detail.get("structure_issues", [])
                        if embedded_detail
                        else [],
                    }
                if not nodes and detail is not None:
                    counts["documents_without_structure"] += 1

            if nodes:
                counts["documents_parsed"] += 1
            if (
                document.get("content_identity_status") == "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
                and nodes
                and detail is not None
                and detail.get("source_artifact_id") != document["artifact_id"]
                and companion_key
            ):
                detail.setdefault("source_selection", {})["unselected_content_identity_status"] = (
                    document["content_identity_status"]
                )
            elif document.get("content_identity_status") == "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED":
                detail = detail or {"parse_status": "NO_EMBEDDED_FULLTEXT"}
                detail["requires_structure_review"] = True
                detail.setdefault("structure_issues", []).append(
                    "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
                )
                for node in nodes:
                    node["structure_issues"] = detail["structure_issues"]
            if detail and detail.get("requires_structure_review"):
                counts["documents_requiring_structure_review"] += 1
            counts["structure_candidates"] += len(nodes)
            status = {
                "document_id": document["document_id"],
                "document_candidate_id": document["document_candidate_id"],
                "artifact_id": document["artifact_id"],
                "verification_status": "CANDIDATE",
            }
            if detail is None:
                status["parse_status"] = "NO_EMBEDDED_FULLTEXT"
            else:
                status["source_content_sha256"] = document.get("content_sha256")
                status |= detail
            _write_line(
                files["document_parse_status.jsonl"],
                status,
            )
            for node in nodes:
                _write_line(files["structure_candidates.jsonl"], node)

        for file in files.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        files.clear()
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
    finally:
        for file in files.values():
            file.close()
        for path in temporary_paths.values():
            if path.exists():
                path.unlink()

    output_sha256 = {name: _sha256(output_dir / name) for name in names}
    run = {
        "schema_version": 1,
        "structure_run_id": structure_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "manifest_path": manifest_path.as_posix(),
        "manifest_sha256": _sha256(manifest_path),
        "identity_dir": identity_dir.as_posix(),
        "input_identity_run_id": identity_run.get("identity_run_id"),
        "input_identity_documents_sha256": identity_run["output_sha256"]["documents.jsonl"],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "counts": counts,
        "output_sha256": output_sha256,
        **({"official_html_action_sources": selection} if selection is not None else {}),
    }
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(output_dir / "run.json")
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("manifest")
    parser.add_argument("identity_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = parse_structure(args.catalog, args.manifest, args.identity_dir, args.output_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
