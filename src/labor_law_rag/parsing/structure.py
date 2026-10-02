"""Trích ứng viên cấu trúc bảo thủ từ toàn văn HTML VBPL đã xác minh."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from html import escape
from html.parser import HTMLParser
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
    "prov-appendix": "APPENDIX",
}
_RANKS = {
    "APPENDIX": 0,
    "PART": 1,
    "CHAPTER": 2,
    "SECTION": 3,
    "SUBSECTION": 4,
    "ARTICLE": 5,
    "CLAUSE": 6,
    "POINT": 7,
}
# Giữ các nhãn parser đã hỗ trợ, nhưng đặt Đ sau D thay vì theo mã Unicode.
_POINT_ORDER = "ABCDĐEFGHIJKLMNOPQRSTUVWXYZ"
_HEADING_PATTERNS = {
    "PART": re.compile(r"^PHẦN\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "CHAPTER": re.compile(r"^CHƯƠNG\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "SECTION": re.compile(r"^MỤC\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "SUBSECTION": re.compile(r"^TIỂU\s+MỤC\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "ARTICLE": re.compile(r"^ĐIỀU\s*(\d+[A-ZĐ]?)\s*[.:]?\s*(.*)$", re.IGNORECASE),
    "CLAUSE": re.compile(
        r"^(\d+[A-ZĐ]?)(?:\.\s*|\s*-\s*(?=[^\d\s]))(.*)$",
        re.IGNORECASE,
    ),
    "POINT": re.compile(r"^([A-ZĐ])\)\s*(.*)$", re.IGNORECASE),
    "APPENDIX": re.compile(r"^PHỤ\s+LỤC\s*(.*)$", re.IGNORECASE),
}
_NORMATIVE_ARTICLE_TRAILING = re.compile(
    r"^(?:(?:Nghị\s+định|Quyết\s+định|Thông\s+tư(?:\s+liên\s+tịch)?|Luật|Bộ\s+luật|"
    r"Nghị\s+quyết(?:\s+liên\s+tịch)?|Pháp\s+lệnh|(?:Bản\s+)?Điều\s+lệ|Quy\s+(?:chế|định)|Văn\s+bản)"
    r"\s+này\b|Bãi\s+bỏ\b|Thay\s+thế\b|Sửa\s+đổi\b)",
    re.IGNORECASE,
)
_FORM_APPENDIX_HEADING = re.compile(
    r"^MẪU\s+SỐ\s+(\d+[A-ZĐ]?(?:/[A-Z0-9Đ]+)?)"
    r"(?:\s*(?:[:.\-–—])\s*(.*)|\s+(\(.*\)))?$",
    re.IGNORECASE,
)
_MODEL_APPENDIX_HEADING = re.compile(r"^BẢN\s+MẪU\s*[:.]?$", re.IGNORECASE)
_MONEY_LINE = re.compile(
    r"^\d{1,3}(?:\.\d{3})+(?:,\d+)?\s*(?:đ(?:ồng)?\b|[x×*/:+=−–-])", re.IGNORECASE
)
_DOCUMENT_NUMBER_LINE = re.compile(r"^\d{1,4}\s*-\s*[A-ZĐ]{2,}\b")


class _HtmlElements(HTMLParser):
    """Chỉ giữ phần tử dạng đoạn và lớp cấu trúc VBPL của chúng."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[dict] = []
        self.current: dict | None = None
        self.parents: list[dict] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        structural = next((item for item in _CLASS_TYPES if item in classes), None)
        if tag == "br" and self.current is not None:
            current = self.current
            self._finish()
            self.current = current | {
                "index": len(self.elements),
                "classes": set(),
                "html_id": None,
                "pieces": [],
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
            }

    def handle_endtag(self, tag: str) -> None:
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
    if kind == "CLAUSE" and (_MONEY_LINE.match(text) or _DOCUMENT_NUMBER_LINE.match(text)):
        return None, None
    if kind == "APPENDIX":
        form = _FORM_APPENDIX_HEADING.fullmatch(text)
        if form:
            return f"MẪU SỐ {form.group(1).upper()}", _text(form.group(2) or form.group(3))
        if _MODEL_APPENDIX_HEADING.fullmatch(text):
            return "BẢN MẪU", None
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
    if kind == "ARTICLE" and trailing:
        trailing = re.sub(r"^[-.:\s]+", "", trailing).strip()
    return label, (trailing or None)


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
    indexes = set()
    offset = 0
    for element in elements:
        if any(start < offset < end for start, end in spans):
            indexes.add(element["index"])
        offset += len(element["text"]) + 1
    return indexes


