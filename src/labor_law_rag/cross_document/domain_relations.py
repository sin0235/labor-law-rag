"""Rà soát quan hệ trong miền lao động bằng toàn văn nguồn chính thức."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import unicodedata
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from html import unescape
from pathlib import Path

from labor_law_rag.cross_document.action_targets import (
    _CONJOINED_DOCUMENT,
    _DOCUMENT_NUMBER,
    _DOCUMENT_TYPE_MENTION,
    _normalized_number,
    _reference_identity_date_matches,
)
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.source_text import resolve_source_locator
from labor_law_rag.parsing.structure import _HtmlElements
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _verified_artifacts
from labor_law_rag.temporal.promotion import (
    _action_endpoint_key,
    _atomic_outputs,
    _index_action_endpoints,
    _require_inputs,
    _run,
    _verified_output,
)
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)

_OUTPUTS = (
    "domain_relation_decisions.jsonl",
    "source_verified_domain_relations.jsonl",
    "priority_relation_review_queue.jsonl",
    "deferred_transition_relation_decisions.jsonl",
)
_RAW_CONTEXT_TYPES = {
    1: "REPEALS",
    3: "LEGAL_BASIS",
    4: "REFERENCES",
    6: "CORRECTS",
    7: "CONSOLIDATES",
    8: "GUIDES_APPLICATION",
    9: "DETAILS_OR_GUIDES",
    10: "AMENDS",
    12: "REPLACES",
    14: "EXPLAINS",
}
_ACTION_RAW_TYPES = {"AMEND": 10, "ADD": 10, "REPEAL": 1, "REPLACE": 12, "CORRECT": 6}
_ACTION_RELATION_TYPES = {
    "AMEND": "AMENDS",
    "ADD": "AMENDS",
    "REPEAL": "REPEALS",
    "REPLACE": "REPLACES",
    "CORRECT": "CORRECTS",
}
_DIRECT_SOURCE_CONTEXT_TYPES = {"AMENDS", "REPEALS", "REPLACES", "CORRECTS", "REFERENCES"}
_REVIEWED_OUT_DECISIONS = {
    "REVIEWED_OUT_RELATION_TYPE_FALSE_POSITIVE",
    "REVIEWED_OUT_UNSUPPORTED_IMPLEMENTATION_RELATION",
    "REVIEWED_OUT_ANACHRONISTIC_TARGET_IDENTITY",
}
_MANUAL_VERIFIED_DECISION = "VERIFIED_DIRECT_OFFICIAL_SOURCE"
_REVIEWED_UNRESOLVED_DECISION = "REVIEWED_NO_DIRECT_SOURCE_FOUND"
_CHECKED_SOURCE_SCOPE = "FULL_OFFICIAL_SOURCE_DOCUMENT_AND_ENDPOINT"
_CHECKED_SOURCE_ONLY_SCOPE = "FULL_OFFICIAL_SOURCE_DOCUMENT_ENDPOINT_UNAVAILABLE"
_PREAMBLE_END = re.compile(
    r"^(?:phần|chương|mục|tiểu\s+mục|điều)\s+(?:[ivxlcdm]+|\d+)\b",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _load_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def _load_relation_review_decisions(
    path: Path,
    catalog_sha256: str,
    snapshot_cutoff: str,
    review_source_queue_path: Path | None = None,
) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict)
        or data.get("schema_version") not in {1, 2, 3, 4}
        or data.get("catalog_sha256") != catalog_sha256
        or data.get("snapshot_cutoff") != snapshot_cutoff
        or data.get("normative_graph_eligible") is not False
        or not isinstance(data.get("decisions"), list)
    ):
        raise ValueError("domain relation review decisions do not match the snapshot")
    decisions = {}
    for decision in data["decisions"]:
        candidate_id = decision.get("relation_candidate_id")
        if (
            not isinstance(candidate_id, str)
            or candidate_id in decisions
            or decision.get("decision_status")
            not in _REVIEWED_OUT_DECISIONS
            | {_MANUAL_VERIFIED_DECISION, _REVIEWED_UNRESOLVED_DECISION}
            or not isinstance(decision.get("source_external_id"), str)
            or not isinstance(decision.get("target_external_id"), str)
            or not isinstance(decision.get("relation_type_raw"), int)
            or not isinstance(decision.get("source_artifact_sha256"), str)
            or not isinstance(decision.get("review_basis"), str)
            or not decision["review_basis"]
            or not isinstance(decision.get("official_source_url"), str)
            or not decision["official_source_url"].startswith(
                (
                    "https://vbpl.vn/",
                    "https://vbpl-bientap-gateway.moj.gov.vn/",
                    "https://congbao.chinhphu.vn/",
                )
            )
        ):
            raise ValueError(f"invalid domain relation review decision: {candidate_id}")
        if data["schema_version"] in {3, 4} and (
            not isinstance(decision.get("reviewed_at"), str)
            or not decision["reviewed_at"]
            or (
                decision.get("checked_source_scope") == _CHECKED_SOURCE_SCOPE
                and (
                    not isinstance(decision.get("target_artifact_sha256"), str)
                    or not decision["target_artifact_sha256"]
                )
            )
            or (
                decision.get("checked_source_scope") == _CHECKED_SOURCE_ONLY_SCOPE
                and (
                    decision.get("target_artifact_sha256") is not None
                    or (
                        decision.get("decision_status") not in _REVIEWED_OUT_DECISIONS
                        and not (
                            data["schema_version"] == 4
                            and decision.get("decision_status") == _REVIEWED_UNRESOLVED_DECISION
                            and decision.get("review_reason_code") == "MISSING_VERIFIED_ENDPOINT"
                        )
                    )
                )
            )
            or decision.get("checked_source_scope")
            not in {_CHECKED_SOURCE_SCOPE, _CHECKED_SOURCE_ONLY_SCOPE}
        ):
            raise ValueError(f"invalid schema v3 domain relation review: {candidate_id}")
        if decision["decision_status"] == _MANUAL_VERIFIED_DECISION:
            required = (
                "evidence_artifact_key",
                "evidence_artifact_sha256",
                "evidence_locator",
                "matched_text",
                "source_span_text",
                "source_span_sha256",
                "target_artifact_sha256",
                "reviewed_at",
            )
            if data["schema_version"] not in {2, 3, 4} or any(
                not isinstance(decision.get(key), str) or not decision[key] for key in required
            ):
                raise ValueError(f"invalid positive domain relation review: {candidate_id}")
            if data["schema_version"] in {3, 4} and decision.get(
                "verified_relation_type"
            ) not in set(_RAW_CONTEXT_TYPES.values()):
                raise ValueError(f"invalid verified relation type: {candidate_id}")
        if decision["decision_status"] == _REVIEWED_UNRESOLVED_DECISION and (
            data["schema_version"] not in {3, 4}
            or decision.get("review_reason_code")
            not in {
                "NO_DIRECT_SOURCE_SPAN_FOUND",
                "SOURCE_SPAN_TYPE_CONFLICT",
                "ACTION_OR_TYPE_SOURCE_MISSING",
                "MISSING_VERIFIED_ACTION_PATH",
                *({"MISSING_VERIFIED_ENDPOINT"} if data["schema_version"] == 4 else set()),
            }
        ):
            raise ValueError(f"invalid unresolved domain relation review: {candidate_id}")
        decisions[candidate_id] = decision
    if data["schema_version"] in {3, 4}:
        if review_source_queue_path is None:
            raise ValueError("schema v3 relation reviews require a source review queue")
        queue_sha256 = _sha256(review_source_queue_path)
        queue_run = _run(review_source_queue_path.parent / "run.json", "review source queue")
        if (
            data.get("review_source_queue_sha256") != queue_sha256
            or data.get("review_source_queue_count")
            != queue_run.get("counts", {}).get("priority_relation_review_queue")
            or queue_run.get("catalog_sha256") != catalog_sha256
            or queue_run.get("snapshot_cutoff") != snapshot_cutoff
            or queue_run.get("output_sha256", {}).get("priority_relation_review_queue.jsonl")
            != queue_sha256
        ):
            raise ValueError("domain relation review source queue is stale")
        queue = _load_jsonl(review_source_queue_path)
        queue_by_id: dict[str, dict] = {}
        for row in queue:
            candidate_id = row.get("relation_candidate_id")
            if isinstance(candidate_id, str):
                queue_by_id[candidate_id] = row
        if len(queue_by_id) != len(queue) or len(queue) != data["review_source_queue_count"]:
            raise ValueError("domain relation review source queue has missing or duplicate IDs")
        missing = set(queue_by_id) - set(decisions)
        if missing:
            raise ValueError(f"domain relation review batch is incomplete: {sorted(missing)[:3]}")
        for candidate_id, row in queue_by_id.items():
            decision = decisions[candidate_id]
            if (
                decision.get("source_external_id") != row.get("source_external_id")
                or decision.get("target_external_id") != row.get("target_external_id")
                or decision.get("relation_type_raw") != row.get("relation_type_raw")
                or decision.get("prior_relation_review_decision")
                != row.get("relation_review_decision")
                or (
                    decision.get("checked_source_scope") != _CHECKED_SOURCE_SCOPE
                    and not (
                        data["schema_version"] == 4
                        and row.get("relation_review_decision") == "NEEDS_ENDPOINT"
                        and decision.get("checked_source_scope") == _CHECKED_SOURCE_ONLY_SCOPE
                        and decision.get("review_reason_code") == "MISSING_VERIFIED_ENDPOINT"
                    )
                )
            ):
                raise ValueError(f"stale review batch decision: {candidate_id}")
    return decisions


def _manual_source_evidence(review: dict, records_by_key: dict[str, dict]) -> dict:
    record = records_by_key.get(review["evidence_artifact_key"])
    if record is None or record.get("sha256") != review["evidence_artifact_sha256"]:
        raise ValueError(f"stale relation evidence artifact: {review['relation_candidate_id']}")
    source_path = Path(record["storage_path"])
    if _sha256(source_path) != record["sha256"]:
        raise ValueError(f"relation evidence checksum mismatch: {review['relation_candidate_id']}")
    locator = review["evidence_locator"]
    if locator.startswith("pdf.pages["):
        source_span = resolve_source_locator(source_path, locator, expected_sha256=record["sha256"])
    elif source_path.suffix == ".json" and locator.startswith("$.data.references["):
        match = re.fullmatch(r"\$\.data\.references\[(\d+)\]", locator)
        if match is None:
            raise ValueError(
                f"invalid relation evidence locator: {review['relation_candidate_id']}"
            )
        payload = json.loads(source_path.read_text(encoding="utf-8"))
        references = (payload.get("data") or {}).get("references") or []
        index = int(match.group(1))
        if index >= len(references):
            raise ValueError(
                f"relation evidence reference missing: {review['relation_candidate_id']}"
            )
        source_span = json.dumps(references[index], ensure_ascii=False, sort_keys=True)
    else:
        if source_path.suffix == ".json":
            payload = json.loads(source_path.read_text(encoding="utf-8"))
            content = ((payload.get("data") or {}).get("documentContent") or {}).get("content")
        else:
            content = source_path.read_text(encoding="utf-8")
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"relation evidence has no text: {review['relation_candidate_id']}")
        if locator == "html.title":
            title = re.search(
                r"<title(?:\s[^>]*)?>(.*?)</title>", content, re.IGNORECASE | re.DOTALL
            )
            source_span = (
                " ".join(re.sub(r"<[^>]+>", "", unescape(title.group(1))).split())
                if title is not None
                else None
            )
        else:
            match = re.search(r"html_elements\[(\d+)\]$", locator)
            if match is None:
                raise ValueError(
                    f"invalid relation evidence locator: {review['relation_candidate_id']}"
                )
            elements = _elements_and_preamble(content)[0]
            element = next(
                (item for item in elements if item["index"] == int(match.group(1))),
                None,
            )
            source_span = element["text"] if element is not None else None
    if not isinstance(source_span, str) or source_span != review["source_span_text"]:
        raise ValueError(f"stale relation evidence span: {review['relation_candidate_id']}")
    if hashlib.sha256(source_span.encode()).hexdigest() != review["source_span_sha256"]:
        raise ValueError(
            f"relation evidence span checksum mismatch: {review['relation_candidate_id']}"
        )
    normalized_text = " ".join(unicodedata.normalize("NFKC", source_span).casefold().split())
    normalized_match = " ".join(
        unicodedata.normalize("NFKC", review["matched_text"]).casefold().split()
    )
    start = normalized_text.find(normalized_match)
    if start < 0:
        raise ValueError(f"relation matched text is absent: {review['relation_candidate_id']}")
    return {
        "legal_basis_provision_id": None,
        "source_version_id": None,
        "artifact_id": record["artifact_id"],
        "artifact_locator": review["evidence_locator"],
        "normalized_text_span_start": start,
        "normalized_text_span_end": start + len(normalized_match),
        "source_span_text": source_span,
        "context_relation_type": review.get("verified_relation_type")
        or _RAW_CONTEXT_TYPES[review["relation_type_raw"]],
        "source_evidence_kind": "MANUAL_DIRECT_OFFICIAL_SOURCE",
    }


def _bind_version_span(evidence: dict, version: dict) -> dict:
    """Đổi offset chuẩn hóa/context sang span chính xác trên nội dung version đã khóa."""
    text = version.get("text_raw") or version.get("text_normalized")
    span = evidence.get("source_span_text")
    start, end = (
        evidence.get("normalized_text_span_start"),
        evidence.get("normalized_text_span_end"),
    )
    if not isinstance(text, str) or not isinstance(span, str):
        return evidence
    if (
        type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(text)
        and text[start:end] == span
    ):
        return evidence | {"source_span_start": start, "source_span_end": end}
    normalized_span = " ".join(unicodedata.normalize("NFKC", span).casefold().split())
    matched = evidence.get("matched_text")
    if not isinstance(matched, str):
        if type(start) is int and type(end) is int and 0 <= start < end <= len(normalized_span):
            matched = normalized_span[start:end]
        elif type(start) is int and type(end) is int and end - start == len(span):
            matched = span
        else:
            return evidence
    pattern = re.escape(matched.strip()).replace(r"\ ", r"\s+")
    if not pattern:
        return evidence
    matches = list(re.finditer(pattern, text, re.IGNORECASE))
    if len(matches) != 1:
        return evidence
    match = matches[0]
    return evidence | {
        "source_span_start": match.start(),
        "source_span_end": match.end(),
        "source_span_text": text[match.start() : match.end()],
    }


def _bind_source_version(
    evidence: dict,
    source_document_id: str,
    versions_by_element: dict[tuple[str, str, int], list[dict]],
) -> dict:
    """Gắn đoạn nguồn vào đúng một phiên bản quy định bằng bộ định vị nguồn đã khóa."""

    direct_id = evidence.get("source_version_id")
    match = re.search(r"html_elements\[(\d+)\]$", evidence.get("artifact_locator") or "")
    if match is None:
        return evidence | {"source_version_binding_status": "NO_SOURCE_ELEMENT_LOCATOR"}
    artifact_id = evidence.get("artifact_id")
    if not isinstance(artifact_id, str):
        return evidence | {"source_version_binding_status": "NO_SOURCE_ELEMENT_LOCATOR"}
    versions = versions_by_element.get((source_document_id, artifact_id, int(match.group(1))), [])
    if isinstance(direct_id, str):
        direct = [version for version in versions if version.get("version_id") == direct_id]
        return (_bind_version_span(evidence, direct[0]) if len(direct) == 1 else evidence) | {
            "source_version_binding_status": "DIRECT_PROVISION_VERSION"
        }
    if len(versions) != 1:
        return evidence | {
            "source_version_binding_status": (
                "NO_SOURCE_VERSION_MATCH" if not versions else "AMBIGUOUS_SOURCE_VERSION_MATCH"
            )
        }
    version = versions[0]
    return _bind_version_span(evidence, version) | {
        "legal_basis_provision_id": version["provision_id"],
        "source_version_id": version["version_id"],
        "source_version_content_hash": version["content_hash"],
        "source_version_binding_status": "EXACT_UNIQUE_SOURCE_ELEMENT",
    }


def _elements_and_preamble(content: str) -> tuple[list[dict], set[int]]:
    parser = _HtmlElements()
    parser.feed(content)
    parser.close()
    preamble_indexes = set()
    for element in parser.elements:
        if any(name.startswith("prov-") for name in element["classes"]) or _PREAMBLE_END.match(
            element["text"]
        ):
            break
        preamble_indexes.add(element["index"])
    return parser.elements, preamble_indexes


def _preamble_title_date_evidence(
    candidate: dict,
    target: dict | None,
    elements: list[dict],
    preamble_indexes: set[int],
    artifact: dict,
) -> dict | None:
    if candidate.get("relation_type_raw") != 3 or not target:
        return None
    title = target.get("title")
    number = target.get("number_normalized")
    issue_date = target.get("issue_date")
    if not (
        isinstance(title, str)
        and title
        and isinstance(number, str)
        and number
        and isinstance(issue_date, str)
        and issue_date
    ):
        return None
    title = re.sub(rf"\s+số\s+{re.escape(number)}.*$", "", title, flags=re.IGNORECASE)
    normalized_title = " ".join(unicodedata.normalize("NFKC", title).casefold().split())
    try:
        year, month, day = map(int, issue_date.split("-"))
    except ValueError:
        return None
    date_pattern = re.compile(
        rf"\bngày\s+0?{day}\s+tháng\s+0?{month}\s+năm\s+{year}\b",
        re.IGNORECASE,
    )
    for element in elements:
        if element["index"] not in preamble_indexes:
            continue
        text = element["text"]
        normalized_text = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
        start = normalized_text.find(normalized_title)
        if start < 0 or not date_pattern.search(normalized_text):
            continue
        return {
            "legal_basis_provision_id": None,
            "source_version_id": None,
            "artifact_id": artifact["artifact_id"],
            "artifact_locator": (
                f"$.data.documentContent.content.html_elements[{element['index']}]"
            ),
            "normalized_text_span_start": start,
            "normalized_text_span_end": start + len(normalized_title),
            "source_span_text": text,
            "context_relation_type": "LEGAL_BASIS",
            "source_evidence_kind": "DOCUMENT_PREAMBLE_TITLE_AND_ISSUE_DATE",
        }
    return None


def _title_reference_evidence(
    candidate: dict, target: dict | None, elements: list[dict], artifact: dict
) -> list[dict]:
    if candidate.get("relation_type_raw") != 4 or not target:
        return []
    title = target.get("title")
    number = target.get("number_normalized")
    if not (isinstance(title, str) and title and isinstance(number, str) and number):
        return []
    normalized_title = " ".join(unicodedata.normalize("NFKC", title).casefold().split())
    normalized_number = " ".join(unicodedata.normalize("NFKC", number).casefold().split())
    normalized_title = re.sub(
        rf"\s+số\s+{re.escape(normalized_number)}(?=\s|$)",
        "",
        normalized_title,
        count=1,
    )
    evidence = []
    for element in elements:
        text = element["text"]
        normalized_text = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
        start = normalized_text.find(normalized_title)
        if start < 0:
            continue
        context_type, context = _relation_context_kind(
            normalized_text, start, start + len(normalized_title)
        )
        if context_type != "REFERENCES":
            continue
        evidence.append(
            {
                "legal_basis_provision_id": None,
                "source_version_id": None,
                "artifact_id": artifact["artifact_id"],
                "artifact_locator": (
                    f"$.data.documentContent.content.html_elements[{element['index']}]"
                ),
                "normalized_text_span_start": start,
                "normalized_text_span_end": start + len(normalized_title),
                "source_span_text": context,
                "context_relation_type": "REFERENCES",
                "source_evidence_kind": "DOCUMENT_TITLE_REFERENCE",
            }
        )
    return evidence


def _title_guidance_evidence(
    candidate: dict, target: dict | None, elements: list[dict], artifact: dict
) -> list[dict]:
    if candidate.get("relation_type_raw") != 9 or not target:
        return []
    title = target.get("title")
    number = target.get("number_normalized")
    if not (isinstance(title, str) and title and isinstance(number, str) and number):
        return []
    normalized_title = " ".join(unicodedata.normalize("NFKC", title).casefold().split())
    normalized_number = " ".join(unicodedata.normalize("NFKC", number).casefold().split())
    normalized_title = re.sub(
        rf"\s+số\s+{re.escape(normalized_number)}(?=\s|$)",
        "",
        normalized_title,
        count=1,
    )
    current_document = r"(?:thông tư|nghị quyết|nghị định|quyết định|văn bản)(?: liên tịch)?"
    direct_guidance = re.compile(
        rf"(?:^hướng dẫn (?:thi hành|áp dụng)|{current_document} này\b[^.;:]{{0,200}}"
        rf"\bhướng dẫn (?:thi hành|áp dụng)|(?:ban hành )?{current_document}(?: này)?\s+"
        rf"quy định\b[^.;:]{{0,240}}\bthi hành(?: một số quy định của)?)\s+"
        rf"{re.escape(normalized_title)}\b",
        re.IGNORECASE,
    )
    evidence = []
    for element in elements:
        text = element["text"]
        normalized_text = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
        match = direct_guidance.search(normalized_text)
        if match is None:
            continue
        start = normalized_text.find(normalized_title, match.start(), match.end())
        evidence.append(
            {
                "legal_basis_provision_id": None,
                "source_version_id": None,
                "artifact_id": artifact["artifact_id"],
                "artifact_locator": (
                    f"$.data.documentContent.content.html_elements[{element['index']}]"
                ),
                "normalized_text_span_start": start,
                "normalized_text_span_end": start + len(normalized_title),
                "source_span_text": text,
                "context_relation_type": "DETAILS_OR_GUIDES",
                "source_evidence_kind": "DOCUMENT_TITLE_GUIDANCE",
            }
        )
    return evidence


def _inherited_element_contexts(elements: list[dict]) -> dict[int, str]:
    inherited = None
    contexts = {}
    for element in elements:
        classes = element["classes"]
        if classes & {"prov-article", "prov-chapter", "prov-section"}:
            inherited = None
        if "prov-clause" in classes:
            inherited = (
                "REPEALS"
                if re.search(
                    r"\bsau đây hết hiệu lực(?: thi hành)?\b",
                    element["text"],
                    re.IGNORECASE,
                )
                else None
            )
        elif inherited and classes & {"prov-item", "prov-content"}:
            contexts[element["index"]] = inherited
    return contexts


def _relation_context_kind(text: str, start: int, end: int) -> tuple[str, str]:
    context = text[max(0, start - 320) : min(len(text), end + 320)]
    before = " ".join(text[max(0, start - 320) : start].casefold().split())
    legal_basis = re.search(
        r"(?:^|[.;:]\s*)căn cứ\s+(?:bộ luật|luật|pháp lệnh|nghị quyết|nghị định|"
        r"quyết định|thông tư)[^.;:]{0,220}$",
        before,
    )
    historical_amendment = re.search(
        r"(?:đã\s+)?được\s+sửa đổi(?:,\s*bổ sung)?[^.;:]{0,100}\btheo\s+"
        r"(?:bộ luật|luật|nghị định|quyết định|thông tư)\s+số\s*$",
        before,
    )
    historical_list = re.search(
        r"(?:đã\s+)?được\s+sửa đổi(?:,\s*bổ sung)?[^.;:]{0,100}\btheo\s+"
        r"(?:(?!\)\s+và\b)[^.;:])*$",
        before,
    )
    if historical_amendment or historical_list:
        return ("LEGAL_BASIS" if legal_basis else "REFERENCES"), context
    whole_text = " ".join(text.casefold().split())
    if re.match(r"^(?:\d+\.\s*)?thay thế cụm từ\b[^.;:]{0,240}\bquy định tại\b", whole_text):
        return "AMENDS", context
    direct_action = list(
        re.finditer(
            r"(?:sửa đổi(?:,\s*bổ sung)?|bổ sung)\b\s+"
            r"(?:(?:(?:một số|các)\s+điều|(?:điểm|khoản|điều)\s+[^.;:]{0,100})"
            r"\s+(?:của\s+)?)?"
            r"(?:bộ luật|luật|pháp lệnh|nghị quyết|nghị định|quyết định|thông tư)\b"
            r"[^.;:]{0,160}\bsố\s*$",
            before,
        )
    )
    direct_action = [match for match in direct_action if not _DOCUMENT_NUMBER.search(match.group())]
    if direct_action:
        preceding_context = before[: direct_action[-1].start()]
        document_title = re.search(
            _DOCUMENT_TYPE_MENTION.pattern + r"\s*$",
            preceding_context,
            re.IGNORECASE,
        )
        enactment = re.search(
            r"\bban hành\s+" + _DOCUMENT_TYPE_MENTION.pattern + r"\s*$",
            preceding_context,
            re.IGNORECASE,
        )
        if _DOCUMENT_NUMBER.search(preceding_context) or (document_title and not enactment):
            return (
                "LEGAL_BASIS" if re.match(r"^\s*căn cứ\b", whole_text) else "REFERENCES"
            ), context
        prefix = before[max(0, direct_action[-1].start() - 12) : direct_action[-1].start()]
        if not prefix.endswith("được "):
            return "AMENDS", context
    # Chủ thể là văn bản trực tiếp trong cùng câu, không phải số hiệu nằm trong tên của nó.
    separators = list(re.finditer(r"[.;]\s+", text[:start]))
    clause_start = separators[-1].end() if separators else 0
    tail = re.split(r"[.;]\s+", text[end:], maxsplit=1)[0]
    tail = " ".join(tail.casefold().split())
    expiry = re.search(r"\bhết hiệu lực(?: thi hành)?\b", tail)
    if expiry and not re.search(r"\b(?:không|chưa)(?:\s+bị)?\s*$", tail[: expiry.start()]):
        preceding = list(_DOCUMENT_NUMBER.finditer(text, clause_start, end))
        first_subject = preceding and preceding[0].start() == start
        subject_prefix = text[clause_start : preceding[0].start()] if preceding else ""
        subject_document = re.fullmatch(
            r"\s*(?:(?:\d+|[a-zđ])[.):]\s*)?(?:các\s+)?"
            + _DOCUMENT_TYPE_MENTION.pattern
            + r"(?:\s+[^.;:\d]*?)?(?:\s+số)?\s*",
            subject_prefix,
            re.IGNORECASE,
        )
        direct_list = bool(_CONJOINED_DOCUMENT.search(text[max(clause_start, start - 80) : start]))
        direct_list = direct_list or bool(
            re.search(
                r"\bvà\s+" + _DOCUMENT_TYPE_MENTION.pattern + r"\s+số\s*$",
                text[clause_start:start],
                re.IGNORECASE,
            )
        )
        nested_title = re.search(
            r"\b(?:hướng dẫn|quy định chi tiết|ban hành kèm theo)\b",
            text[clause_start:start],
            re.IGNORECASE,
        )
        if subject_document and not nested_title and (first_subject or direct_list):
            return "REPEALS", context
    guidance = re.search(
        r"(?:^|[.;:]\s*)(?:hướng dẫn (?:thi hành|thực hiện|áp dụng)|quy định chi tiết)\b"
        r"[^.;:]{0,280}\bsố\s*$",
        before,
    )
    if guidance and not _DOCUMENT_NUMBER.search(guidance.group()):
        return "DETAILS_OR_GUIDES", context
    direct_guidance = re.match(
        r"(?:thông tư|nghị định|nghị quyết|quyết định|văn bản)(?: liên tịch)? này\s+"
        r"hướng dẫn\b[^.;:]{0,280}\bsố\s*$",
        before,
    )
    if direct_guidance and not _DOCUMENT_NUMBER.search(direct_guidance.group()):
        return "DETAILS_OR_GUIDES", context
    subjects = list(
        re.finditer(
            r"(?:thông tư|nghị định|nghị quyết|quyết định|văn bản)(?: liên tịch)? này\b",
            before,
        )
    )
    if subjects:
        tail = before[subjects[-1].end() :]
        guidance = re.search(
            r"hướng dẫn áp dụng|quy định chi tiết|hướng dẫn thi hành|hướng dẫn thực hiện",
            tail,
        )
        if (
            guidance
            and not _DOCUMENT_NUMBER.search(tail[: guidance.start()])
            and not _DOCUMENT_NUMBER.search(tail[guidance.end() :])
        ):
            if guidance.group() == "hướng dẫn áp dụng":
                return "GUIDES_APPLICATION", context
            return "DETAILS_OR_GUIDES", context
    if legal_basis:
        return "LEGAL_BASIS", context
    return "REFERENCES", context


def _slice_name(
    source_id: str, target_id: str | None, domain_ids: set[str], priority_boundary_ids: set[str]
) -> str | None:
    if source_id not in domain_ids and target_id not in domain_ids:
        return None
    if source_id in domain_ids and target_id in domain_ids:
        return "DOMAIN_INTERNAL"
    if source_id in priority_boundary_ids or target_id in priority_boundary_ids:
        return "DOMAIN_PRIORITY_BOUNDARY"
    return "DOMAIN_OTHER_BOUNDARY"


def _source_aligned_actions(actions: list[dict], evidence: dict | None) -> list[dict]:
    """Nối Action theo nguồn trực tiếp khi loại metadata đã bị nguồn sửa lại."""
    if evidence is None:
        return []
    return [
        action
        for action in actions
        if _ACTION_RELATION_TYPES.get(action["action_type"]) == evidence["context_relation_type"]
        and action.get("artifact_id") == evidence.get("artifact_id")
        and action.get("artifact_locator") == evidence.get("artifact_locator")
        and action.get("asserted_by_provision_id") == evidence.get("legal_basis_provision_id")
        and isinstance(evidence.get("legal_basis_provision_id"), str)
    ]


def _source_action_aligned(action: dict, evidence: dict, provisions: dict | None) -> bool:
    if _source_aligned_actions(
        [action],
        evidence
        | {
            "legal_basis_provision_id": evidence.get("legal_basis_provision_id")
            or action["asserted_by_provision_id"]
        },
    ):
        return True
    source = (provisions or {}).get(action["asserted_by_provision_id"], {})
    text_replacement = (
        action.get("action_type") == "REPLACE"
        and evidence["context_relation_type"] == "AMENDS"
        and re.match(
            r"^(?:\d+[.)]\s*)?thay\s+thế\s+(?:cụm\s+)?từ\b",
            source.get("heading_text", ""),
            re.IGNORECASE,
        )
    )
    if (
        not provisions
        or action.get("artifact_id") != evidence.get("artifact_id")
        or (
            _ACTION_RELATION_TYPES.get(action["action_type"]) != evidence["context_relation_type"]
            and not text_replacement
        )
    ):
        return False
    if (
        text_replacement
        and action.get("artifact_locator") == evidence.get("artifact_locator")
        and evidence.get("legal_basis_provision_id") in (None, action["asserted_by_provision_id"])
    ):
        return True
    if evidence.get("source_evidence_kind") == "DOCUMENT_PREAMBLE" and re.match(
        r"^[—–-]*\s*(?:(?:Quốc\s+hội|Chính\s+phủ|Bộ\s+trưởng[^.;]{0,180})\s+ban\s+hành\s+"
        r"(?:Luật|Bộ\s+luật|Nghị\s+định|Thông\s+tư)\s+)?"
        r"(?:s[ửư]a\s+đổi|bổ\s+sung)\b",
        (evidence.get("source_span_text") or "").strip(),
        re.IGNORECASE,
    ):
        return True
    if (
        action.get("document_list_operation") is True
        and action.get("source_list_item_locator") == evidence.get("artifact_locator")
        and any(
            segment.get("locator") == evidence.get("artifact_locator")
            for segment in action.get("source_context_segments", [])
        )
    ):
        return True
    node = provisions.get(action["asserted_by_provision_id"])
    context = " ".join((evidence.get("source_span_text") or "").casefold().split())
    heading = " ".join((node or {}).get("heading_text", "").casefold().split())
    if (
        evidence.get("legal_basis_provision_id") in (None, action["asserted_by_provision_id"])
        and heading
        and context.startswith(heading)
    ):
        return True
    seen = set()
    while node and node.get("parent_id") not in seen:
        parent_id = node.get("parent_id")
        if parent_id is not None and parent_id == evidence.get("legal_basis_provision_id"):
            return True
        seen.add(parent_id)
        node = provisions.get(parent_id)
        heading = " ".join((node or {}).get("heading_text", "").casefold().split())
        if not evidence.get("legal_basis_provision_id") and heading and context.startswith(heading):
            return True
    return False


def _source_verified_actions_at_span(
    actions: list[dict],
    evidence: dict | None,
    provisions: dict[str, dict] | None = None,
) -> list[dict]:
    """Bind Action nguồn đã xác minh; không đòi bản sửa đổi phải được dựng xong."""
    if evidence is None:
        return []

    return [
        action
        for action in actions
        if action.get("verification_status") == "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED"
        and action.get("effective_date_bound_state") == "KNOWN"
        and isinstance(action.get("effective_date"), str)
        and _source_action_aligned(action, evidence, provisions)
    ]


def _decision(
    candidate: dict, evidence: list[dict], action_ids: list[str]
) -> tuple[str, bool, dict | None]:
    if candidate.get("endpoint_resolution_status") != "RESOLVED_EXTERNAL_ALIAS":
        return "NEEDS_ENDPOINT", False, None
    if action_ids:
        return "VERIFIED_ACTION_BACKED", True, None
    raw_type = candidate.get("relation_type_raw")
    expected = _RAW_CONTEXT_TYPES.get(raw_type) if isinstance(raw_type, int) else None
    matching = next((item for item in evidence if item["context_relation_type"] == expected), None)
    if matching is not None:
        return "VERIFIED_SOURCE_SPAN", True, matching
    corrected = next(
        (
            item
            for item in evidence
            if item["context_relation_type"] in _DIRECT_SOURCE_CONTEXT_TYPES
        ),
        None,
    )
    if corrected is not None:
        return "VERIFIED_SOURCE_SPAN_TYPE_CORRECTED", True, corrected
    if evidence:
        return "CONFLICT_SOURCE_SPAN_TYPE", False, evidence[0]
    if expected is None:
        return "NEEDS_ACTION_OR_TYPE_SOURCE", False, None
    return "NEEDS_SOURCE_SPAN", False, None


def _cessation_date_aligned(candidate: dict, action: dict) -> bool:
    """Ngày phát sinh phải gắn lệnh cessation, không lấy ngày ban hành target trong tên."""
    from labor_law_rag.cross_document.legal_candidates import _parse_date

    text = candidate.get("source_context") or ""
    verb = re.search(r"hết\s+hiệu\s+lực(?:\s+thi\s+hành)?", text, re.IGNORECASE)
    if verb is None or action.get("effective_date_bound_state") != "KNOWN":
        return False
    if candidate.get("document_list_operation") is True and re.match(
        r"^(?:\d+[.)]\s*)?Kể\s+từ\s+ngày\s+(?:Nghị\s+định|Thông\s+tư|Luật|Bộ\s+luật|Quyết\s+định)\s+này\s+có\s+hiệu\s+lực\b",
        text,
        re.IGNORECASE,
    ):
        return True
    suffix = text[verb.end() :]
    relative = re.match(
        r"\s+(?:kể\s+)?từ\s+ngày\s+(?:Thông\s+tư(?:\s+liên\s+tịch)?|"
        r"Nghị\s+định|Bộ\s+luật|Luật|Quyết\s+định)\s+này\s+có\s+hiệu\s+lực\b",
        suffix,
        re.IGNORECASE,
    )
    if relative:
        return True
    explicit = re.match(
        r"\s+(?:kể\s+)?từ\s+(?:ngày\s+)?(\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4}|"
        r"\d{1,2}[/-]\d{1,2}[/-]\d{4})",
        suffix,
        re.IGNORECASE,
    )
    return bool(explicit and _parse_date(explicit.group(1))[0] == action.get("effective_date"))


def _source_action_processing_context(directory: Path, catalog_sha256: str) -> dict:
    """Nối ledger consumer đã khóa và kiểm lại phân hoạch, không dựng nội dung target ngoài miền."""
    from labor_law_rag.cross_document.domain_scope import (
        load_provision_domain_scope,
        scope_processing_documents,
    )
    from labor_law_rag.cross_document.source_verification import (
        _action_consumers,
        _scope_node_consumers,
        _verify_target_lineage,
    )
    from labor_law_rag.temporal.processing_scope import verify_processing_scope

    run = _run(directory / "run.json", "source Action reconstruction")
    binding = run["inputs"]["temporal_processing_scope"]
    ledger_dir = Path(binding["path"])
    if _sha256(ledger_dir / "run.json") != binding["sha256"]:
        raise ValueError("source Action processing lineage không khớp")
    ledger_run = verify_processing_scope(ledger_dir, catalog_sha256, run["inputs"])
    paths = {Path(row["path"]).name: Path(row["path"]) for row in ledger_run["inputs"].values()}
    scope_dir = paths["provision_domain_decisions.jsonl"].parent
    load_provision_domain_scope(scope_dir, catalog_sha256)
    targets_dir = paths["action_provision_targets.jsonl"].parent
    _verify_target_lineage(
        _run(targets_dir / "run.json", "source Action targets"),
        paths["priority_review_queue.jsonl"],
        paths["adjudications.jsonl"].parent,
        paths["structure_candidates.jsonl"].parent,
        paths["documents.jsonl"].parent,
        paths["document_relation_candidates.jsonl"].parent,
        scope_dir,
    )
    scope_rows = _load_jsonl(paths["provision_domain_decisions.jsonl"])
    provisions = {row["provision_id"]: row for row in scope_rows}
    by_node = {row["source_node_candidate_id"]: row for row in scope_rows}
    node_consumers = _scope_node_consumers(scope_rows, scope_processing_documents(scope_dir))
    adjudications = {row["subject_id"]: row for row in _load_jsonl(paths["adjudications.jsonl"])}
    targets = defaultdict(list)
    for row in _load_jsonl(paths["action_provision_targets.jsonl"]):
        targets[row["source_action_candidate_id"]].append(row)
    ledger = {
        row["source_action_candidate_id"]: row
        for row in _load_jsonl(ledger_dir / "action_processing_decisions.jsonl")
    }
    by_pair = defaultdict(list)
    for item in _load_jsonl(paths["priority_review_queue.jsonl"]):
        if item["subject_type"] != "LEGISLATIVE_ACTION_CANDIDATE":
            continue
        decision = adjudications[item["subject_id"]]
        expected = _action_consumers(item, decision, targets[item["subject_id"]], node_consumers)
        stored = ledger[item["subject_id"]]
        if any(stored.get(key) != value for key, value in expected.items()):
            raise ValueError("source Action consumer proof không khớp phân hoạch hiện có")
        source = by_node[item["asserting_node_candidate_id"]]
        alignment = item | {"asserted_by_provision_id": source["provision_id"]}
        for target in item["candidate_target_document_ids"]:
            target_scope = _action_consumers(
                item
                | {
                    "number_matches": [
                        match
                        for match in item.get("number_matches") or []
                        if target in match.get("candidate_document_ids", [])
                    ]
                },
                decision,
                [row for row in targets[item["subject_id"]] if row["target_document_id"] == target],
                node_consumers,
            )
            by_pair[item["asserting_document_id"], target].append(
                (alignment, decision, stored | target_scope)
            )
    return {
        "by_pair": by_pair,
        "provisions": provisions,
        "ledger_sha256": _sha256(ledger_dir / "action_processing_decisions.jsonl"),
    }


def _relation_processing_scope_proof(
    source_id: str, target_id: str, evidence: dict, context: dict
) -> dict | None:
    matched = [
        (item, decision, ledger)
        for item, decision, ledger in context["by_pair"].get((source_id, target_id), [])
        if _source_action_aligned(item, evidence, context["provisions"])
    ]
    if not matched or any(
        decision["decision"] != "VERIFIED"
        or ledger["consumer_resolution_status"] != "RESOLVED"
        or "C1" in ledger["consumers"]
        for _, decision, ledger in matched
    ):
        return None
    return {
        "decision": "NO_REQUIRED_C1_CONSUMER",
        "source_action_candidate_ids": sorted({item["subject_id"] for item, _, _ in matched}),
        "consumers": sorted(
            {consumer for _, _, ledger in matched for consumer in ledger["consumers"]}
        ),
        "action_processing_decisions_sha256": context["ledger_sha256"],
    }


def _source_action_supplement(
    directory: Path, catalog_sha256: str, inputs: dict
) -> tuple[list[dict], dict]:
    """Nạp Action qua cùng protocol nguồn, không nhập version hoặc interval của lượt mới."""
    run = _run(directory / "run.json", "source Action reconstruction")
    if run.get("catalog_sha256") != catalog_sha256:
        raise ValueError("source Action reconstruction khác catalog")
    _require_inputs(
        run,
        {
            "identity_documents": inputs["identity_documents.jsonl"],
            "relations": inputs["document_relation_candidates.jsonl"],
        },
        "source Action reconstruction",
    )
    checksums = {
        "source_action_reconstruction": {
            "path": str(directory),
            "sha256": _sha256(directory / "run.json"),
        },
        "source_action_legislative_actions.jsonl": _verified_output(
            directory, run, "legislative_actions.jsonl"
        ),
        "source_action_provision_identities.jsonl": _verified_output(
            directory, run, "provision_identities.jsonl"
        ),
    }
    from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate

    gate_path = directory / "input_gate.json"
    gate = json.loads(gate_path.read_text(encoding="utf-8"))
    upstream = {key: value["path"] for key, value in gate["inputs"].items()}
    structure_dir = Path(upstream["structure"])
    structure_run = _run(structure_dir / "run.json", "source Action structure")
    selection = structure_run.get("official_html_action_sources")
    if selection is not None:
        from labor_law_rag.parsing.structure import _parse_html

        parent_dir = Path(selection["parent_path"])
        parent_run = _run(parent_dir / "run.json", "source Action parent structure")
        if (
            _sha256(parent_dir / "run.json") != selection["parent_run_sha256"]
            or _verified_output(parent_dir, parent_run, "structure_candidates.jsonl")
            != selection["parent_structure_sha256"]
            or parent_run["catalog_sha256"] != catalog_sha256
            or parent_run["input_identity_documents_sha256"] != inputs["identity_documents.jsonl"]
        ):
            raise ValueError("source Action parent structure khác lineage")
        docs = {
            row["document_id"]: row
            for row in _load_jsonl(Path(upstream["identity"]) / "documents.jsonl")
            if row.get("is_canonical") is not False
        }
        manifest_path = Path(run["inputs"]["official_metadata_manifest"]["path"])
        if _sha256(manifest_path) != structure_run["manifest_sha256"]:
            raise ValueError("source Action HTML manifest khác lineage")
        records = {
            row["artifact_id"]: row
            for row in json.loads(manifest_path.read_text(encoding="utf-8"))["artifacts"]
        }
        selected = set(selection["document_ids"])
        actual_nodes = [
            row
            for row in _load_jsonl(structure_dir / "structure_candidates.jsonl")
            if row["document_id"] in selected
        ]
        expected_nodes = []
        for document_id in sorted(selected):
            document = docs[document_id]
            record = records[document["artifact_id"]]
            path = Path(record["storage_path"])
            if _sha256(path) != record["sha256"]:
                raise ValueError("source Action HTML raw checksum không khớp")
            content = json.loads(path.read_text(encoding="utf-8"))["data"]["documentContent"][
                "content"
            ]
            if hashlib.sha256(content.encode()).hexdigest() != document["content_sha256"]:
                raise ValueError("source Action HTML content checksum không khớp")
            expected_nodes.extend(_parse_html(document, content)[0])
        if {row["node_candidate_id"]: row for row in actual_nodes} != {
            row["node_candidate_id"]: row for row in expected_nodes
        }:
            raise ValueError("source Action HTML structure không khớp tái dựng raw")
        checksums["source_action_parent_structure_candidates"] = selection[
            "parent_structure_sha256"
        ]
    with tempfile.TemporaryDirectory(prefix="source-action-gate-") as temporary:
        replay = reconciliation_gate(
            gate["catalog_path"],
            upstream["identity"],
            upstream["structure"],
            upstream["relations"],
            upstream["legal_candidates"],
            upstream["action_targets"],
            Path(temporary) / "gate.json",
            adjudication_dir=upstream["adjudication"],
            reconstruction_dir=directory,
        )
    if (
        replay.get("hard_blockers")
        or any(
            replay["output_sha256"].get(key) != value
            for key, value in gate["output_sha256"].items()
        )
        or replay["catalog_sha256"] != catalog_sha256
    ):
        raise ValueError("source Action input gate không khớp upstream hiện tại")
    candidates_path = Path(upstream["legal_candidates"]) / "legislative_action_candidates.jsonl"
    if _sha256(candidates_path) != run["inputs"]["actions"]:
        raise ValueError("source Action candidates khác lineage")
    candidates = {row["action_candidate_id"]: row for row in _load_jsonl(candidates_path)}
    checksums["source_action_input_gate.json"] = _sha256(gate_path)
    processing = run["inputs"].get("temporal_processing_scope")
    if not isinstance(processing, dict):
        raise TypeError("source Action thiếu ledger processing cùng lineage")
    checksums["source_action_processing_decisions.jsonl"] = _sha256(
        Path(processing["path"]) / "action_processing_decisions.jsonl"
    )
    actions = []
    for row in _load_jsonl(directory / "legislative_actions.jsonl"):
        if row.get("action_type") not in _ACTION_RELATION_TYPES:
            continue
        if row.get("verification_status") != "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED":
            raise ValueError("source Action chưa xác minh evidence")
        candidate = candidates.get(row["source_action_candidate_id"])
        if candidate is None or candidate.get("action_verb_raw") != row.get("action_verb_raw"):
            raise ValueError("source Action không khớp candidate")
        passive = re.match(r"hết\s+hiệu\s+lực", row.get("action_verb_raw") or "", re.IGNORECASE)
        if row.get("effective_date_bound_state") == "KNOWN" and (
            not passive or _cessation_date_aligned(candidate, row)
        ):
            actions.append(row)
    return actions, checksums


def review_domain_relations(
    catalog_path: str | Path,
    identity_dir: str | Path,
    relations_dir: str | Path,
    reconstruction_dir: str | Path,
    promotion_dir: str | Path,
    domain_scope_dir: str | Path,
    output_dir: str | Path,
    *,
    source_manifest_path: str | Path | None = None,
    review_decisions_path: str | Path | None = None,
    review_source_queue_path: str | Path | None = None,
    review_resolution_path: str | Path | None = None,
    source_actions_reconstruction_dir: str | Path | None = None,
) -> dict:
    """Rà soát mọi quan hệ chạm vào lát cắt miền lao động đã đóng băng."""

    started_at = _utc_now()
    identity_dir = Path(identity_dir)
    relations_dir = Path(relations_dir)
    reconstruction_dir = Path(reconstruction_dir)
    promotion_dir = Path(promotion_dir)
    domain_scope_dir = Path(domain_scope_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if review_decisions_path is None and review_source_queue_path is None:
        saved_decisions = output_dir / "review_decisions.json"
        if saved_decisions.is_file():
            saved = json.loads(saved_decisions.read_text(encoding="utf-8"))
            queue_name = saved.get("review_source_queue_path")
            if saved.get("migration", {}).get("input_equivalence_verified") is True and isinstance(
                queue_name, str
            ):
                saved_queue = output_dir / queue_name
                if saved_queue.is_file():
                    review_decisions_path = saved_decisions
                    review_source_queue_path = saved_queue
    catalog, catalog_sha256 = load_catalog(catalog_path)
    resolution = (
        load_resolution(
            review_resolution_path,
            snapshot_cutoff=catalog["snapshot_cutoff"],
            catalog_sha256=catalog_sha256,
        )
        if review_resolution_path is not None
        else None
    )
    runs = {
        "identity": _run(identity_dir / "run.json", "identity run"),
        "relations": _run(relations_dir / "run.json", "relation run"),
        "reconstruction": _run(reconstruction_dir / "run.json", "reconstruction run"),
        "promotion": _run(promotion_dir / "run.json", "promotion run"),
        "domain_scope": _run(domain_scope_dir / "run.json", "domain scope run"),
    }
    if {run.get("catalog_sha256") for run in runs.values()} != {catalog_sha256}:
        raise ValueError("domain relation inputs do not share one catalog snapshot")
    input_checksums = {
        "identity_documents.jsonl": _verified_output(
            identity_dir, runs["identity"], "documents.jsonl"
        ),
        "document_relation_candidates.jsonl": _verified_output(
            relations_dir, runs["relations"], "document_relation_candidates.jsonl"
        ),
        "reconstruction_provision_identities.jsonl": _verified_output(
            reconstruction_dir, runs["reconstruction"], "provision_identities.jsonl"
        ),
        "reconstruction_provision_versions.jsonl": _verified_output(
            reconstruction_dir, runs["reconstruction"], "provision_versions.jsonl"
        ),
        "reconstruction_legislative_actions.jsonl": _verified_output(
            reconstruction_dir, runs["reconstruction"], "legislative_actions.jsonl"
        ),
        "promotion_normative_legislative_actions.jsonl": _verified_output(
            promotion_dir, runs["promotion"], "normative_legislative_actions.jsonl"
        ),
        "domain_documents.jsonl": _verified_output(
            domain_scope_dir, runs["domain_scope"], "domain_documents.jsonl"
        ),
        "promoted_transition_domain_decisions.jsonl": _verified_output(
            domain_scope_dir,
            runs["domain_scope"],
            "promoted_transition_domain_decisions.jsonl",
        ),
        "domain_normative_legislative_actions.jsonl": _verified_output(
            domain_scope_dir, runs["domain_scope"], "domain_normative_legislative_actions.jsonl"
        ),
    }
    _require_inputs(
        runs["domain_scope"],
        {
            "identity_documents": input_checksums["identity_documents.jsonl"],
            **{
                key: input_checksums[key]
                for key in (
                    "reconstruction_provision_identities.jsonl",
                    "reconstruction_provision_versions.jsonl",
                    "reconstruction_legislative_actions.jsonl",
                    "promotion_normative_legislative_actions.jsonl",
                )
            },
        },
        "domain relation scope",
    )
    _require_inputs(
        runs["reconstruction"],
        {
            "identity_documents": input_checksums["identity_documents.jsonl"],
            "relations": input_checksums["document_relation_candidates.jsonl"],
        },
        "domain relation reconstruction",
    )
    source_records = {}
    source_records_by_key = {}
    if source_manifest_path is not None:
        source_manifest_path = Path(source_manifest_path)
        manifest = json.loads(source_manifest_path.read_text(encoding="utf-8"))
        if manifest.get("snapshot_cutoff") != catalog["snapshot_cutoff"]:
            raise ValueError("source manifest and catalog snapshot_cutoff differ")
        _verified_artifacts(catalog, manifest, catalog_sha256)
        latest_records = {
            (record.get("artifact_key"), record.get("source_url")): record
            for record in manifest.get("artifacts", [])
        }
        verified_artifacts = []
        for artifact in catalog["artifacts"]:
            record = latest_records.get((artifact["artifact_key"], artifact["url"]))
            if (
                record is None
                or record.get("quality_status") != "PASSED"
                or not Path(record.get("storage_path", "")).is_file()
            ):
                raise ValueError(f"source artifact is not verified: {artifact['artifact_key']}")
            verified_artifacts.append((artifact, record))
        source_records = {record["artifact_id"]: record for _, record in verified_artifacts}
        source_records_by_key = {
            artifact["artifact_key"]: record for artifact, record in verified_artifacts
        }
        input_checksums["source_manifest.json"] = _sha256(source_manifest_path)
    review_decisions = {}
    if review_decisions_path is not None:
        if not source_records:
            raise ValueError("relation review decisions require a verified source manifest")
        review_decisions_path = Path(review_decisions_path)
        review_source_queue_path = (
            Path(review_source_queue_path) if review_source_queue_path is not None else None
        )
        review_decisions = _load_relation_review_decisions(
            review_decisions_path,
            catalog_sha256,
            catalog["snapshot_cutoff"],
            review_source_queue_path,
        )
        input_checksums["domain_relation_review_decisions.json"] = _sha256(review_decisions_path)
        if review_source_queue_path is not None:
            input_checksums["review_source_queue.jsonl"] = _sha256(review_source_queue_path)
    elif review_source_queue_path is not None:
        raise ValueError("review source queue requires review decisions")

    dependency_path = domain_scope_dir / "source_dependency_candidates.jsonl"
    has_dependencies = runs["domain_scope"].get("schema_version") == 3 or (
        "source_dependency_candidates.jsonl" in runs["domain_scope"].get("output_sha256", {})
    )
    if has_dependencies:
        input_checksums["source_dependency_candidates.jsonl"] = _verified_output(
            domain_scope_dir, runs["domain_scope"], "source_dependency_candidates.jsonl"
        )
    documents = {}
    for row in _load_jsonl(identity_dir / "documents.jsonl"):
        document_id = row["document_id"]
        current = documents.get(document_id)
        if current is None or row.get("is_canonical") is True:
            documents[document_id] = row
    domain_ids = {
        row["document_id"] for row in _load_jsonl(domain_scope_dir / "domain_documents.jsonl")
    }
    deferred_transition_rows = [
        row
        for row in _load_jsonl(domain_scope_dir / "promoted_transition_domain_decisions.jsonl")
        if row["domain_decision"] == "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION"
    ]
    deferred_transition_by_action = _index_action_endpoints(
        deferred_transition_rows, "deferred transitions"
    )
    deferred_action_ids = set(deferred_transition_by_action)
    promoted_actions = _index_action_endpoints(
        _load_jsonl(promotion_dir / "normative_legislative_actions.jsonl"), "promotion"
    )
    priority_boundary_ids = {
        promoted_actions[action_id]["target_entity_id"] for action_id in deferred_action_ids
    }

    candidates = []
    candidates_by_source_id: dict[str, list[str]] = defaultdict(list)
    candidates_by_source_number: dict[str, dict[str, list[str]]] = defaultdict(
        lambda: defaultdict(list)
    )
    relation_candidates = _load_jsonl(relations_dir / "document_relation_candidates.jsonl")
    if has_dependencies:
        dependencies = _load_jsonl(dependency_path)
        if any(row.get("verification_status") != "CANDIDATE" for row in dependencies):
            raise ValueError("dependency từ nội dung nguồn phải giữ trạng thái CANDIDATE")
        relation_candidates.extend(dependencies)
    for candidate in relation_candidates:
        slice_name = _slice_name(
            candidate["source_document_id"],
            candidate.get("target_document_id"),
            domain_ids,
            priority_boundary_ids,
        )
        if slice_name is None:
            continue
        candidate = candidate | {"domain_slice": slice_name}
        candidates.append(candidate)
        candidates_by_source_id[candidate["source_document_id"]].append(
            candidate["relation_candidate_id"]
        )
        target = documents.get(candidate.get("target_document_id"))
        number = _normalized_number(
            candidate.get("target_number_raw") or (target or {}).get("number_normalized")
        )
        if number:
            candidates_by_source_number[candidate["source_document_id"]][number].append(
                candidate["relation_candidate_id"]
            )

    source_document_ids = set(candidates_by_source_id)
    candidates_by_id = {row["relation_candidate_id"]: row for row in candidates}
    for candidate_id, review in review_decisions.items():
        candidate = candidates_by_id.get(candidate_id)
        record = source_records.get((candidate or {}).get("artifact_id"))
        if (
            candidate is None
            or candidate.get("source_external_id") != review["source_external_id"]
            or candidate.get("target_external_id") != review["target_external_id"]
            or candidate.get("relation_type_raw") != review["relation_type_raw"]
            or record is None
            or record.get("sha256") != review["source_artifact_sha256"]
        ):
            raise ValueError(f"stale domain relation review decision: {candidate_id}")
        if isinstance(review.get("target_artifact_sha256"), str):
            target_record = source_records_by_key.get(
                f"vbpl-{candidate['target_external_id']}-record"
            )
            if (
                target_record is None
                or target_record.get("sha256") != review["target_artifact_sha256"]
            ):
                raise ValueError(f"stale relation endpoint artifact: {candidate_id}")
    deferred_actions = [promoted_actions[action_id] for action_id in sorted(deferred_action_ids)]
    scoped_actions = _load_jsonl(domain_scope_dir / "domain_normative_legislative_actions.jsonl")
    for action in scoped_actions:
        promoted = promoted_actions.get(_action_endpoint_key(action))
        if promoted is None or any(action.get(key) != value for key, value in promoted.items()):
            raise ValueError(f"domain action does not match promotion: {action.get('action_id')}")
    causal_actions = [
        action
        for action in scoped_actions + deferred_actions
        if action["action_type"] in _ACTION_RELATION_TYPES
    ]
    relation_actions = _load_jsonl(reconstruction_dir / "legislative_actions.jsonl")
    supplemental_actions = {}
    supplemental_provisions = []
    processing_context = None
    if source_actions_reconstruction_dir is not None:
        directory = Path(source_actions_reconstruction_dir)
        extra_actions, extra_inputs = _source_action_supplement(
            directory, catalog_sha256, input_checksums
        )
        input_checksums.update(extra_inputs)
        processing_context = _source_action_processing_context(directory, catalog_sha256)
        input_checksums["source_action_processing_decisions.jsonl"] = processing_context[
            "ledger_sha256"
        ]
        existing_action_ids = {row["action_id"] for row in relation_actions}
        supplemental_actions = {
            row["action_id"]: row
            for row in extra_actions
            if row["action_id"] not in existing_action_ids
        }
        relation_actions += list(supplemental_actions.values())
        supplemental_provisions = _load_jsonl(directory / "provision_identities.jsonl")
    if any(
        action.get("verification_status") != "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED"
        for action in relation_actions
    ):
        raise ValueError("reconstruction contains a non-verified legislative action")
    action_provision_ids = {
        row["asserted_by_provision_id"] for row in relation_actions + causal_actions
    }
    provision_document = {}
    source_provisions = {}
    with (reconstruction_dir / "provision_identities.jsonl").open(encoding="utf-8") as file:
        for line in file:
            row = json.loads(line)
            if (
                row["document_id"] in source_document_ids
                or row["provision_id"] in action_provision_ids
            ):
                provision_document[row["provision_id"]] = row["document_id"]
                source_provisions[row["provision_id"]] = row

    for row in supplemental_provisions:
        if row["provision_id"] in action_provision_ids:
            existing = source_provisions.get(row["provision_id"])
            if existing is not None and existing != row:
                raise ValueError("source Action provision identity conflict")
            provision_document[row["provision_id"]] = row["document_id"]
            source_provisions[row["provision_id"]] = row

    actions_by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for action in causal_actions:
        source_id = provision_document.get(action["asserted_by_provision_id"])
        if source_id is None:
            raise ValueError(
                f"missing action source provision: {action['asserted_by_provision_id']}"
            )
        actions_by_pair[(source_id, action["target_entity_id"])].append(action)
    source_actions_by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for action in relation_actions:
        source_id = provision_document[action["asserted_by_provision_id"]]
        if source_id in source_document_ids:
            source_actions_by_pair[(source_id, action["target_entity_id"])].append(action)

    deferred_pairs = {
        (provision_document[action["asserted_by_provision_id"]], action["target_entity_id"])
        for action in deferred_actions
    }
    metadata_by_pair: dict[tuple[str, str], list[dict]] = defaultdict(list)
    with (relations_dir / "document_relation_candidates.jsonl").open(encoding="utf-8") as file:
        for line in file:
            candidate = json.loads(line)
            pair = (candidate["source_document_id"], candidate.get("target_document_id"))
            if pair in deferred_pairs:
                metadata_by_pair[pair].append(candidate)

    evidence_by_candidate: dict[str, list[dict]] = defaultdict(list)
    versions_by_element: dict[tuple[str, str, int], list[dict]] = defaultdict(list)
    raw_elements_by_artifact: dict[str, dict[int, str]] = {}

    def version_source_numbers(version: dict) -> dict[str, list[tuple[int, str]]]:
        """Ánh xạ số hiệu trong version về đúng phần tử raw đã kiểm checksum."""
        artifact_id = version.get("artifact_id")
        if not isinstance(artifact_id, str):
            return {}
        record = source_records.get(artifact_id)
        if record is None or not str(record.get("storage_path", "")).endswith(".json"):
            return {}
        if artifact_id not in raw_elements_by_artifact:
            source_path = Path(record["storage_path"])
            if _sha256(source_path) != record["sha256"]:
                raise ValueError(f"source artifact checksum mismatch: {artifact_id}")
            payload = json.loads(source_path.read_text(encoding="utf-8"))
            content = ((payload.get("data") or {}).get("documentContent") or {}).get("content")
            if not isinstance(content, str):
                return {}
            raw_elements_by_artifact[artifact_id] = {
                element["index"]: element["text"] for element in _elements_and_preamble(content)[0]
            }
        by_number: dict[str, list[tuple[int, str]]] = defaultdict(list)
        elements = raw_elements_by_artifact[artifact_id]
        for index in dict.fromkeys(version.get("source_element_indexes") or []):
            text = elements.get(index, "")
            for match in _DOCUMENT_NUMBER.finditer(text):
                number = _normalized_number(match.group())
                if number:
                    by_number[number].append((index, match.group()))
        return by_number

    with (reconstruction_dir / "provision_versions.jsonl").open(encoding="utf-8") as file:
        for line in file:
            version = json.loads(line)
            source_id = provision_document.get(version["provision_id"])
            if source_id not in candidates_by_source_number:
                continue
            for element_index in version.get("source_element_indexes") or []:
                versions_by_element[(source_id, version["artifact_id"], element_index)].append(
                    version
                )
            text = version.get("text_normalized") or ""
            matches = list(_DOCUMENT_NUMBER.finditer(text))
            text_counts = Counter(_normalized_number(match.group()) for match in matches)
            raw_numbers = version_source_numbers(version) if source_records else {}
            ordinal_by_number: Counter[str] = Counter()
            for match in matches:
                number = _normalized_number(match.group())
                if not number:
                    continue
                ordinal = ordinal_by_number[number]
                ordinal_by_number[number] += 1
                candidate_ids = candidates_by_source_number[source_id].get(number)
                if not candidate_ids:
                    continue
                context_type, context = _relation_context_kind(text, match.start(), match.end())
                raw_matches = raw_numbers.get(number or "", [])
                if source_records and len(raw_matches) != text_counts[number]:
                    continue
                if source_records:
                    element_index, raw_span = raw_matches[ordinal]
                    if raw_span != match.group():
                        continue
                    locator = f"$.data.documentContent.content.html_elements[{element_index}]"
                else:
                    locator = version.get("artifact_locator")
                    raw_span = context
                evidence = {
                    "legal_basis_provision_id": version["provision_id"],
                    "source_version_id": version["version_id"],
                    "source_version_content_hash": version["content_hash"],
                    "source_version_binding_status": "DIRECT_PROVISION_VERSION",
                    "artifact_id": version.get("artifact_id"),
                    "artifact_locator": locator,
                    "normalized_text_span_start": match.start(),
                    "normalized_text_span_end": match.end(),
                    "source_span_text": raw_span,
                    "source_context_text": context,
                    "context_relation_type": context_type,
                }
                for candidate_id in candidate_ids:
                    target = documents.get(candidates_by_id[candidate_id].get("target_document_id"))
                    if _reference_identity_date_matches(text, match.start(), match.end(), target):
                        evidence_by_candidate[candidate_id].append(evidence)

    fulltext_match_counts = Counter()
    title_date_match_counts = Counter()
    title_reference_match_counts = Counter()
    title_guidance_match_counts = Counter()
    if source_records:
        for source_id, source_candidate_ids in candidates_by_source_id.items():
            candidates_by_number = candidates_by_source_number[source_id]
            document = documents[source_id]
            record = source_records.get(document.get("artifact_id"))
            if record is None:
                raise ValueError(f"missing verified source artifact: {source_id}")
            source_path = Path(record["storage_path"])
            if _sha256(source_path) != record.get("sha256"):
                raise ValueError(f"source artifact checksum mismatch: {source_id}")
            payload = json.loads(source_path.read_text(encoding="utf-8"))
            data = payload.get("data")
            if not isinstance(data, dict) or str(data.get("id")) != document.get("external_id"):
                raise ValueError(f"source artifact identity mismatch: {source_id}")
            content = (data.get("documentContent") or {}).get("content")
            if not isinstance(content, str) or not content.strip():
                continue
            elements, preamble_indexes = _elements_and_preamble(content)
            inherited_contexts = _inherited_element_contexts(elements)
            for element in elements:
                text = element["text"]
                normalized_text = " ".join(text.casefold().split())
                title = " ".join((document.get("title") or "").casefold().split())
                is_document_title = (
                    element["index"] in preamble_indexes
                    and len(normalized_text) >= 30
                    and normalized_text in title
                )
                for match_index, match in enumerate(_DOCUMENT_NUMBER.finditer(text)):
                    number = _normalized_number(match.group())
                    candidate_ids = candidates_by_number.get(number or "")
                    if not candidate_ids:
                        continue
                    context_type, context = _relation_context_kind(text, match.start(), match.end())
                    if is_document_title:
                        context_type = "REFERENCES"
                    if match_index == 0 and element["index"] in inherited_contexts:
                        context_type = inherited_contexts[element["index"]]
                    for candidate_id in candidate_ids:
                        fulltext_match_counts[candidate_id] += 1
                        candidate = candidates_by_id[candidate_id]
                        target = documents.get(candidate.get("target_document_id"))
                        if not _reference_identity_date_matches(
                            text, match.start(), match.end(), target
                        ):
                            continue
                        is_preamble_basis = (
                            candidate.get("relation_type_raw") == 3
                            and element["index"] in preamble_indexes
                            and context_type == "LEGAL_BASIS"
                        )
                        is_direct_source = context_type in _DIRECT_SOURCE_CONTEXT_TYPES or (
                            candidate.get("relation_type_raw") == 9
                            and context_type == "DETAILS_OR_GUIDES"
                        )
                        if not is_preamble_basis and not is_direct_source:
                            continue
                        evidence_by_candidate[candidate_id].append(
                            {
                                "legal_basis_provision_id": None,
                                "source_version_id": None,
                                "artifact_id": record["artifact_id"],
                                "artifact_locator": (
                                    "$.data.documentContent.content.html_elements"
                                    f"[{element['index']}]"
                                ),
                                "normalized_text_span_start": match.start(),
                                "normalized_text_span_end": match.end(),
                                "source_span_text": text,
                                "context_relation_type": context_type,
                                "source_evidence_kind": "DOCUMENT_PREAMBLE",
                            }
                        )
            for candidate_id in source_candidate_ids:
                candidate = candidates_by_id[candidate_id]
                target = documents.get(candidate.get("target_document_id"))
                evidence = _preamble_title_date_evidence(
                    candidate, target, elements, preamble_indexes, record
                )
                if evidence is not None:
                    title_date_match_counts[candidate_id] += 1
                    evidence_by_candidate[candidate_id].append(evidence)
                title_evidence = _title_reference_evidence(candidate, target, elements, record)
                title_reference_match_counts[candidate_id] += len(title_evidence)
                evidence_by_candidate[candidate_id].extend(title_evidence)
                guidance_evidence = _title_guidance_evidence(candidate, target, elements, record)
                title_guidance_match_counts[candidate_id] += len(guidance_evidence)
                evidence_by_candidate[candidate_id].extend(guidance_evidence)

    decisions = []
    verified_by_key = {}
    deferred_transition_decisions = []
    counts = Counter()
    for action in causal_actions:
        source_id = provision_document[action["asserted_by_provision_id"]]
        pair = (source_id, action["target_entity_id"])
        metadata_candidates = metadata_by_pair.get(pair, [])
        aligned_candidate_ids = sorted(
            candidate["relation_candidate_id"]
            for candidate in metadata_candidates
            if candidate.get("relation_type_raw") == _ACTION_RAW_TYPES[action["action_type"]]
        )
        key = ("ACTION", *_action_endpoint_key(action))
        verified_by_key[key] = {
            "relation_id": _stable_id("domain-relation", *key),
            "source_relation_candidate_ids": aligned_candidate_ids,
            "source_entity_type": "DOCUMENT",
            "source_entity_id": source_id,
            "target_entity_type": "DOCUMENT",
            "target_entity_id": action["target_entity_id"],
            "relation_type": _ACTION_RELATION_TYPES[action["action_type"]],
            "legal_basis_provision_id": action["asserted_by_provision_id"],
            "verified_action_id": action["action_id"],
            "artifact_id": action.get("artifact_id"),
            "artifact_locator": action.get("artifact_locator"),
            "source_span_start": action.get("source_span_start"),
            "source_span_end": action.get("source_span_end"),
            "event_date": action.get("effective_date"),
            "creates_version_id": action.get("creates_version_id"),
            "ends_version_id": action.get("ends_version_id"),
            "valid_from": None,
            "valid_to": None,
            "start_bound_state": "UNKNOWN",
            "end_bound_state": "UNKNOWN",
            "verification_status": "VERIFIED_ACTION_BACKED_RELATION",
            "normative_graph_eligible": False,
        }
        metadata_status = (
            "ACTION_AND_METADATA_RELATION_VERIFIED"
            if aligned_candidate_ids
            else "ACTION_RELATION_VERIFIED_METADATA_ABSENT"
        )
        transition = deferred_transition_by_action.get(_action_endpoint_key(action))
        if transition is None:
            continue
        deferred_transition_decisions.append(
            {
                "transition_candidate_id": transition.get("transition_candidate_id"),
                "action_id": action["action_id"],
                "creates_version_id": action.get("creates_version_id"),
                "ends_version_id": action.get("ends_version_id"),
                "source_document_id": source_id,
                "target_document_id": action["target_entity_id"],
                "relation_type": _ACTION_RELATION_TYPES[action["action_type"]],
                "relation_id": verified_by_key[key]["relation_id"],
                "verified_relation_candidate_ids": aligned_candidate_ids,
                "metadata_relation_candidate_count": len(metadata_candidates),
                "relation_metadata_status": metadata_status,
                "relation_path_verification_status": "VERIFIED_ACTION_BACKED_RELATION_PATH",
                "effective_date": action.get("effective_date"),
                "effective_date_bound_state": action.get("effective_date_bound_state"),
                "labor_domain_relation_path_eligible": True,
                "normative_graph_eligible": False,
            }
        )
        counts[f"deferred_transition_relation:{metadata_status}"] += 1
    queue = []
    for candidate in candidates:
        pair_actions = actions_by_pair.get(
            (candidate["source_document_id"], candidate.get("target_document_id")), []
        )
        aligned_actions = [
            action
            for action in pair_actions
            if _ACTION_RAW_TYPES.get(action["action_type"]) == candidate.get("relation_type_raw")
        ]
        action_ids = sorted(action["action_id"] for action in aligned_actions)
        evidence = evidence_by_candidate.get(candidate["relation_candidate_id"], [])
        decision, source_verified, selected_evidence = _decision(candidate, evidence, action_ids)
        if not aligned_actions and source_verified:
            aligned_actions = _source_aligned_actions(pair_actions, selected_evidence)
            if aligned_actions:
                action_ids = sorted({action["action_id"] for action in aligned_actions})
                decision = "VERIFIED_ACTION_BACKED"
        review = review_decisions.get(candidate["relation_candidate_id"])
        auto_reviewed_out = review is None and decision in _REVIEWED_OUT_DECISIONS
        reviewed_out = auto_reviewed_out or (
            review is not None and review["decision_status"] in _REVIEWED_OUT_DECISIONS
        )
        reviewed_unresolved = (
            review is not None and review["decision_status"] == _REVIEWED_UNRESOLVED_DECISION
        )
        if review is not None:
            decision = review["decision_status"]
            if reviewed_out or reviewed_unresolved:
                source_verified = False
                selected_evidence = None
            else:
                selected_evidence = _manual_source_evidence(review, source_records_by_key)
                source_verified = True
        if source_verified and selected_evidence is not None:
            selected_evidence = _bind_source_version(
                selected_evidence,
                candidate["source_document_id"],
                versions_by_element,
            )
            if not aligned_actions:
                aligned_actions = _source_verified_actions_at_span(
                    source_actions_by_pair.get(
                        (candidate["source_document_id"], candidate.get("target_document_id")), []
                    ),
                    selected_evidence,
                    source_provisions,
                )
                if aligned_actions:
                    action_ids = sorted({action["action_id"] for action in aligned_actions})
                    decision = "VERIFIED_ACTION_BACKED"
            if not aligned_actions and processing_context is not None:
                proof = _relation_processing_scope_proof(
                    candidate["source_document_id"],
                    candidate["target_document_id"],
                    selected_evidence,
                    processing_context,
                )
                if proof is not None:
                    selected_evidence = selected_evidence | {"processing_scope_evidence": proof}
        candidate_raw_type = candidate.get("relation_type_raw")
        row = candidate | {
            "relation_type_candidate": (
                _RAW_CONTEXT_TYPES.get(candidate_raw_type)
                if isinstance(candidate_raw_type, int)
                else None
            ),
            "relation_review_decision": decision,
            "verified_action_ids": action_ids,
            "source_span_candidates": len(evidence),
            "official_fulltext_number_matches": (
                fulltext_match_counts[candidate["relation_candidate_id"]]
                if source_records
                else None
            ),
            "official_fulltext_title_date_matches": (
                title_date_match_counts[candidate["relation_candidate_id"]]
                if source_records
                else None
            ),
            "official_fulltext_title_reference_matches": (
                title_reference_match_counts[candidate["relation_candidate_id"]]
                if source_records
                else None
            ),
            "official_fulltext_title_guidance_matches": (
                title_guidance_match_counts[candidate["relation_candidate_id"]]
                if source_records
                else None
            ),
            "selected_source_evidence": selected_evidence,
            "manual_review_decision": review,
            "reviewed_out_decision": review if reviewed_out else None,
            "reviewed_unresolved_decision": review if reviewed_unresolved else None,
            "review_status": (
                "AUTO_REVIEWED_OUT"
                if auto_reviewed_out
                else "REVIEWED_OUT"
                if reviewed_out
                else "REVIEWED_UNRESOLVED"
                if reviewed_unresolved
                else "REVIEWED_VERIFIED"
                if review is not None
                else "AUTO_VERIFIED"
                if source_verified
                else "UNREVIEWED"
            ),
            "source_relation_verified": source_verified,
            "normative_graph_eligible": False,
        }
        decisions.append(row)
        counts[f"domain_slice:{candidate['domain_slice']}"] += 1
        counts[f"relation_review:{decision}"] += 1
        counts[f"review_status:{row['review_status']}"] += 1
        if candidate["domain_slice"] == "DOMAIN_PRIORITY_BOUNDARY":
            counts[
                "priority_boundary_reviewed_out"
                if reviewed_out
                else "priority_boundary_source_verified"
                if source_verified
                else "priority_boundary_unresolved"
            ] += 1
        if source_verified:
            if aligned_actions:
                relation_inputs = [
                    (
                        ("ACTION", *_action_endpoint_key(action)),
                        _ACTION_RELATION_TYPES[action["action_type"]],
                        {
                            "legal_basis_provision_id": action["asserted_by_provision_id"],
                            "verified_action_id": action["action_id"],
                            "artifact_id": action.get("artifact_id"),
                            "artifact_locator": action.get("artifact_locator"),
                            "source_span_start": action.get("source_span_start"),
                            "source_span_end": action.get("source_span_end"),
                            "event_date": action.get("effective_date"),
                            "source_action_verification_status": action.get("verification_status"),
                            **(
                                {"source_action_evidence": action}
                                if action["action_id"] in supplemental_actions
                                else {}
                            ),
                        },
                        "VERIFIED_ACTION_BACKED_RELATION",
                    )
                    for action in aligned_actions
                ]
            elif selected_evidence is not None:
                key = (
                    "SPAN",
                    candidate["source_document_id"],
                    candidate["target_document_id"],
                    selected_evidence["context_relation_type"],
                    selected_evidence.get("source_version_id")
                    or selected_evidence["artifact_locator"],
                    selected_evidence["normalized_text_span_start"],
                )
                relation_inputs = [
                    (
                        key,
                        selected_evidence["context_relation_type"],
                        selected_evidence,
                        "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
                    )
                ]
            else:
                relation_inputs = []
            for key, relation_type, evidence_fields, verification_status in relation_inputs:
                verified_row = verified_by_key.setdefault(
                    key,
                    {
                        "relation_id": _stable_id("domain-relation", *key),
                        "source_relation_candidate_ids": [],
                        "source_entity_type": "DOCUMENT",
                        "source_entity_id": candidate["source_document_id"],
                        "target_entity_type": "DOCUMENT",
                        "target_entity_id": candidate["target_document_id"],
                        "relation_type": relation_type,
                        **evidence_fields,
                        "valid_from": None,
                        "valid_to": None,
                        "start_bound_state": "UNKNOWN",
                        "end_bound_state": "UNKNOWN",
                        "verification_status": verification_status,
                        "normative_graph_eligible": False,
                    },
                )
                verified_row["source_relation_candidate_ids"].append(
                    candidate["relation_candidate_id"]
                )
        elif review is None and not auto_reviewed_out:
            queue.append(
                row
                | {
                    "review_priority": (
                        "CRITICAL"
                        if candidate["domain_slice"] == "DOMAIN_PRIORITY_BOUNDARY"
                        else "HIGH"
                        if candidate["domain_slice"] == "DOMAIN_INTERNAL"
                        else "LOW"
                    )
                }
            )

    queue.sort(
        key=lambda row: (
            row["review_priority"] != "CRITICAL",
            row["relation_review_decision"],
            row["relation_candidate_id"],
        )
    )
    verified = sorted(verified_by_key.values(), key=lambda row: row["relation_id"])
    for row in verified:
        row["source_relation_candidate_ids"] = sorted(set(row["source_relation_candidate_ids"]))
        if row["source_entity_id"] not in documents or row["target_entity_id"] not in documents:
            raise ValueError(f"domain relation endpoint is missing: {row['relation_id']}")
    if resolution is not None:
        try:
            apply_owned_resolutions(
                decisions,
                resolution,
                "domain_relations",
                case_fields={"DOMAIN_RELATION_SOURCE": ("relation_candidate_id",)},
                positive_predicates={
                    "DOMAIN_RELATION_SOURCE": lambda row: (
                        row.get("source_relation_verified") is True
                    )
                },
                case_types={"DOMAIN_RELATION_SOURCE"},
            )
        except ReviewResolutionError as error:
            raise ValueError(str(error)) from error
        fail_closed_ids = {
            row["relation_candidate_id"]
            for row in decisions
            if row.get("case_type") == "DOMAIN_RELATION_SOURCE"
            and row.get("review_status") == row.get("final_decision")
            and row.get("normative_graph_eligible") is False
            and row.get("final_decision")
            and row.get("final_decision") != "VERIFIED_DIRECT_OFFICIAL_SOURCE"
        }
        if fail_closed_ids:
            verified = [
                row
                for row in verified
                if not fail_closed_ids.intersection(row.get("source_relation_candidate_ids", []))
            ]
        markers = {
            row["relation_candidate_id"]: {
                key: row[key]
                for key in (
                    "review_case_id",
                    "case_type",
                    "case_checksum",
                    "final_decision",
                    "decision_basis",
                    "decided_at",
                    "reviewers",
                )
            }
            for row in decisions
            if row.get("case_type") == "DOMAIN_RELATION_SOURCE"
            and isinstance(row.get("review_case_id"), str)
        }
        for row in verified:
            candidates = row.get("source_relation_candidate_ids", [])
            marker = next(
                (markers[candidate] for candidate in candidates if candidate in markers), None
            )
            if marker is not None:
                row.update(marker)
    output_rows = {
        "domain_relation_decisions.jsonl": decisions,
        "source_verified_domain_relations.jsonl": verified,
        "priority_relation_review_queue.jsonl": queue,
        "deferred_transition_relation_decisions.jsonl": deferred_transition_decisions,
    }
    _atomic_outputs(output_dir, output_rows)
    counts.update(
        {
            "domain_relation_decisions": len(decisions),
            "source_verified_domain_relations": len(verified),
            "priority_relation_review_queue": len(queue),
            "deferred_transition_relation_decisions": len(deferred_transition_decisions),
        }
    )
    run = {
        "schema_version": 1,
        "domain_relation_review_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "inputs": dict(sorted(input_checksums.items())),
        "status": "SUCCEEDED",
        "counts": dict(sorted(counts.items())),
        "started_at": started_at,
        "ended_at": _utc_now(),
        "output_sha256": {name: _sha256(output_dir / name) for name in _OUTPUTS},
    }
    if resolution is not None:
        run["inputs"]["review_resolution"] = {
            "path": resolution.path.as_posix(),
            "sha256": resolution.sha256,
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
    parser.add_argument("relations_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("promotion_dir")
    parser.add_argument("domain_scope_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--source-manifest")
    parser.add_argument("--review-decisions")
    parser.add_argument("--review-source-queue")
    parser.add_argument("--review-resolution")
    parser.add_argument("--source-actions-reconstruction-dir")
    args = parser.parse_args(argv)
    try:
        result = review_domain_relations(
            args.catalog,
            args.identity_dir,
            args.relations_dir,
            args.reconstruction_dir,
            args.promotion_dir,
            args.domain_scope_dir,
            args.output_dir,
            source_manifest_path=args.source_manifest,
            review_decisions_path=args.review_decisions,
            review_source_queue_path=args.review_source_queue,
            review_resolution_path=args.review_resolution,
            source_actions_reconstruction_dir=args.source_actions_reconstruction_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
