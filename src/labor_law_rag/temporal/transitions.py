"""Tạo ứng viên tiền nhiệm/kế nhiệm và ứng viên điều chỉnh khoảng theo hướng thận trọng."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from itertools import groupby, pairwise
from pathlib import Path
from typing import Any

from labor_law_rag.cross_document.provision_targets import (
    resolved_repeal_provision_scope,
    target_scope_resolved,
)
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line
from labor_law_rag.temporal.processing_scope import load_processing_scope
from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate
from labor_law_rag.temporal.reconstruct import (
    _COMPOSED_VERSION_KIND,
    _SOURCE_DATE_STATUSES,
    _load_adjudicated_candidates,
    _provision_id,
)
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)


class TransitionCandidateError(ValueError):
    """Đầu vào chuyển tiếp không nhất quán với các lượt chạy thượng nguồn đã xác minh."""


# ponytail: một cặp ngoặc kép; cần parser trích dẫn lồng nhau trước khi mở rộng.
_FULL_REPLACEMENT = re.compile(
    r"""^(?:(?!'')[^“”"])*?(?:như\s+sau\b\s*[:;]?|bằng|:)\s*(?:[“"]|'')"""
    r"""(?P<body>(?:(?!'')[^“”"])+)(?:[”"]|'')\s*[;.]?\s*$""",
    re.IGNORECASE | re.DOTALL,
)
_TEXT_REPLACEMENT = re.compile(
    r"""^\s*(?:Sửa\s+đổi(?:\s*,\s*bổ\s+sung)?\s+[^“”"']+?như\s+sau\s*:\s*)?"""
    r"""(?P<instruction>Thay\s+thế\s+cụm\s+từ\s*(?:[“"]|'')"""
    r"""(?P<old>(?:(?!'')[^“”"])+)(?:[”"]|'')\s+bằng\s+cụm\s+từ\s*(?:[“"]|'')"""
    r"""(?P<new>(?:(?!'')[^“”"])+)(?:[”"]|'')\s*\.?)[\s.]*$""",
    re.IGNORECASE,
)


def _text_replacement_instruction(text: str) -> dict | None:
    """Nhận đúng một lệnh thay cụm từ, giữ offset trong node nguồn."""
    match = _TEXT_REPLACEMENT.fullmatch(text)
    if match is None:
        return None
    return {
        "old_text": " ".join(match["old"].split()),
        "new_text": " ".join(match["new"].split()),
        "source_span_start": match.start("instruction"),
        "source_span_end": match.end("instruction"),
    }


def _apply_text_replacement(text: str, instruction: dict) -> str | None:
    """Chỉ dựng nội dung khi cụm từ cũ xuất hiện duy nhất trong tiền nhiệm."""
    old = instruction["old_text"]
    if not old or text.count(old) != 1:
        return None
    return text.replace(old, instruction["new_text"], 1)


_CLAUSE_LABEL = re.compile(
    r"^(?P<label>\d+[a-zđ]?)\s*(?:[.)]\s*|-\s*(?!\s*\d))(?P<text>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_POINT_LABEL = re.compile(r"^(?P<label>[a-zđ])\s*[.)]\s*(?P<text>.+)$", re.IGNORECASE | re.DOTALL)
_CLAUSE_MARKER = re.compile(
    r"(?<!\S)(?P<label>\d+[a-zđ]?)\s*(?:[.)](?!\d)\s*|-\s*(?!\s*\d))", re.IGNORECASE
)
_OUTPUTS = (
    "addition_version_candidates.jsonl",
    "provision_transition_candidates.jsonl",
    "successor_version_candidates.jsonl",
    "interval_adjustment_candidates.jsonl",
)


_ARTICLE_LABEL = re.compile(r"^Điều\s*(?P<label>\d+[a-zđ]?)(?=\s|[.:])\s*[.:]?", re.IGNORECASE)
_SECTION_LABEL = re.compile(r"^(?:Mục\s+)?(?P<label>[IVXLCDM]+)\s*[.:]\s*", re.IGNORECASE)
_LEGISLATIVE_INSTRUCTION = re.compile(
    r"^\s*(?P<label>\d+[a-zđ]?|[a-zđ])\s*[.)]\s*"
    r"(?:Bãi\s+bỏ|Sửa(?:\s+đổi)?)\s+(?:khoản|điểm)\b",
    re.IGNORECASE,
)


def _has_composed_base_version(base_versions: dict, provision_id: str) -> bool:
    """Cho biết phiên bản nền của provision được tổng hợp từ hậu duệ hay không.

    Chỉ khi phiên bản nền đã bao phủ toàn bộ cây con thì việc thay thế toàn văn mới
    so sánh được với trích dẫn trong văn bản sửa đổi. Nếu phiên bản nền chỉ là
    direct_content của node cha thì node con vẫn nằm ngoài phạm vi và phải giữ
    nguyên rào TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE.
    """
    versions = base_versions.get(provision_id) or []
    return len(versions) == 1 and versions[0].get("version_kind") == _COMPOSED_VERSION_KIND


def _extracted(text: str, source_span_start: int, source_span_end: int) -> dict:
    text = " ".join(text.strip().split()).rstrip(";").strip()
    if not text:
        return {"status": "EMPTY_REPLACEMENT_CONTENT"}
    return {
        "status": "FULL_REPLACEMENT_EXTRACTED",
        "text_normalized": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "source_span_start": source_span_start,
        "source_span_end": source_span_end,
    }


def _addition_lifecycle_blockers(
    addition: dict, target_rows: list[dict], action_dates: dict
) -> list[dict]:
    """Chặn hành vi đồng thời/sau có phạm vi chưa rõ hoặc giao với quy định mới."""
    blockers = []
    target_key = tuple(addition["structure_key"])
    for row in target_rows:
        if (
            row["target_document_id"] != addition["target_document_id"]
            or row["source_action_candidate_id"] == addition["source_action_candidate_id"]
        ):
            continue
        date = action_dates.get((row["source_action_candidate_id"], row["target_document_id"]))
        if date and date < addition["effective_date"]:
            continue
        complete_scope = [
            tuple(scope)
            for scope in (row.get("complete_scope_keys") or [])
            if isinstance(scope, list) and all(isinstance(part, str) for part in scope)
        ]
        scope_overlaps = any(
            scope == target_key[: len(scope)] or target_key == scope[: len(target_key)]
            for scope in complete_scope
        )
        if row.get("target_scope_kind") == "AGGREGATE_CONTEXT" and target_scope_resolved(row):
            continue
        if not target_scope_resolved(row):
            if complete_scope and not scope_overlaps:
                continue
            reason = (
                "OVERLAPPING_ACTION_REQUIRES_CHAIN"
                if scope_overlaps
                else "OTHER_ACTION_SCOPE_UNRESOLVED"
            )
        elif row.get("target_scope_kind") == "DOCUMENT" or any(
            tuple(r["structure_key"]) == target_key[: len(r["structure_key"])]
            or target_key == tuple(r["structure_key"])[: len(target_key)]
            for r in row["parsed_references"]
        ):
            reason = "OVERLAPPING_ACTION_REQUIRES_CHAIN"
        else:
            continue
        blockers.append(
            {
                "source_action_candidate_id": row["source_action_candidate_id"],
                "reason": reason,
                "effective_date": date,
            }
        )
    return blockers


def _addition_document_ending(
    addition: dict, blockers: list[dict], target_rows: list[dict]
) -> dict | None:
    """Chỉ nối một lệnh chấm dứt toàn văn bản duy nhất, sau ngày khởi tạo đã biết."""
    if len(blockers) != 1:
        return None
    blocker = blockers[0]
    date = blocker.get("effective_date")
    if not isinstance(date, str) or date <= addition["effective_date"]:
        return None
    rows = [
        row
        for row in target_rows
        if row["source_action_candidate_id"] == blocker["source_action_candidate_id"]
        and row["target_document_id"] == addition["target_document_id"]
    ]
    if len(rows) != 1:
        return None
    row = rows[0]
    if (
        row.get("target_scope_kind") != "DOCUMENT"
        or row.get("document_scope_operation") not in {"REPEAL", "REPLACE"}
        or row.get("action_type") != row.get("document_scope_operation")
        or row.get("resolution_status") != "EXACT_DOCUMENT_SCOPE"
        or not target_scope_resolved(row)
    ):
        return None
    return row


def _same_date_old_version_ending(events: list[dict]) -> dict | None:
    """Lệnh bãi bỏ xác minh được cận cuối trạng thái cũ; không chọn trạng thái mới cùng ngày."""
    if (
        len(events) < 2
        or len({(e.get("provision_id"), e.get("effective_date")) for e in events}) != 1
    ):
        return None
    endings = [
        event
        for event in events
        if (
            event.get("action_type") == "REPEAL"
            and event.get("content_status") == "REPEAL_END_ONLY"
            and event.get("target_resolution_status") in {"EXACT_UNIQUE", "EXACT_DOCUMENT_SCOPE"}
            and event.get("reference_scope_complete") is True
            and isinstance(event.get("effective_date"), str)
            and event.get("successor_version_id") is None
        )
    ]
    return endings[0] if len(endings) == 1 else None


def _same_source_replacement_duplicates(events: list[dict], actions: dict) -> bool:
    """Chỉ gộp biểu diễn cha/con cùng văn bản, cùng nội dung thay thế đầy đủ."""
    if not events or any(
        e.get("content_status") != "FULL_REPLACEMENT_EXTRACTED" or not e.get("successor_version_id")
        for e in events
    ):
        return False
    signatures = {
        (
            actions[e["source_action_candidate_id"]][0]
            .get("asserting_document", {})
            .get("document_id"),
            e["action_type"],
            e["successor_version_id"],
        )
        for e in events
    }
    return len(signatures) == 1 and next(iter(signatures))[0] is not None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _separate_replacement_quotes(text: str) -> list[re.Match]:
    """Chỉ nhận chuỗi khép kín gồm nhiều trích dẫn, không có chỉ dẫn xen giữa."""
    header = re.match(
        r"""^(?:(?!'')[^“”"])*?(?:như\s+sau\b\s*[:;]?|bằng|:)\s*""",
        text,
        re.IGNORECASE,
    )
    if header is None:
        return []
    # Dùng match trên chuỗi gốc để các offset luôn trỏ về bằng chứng nguồn.
    quotes = list(
        re.compile(r"""(?:[“"]|'')(?P<body>(?:(?!'')[^“”"])+)(?:[”"]|'')""").finditer(
            text, header.end()
        )
    )
    if len(quotes) < 2:
        return []
    offset = header.end()
    for quote in quotes:
        if text[offset : quote.start()].strip(" \t\n;,."):
            return []
        offset = quote.end()
    return [] if text[offset:].strip(" \t\n;,.") else quotes


def _action_local_content(text: str, item: dict) -> str:
    """Cô lập trích dẫn của hành vi, giữ chiều dài và offset bằng khoảng trắng."""
    start = item.get("source_context_start")
    action_start = item.get("source_span_start")
    if not isinstance(start, int) or not isinstance(action_start, int):
        return text
    if not 0 <= start <= action_start < len(text):
        return text
    header = re.match(
        r"""(?:[”"]\s*)?(?P<header>(?:\d+\s*[.)-]\s*)?"""
        r"""(?:(?:Điều|Khoản|Điểm)[^“”"']*?\s+được\s+)?"""
        r"""(?:Sửa\s*đổi(?:\s*,?\s*bổ\s*sung)?|Bổ\s*sung|Thay\s*thế))"""
        r"""[^“”"']*?(?:như\s+sau\s*:|:)\s*(?=[“"]|'')""",
        text[start:],
        re.IGNORECASE,
    )
    if header is None or not start <= action_start < start + header.end():
        return text
    position = start + header.end()
    quote = re.compile(r"""(?:[“"]|'')(?:(?!'')[^“”"])+(?:[”"]|'')""")
    end = None
    while match := quote.match(text, position):
        end = match.end()
        separator = re.match(r"[\s;,.]*", text[end:])
        position = end + (separator.end() if separator is not None else 0)
    if end is None:
        return text
    if position < len(text) and not re.match(
        r"(?:\d+\s*[.)-]\s*)?(?:(?:Điều|Khoản|Điểm)[^“”\"']*?\s+được\s+)?"
        r"(?:Sửa\s*đổi|Bổ\s*sung|Bãi\s*bỏ|Thay\s*thế)\b",
        text[position:],
        re.IGNORECASE,
    ):
        return text
    content_start = start + header.start("header")
    return " " * content_start + text[content_start:end] + " " * (len(text) - end)


def _replacement_content(
    direct_content: str,
    structure_key: list[str],
    *,
    allow_article: bool = False,
    article_reference: str | None = None,
) -> dict:
    # Cấp lá không phụ thuộc độ sâu: cấu trúc cũ có thêm Phần/Mục.
    leaf_kind = structure_key[-1].split(":", 1)[0] if structure_key else None
    if leaf_kind not in {"ARTICLE", "CLAUSE", "POINT"}:
        return {"status": "REPLACEMENT_LABEL_MISMATCH"}
    if leaf_kind == "ARTICLE" and not allow_article:
        return {"status": "ARTICLE_REQUIRES_STRUCTURAL_REPARSE"}
    match = _FULL_REPLACEMENT.search(direct_content)
    if not match:
        extracted = []
        for quote in _separate_replacement_quotes(direct_content):
            prefix = "như sau: "
            result = _replacement_content(
                prefix + quote.group(), structure_key, allow_article=allow_article
            )
            if result["status"] in {
                "FULL_REPLACEMENT_EXTRACTED",
                "LEGISLATIVE_INSTRUCTION_REQUIRES_RECONSTRUCTION",
            }:
                if result["status"] == "FULL_REPLACEMENT_EXTRACTED":
                    shift = quote.start() - len(prefix)
                    result["source_span_start"] += shift
                    result["source_span_end"] += shift
                extracted.append(result)
        if len(extracted) == 1:
            return extracted[0]
        return {"status": "NO_FULL_REPLACEMENT_QUOTE"}
    body = " ".join(match["body"].strip().split()).rstrip(";").strip()
    expected = structure_key[-1].split(":", 1)[1].casefold()
    instruction = _LEGISLATIVE_INSTRUCTION.match(body)
    if instruction:
        return {
            "status": "LEGISLATIVE_INSTRUCTION_REQUIRES_RECONSTRUCTION"
            if leaf_kind in {"CLAUSE", "POINT"} and instruction["label"].casefold() == expected
            else "REPLACEMENT_LABEL_MISMATCH"
        }
    source_span_start = match.start("body")
    source_span_end = match.end("body")
    if leaf_kind == "ARTICLE":
        article_match = _ARTICLE_LABEL.match(body)
        if article_match is None:
            header = direct_content[: match.start("body")].rstrip(" \t\n“\"'")
            target = r"Điều\s+" + re.escape(expected)
            # Chỉ dùng dẫn chiếu nguyên văn từ action đã resolve, không bỏ tùy ý phần đuôi.
            if article_reference and re.match(
                target + r"\s+(?:của\s+)?(?:Nghị\s+định|Thông\s+tư|Luật|Bộ\s+luật)\b",
                article_reference,
                re.IGNORECASE,
            ):
                target = re.escape(article_reference)
            whole_article = re.fullmatch(
                r"\s*(?:Sửa\s*đổi(?:\s*,?\s*bổ\s*sung)?\s+"
                + target
                + r"|"
                + target
                + r"\s+được\s+sửa\s*đổi(?:\s*,?\s*bổ\s*sung)?)\s*(?:như\s+sau\s*)?:\s*",
                header,
                re.IGNORECASE,
            )
            if whole_article and not re.match(r"Điều\b", body, re.IGNORECASE):
                return _extracted(body, source_span_start, source_span_end)
        if not article_match or article_match["label"].casefold() != expected:
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        return _extracted(body, source_span_start, source_span_end)
    label_match = (_POINT_LABEL if leaf_kind == "POINT" else _CLAUSE_LABEL).match(body)
    if leaf_kind == "POINT" and _POINT_LABEL.match(body):
        markers = list(re.finditer(r"(?<!\S)([a-zđ])\)\s+", match["body"], re.IGNORECASE))
        if len({m[1].casefold() for m in markers}) != len(markers):
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        for index, marker in enumerate(markers):
            if marker[1].casefold() == expected:
                end = markers[index + 1].start() if index + 1 < len(markers) else len(match["body"])
                return _extracted(
                    match["body"][marker.end() : end],
                    match.start("body") + marker.start(),
                    match.start("body") + end,
                )
        return {"status": "REPLACEMENT_LABEL_MISMATCH"}
    if leaf_kind == "CLAUSE" or not label_match or label_match["label"].casefold() != expected:
        if leaf_kind != "CLAUSE":
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        raw_body = match["body"]
        article_match = _ARTICLE_LABEL.match(body)
        section_match = _SECTION_LABEL.match(body)
        if section_match and (
            f"SECTION:{section_match['label'].casefold()}" not in structure_key
            or not re.search(
                rf"\bmục\s+{re.escape(section_match['label'])}\b",
                direct_content[: match.start("body")],
                re.IGNORECASE,
            )
        ):
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        markers = []
        depth = offset = 0
        for marker in _CLAUSE_MARKER.finditer(raw_body):
            for character in raw_body[offset : marker.start()]:
                if character == "(":
                    depth += 1
                elif character == ")":
                    # Dấu a), b) không đóng ngoặc của cụm chú thích đến sau.
                    depth = max(0, depth - 1)
            offset = marker.start()
            if (
                depth == 0
                and raw_body[:offset].strip().casefold() != "điều"
                and not re.search(r"\bví\s+dụ\s*$", raw_body[:offset], re.IGNORECASE)
            ):
                markers.append(marker)
        if not article_match and not section_match and not label_match:
            header = direct_content[: match.start("body")]
            if (
                not markers
                and not _POINT_LABEL.match(body)
                and re.search(rf"\bkhoản\s+{re.escape(expected)}\b", header, re.IGNORECASE)
            ):
                return _extracted(body, source_span_start, source_span_end)
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        if article_match and f"ARTICLE:{article_match['label'].casefold()}" not in structure_key:
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        if len({marker["label"].casefold() for marker in markers}) != len(markers):
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        selected = next(
            (marker for marker in markers if marker["label"].casefold() == expected),
            None,
        )
        if selected is None:
            return {"status": "REPLACEMENT_LABEL_MISMATCH"}
        next_marker = next(
            (marker for marker in markers if marker.start() > selected.start()),
            None,
        )
        text = raw_body[selected.end() : next_marker.start() if next_marker else None]
        source_span_start += selected.start()
        source_span_end = match.start("body") + (
            next_marker.start() if next_marker else len(raw_body)
        )
    else:
        text = label_match["text"]
    return _extracted(text, source_span_start, source_span_end)


_MAX_ASSEMBLED_CHILDREN = 20


def _assembled_direct_content(
    node: dict, children_by_parent: dict[str, list[dict]]
) -> tuple[str, int]:
    """Nối thêm nội dung các node con liền sau khi trích dẫn thay thế bị cắt cụt.

    Structural parser đôi khi tách một danh sách (a), b), c)... nằm BÊN TRONG
    trích dẫn thay thế thành các node con riêng thay vì giữ trong direct_content
    của node cha, khiến _FULL_REPLACEMENT không tìm thấy dấu đóng ngoặc kép.
    Hàm này thử nối thêm nội dung các node con theo đúng thứ tự node_order cho
    tới khi _FULL_REPLACEMENT khớp được hoặc hết node con (giới hạn
    _MAX_ASSEMBLED_CHILDREN để tránh nối tràn lan node không liên quan).
    Không thay đổi hành vi với các node đã trích dẫn đầy đủ trong direct_content
    gốc, vì chỉ được gọi sau khi _FULL_REPLACEMENT thất bại trên văn bản gốc.
    """
    text = node.get("direct_content")
    if not isinstance(text, str):
        return "", 0
    if _FULL_REPLACEMENT.search(text):
        return text, 0
    node_id = node.get("node_candidate_id")
    children = sorted(
        children_by_parent.get(node_id, []) if isinstance(node_id, str) else [],
        key=lambda child: child.get("node_order", 0),
    )
    used = 0
    for child in children[:_MAX_ASSEMBLED_CHILDREN]:
        child_content = child.get("direct_content")
        if not isinstance(child_content, str):
            break
        child_node_type = child.get("node_type")
        label_pattern = (
            {"POINT": _POINT_LABEL, "CLAUSE": _CLAUSE_LABEL}.get(child_node_type)
            if isinstance(child_node_type, str)
            else None
        )
        label = (
            label_pattern.match(child_content) if label_pattern and child.get("label_raw") else None
        )
        if (
            label_pattern
            and child.get("label_raw")
            and (label is None or label["label"].casefold() != child["label_raw"].casefold())
            and not _FULL_REPLACEMENT.search(child_content)
        ):
            # Node con có thể giữ nguyên mệnh đề hành động nhưng mất nhãn cấu trúc;
            # chỉ nhận khi chính node đó đã có quote đầy đủ để bước sau kiểm tra nhãn.
            return node["direct_content"], 0
        text = text + " " + child_content
        used += 1
        if _FULL_REPLACEMENT.search(text):
            break
    return text, used


def _supports_multi_clause_replacement(
    direct_content: str,
    provision_keys: dict[str, set[tuple[str, ...]]],
    *,
    provision_id: str | None = None,
) -> bool:
    keys = [next(iter(keys)) for keys in provision_keys.values() if len(keys) == 1]
    if (
        len(keys) != len(provision_keys)
        or len(keys) < 2
        or any(len(key) not in {2, 3} for key in keys)
        or len({key[0] for key in keys}) != 1
    ):
        return False
    point_parents = {key[:2] for key in keys if len(key) == 3}
    if len(point_parents) > 1:
        return False
    quotes = _separate_replacement_quotes(direct_content)
    contents = [_replacement_content(direct_content, list(key)) for key in keys]
    if any(
        content["status"]
        not in {"FULL_REPLACEMENT_EXTRACTED", "LEGISLATIVE_INSTRUCTION_REQUIRES_RECONSTRUCTION"}
        for content in contents
    ):
        return False
    spans = sorted(
        (c["source_span_start"], c["source_span_end"])
        for c in contents
        if c["status"] == "FULL_REPLACEMENT_EXTRACTED"
    )
    # Một khối có thể chứa nhiều Khoản; không bỏ qua khối chưa gắn với target nào.
    if any(
        not any(quote.start("body") <= start < end <= quote.end("body") for start, end in spans)
        and not (
            (instruction := _LEGISLATIVE_INSTRUCTION.match(quote["body"]))
            and any(
                key[-1].split(":", 1)[1].casefold() == instruction["label"].casefold()
                and content["status"] == "LEGISLATIVE_INSTRUCTION_REQUIRES_RECONSTRUCTION"
                for key, content in zip(keys, contents)
            )
        )
        for quote in quotes
    ):
        return False
    selected = (
        [contents[list(provision_keys).index(provision_id)]]
        if provision_id in provision_keys
        else contents
    )
    return all(c["status"] == "FULL_REPLACEMENT_EXTRACTED" for c in selected) and all(
        left[1] <= right[0] for left, right in pairwise(spans)
    )


def _unique_child_replacement(
    source: dict,
    children: list[dict],
    provision_id: str,
    key: list[str],
    row: dict,
    effective_date: str | None,
    child_targets: dict,
) -> tuple[dict, dict] | None:
    """Gắn mệnh đề cha với đúng lệnh con đã resolve, không ghép các sửa đổi từng phần."""
    text = source.get("direct_content", "")
    if (
        not effective_date
        or row["resolution_status"] != "EXACT_UNIQUE"
        or row["action_type"] not in {"AMEND", "REPLACE"}
        or not re.search(r"\bnhư\s+sau\s*:\s*$", text, re.IGNORECASE)
        or re.search(r"[“”\"]|''", text)
    ):
        return None
    matches = []
    for child in children:
        if child.get("artifact_id") != source.get("artifact_id"):
            continue
        for target, date in child_targets.get(child["node_candidate_id"], []):
            if (
                target["resolution_status"] != "EXACT_UNIQUE"
                or target["action_type"] != row["action_type"]
                or target["target_document_id"] != row["target_document_id"]
                or target["candidate_provision_ids"] != [provision_id]
                or date != effective_date
            ):
                continue
            content = _replacement_content(child.get("direct_content", ""), key)
            if content["status"] == "FULL_REPLACEMENT_EXTRACTED":
                matches.append((child, content))
    return matches[0] if len(matches) == 1 else None


def _is_no_content_change(current_version_id: str, event: dict) -> bool:
    return (
        event.get("content_status")
        in {"FULL_REPLACEMENT_EXTRACTED", "FULL_TEXT_REPLACEMENT_EXTRACTED"}
        and event.get("successor_version_id") == current_version_id
    )


def _predecessor_effectivity_status(
    base_start: str, effective_date: str, *, is_base_version: bool
) -> str:
    if is_base_version and effective_date == base_start:
        return "NEVER_EFFECTIVE"
    return "ACTIVE_BEFORE_ACTION"


def _load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                item = json.loads(line)
            except json.JSONDecodeError as error:
                raise TransitionCandidateError(f"invalid JSON at {path}:{line_number}") from error
            if not isinstance(item, dict):
                raise TransitionCandidateError(f"invalid record at {path}:{line_number}")
            rows.append(item)
    return rows


def build_transition_candidates(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    adjudication_dir: str | Path,
    reconstruction_dir: str | Path,
    provision_targets_dir: str | Path,
    output_dir: str | Path,
    *,
    review_resolution_path: str | Path | None = None,
) -> dict:
    """Ghi các ứng viên chuyển tiếp; không ứng viên nào được thăng hạng để dùng làm quy phạm."""

    started_at = _utc_now()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    input_gate = reconciliation_gate(
        catalog_path,
        identity_dir,
        structure_dir,
        relations_dir,
        legal_candidates_dir,
        action_targets_dir,
        output_dir / "input_gate.json",
        adjudication_dir,
        reconstruction_dir,
        provision_targets_dir,
    )
    resolution = (
        load_resolution(
            review_resolution_path,
            snapshot_cutoff=input_gate["snapshot_cutoff"],
            catalog_sha256=input_gate["catalog_sha256"],
        )
        if review_resolution_path is not None
        else None
    )
    target_rows: list[dict[str, Any]] = _load_jsonl(
        Path(provision_targets_dir) / "action_provision_targets.jsonl"
    )
    processing_binding = input_gate["output_sha256"].get("temporal_processing_scope")
    processing_scope = (
        load_processing_scope(
            processing_binding["path"], input_gate["catalog_sha256"], input_gate["output_sha256"]
        )
        if processing_binding is not None
        else None
    )
    original_target_count = len(target_rows)
    if processing_scope is not None:
        selected_provisions = {
            pid
            for node_id in processing_scope["node_ids"] - processing_scope["context_only_node_ids"]
            if (pid := _provision_id(node_id)) is not None
        }
        target_rows = [
            {
                **row,
                "candidate_provision_ids": [
                    pid for pid in row["candidate_provision_ids"] if pid in selected_provisions
                ],
            }
            for row in target_rows
            if (row["source_action_candidate_id"], row["target_document_id"])
            in processing_scope["action_pairs"]
        ]
    actions = {
        item["subject_id"]: (item, decision)
        for item, decision in _load_adjudicated_candidates(Path(adjudication_dir))[1]
    }
    action_nodes_needed = {
        actions[row["source_action_candidate_id"]][0]["asserting_node_candidate_id"]
        for row in target_rows
    }
    target_node_ids = {
        node_id
        for row in target_rows
        for reference in row.get("parsed_references", [])
        for node_id in reference.get("source_node_candidate_ids", [])
    }
    target_node_ids.update(
        node_id for row in target_rows for node_id in row.get("scope_node_candidate_ids", [])
    )
    scoped_target_nodes = {}
    action_nodes = {}
    target_nodes_with_children = set()
    action_node_children: dict[str, list[dict]] = defaultdict(list)
    structure_path = Path(structure_dir) / "structure_candidates.jsonl"
    with structure_path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                node = json.loads(line)
            except json.JSONDecodeError as error:
                raise TransitionCandidateError(
                    f"invalid structure JSON at {structure_path}:{line_number}"
                ) from error
            node_id = node.get("node_candidate_id")
            if node_id in action_nodes_needed:
                action_nodes[node_id] = node
            if node_id in target_node_ids:
                scoped_target_nodes[node_id] = node
            parent_id = node.get("parent_node_candidate_id")
            if parent_id in target_node_ids:
                target_nodes_with_children.add(parent_id)
            if parent_id in action_nodes_needed:
                action_node_children[parent_id].append(node)

    reconstruction_dir = Path(reconstruction_dir)
    reconstructed_actions = {
        (item["source_action_candidate_id"], item["target_entity_id"]): item
        for item in _load_jsonl(reconstruction_dir / "legislative_actions.jsonl")
    }
    needed_provisions = {
        provision_id for row in target_rows for provision_id in row["candidate_provision_ids"]
    }
    child_targets = defaultdict(list)
    for target in target_rows:
        candidate_id = target["source_action_candidate_id"]
        child_action = reconstructed_actions.get((candidate_id, target["target_document_id"]))
        if child_action:
            child_targets[actions[candidate_id][0]["asserting_node_candidate_id"]].append(
                (target, child_action["effective_date"])
            )
    base_versions: dict[str, list[dict]] = defaultdict(list)
    with (reconstruction_dir / "provision_versions.jsonl").open(encoding="utf-8") as file:
        for line in file:
            item = json.loads(line)
            if item["provision_id"] in needed_provisions:
                base_versions[item["provision_id"]].append(item)
    base_version_ids = {
        version["version_id"] for versions in base_versions.values() for version in versions
    }
    base_intervals: dict[str, list[dict]] = defaultdict(list)
    with (reconstruction_dir / "effectivity_intervals.jsonl").open(encoding="utf-8") as file:
        for line in file:
            item = json.loads(line)
            if item["version_id"] in base_version_ids:
                base_intervals[item["version_id"]].append(item)

    events_by_provision: dict[str, list[dict]] = defaultdict(list)
    successors = {}
    additions = []
    counts = Counter(
        action_document_targets=len(target_rows),
        target_rows_outside_processing_scope=original_target_count - len(target_rows),
    )
    for row in target_rows:
        if row.get("target_scope_kind") == "AGGREGATE_CONTEXT":
            counts["aggregate_context_rows"] += 1
            counts["aggregate_context_incomplete"] += not target_scope_resolved(row)
            continue
        if row.get("target_scope_kind") == "DOCUMENT":
            row = {
                **row,
                "parsed_references": [
                    {
                        "structure_key": scoped_target_nodes[nid]["structure_path"],
                        "source_node_candidate_ids": [nid],
                    }
                    for nid in row.get("scope_node_candidate_ids", [])
                    if nid in scoped_target_nodes
                    and _provision_id(nid) in row["candidate_provision_ids"]
                ],
            }
        action_key = (row["source_action_candidate_id"], row["target_document_id"])
        action = reconstructed_actions.get(action_key)
        if action is None:
            raise TransitionCandidateError(f"missing reconstructed action: {action_key}")
        item, _ = actions[row["source_action_candidate_id"]]
        asserting_node_id = item["asserting_node_candidate_id"]
        source_node = action_nodes.get(asserting_node_id)
        if source_node and isinstance(source_node.get("direct_content"), str):
            source_node = source_node | {
                "direct_content": _action_local_content(source_node["direct_content"], item)
            }
        if row["action_type"] == "ADD":
            for anchor in row.get("addition_anchors", []):
                key = anchor["new_structure_key"]
                existing = [r for r in row["parsed_references"] if r["structure_key"] == key]
                content = {"status": "SOURCE_CONTENT_MISSING"}
                if not key[0].startswith("ARTICLE:"):
                    content = {"status": "LEGACY_ADDITION_CONTENT_UNSUPPORTED"}
                elif source_node and isinstance(source_node.get("direct_content"), str):
                    content = _replacement_content(
                        source_node["direct_content"], key, allow_article=True
                    )
                reason = (
                    "ANCHOR_NOT_UNIQUE"
                    if anchor["resolution_status"]
                    not in {"EXACT_ANCHOR_MATCH", "EXACT_DOCUMENT_ANCHOR"}
                    or (
                        anchor["resolution_status"] == "EXACT_DOCUMENT_ANCHOR"
                        and not target_scope_resolved(row)
                    )
                    else "TARGET_ALREADY_EXISTS"
                    if any(r["source_node_candidate_ids"] for r in existing)
                    else "ACTION_DATE_UNKNOWN"
                    if not action["effective_date"]
                    else content["status"]
                    if content["status"] != "FULL_REPLACEMENT_EXTRACTED"
                    else "PENDING_ADDITION_LIFECYCLE_RECONCILIATION"
                )
                provision_id = _stable_id("added-provision", row["target_document_id"], *key)
                additions.append(
                    {
                        "provision_id": provision_id,
                        "target_document_id": row["target_document_id"],
                        "structure_key": key,
                        "source_action_candidate_id": row["source_action_candidate_id"],
                        "source_adjudication_id": row["source_adjudication_id"],
                        "addition_anchor": anchor,
                        "reference_scope_complete": row.get("reference_scope_complete"),
                        "effective_date": action["effective_date"],
                        "version_id": _stable_id(
                            "provision-version", provision_id, content["content_hash"]
                        )
                        if content.get("content_hash")
                        else None,
                        "text_normalized": content.get("text_normalized"),
                        "content_hash": content.get("content_hash"),
                        "source_span_start": content.get("source_span_start"),
                        "source_span_end": content.get("source_span_end"),
                        "artifact_id": source_node.get("artifact_id") if source_node else None,
                        "artifact_locator": source_node.get("source_locator")
                        if source_node
                        else None,
                        "status": reason,
                        "verification_status": "CANDIDATE",
                    }
                )
        provision_keys = defaultdict(set)
        provision_nodes = defaultdict(set)
        for reference in row.get("parsed_references", []):
            key = tuple(reference["structure_key"])
            for node_id in reference.get("source_node_candidate_ids", []):
                provision_id = _provision_id(node_id)
                provision_keys[provision_id].add(key)
                provision_nodes[provision_id].add(node_id)
        for provision_id in row["candidate_provision_ids"]:
            repeal_scope = resolved_repeal_provision_scope(row, provision_id)
            multi_clause_replacement = (
                row["resolution_status"] == "EXACT_UNIQUE"
                and row["action_type"] in {"AMEND", "REPLACE"}
                and isinstance(source_node, dict)
                and isinstance(source_node.get("direct_content"), str)
                and _supports_multi_clause_replacement(
                    _assembled_direct_content(source_node, action_node_children)[0],
                    provision_keys,
                    provision_id=provision_id,
                )
            )
            evidence_source = source_node
            keys = provision_keys[provision_id]
            node_ids = provision_nodes[provision_id]
            composed_base = _has_composed_base_version(base_versions, provision_id)
            allow_article = composed_base or not (node_ids & target_nodes_with_children)
            content: dict[str, Any] = {"status": "TARGET_NOT_EXACT"}
            document_end = (
                row.get("target_scope_kind") == "DOCUMENT"
                and row.get("document_scope_operation") in {"REPEAL", "REPLACE"}
                and row["action_type"] == row["document_scope_operation"]
                and target_scope_resolved(row)
            )
            if document_end:
                content = {"status": "REPEAL_END_ONLY"}
            elif row.get("target_scope_kind") == "DOCUMENT":
                content = {"status": "DOCUMENT_TEXT_EDIT_REQUIRES_CONTENT_RECONSTRUCTION"}
            elif row["resolution_status"] != "EXACT_UNIQUE" and repeal_scope is None:
                content = {"status": f"TARGET_{row['resolution_status']}"}
            elif len(keys) != 1 or (
                len(row["candidate_provision_ids"]) != 1
                and row["action_type"] != "REPEAL"
                and not multi_clause_replacement
            ):
                content = {"status": "MULTI_PROVISION_ACTION"}
            elif (
                any(node_id in target_nodes_with_children for node_id in node_ids)
                and not composed_base
            ):
                content = {"status": "TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE"}
            elif row["action_type"] == "REPEAL":
                content = {"status": "REPEAL_END_ONLY"}
            elif row["action_type"] not in {"AMEND", "REPLACE"}:
                content = {"status": f"UNSUPPORTED_ACTION_{row['action_type']}"}
            elif source_node is None or not isinstance(source_node.get("direct_content"), str):
                content = {"status": "SOURCE_CONTENT_MISSING"}
            else:
                content = _replacement_content(
                    source_node["direct_content"],
                    list(next(iter(keys))),
                    allow_article=allow_article,
                    article_reference=(item.get("target_references_raw") or [None])[0]
                    if len(item.get("target_references_raw") or []) == 1
                    else None,
                )
                if content["status"] != "FULL_REPLACEMENT_EXTRACTED":
                    assembled_text, assembled_child_count = _assembled_direct_content(
                        source_node, action_node_children
                    )
                    if assembled_child_count:
                        assembled_content = _replacement_content(
                            assembled_text,
                            list(next(iter(keys))),
                            allow_article=allow_article,
                        )
                        if assembled_content["status"] == "FULL_REPLACEMENT_EXTRACTED":
                            assembled_content["assembled_child_count"] = assembled_child_count
                            content = assembled_content
            if (
                source_node
                and len(keys) == 1
                and content["status"] in {"NO_FULL_REPLACEMENT_QUOTE", "MULTI_PROVISION_ACTION"}
            ):
                child_match = _unique_child_replacement(
                    source_node,
                    action_node_children.get(asserting_node_id, []),
                    provision_id,
                    list(next(iter(keys))),
                    row,
                    action["effective_date"],
                    child_targets,
                )
                if child_match:
                    evidence_source, content = child_match
            text_instruction = None
            if (
                content["status"] == "NO_FULL_REPLACEMENT_QUOTE"
                and len(keys) == 1
                and source_node is not None
            ):
                text_instruction = _text_replacement_instruction(source_node["direct_content"])
                if text_instruction is not None:
                    content = {"status": "TEXT_REPLACEMENT_INSTRUCTION"}
            successor_id = None
            if content["status"] == "FULL_REPLACEMENT_EXTRACTED" and evidence_source is not None:
                successor_id = _stable_id(
                    "provision-version", provision_id, content["content_hash"]
                )
                # Offset của chuỗi ghép phải được chiếu về đúng từng node nguồn.
                child_count = content.get("assembled_child_count", 0)
                evidence_nodes = [evidence_source] + sorted(
                    action_node_children.get(asserting_node_id, []),
                    key=lambda node: node.get("node_order", 0),
                )[:child_count]
                evidence = []
                offset = 0
                for evidence_node in evidence_nodes:
                    length = len(evidence_node["direct_content"])
                    start = max(0, content["source_span_start"] - offset)
                    end = min(length, content["source_span_end"] - offset)
                    if start < end:
                        evidence.append(
                            {
                                "source_action_candidate_id": row["source_action_candidate_id"],
                                "source_adjudication_id": row["source_adjudication_id"],
                                "artifact_id": evidence_node["artifact_id"],
                                "artifact_locator": evidence_node["source_locator"],
                                "source_node_candidate_id": evidence_node["node_candidate_id"],
                                "source_content_sha256": evidence_node["source_content_sha256"],
                                "replacement_span_start": start,
                                "replacement_span_end": end,
                                "assembled_child_count": child_count,
                            }
                        )
                    offset += length + 1
                existing = successors.get(successor_id)
                if existing is None:
                    successors[successor_id] = {
                        "version_id": successor_id,
                        "provision_id": provision_id,
                        "text_raw": None,
                        "text_normalized": content["text_normalized"],
                        "content_hash": content["content_hash"],
                        "language": "vi",
                        "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT_CANDIDATE",
                        "evidence": evidence,
                        "verification_status": "CANDIDATE_CHAIN_UNRESOLVED",
                    }
                else:
                    existing["evidence"].extend(evidence)
            event = {
                "transition_candidate_id": _stable_id(
                    "provision-transition-candidate",
                    row["source_action_candidate_id"],
                    row["target_document_id"],
                    provision_id,
                ),
                "provision_id": provision_id,
                "action_id": action["action_id"],
                "source_action_candidate_id": row["source_action_candidate_id"],
                "source_adjudication_id": row["source_adjudication_id"],
                "action_type": row["action_type"],
                "effective_date": action["effective_date"],
                "target_resolution_status": row["resolution_status"],
                "target_scope_kind": row.get("target_scope_kind", "PROVISION"),
                "document_scope_operation": row.get("document_scope_operation"),
                "reference_scope_complete": row.get("reference_scope_complete"),
                "structure_keys": [list(key) for key in sorted(keys)],
                "content_status": content["status"],
                "successor_version_id": successor_id,
                "predecessor_version_id": None,
                "predecessor_effectivity_status": None,
                "chain_status": None,
                "artifact_id": row["artifact_id"],
                "artifact_locator": row["artifact_locator"],
                "verification_status": "CANDIDATE",
                "normative_transition_eligible": False,
            }
            if repeal_scope is not None:
                event.update(
                    target_resolution_status="EXACT_UNIQUE",
                    reference_scope_complete=True,
                    target_provision_scope=repeal_scope,
                    source_target_resolution_status=row["resolution_status"],
                    source_reference_scope_complete=row.get("reference_scope_complete"),
                )
            if text_instruction is not None and source_node is not None:
                event["text_replacement_instruction"] = text_instruction
                event["text_replacement_evidence"] = {
                    "source_action_candidate_id": row["source_action_candidate_id"],
                    "source_adjudication_id": row["source_adjudication_id"],
                    "artifact_id": source_node["artifact_id"],
                    "artifact_locator": source_node["source_locator"],
                    "source_node_candidate_id": source_node["node_candidate_id"],
                    "source_content_sha256": source_node["source_content_sha256"],
                    "replacement_span_start": text_instruction["source_span_start"],
                    "replacement_span_end": text_instruction["source_span_end"],
                    "assembled_child_count": 0,
                }
            events_by_provision[provision_id].append(event)
            counts[f"content_status:{content['status']}"] += 1
            if composed_base and content["status"] == "FULL_REPLACEMENT_EXTRACTED":
                counts["composed_base_version_unlocked"] += 1

    interval_adjustments = []
    for provision_id, events in events_by_provision.items():
        versions = base_versions[provision_id]
        unknown_date = any(event["effective_date"] is None for event in events)
        intervals = base_intervals[versions[0]["version_id"]] if len(versions) == 1 else []
        base_start = intervals[0].get("valid_from") if len(intervals) == 1 else None
        if (
            len(versions) != 1
            or len(intervals) != 1
            or intervals[0].get("start_bound_state") != "KNOWN"
            or not isinstance(base_start, str)
            or unknown_date
        ):
            if len(versions) != 1:
                status = "BLOCKED_BASE_VERSION_MISSING_OR_MULTIPLE"
            elif (
                len(intervals) != 1
                or intervals[0].get("start_bound_state") != "KNOWN"
                or not isinstance(base_start, str)
            ):
                status = "BLOCKED_BASE_INTERVAL_NOT_KNOWN"
            else:
                status = "BLOCKED_CHAIN_UNKNOWN_EFFECTIVE_DATE"
            for event in events:
                event["chain_status"] = status
            continue
        base_version_id = versions[0]["version_id"]
        base_end = (
            intervals[0].get("valid_to") if intervals[0].get("end_bound_state") == "KNOWN" else None
        )
        current_version_id = base_version_id
        closed_by_transition_id = None
        blocked = False
        ordered = sorted(events, key=lambda event: (event["effective_date"], event["action_id"]))
        if ordered[0]["effective_date"] < base_start:
            for event in events:
                event["chain_status"] = "BLOCKED_ACTION_BEFORE_BASE_INTERVAL"
            continue
        for _, same_date_iterator in groupby(ordered, key=lambda event: event["effective_date"]):
            same_date = list(same_date_iterator)
            unknown_post_state = False
            if len(same_date) > 1 and _same_source_replacement_duplicates(same_date, actions):
                same_date.sort(key=lambda e: e["transition_candidate_id"])
                for duplicate in same_date[1:]:
                    duplicate["chain_status"] = "CHAIN_DUPLICATE_SOURCE_EVENT"
                    duplicate["duplicate_of_transition_candidate_id"] = same_date[0][
                        "transition_candidate_id"
                    ]
                same_date = same_date[:1]
            if len(same_date) > 1:
                ending = _same_date_old_version_ending(same_date)
                if (
                    not blocked
                    and current_version_id is not None
                    and ending is not None
                    and (
                        base_end is None
                        or current_version_id != base_version_id
                        or ending["effective_date"] <= base_end
                    )
                ):
                    other_events = [e for e in same_date if e is not ending]
                    for other in other_events:
                        other["chain_status"] = "BLOCKED_SAME_DATE_MULTIPLE_ACTIONS"
                    ending["same_date_end_evidence"] = sorted(
                        e["transition_candidate_id"] for e in other_events
                    )
                    same_date = [ending]
                    unknown_post_state = True
            if len(same_date) > 1:
                for event in same_date:
                    event["chain_status"] = "BLOCKED_SAME_DATE_MULTIPLE_ACTIONS"
                blocked = True
                continue
            event = same_date[0]
            if (
                not blocked
                and current_version_id is None
                and closed_by_transition_id is not None
                and event.get("target_scope_kind") == "DOCUMENT"
                and event.get("target_resolution_status") == "EXACT_DOCUMENT_SCOPE"
                and event.get("reference_scope_complete") is True
                and event.get("document_scope_operation") in {"REPEAL", "REPLACE"}
                and event["action_type"] == event["document_scope_operation"]
                and event["content_status"] == "REPEAL_END_ONLY"
                and event["successor_version_id"] is None
            ):
                event["chain_status"] = "CHAIN_NO_CONTENT_CHANGE"
                event["no_content_change_reason"] = "PROVISION_ALREADY_CLOSED_BY_PRIOR_REPEAL"
                event["closed_by_transition_candidate_id"] = closed_by_transition_id
                continue
            if blocked or current_version_id is None:
                event["chain_status"] = "BLOCKED_BY_PRIOR_EVENT"
                event["blocking_transition_candidate_ids"] = [
                    prior["transition_candidate_id"]
                    for prior in ordered
                    if prior.get("chain_status")
                    in {
                        "BLOCKED_UNSUPPORTED_EVENT",
                        "BLOCKED_ACTION_AFTER_KNOWN_END",
                        "BLOCKED_SAME_DATE_MULTIPLE_ACTIONS",
                        "CHAIN_READY_REPEAL",
                    }
                ]
                continue
            if (
                current_version_id == base_version_id
                and isinstance(base_end, str)
                and event["effective_date"] > base_end
            ):
                event["chain_status"] = "BLOCKED_ACTION_AFTER_KNOWN_END"
                blocked = True
                continue
            if event["content_status"] not in {
                "FULL_REPLACEMENT_EXTRACTED",
                "REPEAL_END_ONLY",
                "TEXT_REPLACEMENT_INSTRUCTION",
            }:
                event["chain_status"] = "BLOCKED_UNSUPPORTED_EVENT"
                blocked = True
                continue
            if event["content_status"] == "TEXT_REPLACEMENT_INSTRUCTION":
                predecessor = successors.get(current_version_id) or versions[0]
                text = _apply_text_replacement(
                    predecessor["text_normalized"], event["text_replacement_instruction"]
                )
                if text is None:
                    counts["content_status:TEXT_REPLACEMENT_INSTRUCTION"] -= 1
                    counts["content_status:TEXT_REPLACEMENT_OLD_PHRASE_NOT_UNIQUE"] += 1
                    event["content_status"] = "TEXT_REPLACEMENT_OLD_PHRASE_NOT_UNIQUE"
                    event["chain_status"] = "BLOCKED_UNSUPPORTED_EVENT"
                    blocked = True
                    continue
                digest = hashlib.sha256(text.encode()).hexdigest()
                successor_id = _stable_id("provision-version", provision_id, digest)
                event["successor_version_id"] = successor_id
                event["content_status"] = "FULL_TEXT_REPLACEMENT_EXTRACTED"
                counts["content_status:TEXT_REPLACEMENT_INSTRUCTION"] -= 1
                counts["content_status:FULL_TEXT_REPLACEMENT_EXTRACTED"] += 1
                evidence = event["text_replacement_evidence"] | {
                    "text_replacement_instruction": event["text_replacement_instruction"],
                    "predecessor_version_id": current_version_id,
                    "predecessor_content_hash": predecessor["content_hash"],
                }
                candidate = successors.setdefault(
                    successor_id,
                    {
                        "version_id": successor_id,
                        "provision_id": provision_id,
                        "text_raw": None,
                        "text_normalized": text,
                        "content_hash": digest,
                        "language": "vi",
                        "version_kind": "AMENDING_SOURCE_TEXT_REPLACEMENT_CANDIDATE",
                        "evidence": [],
                        "verification_status": "CANDIDATE_CHAIN_UNRESOLVED",
                    },
                )
                candidate["evidence"].append(evidence)
            event["predecessor_version_id"] = current_version_id
            event["predecessor_effectivity_status"] = _predecessor_effectivity_status(
                base_start,
                event["effective_date"],
                is_base_version=current_version_id == base_version_id,
            )
            if _is_no_content_change(current_version_id, event):
                event["chain_status"] = "CHAIN_NO_CONTENT_CHANGE"
                continue
            event["chain_status"] = (
                "CHAIN_READY_REPLACEMENT" if event["successor_version_id"] else "CHAIN_READY_REPEAL"
            )
            if event["predecessor_effectivity_status"] != "NEVER_EFFECTIVE":
                interval_adjustments.append(
                    {
                        "interval_adjustment_candidate_id": _stable_id(
                            "interval-adjustment", event["transition_candidate_id"], "END"
                        ),
                        "transition_candidate_id": event["transition_candidate_id"],
                        "version_id": current_version_id,
                        "adjustment_type": "END_AT",
                        "valid_from": None,
                        "valid_to": event["effective_date"],
                        "start_bound_state": "UNCHANGED",
                        "end_bound_state": "KNOWN",
                        "legal_basis_action_id": event["action_id"],
                        "verification_status": "CANDIDATE_CHAIN_READY",
                    }
                )
            current_version_id = event["successor_version_id"]
            if current_version_id is None:
                closed_by_transition_id = event["transition_candidate_id"]
            if unknown_post_state:
                blocked = True
            if current_version_id is not None:
                interval_adjustments.append(
                    {
                        "interval_adjustment_candidate_id": _stable_id(
                            "interval-adjustment", event["transition_candidate_id"], "START"
                        ),
                        "transition_candidate_id": event["transition_candidate_id"],
                        "version_id": current_version_id,
                        "adjustment_type": "START_AT",
                        "valid_from": event["effective_date"],
                        "valid_to": None,
                        "start_bound_state": "KNOWN",
                        "end_bound_state": "UNKNOWN",
                        "legal_basis_action_id": event["action_id"],
                        "verification_status": "CANDIDATE_CHAIN_READY_END_UNKNOWN",
                    }
                )

    events = sorted(
        (event for bucket in events_by_provision.values() for event in bucket),
        key=lambda event: (
            event["provision_id"],
            event["effective_date"] or "",
            event["action_id"],
        ),
    )
    for event in events:
        counts[f"chain_status:{event['chain_status']}"] += 1
    counts["transition_candidates"] = len(events)
    counts["successor_version_candidates"] = len(successors)
    counts["interval_adjustment_candidates"] = len(interval_adjustments)

    addition_identity_counts = Counter(row["provision_id"] for row in additions)
    target_effectivity = {
        row["document_id"]: row
        for row in (
            _load_jsonl(reconstruction_dir / "document_effectivity.jsonl") if additions else []
        )
    }
    action_dates = {key: action["effective_date"] for key, action in reconstructed_actions.items()}
    for addition in additions:
        ending = None
        if addition_identity_counts[addition["provision_id"]] > 1:
            addition["status"] = "MULTIPLE_ADDITIONS_SAME_IDENTITY"
        if addition["status"] == "PENDING_ADDITION_LIFECYCLE_RECONCILIATION":
            addition["lifecycle_blockers"] = _addition_lifecycle_blockers(
                addition, target_rows, action_dates
            )
            ending = _addition_document_ending(
                addition, addition["lifecycle_blockers"], target_rows
            )
            if ending is not None:
                addition["resolved_lifecycle_blockers"] = addition["lifecycle_blockers"]
                addition["lifecycle_blockers"] = []
            addition["status"] = (
                "BLOCKED_ADDITION_INTERACTING_ACTIONS"
                if addition["lifecycle_blockers"]
                else "ADDITION_ACTION_SCOPE_RECONCILED"
            )
            target = target_effectivity.get(addition["target_document_id"], {})
            dates = target.get("verified_dates", [])
            if target.get("reconciliation_status") not in _SOURCE_DATE_STATUSES or len(dates) != 1:
                addition["status"] = "BLOCKED_ADDITION_TARGET_START_UNKNOWN"
            elif dates[0] > addition["effective_date"]:
                addition["status"] = "BLOCKED_ADDITION_BEFORE_TARGET_START"
        counts[f"addition_status:{addition['status']}"] += 1
        if addition["status"] == "ADDITION_ACTION_SCOPE_RECONCILED":
            # Khởi tạo identity mới; cận cuối chỉ đến từ Action toàn văn bản đã xác minh.
            source_id = addition["source_action_candidate_id"]
            action = reconstructed_actions[(source_id, addition["target_document_id"])]
            event_id = _stable_id(
                "provision-transition-candidate",
                source_id,
                addition["target_document_id"],
                addition["provision_id"],
            )
            events.append(
                {
                    "transition_candidate_id": event_id,
                    "provision_id": addition["provision_id"],
                    "action_id": action["action_id"],
                    "source_action_candidate_id": source_id,
                    "source_adjudication_id": addition["source_adjudication_id"],
                    "action_type": "ADD",
                    "effective_date": addition["effective_date"],
                    "target_resolution_status": addition["addition_anchor"]["resolution_status"],
                    "addition_anchor_kind": addition["addition_anchor"].get("anchor_kind"),
                    "reference_scope_complete": addition["reference_scope_complete"],
                    "structure_keys": [addition["structure_key"]],
                    "content_status": "FULL_ADDITION_EXTRACTED",
                    "successor_version_id": addition["version_id"],
                    "predecessor_version_id": None,
                    "predecessor_effectivity_status": "NOT_APPLICABLE_ADDITION",
                    "chain_status": "CHAIN_READY_ADDITION",
                    "artifact_id": actions[source_id][1]["review_evidence"]["artifact_id"],
                    "artifact_locator": actions[source_id][1]["review_evidence"][
                        "artifact_locator"
                    ],
                    "verification_status": "CANDIDATE",
                }
            )
            successors[addition["version_id"]] = addition | {
                "evidence": [
                    {
                        "source_action_candidate_id": source_id,
                        "artifact_id": addition["artifact_id"],
                        "artifact_locator": addition["artifact_locator"],
                        "replacement_span_start": addition["source_span_start"],
                        "replacement_span_end": addition["source_span_end"],
                    }
                ],
            }
            interval_adjustments.append(
                {
                    "interval_adjustment_candidate_id": _stable_id(
                        "interval-adjustment", event_id, "START"
                    ),
                    "transition_candidate_id": event_id,
                    "version_id": addition["version_id"],
                    "adjustment_type": "START_AT",
                    "valid_from": addition["effective_date"],
                    "valid_to": None,
                    "start_bound_state": "KNOWN",
                    "end_bound_state": "UNKNOWN",
                    "legal_basis_action_id": action["action_id"],
                    "verification_status": "CANDIDATE_CHAIN_READY",
                }
            )
            counts["chain_status:CHAIN_READY_ADDITION"] += 1
            if ending is not None:
                ending_source_id = ending["source_action_candidate_id"]
                ending_action = reconstructed_actions[
                    (ending_source_id, addition["target_document_id"])
                ]
                ending_event_id = _stable_id(
                    "provision-transition-candidate",
                    ending_source_id,
                    addition["target_document_id"],
                    addition["provision_id"],
                )
                events.append(
                    {
                        "transition_candidate_id": ending_event_id,
                        "provision_id": addition["provision_id"],
                        "action_id": ending_action["action_id"],
                        "source_action_candidate_id": ending_source_id,
                        "source_adjudication_id": ending["source_adjudication_id"],
                        "action_type": ending["action_type"],
                        "effective_date": ending_action["effective_date"],
                        "target_resolution_status": "EXACT_DOCUMENT_SCOPE",
                        "target_scope_kind": "DOCUMENT",
                        "document_scope_operation": ending["document_scope_operation"],
                        "reference_scope_complete": True,
                        "structure_keys": [addition["structure_key"]],
                        "content_status": "REPEAL_END_ONLY",
                        "successor_version_id": None,
                        "predecessor_version_id": addition["version_id"],
                        "predecessor_effectivity_status": "ACTIVE_BEFORE_ACTION",
                        "chain_status": "CHAIN_READY_REPEAL",
                        "artifact_id": ending["artifact_id"],
                        "artifact_locator": ending["artifact_locator"],
                        "verification_status": "CANDIDATE",
                        "addition_document_end_evidence": {
                            "creating_transition_candidate_id": event_id,
                            "creating_source_action_candidate_id": source_id,
                            "ending_action_provision_target_id": ending[
                                "action_provision_target_id"
                            ],
                        },
                    }
                )
                interval_adjustments.append(
                    {
                        "interval_adjustment_candidate_id": _stable_id(
                            "interval-adjustment", ending_event_id, "END"
                        ),
                        "transition_candidate_id": ending_event_id,
                        "version_id": addition["version_id"],
                        "adjustment_type": "END_AT",
                        "valid_from": None,
                        "valid_to": ending_action["effective_date"],
                        "start_bound_state": "UNCHANGED",
                        "end_bound_state": "KNOWN",
                        "legal_basis_action_id": ending_action["action_id"],
                        "verification_status": "CANDIDATE_CHAIN_READY",
                    }
                )
                counts["chain_status:CHAIN_READY_REPEAL"] += 1
    counts["transition_candidates"] = len(events)
    counts["successor_version_candidates"] = len(successors)
    counts["interval_adjustment_candidates"] = len(interval_adjustments)
    output_rows = {
        "addition_version_candidates.jsonl": additions,
        "provision_transition_candidates.jsonl": events,
        "successor_version_candidates.jsonl": [successors[key] for key in sorted(successors)],
        "interval_adjustment_candidates.jsonl": sorted(
            interval_adjustments, key=lambda item: item["interval_adjustment_candidate_id"]
        ),
    }
    if resolution is not None:
        try:
            apply_owned_resolutions(
                output_rows["provision_transition_candidates.jsonl"],
                resolution,
                "transitions",
                case_fields={"TRANSITION_CHAIN": ("transition_candidate_id",)},
                positive_predicates={
                    "TRANSITION_CHAIN": lambda row: (
                        str(row.get("chain_status", "")).startswith("CHAIN_")
                        or row.get("chain_status") == "CHAIN_NO_CONTENT_CHANGE"
                    )
                },
                case_types={"TRANSITION_CHAIN"},
            )
        except ReviewResolutionError as error:
            raise TransitionCandidateError(str(error)) from error
    temporary_paths = {}
    try:
        for name, rows in output_rows.items():
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=output_dir, delete=False
            ) as file:
                temporary_paths[name] = Path(file.name)
                for row in rows:
                    _write_line(file, row)
                file.flush()
                os.fsync(file.fileno())
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
    finally:
        for temporary_path in temporary_paths.values():
            temporary_path.unlink(missing_ok=True)

    run = {
        "schema_version": 1,
        "transition_candidates_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": input_gate["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": input_gate["catalog_sha256"],
        "inputs": {
            **input_gate["output_sha256"],
            **(
                {
                    "review_resolution": {
                        "path": resolution.path.as_posix(),
                        "sha256": resolution.sha256,
                    }
                }
                if resolution is not None
                else {}
            ),
        },
        "status": "SUCCEEDED",
        "counts": dict(sorted(counts.items())),
        "started_at": started_at,
        "ended_at": _utc_now(),
        "output_sha256": {name: _sha256(output_dir / name) for name in _OUTPUTS},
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
    parser.add_argument("identity_dir")
    parser.add_argument("structure_dir")
    parser.add_argument("relations_dir")
    parser.add_argument("legal_candidates_dir")
    parser.add_argument("action_targets_dir")
    parser.add_argument("adjudication_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("provision_targets_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--review-resolution")
    args = parser.parse_args(argv)
    try:
        result = build_transition_candidates(
            args.catalog,
            args.identity_dir,
            args.structure_dir,
            args.relations_dir,
            args.legal_candidates_dir,
            args.action_targets_dir,
            args.adjudication_dir,
            args.reconstruction_dir,
            args.provision_targets_dir,
            args.output_dir,
            review_resolution_path=args.review_resolution,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