def _parse_html(document: dict, content: str) -> tuple[list[dict], dict]:
    parser = _HtmlElements()
    parser.feed(content)
    parser.close()
    # Văn bản cũ không chia Điều dùng A./B. cho Phần và I./II. cho Mục.
    legacy_sections = True
    for element in parser.elements:
        kind = _class_type(element["classes"])
        if kind == "APPENDIX" or _heading("APPENDIX", element["text"])[0] is not None:
            break
        if kind == "ARTICLE" or _heading("ARTICLE", element["text"])[0] is not None:
            legacy_sections = False
            break
    stack: list[dict] = []
    nodes: list[dict] = []
    unattached = 0
    class_nodes = 0
    fallback_nodes = 0
    corrupt_tail_start = None
    decimal_parent = None
    parents_with_children = set()
    replacement_continuations = _replacement_continuation_indexes(parser.elements)

    for element in parser.elements:
        text = element["text"]
        if text.count("�") >= 3 and re.search(r"['\"]>", text[:80]):
            corrupt_tail_start = element["index"]
            break
        if stack and element["index"] in replacement_continuations:
            _append_content(stack[-1], text, element["index"])
            continue
        decimal = re.match(r"^(\d+)(?:\.\d+)+\.\s+\S", text)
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
            # Không dùng class của portal để biến nội dung hoặc số tiền thành quy định giả.
            if (kind == "ARTICLE" and label is None) or (
                kind == "CLAUSE" and _MONEY_LINE.match(text)
            ):
                kind = None
            # Chỉ hiệu chỉnh class sai khi có heading Điều tường minh, không phải dẫn chiếu.
            if label is None and re.match(r"^Điều\s*\d+[A-ZĐ]?[.:]\s", text, re.IGNORECASE):
                kind = "ARTICLE"
                label, trailing = _heading(kind, text)
                source = "TEXT_HEADING_CLASS_CONFLICT"
            class_nodes += 1
        elif "prov-content" not in element["classes"]:
            fallback = _fallback_heading(element["text"])
            if fallback is None and legacy_sections and text.isupper():
                legacy = re.fullmatch(r"([A-H]|[IVX]+)\s*[.\-–]\s+(.+)", text)
                if legacy:
                    fallback = (
                        "PART" if legacy[1] in "ABCDEFGH" else "SECTION",
                        legacy[1],
                        legacy[2],
                    )
            if fallback:
                kind, label, trailing = fallback
                source = "TEXT_FALLBACK"
                fallback_nodes += 1

        if kind == "POINT" and decimal_parent is not None and stack[-1] is decimal_parent:
            _append_content(decimal_parent, text, element["index"])
            continue
        if kind:
            decimal_parent = None
            if (
                kind in {"PART", "CHAPTER", "SECTION", "SUBSECTION", "APPENDIX"}
                and label is None
                and stack
                and stack[-1]["node_type"] == kind
            ):
                stack[-1]["heading_text"] = _text(f"{stack[-1]['heading_text']} {element['text']}")
                stack[-1]["source_element_indexes"].append(element["index"])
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
                + [f"{kind}:{label or len(nodes) + 1}"],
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
            if kind in {"CLAUSE", "POINT"} and trailing:
                _append_content(node, trailing, element["index"])
            nodes.append(node)
            stack.append(node)
            continue

        if stack:
            _append_content(stack[-1], element["text"], element["index"])
        else:
            unattached += 1

    output = []
    parent_ids = {node["parent_node_candidate_id"] for node in nodes}
    for node in nodes:
        # Điều không có đoạn con đôi khi đặt cả câu quy phạm ngay trong heading.
        if node["node_type"] == "ARTICLE" and node["node_candidate_id"] not in parent_ids:
            _, trailing = _heading("ARTICLE", node["heading_text"])
            if (
                trailing
                and (
                    _NORMATIVE_ARTICLE_TRAILING.match(trailing)
                    or (
                        trailing.endswith(".")
                        and re.search(
                            r"\b(?:phải|được|có\s+trách\s+nhiệm|có\s+quyền|công\s+bố|"
                            r"hướng\s+dẫn\s+chi\s+tiết\s+thi\s+hành|là(?=\s*:))\b",
                            trailing,
                            re.IGNORECASE,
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
            segments.append(
                {
                    "start": offset,
                    "end": offset + len(part),
                    "element_index": index,
                    "locator": f"{document.get('content_locator')}.html_elements[{index}]",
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
    return output, {
        "parse_status": status,
        "elements": len(parser.elements),
        "nodes": len(output),
        "duplicate_structure_paths": duplicate_paths,
        "requires_structure_review": bool(duplicate_paths) or corrupt_tail_start is not None,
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
    for line in lines:
        text = line["text"]
        bold = line.get("bold_ratio", 0.0) >= 0.5
        kind = label = None
        for candidate in ("PART", "CHAPTER", "SECTION", "SUBSECTION", "APPENDIX"):
            label, _ = _heading(candidate, text)
            if label is not None and bold:
                kind = candidate
                break
        if kind is None:
            article = re.match(r"^ĐIỀU\s*(\d+[A-ZĐ]?)\s*[.:]\s*(.*)$", text, re.IGNORECASE)
            normative_heading = article is not None and bool(
                _NORMATIVE_ARTICLE_TRAILING.match(article.group(2))
            )
            if article is not None and (
                bold or line.get("article_label_bold", False) or normative_heading
            ):
                label = _text(article.group(1))
                order = _pdf_label_order(label or "")
                if (
                    order is not None
                    and not in_appendix
                    and (last_article is None or order > last_article)
                ):
                    kind = "ARTICLE"
                    last_article = order
            elif not in_appendix and stack and any(item[0] == "ARTICLE" for item in stack):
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


def _parse_pdf(document: dict, lines: list[dict], metadata: dict, artifact_id: str):
    kinds = _pdf_heading_kinds(lines)
    synthetic_html = "".join(
        f'<p class="prov-{kind.lower() if kind else "content"}">{escape(line["text"])}</p>'
        for line, kind in zip(lines, kinds)
    )
    pdf_document = document | {
        "artifact_id": artifact_id,
        "content_sha256": metadata["source_content_sha256"],
        "content_locator": "pdf",
    }
    nodes, detail = _parse_html(pdf_document, synthetic_html)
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
        heading_line = source_lines[0]
        node["source_locator"] = pdf_locator(heading_line["page"], heading_line["line"])
        node["parser"] = "PDF_XML_LAYOUT"
        node["source_artifact_sha256"] = metadata["raw_artifact_sha256"]
        node["source_content_sha256"] = metadata["source_content_sha256"]
    detail = detail | {
        "parse_status": "PARSED_PDF_FALLBACK" if nodes else "NO_STRUCTURE",
        "pdf_text_status": "TEXT_EXTRACTED" if lines else "NO_TEXT_EXTRACTED",
        "source_artifact_id": artifact_id,
        "source_artifact_sha256": metadata["raw_artifact_sha256"],
        "source_content_sha256": metadata["source_content_sha256"],
        "extractor": metadata["extractor"],
        "extractor_version": metadata["extractor_version"],
    }
    return nodes, detail


def parse_structure(
    catalog_path: str | Path,
    manifest_path: str | Path,
    identity_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Trích ứng viên cấu trúc mà không khẳng định định danh hoặc hiệu lực pháp lý."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    identity_dir = Path(identity_dir)
    identity_run, documents = _identity_documents(identity_dir, catalog_sha256)
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("snapshot_cutoff") != catalog["snapshot_cutoff"]:
        raise StructureParsingError("catalog and manifest snapshot_cutoff differ")
    verified_vbpl = _verified_artifacts(catalog, manifest, catalog_sha256)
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
            if document.get("is_canonical") is False or doc_id in seen_document_ids:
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
                counts["documents_with_embedded_fulltext"] += 1

            if not nodes:
                primary_artifact = artifacts_by_manifest_id[document["artifact_id"]]
                companion_key = primary_artifact.get("required_companion_artifact_key")
                if companion_key:
                    companion = records_by_key.get(companion_key)
                    if companion is None:
                        raise StructureParsingError(
                            f"required companion artifact is not verified: {companion_key}"
                        )
                    companion_artifact, companion_record = companion
                    try:
                        lines, metadata = extract_pdf_lines(
                            Path(companion_record["storage_path"]),
                            expected_sha256=companion_record.get("sha256"),
                        )
                        nodes, detail = _parse_pdf(
                            document, lines, metadata, companion_record["artifact_id"]
                        )
                    except (KeyError, SourceTextError) as error:
                        raise StructureParsingError(
                            f"cannot parse companion artifact: {companion_artifact['artifact_key']}"
                        ) from error
                    if nodes:
                        counts["documents_parsed_from_companion_pdf"] += 1
                if not nodes and detail is not None:
                    counts["documents_without_structure"] += 1

            if nodes:
                counts["documents_parsed"] += 1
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
