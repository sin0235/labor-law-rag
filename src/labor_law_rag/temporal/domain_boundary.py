"""Hiện thực hóa các chuyển tiếp biên miền lao động đã xác minh thành lớp phủ đóng khi lỗi."""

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
from pathlib import Path
from typing import TypeVar

from labor_law_rag.cross_document.domain_relations import (
    _DOCUMENT_NUMBER,
    _elements_and_preamble,
    _normalized_number,
    _relation_context_kind,
)
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256
from labor_law_rag.temporal.action_coverage import scoped_action_coverage
from labor_law_rag.temporal.promotion import (
    _action_endpoint_key,
    _atomic_outputs,
    _index_action_endpoints,
    _load_selected,
    _require_inputs,
    _run,
    _verified_output,
)
from labor_law_rag.temporal.reconstruct import _load_action_coverage, _partial_document_open_ended
from labor_law_rag.temporal.relation_intervals import _manifest_records
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)

_OUTPUTS = (
    "boundary_transition_domain_decisions.jsonl",
    "boundary_domain_documents.jsonl",
    "boundary_provision_domain_decisions.jsonl",
    "boundary_normative_legislative_actions.jsonl",
    "boundary_normative_provision_versions.jsonl",
    "boundary_normative_effectivity_intervals.jsonl",
    "boundary_temporal_review_queue.jsonl",
    "domain_temporal_provision_versions.jsonl",
    "domain_temporal_effectivity_intervals.jsonl",
    "domain_temporal_review_queue.jsonl",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _unique_index(rows: list[dict], key: str, label: str) -> dict[str, dict]:
    result = {}
    for row in rows:
        value = row.get(key)
        if not isinstance(value, str) or value in result:
            raise ValueError(f"{label} has a missing or duplicate {key}: {value}")
        result[value] = row
    return result


def _canonical_document_index(rows: list[dict], label: str) -> dict[str, dict]:
    """Chọn bản ghi canonical khi identity giữ lại bản sao trùng định danh."""

    result: dict[str, dict] = {}
    for row in rows:
        document_id = row.get("document_id")
        if not isinstance(document_id, str):
            raise TypeError(f"{label} has a missing document_id: {document_id}")
        current = result.get(document_id)
        if current is None or (
            row.get("is_canonical") is True and current.get("is_canonical") is not True
        ):
            result[document_id] = row
        elif current.get("is_canonical") is True and row.get("is_canonical") is not True:
            continue
        else:
            raise ValueError(f"{label} has a duplicate canonical document_id: {document_id}")
    return result


_KeyT = TypeVar("_KeyT", str, tuple[str, str, str])


def _require_exact(actual: set[_KeyT], expected: set[_KeyT], label: str) -> None:
    if actual != expected:
        missing = sorted(expected - actual)[:3]
        extra = sorted(actual - expected)[:3]
        raise ValueError(f"{label} is not closed; missing={missing}, extra={extra}")


def _require_disjoint(left: set[_KeyT], right: set[_KeyT], label: str) -> None:
    overlap = sorted(left & right)
    if overlap:
        raise ValueError(f"{label} overlaps the baseline: {overlap[:3]}")


def _validate_action(action: dict) -> None:
    action_type = action.get("action_type")
    creates = action.get("creates_version_id")
    ends = action.get("ends_version_id")
    valid_shape = (
        (action_type == "AMEND" and isinstance(creates, str) and isinstance(ends, str))
        or (action_type == "REPEAL" and creates is None and isinstance(ends, str))
        or (
            action_type == "REPLACE"
            and isinstance(ends, str)
            and (creates is None or isinstance(creates, str))
        )
        or (action_type == "ADD" and isinstance(creates, str) and ends is None)
    )
    if (
        not valid_shape
        or action.get("verification_status") != "VERIFIED_LEGISLATIVE_TRANSITION"
        or action.get("normative_graph_eligible") is not True
        or action.get("effective_date_bound_state") != "KNOWN"
        or not isinstance(action.get("effective_date"), str)
        or not isinstance(action.get("artifact_id"), str)
        or not isinstance(action.get("artifact_locator"), str)
    ):
        raise ValueError(f"action is not safe to materialize: {action.get('action_id')}")


def _temporal_status(interval: dict) -> tuple[str, bool]:
    start_state = interval.get("start_bound_state")
    end_state = interval.get("end_bound_state")
    if (
        start_state != "KNOWN"
        or not isinstance(interval.get("valid_from"), str)
        or interval.get("verification_status")
        not in {
            "VERIFIED_BOUNDED",
            "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
            "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT",
            "VERIFIED_START_END_UNKNOWN",
            "OPEN_ENDED_VERIFIED",
        }
    ):
        raise ValueError(f"interval has an unsafe start or verification state: {interval}")
    if end_state == "KNOWN" and isinstance(interval.get("valid_to"), str):
        if interval["valid_to"] <= interval["valid_from"]:
            raise ValueError(f"interval is not positive: {interval}")
        return "VERIFIED_BOUNDED", True
    if end_state == "UNKNOWN" and interval.get("valid_to") is None:
        return "UNKNOWN_END_BOUND", False
    if end_state == "OPEN_ENDED_VERIFIED" and interval.get("valid_to") is None:
        if interval.get("verification_status") != "OPEN_ENDED_VERIFIED":
            raise ValueError(
                f"open-ended interval has an inconsistent verification state: {interval}"
            )
        return "OPEN_ENDED_VERIFIED", True
    raise ValueError(f"interval has an inconsistent end bound: {interval}")


def _version_direct_source_artifact_ids(version: dict) -> set[str]:
    artifact_ids = set()
    if isinstance(version.get("artifact_id"), str) and isinstance(
        version.get("artifact_locator"), str
    ):
        artifact_ids.add(version["artifact_id"])
    artifact_ids.update(
        evidence["artifact_id"]
        for evidence in version.get("evidence", [])
        if isinstance(evidence, dict)
        and isinstance(evidence.get("artifact_id"), str)
        and isinstance(evidence.get("artifact_locator"), str)
        and isinstance(evidence.get("source_content_sha256"), str)
    )
    return artifact_ids


def _version_has_direct_source(version: dict) -> bool:
    return bool(_version_direct_source_artifact_ids(version))


def _official_source_url(catalog: dict, document: dict) -> str:
    artifact_key = f"{document.get('source')}-{document.get('external_id')}-record"
    urls = {
        artifact.get("url")
        for artifact in catalog.get("artifacts", [])
        if artifact.get("artifact_key") == artifact_key and isinstance(artifact.get("url"), str)
    }
    if len(urls) != 1:
        raise ValueError(f"official source URL is not unique: {artifact_key}")
    return urls.pop()


def _document_expiry_decision(
    document: dict,
    assertions: list[dict],
    valid_from: str,
    snapshot_cutoff: str | None = None,
    *,
    unresolved_event_dates: tuple[str | None, ...] = (),
) -> tuple[dict | None, str | None]:
    relevant = [
        assertion
        for assertion in assertions
        if assertion.get("artifact_id") == document.get("artifact_id")
        and assertion.get("subject_id") == document.get("document_candidate_id")
    ]
    status_rows = [row for row in relevant if row.get("field") == "effectivity_status"]
    if len(status_rows) != 1 or status_rows[0].get("normalized_value") != document.get(
        "effectivity_status_raw"
    ):
        return None, "DOCUMENT_EFFECTIVITY_STATUS_ASSERTION_UNRESOLVED"
    status = document.get("effectivity_status_raw")
    if status == "Hết hiệu lực một phần":
        return None, "PARTIAL_EXPIRY_REQUIRES_PROVISION_ACTION"
    if status == "Còn hiệu lực":
        effective_to = document.get("effective_to")
        date_rows = [row for row in relevant if row.get("field") == "effective_to"]
        if effective_to is not None:
            if (
                not isinstance(effective_to, str)
                or len(date_rows) != 1
                or date_rows[0].get("normalized_value") != effective_to
                or not isinstance(date_rows[0].get("assertion_id"), str)
                or not isinstance(date_rows[0].get("artifact_locator"), str)
                or effective_to <= valid_from
                or (snapshot_cutoff is not None and effective_to <= snapshot_cutoff)
            ):
                return None, "CURRENT_EFFECTIVE_TO_INCONSISTENT"
            status_row = status_rows[0]
            return (
                {
                    "valid_to": effective_to,
                    "end_bound_state": "KNOWN",
                    "verification_status": "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
                    "end_bound_source": "VBPL_OFFICIAL_EFFECTIVE_TO_ASSERTION",
                    "end_bound_assertion_id": date_rows[0]["assertion_id"],
                    "end_bound_artifact_id": date_rows[0]["artifact_id"],
                    "end_bound_artifact_locator": date_rows[0]["artifact_locator"],
                    "end_bound_status_assertion_id": status_row["assertion_id"],
                    "end_bound_status_artifact_locator": status_row["artifact_locator"],
                },
                None,
            )
        if date_rows:
            return None, "CURRENT_EFFECTIVE_TO_INCONSISTENT"
        # Trạng thái cấp văn bản không chứng minh từng provision chưa bị sửa đổi.
        return None, "PROVISION_CLOSURE_NOT_CERTIFIED_BY_DOCUMENT_STATUS"
    if status != "Hết hiệu lực toàn bộ":
        return None, "DOCUMENT_EFFECTIVITY_STATUS_UNRESOLVED"

    effective_to = document.get("effective_to")
    date_rows = [row for row in relevant if row.get("field") == "effective_to"]
    if effective_to is None and not date_rows:
        return None, "FULL_EXPIRY_DATE_MISSING"
    if (
        not isinstance(effective_to, str)
        or len(date_rows) != 1
        or date_rows[0].get("normalized_value") != effective_to
        or not isinstance(date_rows[0].get("assertion_id"), str)
        or not isinstance(date_rows[0].get("artifact_locator"), str)
    ):
        raise ValueError(
            f"document expiry assertion is inconsistent: {document.get('document_id')}"
        )
    if effective_to <= valid_from:
        return None, "DOCUMENT_EXPIRY_DATE_NOT_AFTER_VERSION_START"
    if any(date is None or valid_from <= date < effective_to for date in unresolved_event_dates):
        return None, "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED"
    return (
        {
            "valid_to": effective_to,
            "end_bound_state": "KNOWN",
            "verification_status": "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
            "end_bound_source": "VBPL_OFFICIAL_EFFECTIVE_TO_ASSERTION",
            "end_bound_assertion_id": date_rows[0]["assertion_id"],
            "end_bound_artifact_id": date_rows[0]["artifact_id"],
            "end_bound_artifact_locator": date_rows[0]["artifact_locator"],
            "end_bound_status_assertion_id": status_rows[0]["assertion_id"],
            "end_bound_status_artifact_locator": status_rows[0]["artifact_locator"],
        },
        None,
    )


def _load_end_bound_review_data(path: Path, catalog_sha256: str, snapshot_cutoff: str) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict)
        or data.get("schema_version") not in {1, 2, 3}
        or data.get("catalog_sha256") != catalog_sha256
        or data.get("snapshot_cutoff") != snapshot_cutoff
        or not isinstance(data.get("decisions"), list)
        or (
            data.get("schema_version") in {2, 3}
            and not isinstance(data.get("unresolved_reviews"), list)
        )
    ):
        raise ValueError("temporal end-bound decisions do not match the snapshot")
    return data


