"""Phân giải các hành vi lập pháp đã xác minh tới đúng ứng viên quy định bị tác động."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import unicodedata
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line
from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate
from labor_law_rag.temporal.reconstruct import _load_adjudicated_candidates, _provision_id
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)


class ProvisionTargetError(ValueError):
    """Không thể phân giải an toàn hành vi đã xác minh hoặc ảnh chụp cấu trúc."""


_LABEL = r"\d+(?:\s*[a-zđ]\b)?"
_POINT_LABEL = r"[a-zđ]"
_ARTICLE_INSERTION = re.compile(
    rf"Điều\s+(?P<labels>{_LABEL}(?:\s*(?:,|và\b)\s*(?:Điều\s+)?{_LABEL})*)"
    r"(?:\s+vào\s+Chương\s+(?P<chapter>[IVXLCDM]+)(?:\s+và|,)?)?"
    rf"\s+(?:vào\s+)?(?P<direction>sau|trước)\s+Điều\s+(?P<anchor>{_LABEL})",
    re.IGNORECASE,
)
_CLAUSE_LIST = rf"khoản\s+{_LABEL}(?:\s*(?:,|và\b)\s*(?:khoản\s+)?{_LABEL})*"
_MIXED_CLAUSE_AMEND = re.compile(
    rf"(?P<old>(?P<clauses>{_CLAUSE_LIST})(?:\s+Điều\s+(?P<old_article>{_LABEL}))?)"
    rf"\s*(?:;|và)\s*bổ\s+sung\s+{_CLAUSE_LIST}"
    rf"(?:\s+sau\s+khoản\s+{_LABEL})?\s+(?:vào\s+)?"
    rf"Điều\s+(?P<article>{_LABEL})",
    re.IGNORECASE,
)
_POINT_PATH = re.compile(
    rf"\bđiểm\s+(?P<points>{_POINT_LABEL}(?:\s*(?:,|và\b)\s*(?:điểm\s+)?{_POINT_LABEL})*)"
    rf"\s*,?\s*khoản\s+(?P<clause>{_LABEL})\s*,?\s*điều\s+(?P<article>{_LABEL})",
    re.IGNORECASE,
)
_CLAUSE_PATH = re.compile(
    rf"\bkhoản\s+(?P<clauses>{_LABEL}(?:\s*(?:,|và\b)\s*(?:khoản\s+)?{_LABEL})*)"
    rf"\s*,?\s*điều\s+(?P<article>{_LABEL})",
    re.IGNORECASE,
)
_ARTICLE_BARE_LIST = re.compile(
    rf"\b(?:các\s+)?điều\s+(?P<articles>{_LABEL}(?:\s*(?:,|và\b)\s*{_LABEL})+)",
    re.IGNORECASE,
)
_ARTICLE_PATH = re.compile(rf"\bđiều\s+(?P<article>{_LABEL})", re.IGNORECASE)
_SHARED_POINTS = rf"{_POINT_LABEL}(?:\s*(?:,|và\b)\s*(?:điểm\s+)?{_POINT_LABEL})*"
_LEGACY_CLAUSE_PATH = re.compile(
    rf"\b(?:điểm\s+(?P<points>{_SHARED_POINTS})\s+)?"
    rf"(?P<clauses>{_CLAUSE_LIST})\s*,?\s*(?:vào\s+)?"
    r"(?:mục\s+(?P<section>[IVX]+)\b(?:\s+chế\s+độ\s+[^.;:\d]+?)?\s+phần\s+(?P<part>[A-H])\b"
    r"|mục\s+(?P<section_only>[IVX]+)\b|phần\s+(?P<part_only>[A-H])\b)",
    re.IGNORECASE,
)
_SHARED_BRANCH = rf"(?:điểm\s+{_SHARED_POINTS}\s*,?\s*)?khoản\s+{_LABEL}\b"
_SHARED_ARTICLE_PATH = re.compile(
    rf"\b(?P<branches>{_SHARED_BRANCH}(?:\s*(?:,|và\b)\s*{_SHARED_BRANCH})+)"
    rf"\s*,?\s*điều\s+(?P<article>{_LABEL})\b",
    re.IGNORECASE,
)
_SHARED_BRANCH_PATH = re.compile(
    rf"(?:điểm\s+(?P<points>{_SHARED_POINTS})\s*,?\s*)?"
    rf"khoản\s+(?P<clause>{_LABEL})\b",
    re.IGNORECASE,
)
_REFERENCE_WORD = re.compile(r"\b(?:tiết|điểm|khoản|điều|chương|mục|phụ\s+lục)\b", re.IGNORECASE)
_ADD_CLAUSE_PATH = re.compile(
    rf"khoản\s+(?P<clauses>{_LABEL}(?:\s*(?:,|và\b)\s*(?:khoản\s+)?{_LABEL})*)"
    rf"\s+(?:vào\s+|(?:vào\s+)?sau\s+khoản\s+{_LABEL}\s+)"
    rf"(?:và\s+trước\s+khoản\s+{_LABEL}\s+)?Điều\s+(?P<article>{_LABEL})"
    r"(?:\s+của\b.*)?",
    re.IGNORECASE,
)
_ADD_CLAUSE_AFTER_ANCHOR = re.compile(
    rf"khoản\s+(?P<clauses>{_LABEL}(?:\s*(?:,|và\b)\s*(?:khoản\s+)?{_LABEL})*)"
    rf"\s+(?:vào\s+)?sau\s+khoản\s+{_LABEL}",
    re.IGNORECASE,
)
_UNSAFE_REFERENCE = re.compile(
    rf"\b(?:điểm|khoản|điều)\s+{_LABEL}\s+(?:đến|tới|-)\s+"
    rf"(?:(?:điểm|khoản|điều)\s+)?{_LABEL}\b|"
    rf"\b(?:điểm|khoản|điều)\s+{_LABEL}\s+thứ\b|\btrừ\b",
    re.IGNORECASE,
)
_NEW_CONTENT = re.compile(r"\bnhư\s+sau\b|[\"“]", re.IGNORECASE)
_HISTORICAL_AMENDMENT = re.compile(
    r",?\s*(?:đã\s+)?được\s+sửa\s+đổi(?:,\s*bổ\s+sung)?\s+(?:tại|bởi)\b",
    re.IGNORECASE,
)
_HISTORY_THEO = re.compile(
    r"(?:đã\s+)?được\s+sửa\s+đổi(?:,\s*bổ\s+sung)?\s+(?:một\s+số\s+điều\s+)?"
    r"theo\s+Luật\s+số\s+\d+/\d+/QH\d+\b",
    re.IGNORECASE,
)
_ARTICLE_QUALIFIER = re.compile(
    r"\s+(?:Mục\s+(?P<section>\d+|[IVXLCDM]+)\s+)?Chương\s+(?P<chapter>[IVXLCDM]+|\d+)\b",
    re.IGNORECASE,
)
_EDITORIAL_TARGET_PREFIX = re.compile(
    r"^điều\s+và\s+sửa\s+đổi(?:,\s*bổ\s+sung)?\s+",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _normalize_label(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).split()).casefold()


def _labels(value: str, kind: str, pattern: str) -> list[str]:
    value = re.sub(rf"\b{kind}\b", "", value, flags=re.IGNORECASE)
    labels = [item.strip() for item in re.split(r"\s*(?:,|\bvà\b)\s*", value)]
    return [_normalize_label(item) for item in labels if re.fullmatch(pattern, item, re.IGNORECASE)]


def _overlaps(span: tuple[int, int], spans: list[tuple[int, int]]) -> bool:
    return any(span[0] < end and start < span[1] for start, end in spans)


def _reference_paths(values: list[str]) -> tuple[list[dict], bool]:
    references = []
    complete = bool(values)
    for raw in values:
        first_reference = len(references)
        prefix = _NEW_CONTENT.split(raw, maxsplit=1)[0].strip(" :,;")
        history = list(_HISTORY_THEO.finditer(prefix))
        if history:
            # Chỉ bỏ mệnh đề lịch sử đã nhận diện; giữ nguyên các target phía sau.
            prefix = _HISTORY_THEO.sub(lambda m: " " * len(m.group()), prefix)
            if re.search(r"\b(?:Điều|Khoản|Điểm)\s+\d", prefix[history[0].end() :], re.IGNORECASE):
                complete = False
        prefix = _HISTORICAL_AMENDMENT.split(prefix, maxsplit=1)[0].strip(" :,;(")
        prefix = _EDITORIAL_TARGET_PREFIX.sub("", prefix, count=1).strip(" :,;")
        if not prefix or _UNSAFE_REFERENCE.search(prefix):
            complete = False
            continue
        # “Chi tiết” trong tên văn bản không phải cấp cấu trúc “tiết”.
        covered = [match.span() for match in re.finditer(r"\bchi\s+tiết\b", prefix, re.IGNORECASE)]
        for match in _LEGACY_CLAUSE_PATH.finditer(prefix):
            covered.append(match.span())
            part = match["part"] or match["part_only"]
            section = match["section"] or match["section_only"]
            parent = ([f"PART:{_normalize_label(part)}"] if part else []) + (
                [f"SECTION:{_normalize_label(section)}"] if section else []
            )
            points = _labels(match["points"], "điểm", _POINT_LABEL) if match["points"] else []
            for clause in _labels(match["clauses"], "khoản", _LABEL):
                key = parent + [f"CLAUSE:{clause}"]
                for path in [key + [f"POINT:{p}"] for p in points] if points else [key]:
                    references.append({"reference_raw": match.group(), "structure_key": path})
        # Điều ở cuối chỉ áp dụng cho chuỗi nhánh Khoản/Điểm liên tiếp, không qua động từ.
        for match in _SHARED_ARTICLE_PATH.finditer(prefix):
            covered.append(match.span())
            for branch in _SHARED_BRANCH_PATH.finditer(match["branches"]):
                key = [
                    f"ARTICLE:{_normalize_label(match['article'])}",
                    f"CLAUSE:{_normalize_label(branch['clause'])}",
                ]
                points = _labels(branch["points"], "điểm", _POINT_LABEL) if branch["points"] else []
                for path in [key + [f"POINT:{point}"] for point in points] if points else [key]:
                    references.append({"reference_raw": match.group(), "structure_key": path})
        for match in _POINT_PATH.finditer(prefix):
            if _overlaps(match.span(), covered):
                continue
            covered.append(match.span())
            article = _normalize_label(match["article"])
            clause = _normalize_label(match["clause"])
            for point in _labels(match["points"], "điểm", _POINT_LABEL):
                references.append(
                    {
                        "reference_raw": match.group(),
                        "structure_key": [
                            f"ARTICLE:{article}",
                            f"CLAUSE:{clause}",
                            f"POINT:{point}",
                        ],
                    }
                )
        for match in _CLAUSE_PATH.finditer(prefix):
            if _overlaps(match.span(), covered):
                continue
            covered.append(match.span())
            article = _normalize_label(match["article"])
            for clause in _labels(match["clauses"], "khoản", _LABEL):
                references.append(
                    {
                        "reference_raw": match.group(),
                        "structure_key": [f"ARTICLE:{article}", f"CLAUSE:{clause}"],
                    }
                )
        for match in _ARTICLE_BARE_LIST.finditer(prefix):
            if _overlaps(match.span(), covered):
                continue
            covered.append(match.span())
            for article in _labels(match["articles"], "điều", _LABEL):
                references.append(
                    {
                        "reference_raw": match.group(),
                        "structure_key": [f"ARTICLE:{article}"],
                    }
                )
        for match in _ARTICLE_PATH.finditer(prefix):
            if _overlaps(match.span(), covered):
                continue
            covered.append(match.span())
            article = _normalize_label(match["article"])
            references.append(
                {
                    "reference_raw": match.group(),
                    "structure_key": [f"ARTICLE:{article}"],
                }
            )
        qualifiers = list(_ARTICLE_QUALIFIER.finditer(prefix))
        if len(qualifiers) == 1:
            qualifier = qualifiers[0]
            local_refs = references[first_reference:]
            if (
                local_refs
                and all(len(r["structure_key"]) == 1 for r in local_refs)
                and not _ARTICLE_PATH.search(prefix[qualifier.end() :])
            ):
                covered.append(qualifier.span())
                keys = (
                    [f"SECTION:{_normalize_label(qualifier['section'])}"]
                    if qualifier["section"]
                    else []
                ) + [f"CHAPTER:{_normalize_label(qualifier['chapter'])}"]
                for ref in local_refs:
                    ref["required_ancestor_keys"] = keys
        complete &= all(
            any(start <= match.start() < end for start, end in covered)
            for match in _REFERENCE_WORD.finditer(prefix)
        )
    unique = {tuple(reference["structure_key"]): reference for reference in references}
    return [unique[key] for key in sorted(unique)], complete


def _matches_ancestors(reference: dict, node: dict) -> bool:
    """Không bỏ qua Mục/Chương được nguồn dùng để định vị Điều."""
    path = {
        f"{p.split(':', 1)[0]}:{_normalize_label(p.split(':', 1)[1])}"
        for p in node.get("structure_path", [])
        if isinstance(p, str) and ":" in p
    }
    return set(reference.get("required_ancestor_keys", [])).issubset(path)


def _prefer_body_matches(nodes: list[dict]) -> list[dict]:
    """Ưu tiên Điều/Khoản trong phần chính khi số hiệu trùng ở Phụ lục."""
    body = [
        node
        for node in nodes
        if not any(
            isinstance(part, str) and part.startswith("APPENDIX:")
            for part in node.get("structure_path", [])
        )
    ]
    return body if len(body) == 1 else nodes


def _action_reference_paths(item: dict) -> tuple[list[dict], bool]:
    """Chỉ kế thừa Điều đích duy nhất từ heading sửa đổi của cha trực tiếp."""
    values = item.get("target_references_raw", [])
    if item.get("action_type") == "ADD" and len(values) == 1:
        point_add = re.fullmatch(
            rf"điểm\s+({_SHARED_POINTS})\s+vào\s+khoản\s+({_LABEL})\s+Điều\s+({_LABEL})",
            values[0].strip(),
            re.IGNORECASE,
        )
        if point_add:
            return [
                {
                    "reference_raw": values[0],
                    "structure_key": [
                        f"ARTICLE:{_normalize_label(point_add[3])}",
                        f"CLAUSE:{_normalize_label(point_add[2])}",
                        f"POINT:{point}",
                    ],
                }
                for point in _labels(point_add[1], "điểm", _POINT_LABEL)
            ], True
    if item.get("action_type") == "ADD" and len(values) == 1:
        article_add = _ARTICLE_INSERTION.fullmatch(values[0].strip())
        if article_add:
            return [
                {
                    "reference_raw": values[0],
                    "structure_key": [f"ARTICLE:{label}"],
                }
                for label in _labels(article_add["labels"], "Điều", _LABEL)
            ], True
    # Tách nhánh sửa đổi khỏi nhánh bổ sung; không lấy Khoản mới làm tiền nhiệm.
    if item.get("action_type") == "AMEND" and len(values) == 1:
        raw = values[0].strip()
        mixed = _MIXED_CLAUSE_AMEND.fullmatch(raw)
        if not mixed and item.get("asserting_node_type") == "CLAUSE":
            heading = re.sub(
                r"^\s*\d+\s*[.)]\s*sửa\s+đổi(?:,?\s*bổ\s+sung)?\s+",
                "",
                item.get("asserting_heading_text") or "",
                flags=re.IGNORECASE,
            )
            mixed = _MIXED_CLAUSE_AMEND.fullmatch(_NEW_CONTENT.split(heading)[0].strip(" :;"))
            if mixed and mixed["old"].casefold() != raw.casefold():
                mixed = None
        if mixed and (
            not mixed["old_article"]
            or _normalize_label(mixed["old_article"]) == _normalize_label(mixed["article"])
        ):
            article = _normalize_label(mixed["article"])
            return [
                {
                    "reference_raw": values[0],
                    "structure_key": [f"ARTICLE:{article}", f"CLAUSE:{clause}"],
                }
                for clause in sorted(set(_labels(mixed["clauses"], "khoản", _LABEL)))
            ], True
    if item.get("action_type") == "ADD" and values:
        matches = [_ADD_CLAUSE_PATH.fullmatch(raw.strip()) for raw in values]
        if all(matches):
            added = {}
            for raw, match in zip(values, matches, strict=True):
                for clause in _labels(match["clauses"], "khoản", _LABEL):
                    key = (f"ARTICLE:{_normalize_label(match['article'])}", f"CLAUSE:{clause}")
                    added[key] = {"reference_raw": raw, "structure_key": list(key)}
            return [added[key] for key in sorted(added)], True
        matches = [_ADD_CLAUSE_AFTER_ANCHOR.fullmatch(raw.strip()) for raw in values]
        if all(matches):
            texts = [item.get("asserting_heading_text") or ""] + [
                ancestor.get("heading_text") or ""
                for ancestor in item.get("ancestor_context") or []
                if isinstance(ancestor, dict)
            ]
            articles = set()
            for text in reversed(texts):
                articles = {
                    ref["structure_key"][0]
                    for ref in _reference_paths([text])[0]
                    if ref["structure_key"] and ref["structure_key"][0].startswith("ARTICLE:")
                }
                if len(articles) == 1:
                    break
            if len(articles) == 1:
                article = next(iter(articles)).split(":", 1)[1]
                added = {}
                for raw, match in zip(values, matches, strict=True):
                    for clause in _labels(match["clauses"], "khoản", _LABEL):
                        key = (f"ARTICLE:{article}", f"CLAUSE:{clause}")
                        added[key] = {"reference_raw": raw, "structure_key": list(key)}
                return [added[key] for key in sorted(added)], True
    references, complete = _reference_paths(values)
    ancestors = item.get("ancestor_context") or []
    if (
        references
        or not values
        or not ancestors
        or item.get("action_type") not in {"AMEND", "REPEAL"}
    ):
        return references, complete
    parent = ancestors[-1]
    if parent.get("node_type") != "CLAUSE":
        return references, complete
    heading = re.sub(r"^\s*\d+\s*[.)]\s*", "", parent.get("heading_text") or "")
    if not re.match(r"(?:sửa\s+đổi|bãi\s+bỏ)\b", heading, re.IGNORECASE):
        return references, complete
    parent_refs, parent_complete = _reference_paths([heading])
    articles = {ref["structure_key"][0] for ref in parent_refs}
    if not parent_complete or len(articles) != 1:
        return references, complete
    article = next(iter(articles)).split(":", 1)[1]
    inherited = {}
    for raw in values:
        # Chỉ nhận cụm Khoản/Điểm thuần túy; không đi qua nội dung mới hoặc vị trí chèn.
        if not re.fullmatch(
            rf"(?:{_SHARED_BRANCH})(?:\s*(?:,|và\b)\s*{_SHARED_BRANCH})*", raw, re.IGNORECASE
        ):
            return references, complete
        parsed, resolved = _reference_paths([f"{raw} Điều {article}"])
        if not resolved:
            return references, complete
        for ref in parsed:
            ref["reference_raw"] = raw
            inherited[tuple(ref["structure_key"])] = ref
    return [inherited[key] for key in sorted(inherited)], True


def _explicit_action_scope_keys(item: dict, references: list[dict]) -> list[list[str]]:
    """Thu hẹp phạm vi action từ reference rõ, kể cả khi node cấu trúc còn thiếu."""
    keys = {
        tuple(ref["structure_key"])
        for ref in references
        if any(part.startswith("ARTICLE:") for part in ref["structure_key"])
    }
    texts = [item.get("asserting_heading_text") or ""] + [
        ancestor.get("heading_text") or ""
        for ancestor in item.get("ancestor_context") or []
        if isinstance(ancestor, dict)
    ]
    context_article_candidates = []
    for text in reversed(texts):
        candidate = {
            ref["structure_key"][0]
            for ref in _reference_paths([text])[0]
            if ref["structure_key"] and ref["structure_key"][0].startswith("ARTICLE:")
        }
        if len(candidate) == 1:
            context_article_candidates.append(candidate)
            break
    articles = (
        context_article_candidates[0]
        if context_article_candidates
        else {
            ref["structure_key"][0]
            for text in texts
            if text
            for ref in _reference_paths([text])[0]
            if ref["structure_key"] and ref["structure_key"][0].startswith("ARTICLE:")
        }
    )
    if len(articles) != 1:
        return [list(key) for key in sorted(keys)]
    article = next(iter(articles)).split(":", 1)[1]
    for raw in item.get("target_references_raw", []):
        if re.search(r"\b(?:mục|phần|phụ\s+lục|chương)\b", raw, re.IGNORECASE):
            continue
        needle = re.sub(r"[\s,.;:]+", " ", raw.casefold()).strip()
        if not any(needle in re.sub(r"[\s,.;:]+", " ", text.casefold()).strip() for text in texts):
            continue
        parsed, _ = _reference_paths([f"{raw} Điều {article}"])
        keys.update(
            tuple(ref["structure_key"])
            for ref in parsed
            if any(part.startswith("ARTICLE:") for part in ref["structure_key"])
        )
    specific = {
        key for key in keys if not any(other != key and other[: len(key)] == key for other in keys)
    }
    return [list(key) for key in sorted(specific)]


def _node_key(node: dict) -> tuple[str, ...] | None:
    path = node.get("structure_path", [])
    if (
        node.get("node_type") in {"PART", "CHAPTER", "SECTION", "CLAUSE", "POINT"}
        and all(isinstance(part, str) and ":" in part for part in path)
        and any(part.startswith(("PART:", "CHAPTER:", "SECTION:")) for part in path)
        and all(
            part.split(":", 1)[0] in {"PART", "CHAPTER", "SECTION", "CLAUSE", "POINT"}
            for part in path
        )
    ):
        return tuple(
            f"{part.split(':', 1)[0]}:{_normalize_label(part.split(':', 1)[1])}" for part in path
        )
    parts = {}
    for part in node.get("structure_path", []):
        if not isinstance(part, str) or ":" not in part:
            continue
        kind, label = part.split(":", 1)
        if kind in {"ARTICLE", "CLAUSE", "POINT"}:
            parts[kind] = _normalize_label(label)
    if node.get("node_type") == "POINT" and all(
        key in parts for key in ("ARTICLE", "CLAUSE", "POINT")
    ):
        return (
            f"ARTICLE:{parts['ARTICLE']}",
            f"CLAUSE:{parts['CLAUSE']}",
            f"POINT:{parts['POINT']}",
        )
    if node.get("node_type") == "CLAUSE" and all(key in parts for key in ("ARTICLE", "CLAUSE")):
        return (f"ARTICLE:{parts['ARTICLE']}", f"CLAUSE:{parts['CLAUSE']}")
    if node.get("node_type") == "ARTICLE" and "ARTICLE" in parts:
        return (f"ARTICLE:{parts['ARTICLE']}",)
    return None


def _addition_anchor(reference: dict) -> tuple[str, ...] | None:
    """Lấy cha chứa quy định mới; Điều mới chỉ dùng neo sau được ghi tường minh."""
    key = tuple(reference["structure_key"])
    if len(key) > 1:
        return key[:-1]
    required = reference.get("required_ancestor_keys") or []
    if required and all(isinstance(part, str) for part in required):
        return tuple(required)
    raw = reference["reference_raw"]
    match = _ARTICLE_INSERTION.fullmatch(raw.strip())
    if match and key in [
        (f"ARTICLE:{label}",) for label in _labels(match["labels"], "Điều", _LABEL)
    ]:
        return (f"ARTICLE:{_normalize_label(match['anchor'])}",)
    return None


def resolve_provision_targets(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    adjudication_dir: str | Path,
    output_dir: str | Path,
    *,
    review_resolution_path: str | Path | None = None,
) -> dict:
    """Phân giải chính xác ứng viên cấu trúc mà không tạo chuyển tiếp quy phạm."""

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
    actions = _load_adjudicated_candidates(Path(adjudication_dir))[1]
    prepared = []
    needed: set[tuple[str, tuple[str, ...]]] = set()
    counts = Counter(verified_actions=len(actions))
    for item, decision in actions:
        references, complete = _action_reference_paths(item)
        targets = item.get("candidate_target_documents", [])
        direct_target = (
            decision.get("review_evidence", {}).get("target_resolution_basis")
            in {
                "SOURCE_OR_ANCESTOR_EXACT_NUMBER",
                "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER",
                "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION",
            }
            and len(targets) == 1
        )
        for target in targets:
            document_id = target.get("document_id")
            if not isinstance(document_id, str):
                raise ProvisionTargetError(f"invalid target document: {item['subject_id']}")
            prepared.append((item, decision, document_id, references, complete, direct_target))
            for reference in references:
                needed.add((document_id, tuple(reference["structure_key"])))
                if item["action_type"] == "ADD" and (anchor := _addition_anchor(reference)):
                    needed.add((document_id, anchor))

    matches: dict[tuple[str, tuple[str, ...]], list[dict]] = defaultdict(list)
    structure_path = Path(structure_dir) / "structure_candidates.jsonl"
    with structure_path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                node = json.loads(line)
            except json.JSONDecodeError as error:
                raise ProvisionTargetError(
                    f"invalid structure JSON at {structure_path}:{line_number}"
                ) from error
            doc_id = node.get("document_id")
            key = _node_key(node)
            if isinstance(doc_id, str) and key is not None:
                index_key = (doc_id, key)
                if index_key in needed:
                    matches[index_key].append(node)
                # Mục không ghi Phần chỉ được khớp khi duy nhất trên toàn văn bản.
                if key[0].startswith("PART:") and len(key) > 1 and key[1].startswith("SECTION:"):
                    unqualified = (doc_id, key[1:])
                    if unqualified in needed:
                        matches[unqualified].append(node)

    output_path = output_dir / "action_provision_targets.jsonl"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        temporary_path = Path(file.name)
        try:
            for item, decision, document_id, references, complete, direct_target in prepared:
                resolved = []
                ambiguous = False
                missing = False
                for reference in references:
                    nodes = [
                        node
                        for node in matches[(document_id, tuple(reference["structure_key"]))]
                        if _matches_ancestors(reference, node)
                    ]
                    nodes = _prefer_body_matches(nodes)
                    if item["action_type"] == "ADD" and len(reference["structure_key"]) > 1:
                        body_anchor = _prefer_body_matches(
                            matches[(document_id, tuple(reference["structure_key"][:-1]))]
                        )
                        if body_anchor and all(
                            any(
                                isinstance(part, str) and part.startswith("APPENDIX:")
                                for part in node.get("structure_path", [])
                            )
                            for node in nodes
                        ):
                            nodes = []
                    ambiguous |= len(nodes) > 1
                    missing |= not nodes
                    resolved.append(
                        reference
                        | {
                            "candidate_provision_ids": sorted(
                                pid
                                for node in nodes
                                if (pid := _provision_id(node["node_candidate_id"])) is not None
                            ),
                            "source_node_candidate_ids": sorted(
                                node["node_candidate_id"] for node in nodes
                            ),
                        }
                    )
                if not direct_target:
                    status = "UNSUPPORTED_TARGET_RESOLUTION"
                elif not references:
                    status = "NO_EXACT_PROVISION_REFERENCE"
                elif ambiguous:
                    status = "AMBIGUOUS_STRUCTURE_MATCH"
                elif missing:
                    status = "NO_STRUCTURE_MATCH"
                elif not complete:
                    status = "PARTIAL_EXACT_MATCH"
                else:
                    status = "EXACT_UNIQUE"
                provision_ids = sorted(
                    {
                        provision_id
                        for reference in resolved
                        for provision_id in reference["candidate_provision_ids"]
                    }
                )
                anchors = []
                if item["action_type"] == "ADD" and direct_target and complete and references:
                    for reference in references:
                        key = _addition_anchor(reference)
                        nodes = _prefer_body_matches(matches[(document_id, key)]) if key else []
                        insertion = _ARTICLE_INSERTION.fullmatch(reference["reference_raw"].strip())
                        if insertion and insertion["chapter"]:
                            required = {
                                "required_ancestor_keys": [
                                    f"CHAPTER:{_normalize_label(insertion['chapter'])}"
                                ]
                            }
                            nodes = [node for node in nodes if _matches_ancestors(required, node)]
                        anchors.append(
                            {
                                "new_structure_key": reference["structure_key"],
                                "anchor_structure_key": list(key) if key else None,
                                "anchor_kind": "PARENT"
                                if len(reference["structure_key"]) > 1
                                else "BEFORE"
                                if insertion and insertion["direction"].casefold() == "trước"
                                else "AFTER",
                                "source_node_candidate_ids": [
                                    node["node_candidate_id"] for node in nodes
                                ],
                                "resolution_status": "EXACT_ANCHOR_MATCH"
                                if len(nodes) == 1
                                else "UNRESOLVED_ANCHOR",
                            }
                        )
                anchor_status = (
                    "EXACT_ANCHOR_MATCH"
                    if anchors
                    and all(a["resolution_status"] == "EXACT_ANCHOR_MATCH" for a in anchors)
                    else "UNRESOLVED_ANCHOR"
                    if item["action_type"] == "ADD"
                    else None
                )
                if anchor_status:
                    counts[f"addition_anchor_status:{anchor_status}"] += 1
                # Khớp neo không phải khớp quy định cũ; không đổi candidate_provision_ids.
                if (
                    status == "NO_STRUCTURE_MATCH"
                    and anchor_status == "EXACT_ANCHOR_MATCH"
                    and not provision_ids
                ):
                    status = "EXACT_ANCHOR_MATCH"
                counts["action_document_targets"] += 1
                counts[f"resolution_status:{status}"] += 1
                counts["parsed_reference_paths"] += len(references)
                counts["candidate_provision_ids"] += len(provision_ids)
                _write_line(
                    file,
                    {
                        "action_provision_target_id": _stable_id(
                            "action-provision-target", item["subject_id"], document_id
                        ),
                        "source_action_candidate_id": item["subject_id"],
                        "source_adjudication_id": decision["adjudication_id"],
                        "action_type": item["action_type"],
                        "asserting_document_id": item["asserting_document"]["document_id"],
                        "target_document_id": document_id,
                        "target_references_raw": item.get("target_references_raw", []),
                        "parsed_references": resolved,
                        "reference_scope_complete": complete,
                        "complete_scope_keys": (
                            [reference["structure_key"] for reference in references]
                            if complete
                            else []
                        ),
                        "explicit_scope_keys": _explicit_action_scope_keys(item, references),
                        "addition_anchors": anchors,
                        "addition_anchor_status": anchor_status,
                        "candidate_provision_ids": provision_ids,
                        "resolution_status": status,
                        "resolution_basis": (
                            "SOURCE_EXACT_STRUCTURAL_PATH"
                            if status == "EXACT_UNIQUE"
                            else "SOURCE_EXACT_ADDITION_ANCHOR"
                            if status == "EXACT_ANCHOR_MATCH"
                            else None
                        ),
                        "artifact_id": decision["review_evidence"]["artifact_id"],
                        "artifact_locator": decision["review_evidence"]["artifact_locator"],
                        "source_span_start": decision["review_evidence"]["source_span_start"],
                        "source_span_end": decision["review_evidence"]["source_span_end"],
                        "verification_status": "CANDIDATE_TRANSITION_MAPPING",
                        "normative_transition_eligible": False,
                    },
                )
        except BaseException:
            temporary_path.unlink(missing_ok=True)
            raise
        file.flush()
        os.fsync(file.fileno())
    temporary_path.replace(output_path)
    if resolution is not None:
        rows = [
            json.loads(line)
            for line in output_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        try:
            apply_owned_resolutions(
                rows,
                resolution,
                "provision_targets",
                case_fields={"PROVISION_TARGET": ("action_provision_target_id",)},
                positive_predicates={
                    "PROVISION_TARGET": lambda row: (
                        row.get("resolution_status") in {"EXACT_UNIQUE", "EXACT_ANCHOR_MATCH"}
                    )
                },
            )
        except ReviewResolutionError as error:
            raise ProvisionTargetError(str(error)) from error
        output_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
            encoding="utf-8",
        )

    run = {
        "schema_version": 1,
        "provision_targets_run_id": str(uuid.uuid4()),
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
        "output_sha256": {output_path.name: _sha256(output_path)},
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
    parser.add_argument("output_dir")
    parser.add_argument("--review-resolution")
    args = parser.parse_args(argv)
    try:
        result = resolve_provision_targets(
            args.catalog,
            args.identity_dir,
            args.structure_dir,
            args.relations_dir,
            args.legal_candidates_dir,
            args.action_targets_dir,
            args.adjudication_dir,
            args.output_dir,
            review_resolution_path=args.review_resolution,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
