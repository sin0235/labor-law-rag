"""Bind dẫn chiếu tường minh với identity nguồn; không xác lập hiệu lực pháp lý."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from labor_law_rag.cross_document.action_targets import (
    _DOCUMENT_NUMBER,
    _DOCUMENT_TYPE_MENTION,
    _normalized_number,
)
from labor_law_rag.cross_document.provision_targets import (
    _ARTICLE_BARE_LIST,
    _ARTICLE_PATH,
    _CLAUSE_PATH,
    _POINT_PATH,
    _SHARED_ARTICLE_PATH,
    _matches_ancestors,
    _normalize_label,
    _reference_paths,
)
from labor_law_rag.temporal.eligibility import _verified_provenance, _verified_version_content

_DOCUMENT_SUFFIX = re.compile(
    rf"\s+(?:của\s+)?(?P<kind>{_DOCUMENT_TYPE_MENTION.pattern})\s+"
    rf"(?:(?:số\s+)?(?P<number>{_DOCUMENT_NUMBER.pattern})|(?P<self>này)\b)",
    re.IGNORECASE,
)
_RANGE_PREFIX = re.compile(
    r"\b(?:điều|khoản|điểm)\s+\w+\s+(?:đến|tới|-)\s*(?:\w+\s*)?$",
    re.IGNORECASE,
)
_AMENDING_TITLE = re.compile(r"\bsửa\s+đổi\b|\bbổ\s+sung\b", re.IGNORECASE)


def provision_reference_spans(text: str) -> list[dict]:
    """Dùng grammar Điều/Khoản/Điểm sẵn có, giữ offset trên nguyên văn version."""
    by_end = {}
    for pattern in (
        _POINT_PATH,
        _SHARED_ARTICLE_PATH,
        _CLAUSE_PATH,
        _ARTICLE_BARE_LIST,
        _ARTICLE_PATH,
    ):
        for match in pattern.finditer(text):
            by_end[match.end()] = min(match.start(), by_end.get(match.end(), match.start()))
    result = []
    for end, start in sorted(by_end.items()):
        suffix = _DOCUMENT_SUFFIX.match(text, end)
        if suffix is None:
            continue
        # Một số hiệu áp dụng cho cả danh sách "Điều 1, Điều 2 của Luật số ...".
        while preceding := [
            (e, s)
            for e, s in by_end.items()
            if e < start and re.fullmatch(r"\s*(?:,|và)\s*", text[e:start], re.IGNORECASE)
        ]:
            _, start = max(preceding)
        references, complete = _reference_paths([text[start:end]])
        if _RANGE_PREFIX.search(text[:start]):
            complete = False
        result.append(
            {
                "source_span_start": start,
                "source_span_end": suffix.end(),
                "source_span_text": text[start : suffix.end()],
                "parsed_references": references,
                "reference_scope_complete": complete,
                "target_number": _normalized_number(suffix["number"]),
                "target_document_type": " ".join(suffix["kind"].casefold().split()),
                "self_reference": suffix["self"] is not None,
            }
        )
    return result


def provision_path(identity: dict) -> tuple[str, ...]:
    """Giữ độ hạt được dẫn, không gộp identity chỉ vì cùng số Điều."""
    return tuple(
        f"{part.split(':', 1)[0]}:{_normalize_label(part.split(':', 1)[1])}"
        for part in (identity.get("path") or [])
        if isinstance(part, str)
        and part.split(":", 1)[0] in {"ARTICLE", "CLAUSE", "POINT"}
        and ":" in part
    )


def reference_document_matches(reference: dict, document: dict) -> bool:
    """Số hiệu phải khớp chính xác; loại văn bản không được đổi nghĩa 'này'."""
    kind = reference["target_document_type"]
    declared = " ".join((document.get("type_raw") or "").casefold().split())
    title = " ".join((document.get("title") or "").casefold().split())
    kind_matches = (
        kind == declared
        or kind == "bộ luật"
        and declared == "luật"
        and (title.startswith("bộ luật"))
    )
    return bool(
        kind_matches
        and (
            reference["self_reference"]
            or (
                reference["target_number"] is not None
                and reference["target_number"]
                == _normalized_number(document.get("number_normalized"))
            )
        )
    )


def self_reference_scope_ok(
    reference: dict, text: str, source_identity: dict, document: dict, artifact_id: str | None
) -> bool:
    """Không bind 'này' trong lời trích sửa đổi sang văn bản đang chứa lời trích."""
    return bool(
        reference_document_matches(reference, document)
        and source_identity.get("document_id") == document.get("document_id")
        and document.get("artifact_id") == artifact_id
        and not _AMENDING_TITLE.search(document.get("title") or "")
        and not _AMENDING_TITLE.search(text)
        and not any(char in text for char in "\"“”'‘’")
    )


def resolve_provision_references(
    units: dict[str, dict],
    versions: dict[str, dict],
    identities: dict[str, dict],
    documents: dict[str, dict],
) -> tuple[list[dict], list[dict]]:
    """Chỉ trả fact có span nguồn và đích duy nhất; thiếu/mơ hồ giữ trong ledger."""
    numbers, paths = defaultdict(list), defaultdict(list)
    for document_id, row in documents.items():
        number = _normalized_number(row.get("number_normalized"))
        if number:
            numbers[number].append(document_id)
    for provision_id, row in identities.items():
        paths[(row.get("document_id"), provision_path(row))].append(provision_id)
    facts, ledger = [], []
    for version_id, unit in units.items():
        text = unit.get("text_raw")
        if not isinstance(text, str):
            continue
        references = provision_reference_spans(text)
        if not references:
            continue
        proof = unit.get("source_content_verification") or {}
        source_provision_id = versions.get(version_id, {}).get("provision_id")
        source_identity = (
            identities.get(source_provision_id, {}) if isinstance(source_provision_id, str) else {}
        )
        source_ok = (
            _verified_provenance(unit)
            and _verified_version_content(unit)
            and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
            and proof.get("version_content_sha256") == hashlib.sha256(text.encode()).hexdigest()
            and all(
                proof.get(p) == unit["provenance"].get(u)
                for p, u in (
                    ("artifact_id", "artifact_id"),
                    ("artifact_sha256", "artifact_sha256"),
                    ("source_content_sha256", "source_content_hash"),
                    ("source_locator", "source_locator"),
                )
            )
            and bool(source_identity)
        )
        for reference in references:
            base = {"source_version_id": version_id, **reference}
            if not source_ok or not reference["reference_scope_complete"]:
                ledger.append({**base, "reason": "REFERENCE_SOURCE_OR_SCOPE_UNRESOLVED"})
                continue
            if reference["self_reference"]:
                document_ids = [source_identity["document_id"]]
            else:
                document_ids = numbers.get(reference["target_number"], [])
            if len(document_ids) != 1:
                ledger.append(
                    {
                        **base,
                        "reason": "REFERENCE_DOCUMENT_NOT_UNIQUE",
                        "candidate_document_ids": document_ids,
                    }
                )
                continue
            document_id = document_ids[0]
            document = documents.get(document_id, {})
            scope_ok = (
                self_reference_scope_ok(
                    reference,
                    text,
                    source_identity,
                    document,
                    proof.get("artifact_id"),
                )
                if reference["self_reference"]
                else reference_document_matches(reference, document)
            )
            if not scope_ok:
                ledger.append({**base, "reason": "REFERENCE_DOCUMENT_SCOPE_UNRESOLVED"})
                continue
            for parsed in reference["parsed_references"]:
                candidates = [
                    pid
                    for pid in paths.get((document_id, tuple(parsed["structure_key"])), [])
                    if _matches_ancestors(parsed, {"structure_path": identities[pid]["path"]})
                ]
                if len(candidates) != 1:
                    ledger.append(
                        {
                            **base,
                            "reason": "REFERENCE_PROVISION_NOT_UNIQUE",
                            "target_document_id": document_id,
                            "parsed_reference": parsed,
                            "candidate_provision_ids": candidates,
                        }
                    )
                    continue
                facts.append(
                    {
                        **base,
                        "target_document_id": document_id,
                        "target_provision_id": candidates[0],
                        "target_structure_key": parsed["structure_key"],
                    }
                )
    return facts, ledger