def _load_end_bound_decisions(
    path: Path, catalog_sha256: str, snapshot_cutoff: str
) -> dict[str, dict]:
    data = _load_end_bound_review_data(path, catalog_sha256, snapshot_cutoff)
    decisions = _unique_index(data["decisions"], "version_id", "temporal end-bound decisions")
    decision_ids = set()
    for version_id, decision in decisions.items():
        decision_id = decision.get("decision_id")
        required_strings = (
            "target_document_id",
            "source_document_id",
            "source_document_number",
            "valid_to",
            "target_version_content_hash",
            "source_node_candidate_id",
            "source_artifact_id",
            "source_artifact_locator",
            "source_content_sha256",
            "source_direct_content_sha256",
            "effective_from_assertion_id",
            "effective_from_artifact_locator",
            "source_url",
        )
        if decision.get("relation_type") == "CEASES_EFFECT_FOR_DOCUMENT":
            required_strings = (
                "target_document_id",
                "source_document_id",
                "valid_to",
                "target_version_content_hash",
                "source_artifact_id",
                "source_artifact_sha256",
                "source_artifact_locator",
                "source_span_sha256",
            )
        if (
            not isinstance(decision_id, str)
            or decision_id in decision_ids
            or decision.get("decision_status") != "VERIFIED_DIRECT_OFFICIAL_SOURCE"
            or decision.get("relation_type")
            not in {
                "REPLACES_DOCUMENT",
                "CEASES_EFFECT_FOR_PROVISION_SCOPE",
                "CEASES_EFFECT_FOR_DOCUMENT",
            }
            or any(
                not isinstance(decision.get(key), str) or not decision[key]
                for key in required_strings
            )
            or (
                decision.get("relation_type") == "CEASES_EFFECT_FOR_PROVISION_SCOPE"
                and (
                    not isinstance(decision.get("source_scope_text"), str)
                    or not decision["source_scope_text"]
                    or not isinstance(decision.get("target_scope_text"), str)
                    or not decision["target_scope_text"]
                )
            )
        ):
            raise ValueError(f"invalid temporal end-bound decision: {version_id}")
        decision_ids.add(decision_id)
    return decisions


def _load_unresolved_end_bound_reviews(
    path: Path, catalog_sha256: str, snapshot_cutoff: str
) -> dict[str, dict]:
    data = _load_end_bound_review_data(path, catalog_sha256, snapshot_cutoff)
    reviews = _unique_index(
        data.get("unresolved_reviews", []),
        "version_id",
        "unresolved temporal end-bound reviews",
    )
    review_ids = set()
    required = (
        "review_id",
        "target_document_id",
        "target_version_content_hash",
        "review_reason",
        "reviewed_artifact_id",
        "reviewed_content_sha256",
        "official_source_url",
        "review_basis",
        "reviewed_at",
    )
    for version_id, review in reviews.items():
        if (
            review.get("decision_status") != "REVIEWED_NO_DIRECT_END_BOUND_FOUND"
            or any(not isinstance(review.get(key), str) or not review[key] for key in required)
            or review["review_id"] in review_ids
            or not review["official_source_url"].startswith(
                "https://vbpl-bientap-gateway.moj.gov.vn/"
            )
        ):
            raise ValueError(f"invalid unresolved temporal end-bound review: {version_id}")
        review_ids.add(review["review_id"])
    if set(reviews) & set(_load_end_bound_decisions(path, catalog_sha256, snapshot_cutoff)):
        raise ValueError("resolved and unresolved temporal reviews overlap")
    return reviews


def _direct_document_cessation(text: str, target_number: str) -> bool:
    """Chỉ nhận chủ thể toàn văn bản và mốc bắt đầu của chính văn bản nguồn."""
    for match in _DOCUMENT_NUMBER.finditer(text):
        if _normalized_number(match.group()) != _normalized_number(target_number):
            continue
        if _relation_context_kind(text, match.start(), match.end())[0] != "REPEALS":
            continue
        tail = re.split(r"[.;]\s+", text[match.end() :], maxsplit=1)[0]
        cessation = re.search(
            r"hết hiệu lực(?: thi hành)?\s+kể từ ngày\s+"
            r"(?:nghị định|thông tư|luật|bộ luật|quyết định) này có hiệu lực",
            tail,
            re.IGNORECASE,
        )
        if cessation and not re.search(
            r"\b(?:trừ|ngoại trừ|đối với|một phần)\b", tail[cessation.start() :], re.IGNORECASE
        ):
            return True
    return False


def _verified_document_cessation_span(
    payload: dict,
    target_number: str,
    locator: str,
    span_sha256: str,
    parent_locator: str | None = None,
    parent_sha256: str | None = None,
) -> None:
    """Kiểm cùng một chứng cứ cessation cho version và quan hệ tham chiếu."""
    elements = _elements_and_preamble(payload["documentContent"]["content"])[0]
    by_index = {row["index"]: row["text"] for row in elements}

    def span(value: str) -> tuple[int, str]:
        match = re.fullmatch(r"\$\.data\.documentContent\.content\.html_elements\[(\d+)\]", value)
        if match is None or int(match[1]) not in by_index:
            raise ValueError("document cessation locator không hợp lệ")
        return int(match[1]), by_index[int(match[1])]

    index, text = span(locator)
    if hashlib.sha256(text.encode()).hexdigest() != span_sha256:
        raise ValueError("document cessation span checksum không khớp")
    verified = _direct_document_cessation(text, target_number)
    if parent_locator is not None:
        parent_index, parent_text = span(parent_locator)
        intervening = [row for row in elements if parent_index < row["index"] <= index]
        if (
            parent_index >= index
            or hashlib.sha256(parent_text.encode()).hexdigest() != parent_sha256
            or not re.fullmatch(
                r"\d+\.\s*Kể từ ngày (?:Nghị định|Thông tư|Luật|Bộ luật|Quyết định) này có hiệu lực thi hành, "
                r"các (?:Nghị định|Thông tư|Luật|Bộ luật|Quyết định) sau đây hết hiệu lực thi hành:",
                parent_text,
                re.IGNORECASE,
            )
            or any(not re.match(r"[a-zđ]\)\s", row["text"], re.IGNORECASE) for row in intervening)
        ):
            raise ValueError("document cessation câu dẫn/danh sách không khớp")
        for item in re.split(r";\s*", re.sub(r"^[a-zđ]\)\s*", "", text, flags=re.IGNORECASE)):
            mentions = list(_DOCUMENT_NUMBER.finditer(item))
            if not mentions or _normalized_number(mentions[0].group()) != _normalized_number(
                target_number
            ):
                continue
            prefix = item[: mentions[0].start()]
            if re.fullmatch(
                r"\s*(?:Nghị định|Thông tư|Luật|Bộ luật|Quyết định)\s+số\s*", prefix, re.IGNORECASE
            ):
                verified = True
    if not verified:
        raise ValueError("document cessation chưa ràng buộc chủ thể/phạm vi/ngày nguồn")


def _raw_document_cessation(
    decision: dict,
    interval: dict,
    version: dict,
    actions: list[dict],
    documents: dict[str, dict],
    records: dict[str, dict],
) -> dict:
    """Kiểm lệnh hết hiệu lực toàn văn bản ngay trên raw đã khóa, kể cả danh sách có câu dẫn."""
    source_doc_id = decision.get("source_document_id")
    target_doc_id = decision.get("target_document_id")
    source_artifact_id = decision.get("source_artifact_id")
    source = documents.get(source_doc_id) if isinstance(source_doc_id, str) else None
    target = documents.get(target_doc_id) if isinstance(target_doc_id, str) else None
    record = records.get(source_artifact_id) if isinstance(source_artifact_id, str) else None
    creating = [row for row in actions if row.get("creates_version_id") == version["version_id"]]
    if (
        source is None
        or target is None
        or record is None
        or source.get("artifact_id") != record.get("artifact_id")
        or record.get("sha256") != decision.get("source_artifact_sha256")
        or version.get("content_hash") != decision.get("target_version_content_hash")
        or decision.get("version_id") != version.get("version_id")
        or len(creating) != 1
        or creating[0].get("target_entity_id") != target["document_id"]
        or source.get("effective_from") != decision.get("valid_to")
        or not isinstance(interval.get("valid_from"), str)
        or decision["valid_to"] <= interval["valid_from"]
    ):
        raise ValueError("document cessation identity/version/date binding không khớp")
    path = Path(record["storage_path"])
    if path.suffix != ".json" or _sha256(path) != record["sha256"]:
        raise ValueError("document cessation raw checksum không khớp")
    payload = json.loads(path.read_text(encoding="utf-8"))["data"]
    if (
        str(payload.get("id")) != str(source.get("external_id"))
        or str(payload.get("effFrom", "")).split("T", 1)[0] != decision["valid_to"]
    ):
        raise ValueError("document cessation raw identity/date không khớp")
    _verified_document_cessation_span(
        payload,
        target["number_normalized"],
        decision["source_artifact_locator"],
        decision["source_span_sha256"],
        decision.get("source_parent_locator"),
        decision.get("source_parent_sha256"),
    )
    return {
        "valid_to": decision["valid_to"],
        "end_bound_state": "KNOWN",
        "verification_status": "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT",
        "end_bound_source": "REVIEWED_OFFICIAL_DOCUMENT_CESSATION",
        "end_bound_decision_id": decision["decision_id"],
        "end_bound_relation_type": "CEASES_EFFECT_FOR_DOCUMENT",
        "end_bound_target_content_hash": version["content_hash"],
        "end_bound_source_document_id": source["document_id"],
        "end_bound_artifact_id": record["artifact_id"],
        "end_bound_artifact_locator": decision["source_artifact_locator"],
        "end_bound_target_status_at_review": target.get("effectivity_status_raw"),
        "end_bound_source_review": decision,
    }


def _reviewed_end_bound(
    decision: dict,
    interval: dict,
    version: dict,
    actions: list[dict] | dict[str, dict],
    documents: dict[str, dict],
    nodes: dict[str, dict],
    assertions: dict[str, dict],
    targets: list[dict] | None = None,
) -> dict:
    action_list = actions if isinstance(actions, list) else list(actions.values())
    creating_actions = [
        action
        for action in action_list
        if action.get("creates_version_id") == version["version_id"]
    ]
    target = documents.get(decision["target_document_id"])
    source = documents.get(decision["source_document_id"])
    node = nodes.get(decision["source_node_candidate_id"])
    assertion = assertions.get(decision["effective_from_assertion_id"])
    valid_to = decision["valid_to"]
    scoped_end = decision["relation_type"] == "CEASES_EFFECT_FOR_PROVISION_SCOPE" and isinstance(
        decision.get("ending_source_action_id"), str
    )
    if scoped_end:
        endings = [
            row
            for row in action_list
            if row.get("action_id") == decision.get("ending_source_action_id")
            and row.get("verification_status") == "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED"
        ]
        mappings = [
            row
            for row in (targets or [])
            if row.get("source_action_candidate_id")
            == decision.get("ending_source_action_candidate_id")
            and row.get("target_document_id") == decision["target_document_id"]
        ]
        if (
            len(endings) != 1
            or len(mappings) != 1
            or endings[0].get("verification_status") != "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED"
            or endings[0].get("source_action_candidate_id")
            != decision["ending_source_action_candidate_id"]
            or endings[0].get("action_type") not in {"AMEND", "REPEAL", "REPLACE"}
            or endings[0].get("effective_date_bound_state") != "KNOWN"
            or endings[0].get("effective_date") != valid_to
            or endings[0].get("target_entity_id") != decision["target_document_id"]
            or endings[0].get("artifact_id") != decision["source_artifact_id"]
            or endings[0].get("artifact_locator") != decision["source_artifact_locator"]
            or mappings[0].get("resolution_status") != "EXACT_UNIQUE"
            or mappings[0].get("action_type") != endings[0].get("action_type")
            or mappings[0].get("reference_scope_complete") is not True
            or version["provision_id"] not in mappings[0].get("candidate_provision_ids", [])
            or mappings[0].get("artifact_id") != decision["source_artifact_id"]
            or mappings[0].get("artifact_locator") != decision["source_artifact_locator"]
        ):
            raise ValueError("provision end chưa có Action nguồn và exact target cùng lineage")
    if (
        len(creating_actions) != 1
        or creating_actions[0].get("target_entity_id") != decision["target_document_id"]
        or target is None
        or (not scoped_end and target.get("effectivity_status_raw") != "Hết hiệu lực toàn bộ")
        or (not scoped_end and target.get("effective_to") is not None)
        or version.get("content_hash") != decision["target_version_content_hash"]
        or source is None
        or source.get("number_normalized") != decision["source_document_number"]
        or source.get("artifact_id") != decision["source_artifact_id"]
        or node is None
        or node.get("document_id") != decision["source_document_id"]
        or node.get("artifact_id") != decision["source_artifact_id"]
        or node.get("source_locator") != decision["source_artifact_locator"]
        or node.get("source_content_sha256") != decision["source_content_sha256"]
        or node.get("direct_content_sha256") != decision["source_direct_content_sha256"]
        or (
            not scoped_end
            and (
                not isinstance(target.get("number_normalized"), str)
                or target["number_normalized"] not in (node.get("direct_content") or "")
            )
        )
        or assertion is None
        or assertion.get("subject_id") != source.get("document_candidate_id")
        or assertion.get("artifact_id") != decision["source_artifact_id"]
        or assertion.get("artifact_locator") != decision["effective_from_artifact_locator"]
        or assertion.get("field") != "effective_from"
        or assertion.get("normalized_value") != valid_to
        or valid_to <= interval["valid_from"]
        or (
            decision["relation_type"] == "CEASES_EFFECT_FOR_PROVISION_SCOPE"
            and (
                decision["source_scope_text"] not in (node.get("direct_content") or "")
                or decision["target_scope_text"] not in (version.get("text_normalized") or "")
            )
        )
    ):
        raise ValueError(
            f"reviewed end bound disagrees with direct source: {version['version_id']}"
        )
    return {
        "valid_to": valid_to,
        "end_bound_state": "KNOWN",
        "verification_status": "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT",
        "end_bound_source": "REVIEWED_OFFICIAL_PROVISION_END_ACTION"
        if scoped_end
        else "REVIEWED_OFFICIAL_REPLACEMENT_CLAUSE",
        "end_bound_decision_id": decision["decision_id"],
        "end_bound_relation_type": decision["relation_type"],
        "end_bound_target_content_hash": decision["target_version_content_hash"],
        "end_bound_source_document_id": decision["source_document_id"],
        "end_bound_source_node_candidate_id": decision["source_node_candidate_id"],
        "end_bound_artifact_id": decision["source_artifact_id"],
        "end_bound_artifact_locator": decision["source_artifact_locator"],
        "end_bound_source_content_sha256": decision["source_content_sha256"],
        "end_bound_source_direct_content_sha256": decision["source_direct_content_sha256"],
        "end_bound_assertion_id": decision["effective_from_assertion_id"],
        "end_bound_assertion_artifact_locator": decision["effective_from_artifact_locator"],
        **({"end_bound_source_review": decision} if scoped_end else {}),
    } | {
        f"end_bound_{key}": decision[key]
        for key in ("source_scope_text", "target_scope_text")
        if key in decision
    }


def _partial_expiry_review_context(
    interval: dict,
    creating_action: dict,
    candidates: list[dict],
    asserting_documents: dict[str, dict],
) -> dict:
    later = []
    for candidate in candidates:
        document = asserting_documents.get(candidate["asserting_document_id"])
        effective_from = document.get("effective_from") if document is not None else None
        if (
            candidate["source_action_candidate_id"]
            == creating_action.get("source_action_candidate_id")
            or candidate["target_document_id"] != creating_action.get("target_entity_id")
            or not isinstance(effective_from, str)
            or effective_from <= interval["valid_from"]
        ):
            continue
        later.append(candidate)
    return {
        "review_reason": (
            "PARTIAL_EXPIRY_LATER_ACTION_TRANSITION_UNRESOLVED"
            if later
            and all(candidate["resolution_status"] == "EXACT_UNIQUE" for candidate in later)
            else "PARTIAL_EXPIRY_LATER_ACTION_MAPPING_UNRESOLVED"
            if later
            else "PARTIAL_EXPIRY_NO_MAPPED_LATER_PROVISION_ACTION"
        ),
        "candidate_action_ids": sorted(
            {candidate["source_action_candidate_id"] for candidate in later}
        ),
        "candidate_resolution_statuses": sorted(
            {candidate["resolution_status"] for candidate in later}
        ),
    }


def materialize_domain_boundary(
    catalog_path: str | Path,
    identity_dir: str | Path,
    reconstruction_dir: str | Path,
    promotion_dir: str | Path,
    domain_scope_dir: str | Path,
    domain_relations_dir: str | Path,
    output_dir: str | Path,
    vbpl_dir: str | Path | None = None,
    structure_dir: str | Path | None = None,
    temporal_decisions_path: str | Path | None = None,
    provision_targets_dir: str | Path | None = None,
    *,
    review_resolution_path: str | Path | None = None,
    transitions_dir: str | Path | None = None,
    source_manifest_path: str | Path | None = None,
    action_coverage_path: str | Path | None = None,
) -> dict:
    """Ghi lớp phủ bổ sung; các biên thời gian chưa phân giải vẫn không được phép truy vấn."""

    started_at = _utc_now()
    identity_dir = Path(identity_dir)
    reconstruction_dir = Path(reconstruction_dir)
    promotion_dir = Path(promotion_dir)
    domain_scope_dir = Path(domain_scope_dir)
    domain_relations_dir = Path(domain_relations_dir)
    vbpl_dir = Path(vbpl_dir) if vbpl_dir is not None else None
    structure_dir = Path(structure_dir) if structure_dir is not None else None
    provision_targets_dir = (
        Path(provision_targets_dir) if provision_targets_dir is not None else None
    )
    temporal_decisions_path = (
        Path(temporal_decisions_path) if temporal_decisions_path is not None else None
    )
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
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
        "reconstruction": _run(reconstruction_dir / "run.json", "reconstruction run"),
        "promotion": _run(promotion_dir / "run.json", "promotion run"),
        "domain_scope": _run(domain_scope_dir / "run.json", "domain scope run"),
        "domain_relations": _run(domain_relations_dir / "run.json", "domain relation run"),
    }
    if vbpl_dir is not None:
        runs["vbpl"] = _run(vbpl_dir / "run.json", "VBPL parsing run")
    if structure_dir is not None:
        runs["structure"] = _run(structure_dir / "run.json", "structure run")
    if provision_targets_dir is not None:
        runs["provision_targets"] = _run(
            provision_targets_dir / "run.json", "provision targets run"
        )
    if transitions_dir is not None:
        transitions_dir = Path(transitions_dir)
        runs["transitions"] = _run(transitions_dir / "run.json", "transition run")
    if {run.get("catalog_sha256") for run in runs.values()} != {catalog_sha256}:
        raise ValueError("domain boundary inputs do not share one catalog snapshot")
    inputs = {
        "identity_documents.jsonl": _verified_output(
            identity_dir, runs["identity"], "documents.jsonl"
        ),
        "reconstruction_provision_identities.jsonl": _verified_output(
            reconstruction_dir, runs["reconstruction"], "provision_identities.jsonl"
        ),
        "reconstruction_provision_versions.jsonl": _verified_output(
            reconstruction_dir, runs["reconstruction"], "provision_versions.jsonl"
        ),
        "promotion_normative_legislative_actions.jsonl": _verified_output(
            promotion_dir, runs["promotion"], "normative_legislative_actions.jsonl"
        ),
        "promotion_normative_provision_versions.jsonl": _verified_output(
            promotion_dir, runs["promotion"], "normative_provision_versions.jsonl"
        ),
        "promotion_normative_effectivity_intervals.jsonl": _verified_output(
            promotion_dir, runs["promotion"], "normative_effectivity_intervals.jsonl"
        ),
        "domain_scope_transition_decisions.jsonl": _verified_output(
            domain_scope_dir,
            runs["domain_scope"],
            "promoted_transition_domain_decisions.jsonl",
        ),
        "domain_scope_documents.jsonl": _verified_output(
            domain_scope_dir, runs["domain_scope"], "domain_documents.jsonl"
        ),
        "domain_scope_provision_decisions.jsonl": _verified_output(
            domain_scope_dir, runs["domain_scope"], "provision_domain_decisions.jsonl"
        ),
        "domain_scope_normative_actions.jsonl": _verified_output(
            domain_scope_dir,
            runs["domain_scope"],
            "domain_normative_legislative_actions.jsonl",
        ),
        "domain_scope_normative_versions.jsonl": _verified_output(
            domain_scope_dir, runs["domain_scope"], "domain_normative_provision_versions.jsonl"
        ),
        "domain_scope_normative_intervals.jsonl": _verified_output(
            domain_scope_dir,
            runs["domain_scope"],
            "domain_normative_effectivity_intervals.jsonl",
        ),
        "domain_relation_decisions.jsonl": _verified_output(
            domain_relations_dir,
            runs["domain_relations"],
            "deferred_transition_relation_decisions.jsonl",
        ),
        "domain_source_verified_relations.jsonl": _verified_output(
            domain_relations_dir,
            runs["domain_relations"],
            "source_verified_domain_relations.jsonl",
        ),
    }
    if vbpl_dir is not None:
        inputs["vbpl_source_assertions.jsonl"] = _verified_output(
            vbpl_dir, runs["vbpl"], "source_assertions.jsonl"
        )
    if structure_dir is not None:
        inputs["structure_candidates.jsonl"] = _verified_output(
            structure_dir, runs["structure"], "structure_candidates.jsonl"
        )
    if provision_targets_dir is not None:
        inputs["action_provision_targets.jsonl"] = _verified_output(
            provision_targets_dir,
            runs["provision_targets"],
            "action_provision_targets.jsonl",
        )
    temporal_decisions = {}
    unresolved_dates_by_provision: dict[str, list[str | None]] = defaultdict(list)
    if transitions_dir is not None:
        digest = _verified_output(
            transitions_dir, runs["transitions"], "provision_transition_candidates.jsonl"
        )
        _require_inputs(
            runs["promotion"],
            {
                "transition_provision_transition_candidates.jsonl": digest,
            },
            "domain boundary transitions",
        )
        inputs["transition_provision_transition_candidates.jsonl"] = digest
        for row in _load_selected(
            transitions_dir / "provision_transition_candidates.jsonl", "transition_candidate_id"
        ):
            if row.get("chain_status", "").startswith("BLOCKED_"):
                unresolved_dates_by_provision[row["provision_id"]].append(row.get("effective_date"))
    unresolved_temporal_reviews = {}
    if temporal_decisions_path is not None:
        if vbpl_dir is None or structure_dir is None:
            raise ValueError("temporal decisions require VBPL assertions and structure inputs")
        temporal_decisions = _load_end_bound_decisions(
            temporal_decisions_path, catalog_sha256, catalog["snapshot_cutoff"]
        )
        unresolved_temporal_reviews = _load_unresolved_end_bound_reviews(
            temporal_decisions_path, catalog_sha256, catalog["snapshot_cutoff"]
        )
        inputs["temporal_end_bound_decisions.json"] = _sha256(temporal_decisions_path)
    relation_inputs = runs["domain_relations"].get("inputs", {})
    compatibility = {
        "identity_documents.jsonl": inputs["identity_documents.jsonl"],
        "reconstruction_provision_identities.jsonl": inputs[
            "reconstruction_provision_identities.jsonl"
        ],
        "reconstruction_provision_versions.jsonl": inputs[
            "reconstruction_provision_versions.jsonl"
        ],
        "promotion_normative_legislative_actions.jsonl": inputs[
            "promotion_normative_legislative_actions.jsonl"
        ],
        "domain_documents.jsonl": inputs["domain_scope_documents.jsonl"],
        "promoted_transition_domain_decisions.jsonl": inputs[
            "domain_scope_transition_decisions.jsonl"
        ],
        "domain_normative_legislative_actions.jsonl": inputs[
            "domain_scope_normative_actions.jsonl"
        ],
    }
    if any(relation_inputs.get(key) != value for key, value in compatibility.items()):
        raise ValueError("domain relation decisions are stale or provenance-incompatible")

    relation_paths = _index_action_endpoints(
        _load_selected(
            domain_relations_dir / "deferred_transition_relation_decisions.jsonl",
            "action_id",
        ),
        "domain relation paths",
    )
    action_ids = set(relation_paths)
    for action_id, path in relation_paths.items():
        if (
            path.get("relation_path_verification_status") != "VERIFIED_ACTION_BACKED_RELATION_PATH"
            or path.get("labor_domain_relation_path_eligible") is not True
            or path.get("normative_graph_eligible") is not False
            or path.get("effective_date_bound_state") != "KNOWN"
            or not isinstance(path.get("relation_id"), str)
        ):
            raise ValueError(f"unsafe domain relation path: {action_id}")

    relation_ids = {path["relation_id"] for path in relation_paths.values()}
    source_relations = _unique_index(
        _load_selected(
            domain_relations_dir / "source_verified_domain_relations.jsonl",
            "relation_id",
            relation_ids,
        ),
        "relation_id",
        "source-verified domain relations",
    )
    _require_exact(set(source_relations), relation_ids, "source-verified domain relations")
    for action_id, path in relation_paths.items():
        relation = source_relations[path["relation_id"]]
        if (
            relation.get("verified_action_id") != path["action_id"]
            or _action_endpoint_key(relation | {"action_id": relation.get("verified_action_id")})
            != action_id
            or relation.get("source_entity_id") != path.get("source_document_id")
            or relation.get("target_entity_id") != path.get("target_document_id")
            or relation.get("relation_type") != path.get("relation_type")
            or relation.get("event_date") != path.get("effective_date")
            or relation.get("verification_status") != "VERIFIED_ACTION_BACKED_RELATION"
            or relation.get("normative_graph_eligible") is not False
            or not isinstance(relation.get("artifact_id"), str)
            or not isinstance(relation.get("artifact_locator"), str)
        ):
            raise ValueError(f"relation path is not source-verified: {action_id}")

    selected_source_action_ids = {key[0] for key in action_ids}
    transition_by_action = _index_action_endpoints(
        _load_selected(
            domain_scope_dir / "promoted_transition_domain_decisions.jsonl",
            "action_id",
            selected_source_action_ids,
        ),
        "baseline transition decisions",
    )
    transition_by_action = {
        key: row for key, row in transition_by_action.items() if key in action_ids
    }
    _require_exact(set(transition_by_action), action_ids, "baseline transition decisions")
    for action_id, transition in transition_by_action.items():
        if (
            transition.get("domain_decision") != "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION"
            or transition.get("labor_domain_eligible") is not False
            or transition.get("normative_transition_eligible") is not True
            or transition.get("transition_candidate_id")
            != relation_paths[action_id].get("transition_candidate_id")
        ):
            raise ValueError(
                f"relation path does not resolve a current deferred action: {action_id}"
            )

    action_by_id = _index_action_endpoints(
        _load_selected(
            promotion_dir / "normative_legislative_actions.jsonl",
            "action_id",
            selected_source_action_ids,
        ),
        "promoted boundary actions",
    )
    action_by_id = {key: row for key, row in action_by_id.items() if key in action_ids}
    _require_exact(set(action_by_id), action_ids, "promoted boundary actions")
    for action_id, action in action_by_id.items():
        _validate_action(action)
        path = relation_paths[action_id]
        if path.get("target_document_id") != action.get("target_entity_id") or path.get(
            "effective_date"
        ) != action.get("effective_date"):
            raise ValueError(f"relation path disagrees with promoted action: {action_id}")

    version_ids = {
        version_id
        for action in action_by_id.values()
        for version_id in (action.get("creates_version_id"), action.get("ends_version_id"))
        if isinstance(version_id, str)
    }
    promoted_versions = _unique_index(
        _load_selected(
            promotion_dir / "normative_provision_versions.jsonl", "version_id", version_ids
        ),
        "version_id",
        "promoted boundary versions",
    )
    missing_version_ids = version_ids - set(promoted_versions)
    reconstructed_versions = _unique_index(
        _load_selected(
            reconstruction_dir / "provision_versions.jsonl",
            "version_id",
            missing_version_ids,
        ),
        "version_id",
        "reconstructed boundary versions",
    )
    version_by_id = promoted_versions | reconstructed_versions
    _require_exact(set(version_by_id), version_ids, "boundary versions")
    for version_id, version in version_by_id.items():
        if (
            not isinstance(version.get("provision_id"), str)
            or not isinstance(version.get("text_normalized"), str)
            or not version["text_normalized"].strip()
            or not isinstance(version.get("content_hash"), str)
            or not _version_has_direct_source(version)
        ):
            raise ValueError(f"boundary version lacks direct source content: {version_id}")

    interval_by_version = _unique_index(
        _load_selected(
            promotion_dir / "normative_effectivity_intervals.jsonl",
            "version_id",
            version_ids,
        ),
        "version_id",
        "boundary intervals",
    )
    _require_exact(set(interval_by_version), version_ids, "boundary intervals")
    baseline_actions = _load_selected(
        domain_scope_dir / "domain_normative_legislative_actions.jsonl", "action_id"
    )
    for action in baseline_actions:
        _validate_action(action)
    baseline_version_by_id = _unique_index(
        _load_selected(
            domain_scope_dir / "domain_normative_provision_versions.jsonl", "version_id"
        ),
        "version_id",
        "baseline versions",
    )
    baseline_interval_by_version = _unique_index(
        _load_selected(
            domain_scope_dir / "domain_normative_effectivity_intervals.jsonl", "version_id"
        ),
        "version_id",
        "baseline intervals",
    )
    baseline_action_ids = {
        _action_endpoint_key(action)
        for action in baseline_actions
        if isinstance(action.get("action_id"), str)
    }
    baseline_version_ids = set(baseline_version_by_id)
    baseline_interval_ids = set(baseline_interval_by_version)
    _require_exact(baseline_version_ids, baseline_interval_ids, "baseline temporal entities")
    _require_disjoint(action_ids, baseline_action_ids, "boundary actions")
    _require_disjoint(version_ids, baseline_version_ids, "boundary versions")
    _require_disjoint(version_ids, baseline_interval_ids, "boundary intervals")

    all_actions = baseline_actions + list(action_by_id.values())
    all_version_by_id = baseline_version_by_id | version_by_id
    all_interval_by_version = baseline_interval_by_version | interval_by_version

    action_ids_by_version: dict[str, set[str]] = defaultdict(set)
    action_ids_by_provision: dict[str, set[str]] = defaultdict(set)
    for action in all_actions:
        action_id = action["action_id"]
        action_ids_by_provision[action["asserted_by_provision_id"]].add(action_id)
        for version_id in (action.get("creates_version_id"), action.get("ends_version_id")):
            if isinstance(version_id, str) and version_id in all_version_by_id:
                action_ids_by_version[version_id].add(action_id)
                action_ids_by_provision[all_version_by_id[version_id]["provision_id"]].add(
                    action_id
                )

    baseline_version_rows = _load_selected(
        domain_scope_dir / "domain_normative_provision_versions.jsonl", "version_id"
    )
    provision_ids = set(action_ids_by_provision) | {
        row["provision_id"]
        for row in baseline_version_rows
        if isinstance(row.get("provision_id"), str)
    }
    provision_by_id = _unique_index(
        _load_selected(
            reconstruction_dir / "provision_identities.jsonl", "provision_id", provision_ids
        ),
        "provision_id",
        "boundary provisions",
    )
    # Provision mới chỉ có trong output ADD đã promote, chưa tồn tại ở cây snapshot gốc.
    for action in all_actions:
        if action.get("action_type") != "ADD":
            continue
        creates_version_id = action.get("creates_version_id")
        version = (
            all_version_by_id.get(creates_version_id, {})
            if isinstance(creates_version_id, str)
            else {}
        )
        provision_id = version.get("provision_id")
        if (
            not isinstance(provision_id, str)
            or provision_id not in provision_ids
            or provision_id in provision_by_id
        ):
            continue
        asserted_provision_id = action.get("asserted_by_provision_id")
        source = (
            provision_by_id.get(asserted_provision_id)
            if isinstance(asserted_provision_id, str)
            else None
        )
        path = version.get("structure_key")
        if (
            not source
            or version.get("version_kind") != "ADDING_SOURCE_NEW_PROVISION"
            or version.get("target_document_id") != action.get("target_entity_id")
            or version.get("source_action_candidate_id") != action.get("source_action_candidate_id")
            or not isinstance(path, list)
            or not path
            or not all(isinstance(part, str) and ":" in part for part in path)
        ):
            raise ValueError(f"invalid promoted addition identity: {provision_id}")
        node_type, label = path[-1].split(":", 1)
        provision_by_id[provision_id] = {
            "provision_id": provision_id,
            "document_id": version["target_document_id"],
            "path_raw": path,
            "node_type": node_type,
            "label_raw": label,
            "source_node_candidate_id": source["source_node_candidate_id"],
            "identity_status": "PROMOTED_ADDITION",
            "source_action_candidate_id": action["source_action_candidate_id"],
        }
    _require_exact(set(provision_by_id), provision_ids, "boundary provisions")
    if provision_targets_dir is not None and structure_dir is None:
        raise ValueError("partial-expiry review packets require structure inputs")
    review_source_nodes = {}
    if structure_dir is not None:
        review_source_node_ids = {
            provision["source_node_candidate_id"] for provision in provision_by_id.values()
        }
        review_source_nodes = _unique_index(
            _load_selected(
                structure_dir / "structure_candidates.jsonl",
                "node_candidate_id",
                review_source_node_ids,
            ),
            "node_candidate_id",
            "boundary review source nodes",
        )
        _require_exact(
            set(review_source_nodes), review_source_node_ids, "boundary review source nodes"
        )
    for action_id, action in action_by_id.items():
        source_document_id = provision_by_id[action["asserted_by_provision_id"]]["document_id"]
        if source_document_id != relation_paths[action_id].get("source_document_id"):
            raise ValueError(f"relation source document is orphaned: {action_id}")

    boundary_provision_document_ids = {
        provision["document_id"] for provision in provision_by_id.values()
    }
    partial_candidates_by_provision: dict[str, list[dict]] = defaultdict(list)
    document_candidates_by_target: dict[str, list[dict]] = defaultdict(list)
    candidate_asserting_document_ids = set()
    if provision_targets_dir is not None:
        path = provision_targets_dir / "action_provision_targets.jsonl"
        with path.open(encoding="utf-8") as file:
            for line_number, line in enumerate(file, 1):
                try:
                    candidate = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"invalid provision target JSON at {path}:{line_number}"
                    ) from error
                candidate_provision_ids = candidate.get("candidate_provision_ids")
                matched = (
                    set(candidate_provision_ids) & provision_ids
                    if isinstance(candidate_provision_ids, list)
                    and all(isinstance(item, str) for item in candidate_provision_ids)
                    else set()
                )
                target_document_id = candidate.get("target_document_id")
                if not matched and target_document_id not in boundary_provision_document_ids:
                    continue
                if (
                    len(candidate_provision_ids) != len(set(candidate_provision_ids))
                    or any(
                        not isinstance(candidate.get(key), str)
                        for key in (
                            "source_action_candidate_id",
                            "asserting_document_id",
                            "target_document_id",
                            "resolution_status",
                        )
                    )
                    or candidate.get("verification_status") != "CANDIDATE_TRANSITION_MAPPING"
                    or candidate.get("normative_transition_eligible") is not False
                ):
                    raise ValueError(f"unsafe provision target candidate at {path}:{line_number}")
                candidate_asserting_document_ids.add(candidate["asserting_document_id"])
                if target_document_id in boundary_provision_document_ids:
                    document_candidates_by_target[target_document_id].append(candidate)
                for provision_id in matched:
                    partial_candidates_by_provision[provision_id].append(candidate)

    candidate_asserting_documents = _canonical_document_index(
        _load_selected(
            identity_dir / "documents.jsonl",
            "document_id",
            candidate_asserting_document_ids,
        ),
        "partial-expiry candidate asserting documents",
    )
    _require_exact(
        set(candidate_asserting_documents),
        candidate_asserting_document_ids,
        "partial-expiry candidate asserting documents",
    )

    domain_scope_document_ids = {
        row["document_id"]
        for row in _load_selected(domain_scope_dir / "domain_documents.jsonl", "document_id")
    }
    all_identity_documents = _load_selected(identity_dir / "documents.jsonl", "__all__")
    version_artifact_ids = {
        artifact_id
        for version in all_version_by_id.values()
        for artifact_id in _version_direct_source_artifact_ids(version)
    } | {
        action["artifact_id"]
        for action in all_actions
        if isinstance(action.get("artifact_id"), str)
    }
    artifact_document_ids = {
        doc["document_id"]
        for doc in all_identity_documents
        if doc.get("artifact_id") in version_artifact_ids
    }
    companion_nodes = []
    if structure_dir is not None:
        companion_nodes = _load_selected(
            structure_dir / "structure_candidates.jsonl", "artifact_id", version_artifact_ids
        )
        artifact_document_ids.update(node["document_id"] for node in companion_nodes)
    document_ids = (
        domain_scope_document_ids
        | {row["document_id"] for row in provision_by_id.values()}
        | {action["target_entity_id"] for action in all_actions}
        | {decision["source_document_id"] for decision in temporal_decisions.values()}
        | artifact_document_ids
    )
    document_by_id = _canonical_document_index(
        _load_selected(identity_dir / "documents.jsonl", "document_id", document_ids),
        "boundary documents",
    )
    _require_exact(set(document_by_id), document_ids, "boundary documents")
    for version_id, review in unresolved_temporal_reviews.items():
        version = all_version_by_id.get(version_id)
        prov_id = (version or {}).get("provision_id")
        provision = provision_by_id.get(prov_id) if isinstance(prov_id, str) else None
        doc_id = (provision or {}).get("document_id")
        document = document_by_id.get(doc_id) if isinstance(doc_id, str) else None
        if (
            version is None
            or document is None
            or review["target_document_id"] != document["document_id"]
            or review["target_version_content_hash"] != version.get("content_hash")
            or review["reviewed_artifact_id"] != document.get("artifact_id")
            or review["reviewed_content_sha256"] != document.get("content_sha256")
            or review["official_source_url"] != _official_source_url(catalog, document)
        ):
            raise ValueError(f"stale unresolved temporal end-bound review: {version_id}")
    raw_artifact_ids = {document.get("artifact_id") for document in document_by_id.values()}
    if None in raw_artifact_ids or any(not isinstance(aid, str) for aid in raw_artifact_ids):
        raise ValueError("boundary document lacks artifact provenance")
    boundary_artifact_ids: set[str] = {aid for aid in raw_artifact_ids if isinstance(aid, str)}
    # PDF companion đã được structure xác minh có artifact khác record định danh VBPL.
    boundary_artifact_ids.update(
        node["artifact_id"] for node in companion_nodes if node["document_id"] in document_by_id
    )
    for action_id, action in action_by_id.items():
        source_document = document_by_id[relation_paths[action_id]["source_document_id"]]
        relation = source_relations[relation_paths[action_id]["relation_id"]]
        if action.get("artifact_id") != source_document.get("artifact_id") or relation.get(
            "artifact_id"
        ) != source_document.get("artifact_id"):
            raise ValueError(f"boundary source artifact is inconsistent: {action_id}")
    for version_id, version in all_version_by_id.items():
        if not _version_direct_source_artifact_ids(version) <= boundary_artifact_ids:
            raise ValueError(f"boundary version references an unknown artifact: {version_id}")

    assertions_by_artifact: dict[str, list[dict]] = defaultdict(list)
    if vbpl_dir is not None:
        for assertion in _load_selected(
            vbpl_dir / "source_assertions.jsonl", "artifact_id", boundary_artifact_ids
        ):
            assertions_by_artifact[assertion["artifact_id"]].append(assertion)
    assertions_by_id = {
        assertion["assertion_id"]: assertion
        for rows in assertions_by_artifact.values()
        for assertion in rows
        if isinstance(assertion.get("assertion_id"), str)
    }
    end_bound_nodes = {}
    raw_decisions = {
        key: value
        for key, value in temporal_decisions.items()
        if value.get("relation_type") == "CEASES_EFFECT_FOR_DOCUMENT"
    }
    source_records = {}
    if raw_decisions:
        if source_manifest_path is None:
            raise ValueError("document cessation thiếu source manifest đã khóa")
        source_records = {
            row["artifact_id"]: row
            for row in _manifest_records(
                Path(source_manifest_path), catalog, catalog_sha256
            ).values()
        }
        inputs["temporal_source_manifest.json"] = _sha256(Path(source_manifest_path))
    if temporal_decisions:
        if structure_dir is None:
            raise ValueError("temporal end-bound requires structure_dir")
        node_ids = {
            decision["source_node_candidate_id"]
            for decision in temporal_decisions.values()
            if decision.get("relation_type") != "CEASES_EFFECT_FOR_DOCUMENT"
        }
        end_bound_nodes = _unique_index(
            _load_selected(
                structure_dir / "structure_candidates.jsonl", "node_candidate_id", node_ids
            ),
            "node_candidate_id",
            "temporal end-bound source nodes",
        )
        _require_exact(set(end_bound_nodes), node_ids, "temporal end-bound source nodes")
        _require_exact(
            set(temporal_decisions) & set(all_interval_by_version),
            set(temporal_decisions),
            "temporal end-bound versions",
        )
    temporal_review_reason = {}
    action_coverage, coverage_sha256 = _load_action_coverage(
        Path(action_coverage_path) if action_coverage_path is not None else None,
        catalog["snapshot_cutoff"],
    )
    if coverage_sha256 is not None:
        _require_inputs(
            runs["reconstruction"],
            {"action_coverage.jsonl": coverage_sha256},
            "domain closure coverage",
        )
        inputs["reconstruction_action_coverage.jsonl"] = coverage_sha256
    coverage_targets = (
        _load_selected(
            Path(provision_targets_dir) / "action_provision_targets.jsonl",
            "action_provision_target_id",
        )
        if provision_targets_dir is not None
        and (
            coverage_sha256 is not None
            or any(
                row.get("relation_type") == "CEASES_EFFECT_FOR_PROVISION_SCOPE"
                for row in temporal_decisions.values()
            )
        )
        else []
    )
    temporal_review_context = {}
    ending_source_actions = []
    if any(
        row.get("relation_type") == "CEASES_EFFECT_FOR_PROVISION_SCOPE"
        for row in temporal_decisions.values()
    ):
        inputs["reconstruction_source_actions.jsonl"] = _verified_output(
            reconstruction_dir, runs["reconstruction"], "legislative_actions.jsonl"
        )
        ending_source_actions = _load_selected(
            reconstruction_dir / "legislative_actions.jsonl", "action_id"
        )
    creating_action_by_version = {}
    official_expiry_version_ids = set()
    open_ended_version_ids = set()
    reviewed_end_bound_version_ids = set()
    for version_id, interval in all_interval_by_version.items():
        temporal_status, _ = _temporal_status(interval)
        if temporal_status != "UNKNOWN_END_BOUND" or vbpl_dir is None:
            if temporal_status == "UNKNOWN_END_BOUND":
                temporal_review_reason[version_id] = "UNKNOWN_END_BOUND"
            continue
        decision = temporal_decisions.get(version_id)
        if decision is not None:
            if decision.get("relation_type") == "CEASES_EFFECT_FOR_PROVISION_SCOPE" and any(
                event_date is None or interval["valid_from"] <= event_date < decision["valid_to"]
                for event_date in unresolved_dates_by_provision[
                    all_version_by_id[version_id]["provision_id"]
                ]
            ):
                raise ValueError(
                    "provision end còn transition chưa rõ trong khoảng trước ngày kết thúc"
                )
            if decision.get("relation_type") == "CEASES_EFFECT_FOR_DOCUMENT":
                provision_id = all_version_by_id[version_id]["provision_id"]
                if any(
                    event_date is None
                    or interval["valid_from"] <= event_date < decision["valid_to"]
                    for event_date in unresolved_dates_by_provision[provision_id]
                ):
                    raise ValueError(
                        "document cessation chưa giải quyết chuỗi transition trong khoảng"
                    )
                all_interval_by_version[version_id] = interval | _raw_document_cessation(
                    decision,
                    interval,
                    all_version_by_id[version_id],
                    all_actions,
                    document_by_id,
                    source_records,
                )
            else:
                all_interval_by_version[version_id] = interval | _reviewed_end_bound(
                    decision,
                    interval,
                    all_version_by_id[version_id],
                    all_actions + ending_source_actions,
                    document_by_id,
                    end_bound_nodes,
                    assertions_by_id,
                    coverage_targets,
                )
            reviewed_end_bound_version_ids.add(version_id)
            continue
        creating_actions = [
            action for action in all_actions if action.get("creates_version_id") == version_id
        ]
        if len(creating_actions) > 1:
            raise ValueError(f"unknown-end version has multiple creating actions: {version_id}")
        if len(creating_actions) == 1:
            creating_action_by_version[version_id] = creating_actions[0]
        elif version_id in version_ids:
            raise ValueError(f"unknown-end version lacks one creating action: {version_id}")
        else:
            creating_action_by_version[version_id] = {}
        prov_id = all_version_by_id[version_id].get("provision_id")
        provision = provision_by_id.get(prov_id) if isinstance(prov_id, str) else None
        doc_id = provision.get("document_id") if provision is not None else None
        document = document_by_id.get(doc_id) if isinstance(doc_id, str) else None
        if provision is None or document is None:
            temporal_review_reason[version_id] = "DOCUMENT_EFFECTIVITY_STATUS_ASSERTION_UNRESOLVED"
            continue
        if any(action.get("ends_version_id") == version_id for action in all_actions):
            temporal_review_reason[version_id] = "UNKNOWN_END_BOUND"
            continue
        covered = _partial_document_open_ended(
            document,
            all_version_by_id[version_id],
            interval,
            scoped_action_coverage(
                action_coverage.get(document["document_id"]),
                provision,
                coverage_targets,
                inputs.get("action_provision_targets.jsonl", ""),
            ),
            catalog["snapshot_cutoff"],
            creating_action=creating_actions[0] if creating_actions else None,
        )
        if covered is not None and not any(
            event_date is None or event_date >= interval["valid_from"]
            for event_date in unresolved_dates_by_provision[provision["provision_id"]]
        ):
            all_interval_by_version[version_id] = covered
            open_ended_version_ids.add(version_id)
            continue
        end_bound, review_reason = _document_expiry_decision(
            document,
            assertions_by_artifact.get(document["artifact_id"], []),
            interval["valid_from"],
            catalog["snapshot_cutoff"],
            unresolved_event_dates=tuple(unresolved_dates_by_provision[provision["provision_id"]]),
        )
        if end_bound is None:
            if review_reason == "PARTIAL_EXPIRY_REQUIRES_PROVISION_ACTION":
                if provision_targets_dir is None:
                    raise ValueError("partial expiry classification requires provision targets")
                if creating_actions:
                    context = _partial_expiry_review_context(
                        interval,
                        creating_actions[0],
                        partial_candidates_by_provision[
                            all_version_by_id[version_id]["provision_id"]
                        ],
                        candidate_asserting_documents,
                    )
                    temporal_review_reason[version_id] = context["review_reason"]
                    temporal_review_context[version_id] = context
                else:
                    temporal_review_reason[version_id] = (
                        "PARTIAL_EXPIRY_NO_MAPPED_LATER_PROVISION_ACTION"
                    )
            else:
                temporal_review_reason[version_id] = review_reason
        else:
            all_interval_by_version[version_id] = interval | end_bound
            if end_bound["verification_status"] == "OPEN_ENDED_VERIFIED":
                open_ended_version_ids.add(version_id)
            else:
                official_expiry_version_ids.add(version_id)
    temporal_by_version = {
        version_id: _temporal_status(interval)
        for version_id, interval in all_interval_by_version.items()
    }
    baseline_provision_rows = _load_selected(
        domain_scope_dir / "provision_domain_decisions.jsonl", "provision_id"
    )
    baseline_provision_ids = {
        row["provision_id"]
        for row in baseline_provision_rows
        if row.get("labor_domain_eligible") is True
    }
    baseline_domain_decision_by_provision = {
        row["provision_id"]: row.get("domain_decision")
        for row in baseline_provision_rows
        if row.get("labor_domain_eligible") is True
    }
    baseline_document_ids = {
        row["document_id"]
        for row in _load_selected(domain_scope_dir / "domain_documents.jsonl", "document_id")
    }
    new_provision_ids = provision_ids - baseline_provision_ids
    new_document_ids = document_ids - baseline_document_ids

    document_action_ids: dict[str, set[str]] = defaultdict(set)
    document_roles: dict[str, set[str]] = defaultdict(set)
    for action_id, action in action_by_id.items():
        source_id = relation_paths[action_id]["source_document_id"]
        target_id = action["target_entity_id"]
        document_action_ids[source_id].add(action["action_id"])
        document_action_ids[target_id].add(action["action_id"])
        document_roles[source_id].add("RELATION_SOURCE")
        document_roles[target_id].add("RELATION_TARGET")
    for decision in temporal_decisions.values():
        document_roles[decision["source_document_id"]].add("TEMPORAL_END_BOUND_SOURCE")
        document_roles[decision["target_document_id"]].add("TEMPORAL_END_BOUND_TARGET")
    for doc_id in artifact_document_ids:
        if not document_roles[doc_id]:
            document_roles[doc_id].add("VERSION_SOURCE")

    transition_rows = []
    action_rows = []
    for action_id in sorted(action_ids):
        path = relation_paths[action_id]
        transition_rows.append(
            transition_by_action[action_id]
            | {
                "domain_decision": "IN_SCOPE_VERIFIED_RELATION_PATH",
                "verified_relation_id": path["relation_id"],
                "relation_metadata_status": path["relation_metadata_status"],
                "labor_domain_eligible": True,
                "normative_transition_eligible": True,
            }
        )
        action_rows.append(
            action_by_id[action_id]
            | {
                "domain_decision": "IN_SCOPE_VERIFIED_RELATION_PATH",
                "verified_relation_id": path["relation_id"],
                "labor_domain_eligible": True,
                "normative_graph_eligible": True,
            }
        )

    document_rows = [
        document_by_id[document_id]
        | {
            "domain_decision": "IN_SCOPE_VERIFIED_RELATION_PATH",
            "boundary_document_roles": sorted(document_roles[document_id]),
            "boundary_action_ids": sorted(document_action_ids[document_id]),
            "labor_domain_eligible": True,
            "whole_document_normative_eligible": False,
        }
        for document_id in sorted(new_document_ids)
    ]
    provision_rows = [
        provision_by_id[provision_id]
        | {
            "domain_decision": "IN_SCOPE_VERIFIED_RELATION_PATH",
            "domain_action_ids": sorted(action_ids_by_provision[provision_id]),
            "labor_domain_eligible": True,
        }
        for provision_id in sorted(new_provision_ids)
    ]
    version_rows = []
    interval_rows = []
    domain_version_rows = []
    domain_interval_rows = []
    temporal_queue = []
    boundary_temporal_queue = []
    for version_id in sorted(all_version_by_id):
        temporal_status, query_eligible = temporal_by_version[version_id]
        action_refs = sorted(action_ids_by_version[version_id])
        domain_origin = "DOMAIN_BOUNDARY" if version_id in version_ids else "DOMAIN_SCOPE"
        common = {
            "domain_decision": (
                "IN_SCOPE_VERIFIED_RELATION_PATH"
                if domain_origin == "DOMAIN_BOUNDARY"
                else baseline_domain_decision_by_provision.get(
                    all_version_by_id[version_id]["provision_id"],
                    "IN_SCOPE_TARGET_PROVISION_SOURCE",
                )
            ),
            "domain_origin": domain_origin,
            "domain_action_ids": action_refs,
            "domain_temporal_status": temporal_status,
            "labor_domain_eligible": True,
            "normative_transition_eligible": True,
            "normative_temporal_query_eligible": query_eligible,
        }
        domain_version_rows.append(all_version_by_id[version_id] | common)
        domain_interval_rows.append(all_interval_by_version[version_id] | common)
        if domain_origin == "DOMAIN_BOUNDARY":
            boundary_common = common | {"boundary_temporal_status": temporal_status}
            version_rows.append(version_by_id[version_id] | boundary_common)
            interval_rows.append(all_interval_by_version[version_id] | boundary_common)
        if not query_eligible:
            provision = provision_by_id[all_version_by_id[version_id]["provision_id"]]
            document = document_by_id[provision["document_id"]]
            source_node = review_source_nodes.get(provision["source_node_candidate_id"])
            if source_node is None:
                raise ValueError(f"boundary review source node is missing: {version_id}")
            review_context = temporal_review_context.get(
                version_id,
                {"candidate_action_ids": [], "candidate_resolution_statuses": []},
            )
            candidate_action_ids = review_context["candidate_action_ids"]
            candidate_actions = []
            for candidate in partial_candidates_by_provision[provision["provision_id"]]:
                if candidate["source_action_candidate_id"] not in candidate_action_ids:
                    continue
                asserting_document = candidate_asserting_documents[
                    candidate["asserting_document_id"]
                ]
                candidate_actions.append(
                    {
                        "candidate_action_id": candidate["source_action_candidate_id"],
                        "resolution_status": candidate["resolution_status"],
                        "asserting_document_id": candidate["asserting_document_id"],
                        "asserting_document_number": asserting_document["number_normalized"],
                        "asserting_document_effective_from": asserting_document["effective_from"],
                        "official_source_url": _official_source_url(catalog, asserting_document),
                        "artifact_id": candidate["artifact_id"],
                        "artifact_locator": candidate["artifact_locator"],
                        "target_references_raw": candidate["target_references_raw"],
                    }
                )
            candidate_actions.sort(key=lambda item: item["candidate_action_id"])
            document_later_actions = []
            creator_candidate_id = creating_action_by_version.get(version_id, {}).get(
                "source_action_candidate_id"
            )
            for candidate in document_candidates_by_target[document["document_id"]]:
                asserting_document = candidate_asserting_documents[
                    candidate["asserting_document_id"]
                ]
                candidate_id = candidate["source_action_candidate_id"]
                if (
                    candidate_id == creator_candidate_id
                    or asserting_document.get("effective_from") is None
                    or asserting_document["effective_from"]
                    <= all_interval_by_version[version_id]["valid_from"]
                ):
                    continue
                document_later_actions.append(
                    {
                        "candidate_action_id": candidate_id,
                        "action_type": candidate["action_type"],
                        "resolution_status": candidate["resolution_status"],
                        "maps_current_provision": provision["provision_id"]
                        in candidate["candidate_provision_ids"],
                        "asserting_document_id": candidate["asserting_document_id"],
                        "asserting_document_number": asserting_document["number_normalized"],
                        "asserting_document_effective_from": asserting_document["effective_from"],
                        "official_source_url": _official_source_url(catalog, asserting_document),
                        "artifact_id": candidate["artifact_id"],
                        "artifact_locator": candidate["artifact_locator"],
                        "target_references_raw": candidate["target_references_raw"],
                        "parsed_references": candidate["parsed_references"],
                    }
                )
            document_later_actions.sort(
                key=lambda item: (
                    item["asserting_document_effective_from"],
                    item["candidate_action_id"],
                )
            )
            unresolved_review = unresolved_temporal_reviews.get(version_id)
            if (
                unresolved_review is not None
                and unresolved_review["review_reason"] != (temporal_review_reason[version_id])
            ):
                raise ValueError(f"stale unresolved review reason: {version_id}")
            queue_row = {
                "version_id": version_id,
                "provision_id": provision["provision_id"],
                "domain_origin": domain_origin,
                "domain_action_ids": action_refs,
                "review_reason": temporal_review_reason[version_id],
                "review_status": (
                    "REVIEWED_UNRESOLVED" if unresolved_review is not None else "UNREVIEWED"
                ),
                "unresolved_review": unresolved_review,
                "candidate_action_ids": candidate_action_ids,
                "candidate_resolution_statuses": review_context["candidate_resolution_statuses"],
                "candidate_actions": candidate_actions,
                "document_later_actions": document_later_actions,
                "target_document_id": document["document_id"],
                "target_document_number": document["number_normalized"],
                "target_document_title": document["title"],
                "target_document_issue_date": document["issue_date"],
                "target_document_effectivity_status": document["effectivity_status_raw"],
                "official_source_url": _official_source_url(catalog, document),
                "provision_path": provision["path_raw"],
                "source_node_candidate_id": source_node["node_candidate_id"],
                "source_artifact_id": source_node["artifact_id"],
                "source_artifact_locator": source_node["source_locator"],
                "source_content_sha256": source_node["source_content_sha256"],
                "version_content_hash": all_version_by_id[version_id]["content_hash"],
                "valid_from": all_interval_by_version[version_id]["valid_from"],
                "valid_to": None,
                "start_bound_state": "KNOWN",
                "end_bound_state": "UNKNOWN",
                "normative_temporal_query_eligible": False,
            }
            temporal_queue.append(queue_row)
            if domain_origin == "DOMAIN_BOUNDARY":
                boundary_temporal_queue.append(queue_row)

    _require_exact(
        set(unresolved_temporal_reviews),
        {
            row["version_id"]
            for row in temporal_queue
            if row["review_status"] == "REVIEWED_UNRESOLVED"
        },
        "unresolved temporal end-bound reviews",
    )

    output_rows = {
        "boundary_transition_domain_decisions.jsonl": transition_rows,
        "boundary_domain_documents.jsonl": document_rows,
        "boundary_provision_domain_decisions.jsonl": provision_rows,
        "boundary_normative_legislative_actions.jsonl": action_rows,
        "boundary_normative_provision_versions.jsonl": version_rows,
        "boundary_normative_effectivity_intervals.jsonl": interval_rows,
        "boundary_temporal_review_queue.jsonl": boundary_temporal_queue,
        "domain_temporal_provision_versions.jsonl": domain_version_rows,
        "domain_temporal_effectivity_intervals.jsonl": domain_interval_rows,
        "domain_temporal_review_queue.jsonl": temporal_queue,
    }
    if resolution is not None:
        representatives = [
            row for row in domain_interval_rows if isinstance(row.get("version_id"), str)
        ]
        try:
            apply_owned_resolutions(
                representatives,
                resolution,
                "domain_boundary",
                case_fields={
                    "DOMAIN_SCOPE_END_BOUND": ("version_id",),
                    "BOUNDARY_END_BOUND": ("version_id",),
                },
                positive_predicates={
                    "DOMAIN_SCOPE_END_BOUND": lambda row: (
                        row.get("end_bound_state") in {"KNOWN", "OPEN_ENDED_VERIFIED"}
                    ),
                    "BOUNDARY_END_BOUND": lambda row: (
                        row.get("end_bound_state") in {"KNOWN", "OPEN_ENDED_VERIFIED"}
                    ),
                },
                case_types={"DOMAIN_SCOPE_END_BOUND", "BOUNDARY_END_BOUND"},
            )
        except ReviewResolutionError as error:
            raise ValueError(str(error)) from error
        marker_by_version = {
            row["version_id"]: {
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
            for row in representatives
            if isinstance(row.get("review_case_id"), str)
        }
        fail_closed_versions = {
            version_id
            for version_id, marker in marker_by_version.items()
            if marker["final_decision"] != "VERIFIED_END_BOUND"
        }
        for rows in output_rows.values():
            for row in rows:
                version_id = row.get("version_id")
                marker = marker_by_version.get(version_id)
                if marker is None:
                    continue
                row.update(marker)
                if version_id in fail_closed_versions:
                    row["normative_temporal_query_eligible"] = False
    _atomic_outputs(output_dir, output_rows)
    counts = Counter(
        f"boundary_temporal:{row['boundary_temporal_status']}" for row in interval_rows
    )
    counts.update(
        f"boundary_temporal_review:{row['review_reason']}" for row in boundary_temporal_queue
    )
    counts.update(
        f"boundary_temporal_review_status:{row['review_status']}" for row in boundary_temporal_queue
    )
    counts.update(
        f"domain_temporal:{row['domain_temporal_status']}" for row in domain_interval_rows
    )
    counts.update(f"domain_temporal_review:{row['review_reason']}" for row in temporal_queue)
    counts.update(f"domain_temporal_review_status:{row['review_status']}" for row in temporal_queue)
    counts.update(
        {
            "boundary_transition_domain_decisions": len(transition_rows),
            "boundary_domain_documents": len(document_rows),
            "boundary_existing_documents_reused": len(document_ids & baseline_document_ids),
            "boundary_provision_domain_decisions": len(provision_rows),
            "boundary_existing_provisions_reused": len(provision_ids & baseline_provision_ids),
            "boundary_normative_legislative_actions": len(action_rows),
            "boundary_normative_provision_versions": len(version_rows),
            "boundary_normative_effectivity_intervals": len(interval_rows),
            "boundary_temporal_review_queue": len(boundary_temporal_queue),
            "boundary_temporal_review_documents": len(
                {row["target_document_id"] for row in boundary_temporal_queue}
            ),
            "boundary_temporal_reviewed_unknown": sum(
                row["review_status"] == "REVIEWED_UNRESOLVED" for row in boundary_temporal_queue
            ),
            "boundary_temporal_unreviewed": sum(
                row["review_status"] == "UNREVIEWED" for row in boundary_temporal_queue
            ),
            "boundary_temporal_official_document_expiry": len(
                official_expiry_version_ids & version_ids
            ),
            "boundary_temporal_reviewed_source_replacement": len(
                reviewed_end_bound_version_ids & version_ids
            ),
            "boundary_temporal_open_ended_verified": len(open_ended_version_ids & version_ids),
            "domain_temporal_provision_versions": len(domain_version_rows),
            "domain_temporal_effectivity_intervals": len(domain_interval_rows),
            "domain_temporal_review_queue": len(temporal_queue),
            "domain_temporal_review_documents": len(
                {row["target_document_id"] for row in temporal_queue}
            ),
            "domain_temporal_reviewed_unknown": sum(
                row["review_status"] == "REVIEWED_UNRESOLVED" for row in temporal_queue
            ),
            "domain_temporal_unreviewed": sum(
                row["review_status"] == "UNREVIEWED" for row in temporal_queue
            ),
            "domain_temporal_query_eligible": sum(
                row["normative_temporal_query_eligible"] is True for row in domain_interval_rows
            ),
            "domain_temporal_official_document_expiry": len(official_expiry_version_ids),
            "domain_temporal_reviewed_source_replacement": len(reviewed_end_bound_version_ids),
            "domain_temporal_open_ended_verified": len(open_ended_version_ids),
        }
    )
    run = {
        "schema_version": 1,
        "domain_boundary_promotion_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "inputs": dict(sorted(inputs.items())),
        "status": "SUCCEEDED",
        "normative_overlay_status": (
            "PARTIAL_TEMPORAL_CLOSURE" if temporal_queue else "TEMPORAL_CLOSURE_VERIFIED"
        ),
        "counts": dict(sorted(counts.items())),
        "started_at": started_at,
        "ended_at": _utc_now(),
        "output_sha256": {name: _sha256(output_dir / name) for name in _OUTPUTS},
    }
    if action_coverage_path is not None:
        run["action_coverage_path"] = Path(action_coverage_path).resolve().as_posix()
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
    parser.add_argument("reconstruction_dir")
    parser.add_argument("promotion_dir")
    parser.add_argument("domain_scope_dir")
    parser.add_argument("domain_relations_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--vbpl-dir")
    parser.add_argument("--structure-dir")
    parser.add_argument("--temporal-decisions")
    parser.add_argument("--provision-targets-dir")
    parser.add_argument("--review-resolution")
    parser.add_argument("--transitions-dir")
    parser.add_argument("--source-manifest")
    parser.add_argument("--action-coverage")
    args = parser.parse_args(argv)
    try:
        result = materialize_domain_boundary(
            args.catalog,
            args.identity_dir,
            args.reconstruction_dir,
            args.promotion_dir,
            args.domain_scope_dir,
            args.domain_relations_dir,
            args.output_dir,
            args.vbpl_dir,
            args.structure_dir,
            args.temporal_decisions,
            args.provision_targets_dir,
            review_resolution_path=args.review_resolution,
            transitions_dir=args.transitions_dir,
            source_manifest_path=args.source_manifest,
            action_coverage_path=args.action_coverage,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
