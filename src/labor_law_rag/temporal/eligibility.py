"""Áp dụng quyết định applicability đã review trước khi xếp hạng C1.

Module này không diễn giải luật hoặc tự tính hiệu lực của quy tắc chuyển tiếp;
producer phải bind quyết định đã review vào issue, facts, version và nguồn chứng minh.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, timedelta
from typing import NoReturn

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_STATUSES = {"TRUE", "FALSE", "UNKNOWN"}
_BASES = {"ORDINARY", "TRANSITION", "HISTORY"}
_BOUNDED_INTERVAL_STATUSES = {
    "VERIFIED_BOUNDED",
    "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
    "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT",
}
_REVIEWABLE_UNKNOWN_END_STATUSES = {
    "PARTIAL_START_VERIFIED_END_UNKNOWN",
    "VERIFIED_START_END_UNKNOWN",
}
_VERIFIED_VERSION_STATUSES = {"VERIFIED", "VERIFIED_LEGISLATIVE_TRANSITION"}
_SOURCE_CONTENT_VERIFICATION_FIELDS = {
    "status",
    "artifact_id",
    "artifact_sha256",
    "source_content_sha256",
    "version_content_sha256",
    "source_locator",
    "source_element_indexes",
    "verification_basis",
}
_ENVELOPE_FIELDS = {
    "schema_version",
    "namespace",
    "snapshot_cutoff",
    "query_plan_sha256",
    "logical_units_sha256",
    "decisions",
}
_DECISION_FIELDS = {
    "issue_id",
    "source_entity_id",
    "status",
    "basis",
    "time_basis",
    "case_fact_ids",
    "rule_version_ids",
    "source_spans",
    "reason_code",
}
_REVIEWED_COVERAGE_FIELDS = {
    "policy_id",
    "reviewer",
    "decided_at",
    "start",
    "end",
    "transition_review",
    "effectivity_review",
}
_SOURCE_SPAN_FIELDS = {
    "source_entity_id",
    "artifact_id",
    "artifact_sha256",
    "source_locator",
    "source_content_hash",
    "source_span",
}


class QueryEligibilityError(ValueError):
    """Lỗi schema hoặc binding giữa QueryPlan, unit và quyết định applicability."""


def _fail(message: str) -> NoReturn:
    raise QueryEligibilityError(message)


def _json_value(value: object, field: str = "QueryPlan") -> None:
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            _fail(f"{field} must use string JSON keys")
        for key, item in value.items():
            _json_value(item, f"{field}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _json_value(item, f"{field}[{index}]")
    elif (
        value is None
        or isinstance(value, (str, bool, int))
        or isinstance(value, float)
        and math.isfinite(value)
    ):
        return
    else:
        _fail(f"{field} is not a finite JSON value")


def query_plan_sha256(plan: dict) -> str:
    """Băm QueryPlan bằng JSON chuẩn hóa để bind nguyên vẹn quyết định."""
    if not isinstance(plan, dict):
        _fail("QueryPlan must be an object")
    _json_value(plan)
    encoded = json.dumps(
        plan,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(f"{field} must be a non-empty string")
    return value


def _iso_date(value: object, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        _fail(f"{field} must be an ISO date (YYYY-MM-DD)")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise QueryEligibilityError(f"{field} is not a valid date") from error
    if parsed.isoformat() != value:
        _fail(f"{field} must be an ISO date (YYYY-MM-DD)")
    return value


def _strings(value: object, field: str) -> list[str]:
    if not isinstance(value, list):
        _fail(f"{field} must be a list")
    result = []
    seen = set()
    for item in value:
        item = _string(item, field)
        if item in seen:
            _fail(f"{field} contains duplicate value: {item}")
        seen.add(item)
        result.append(item)
    return result


def _plan_issues(plan: dict) -> tuple[list[dict], set[str]]:
    issues = plan.get("issues")
    facts = plan.get("case_facts", [])
    if not isinstance(issues, list) or not issues:
        _fail("QueryPlan.issues must be a non-empty list")
    if not isinstance(facts, list):
        _fail("QueryPlan.case_facts must be a list")
    fact_ids = set()
    for fact in facts:
        if not isinstance(fact, dict):
            _fail("QueryPlan.case_facts must contain objects")
        fact_id = _string(fact.get("case_fact_id"), "case_fact_id")
        if fact_id in fact_ids:
            _fail(f"QueryPlan contains duplicate case_fact_id: {fact_id}")
        fact_ids.add(fact_id)

    issue_ids = set()
    for issue in issues:
        if not isinstance(issue, dict):
            _fail("QueryPlan.issues must contain objects")
        issue_id = _string(issue.get("issue_id"), "issue_id")
        if issue_id in issue_ids:
            _fail(f"QueryPlan contains duplicate issue_id: {issue_id}")
        issue_ids.add(issue_id)
        _string(issue.get("time_basis"), f"{issue_id}.time_basis")
        issue_facts = _strings(issue.get("case_fact_ids", []), f"{issue_id}.case_fact_ids")
        if not set(issue_facts) <= fact_ids:
            _fail(f"{issue_id} references a case_fact absent from QueryPlan")
        basis_facts = _strings(
            issue.get("time_basis_fact_ids", []), f"{issue_id}.time_basis_fact_ids"
        )
        if not set(basis_facts) <= set(issue_facts):
            _fail(f"{issue_id} has a time_basis_fact_id outside the issue scope")
        if issue.get("legal_as_of") is not None:
            _iso_date(issue["legal_as_of"], f"{issue_id}.legal_as_of")
        interval = issue.get("legal_interval")
        if interval is not None:
            if issue.get("legal_as_of") is not None:
                _fail(f"{issue_id} has both legal_as_of and legal_interval")
            if not isinstance(interval, dict):
                _fail(f"{issue_id}.legal_interval must be an object or null")
            start = _iso_date(interval.get("start"), f"{issue_id}.legal_interval.start")
            end = _iso_date(interval.get("end"), f"{issue_id}.legal_interval.end")
            if start > end:
                _fail(f"{issue_id}.legal_interval starts after it ends")
    return issues, fact_ids


def _units_by_entity(units: list[dict], snapshot_cutoff: str) -> tuple[dict[str, dict], list[int]]:
    if not isinstance(units, list):
        _fail("units must be a list")
    by_entity = {}
    unit_ids = set()
    for row_id, unit in enumerate(units):
        if not isinstance(unit, dict):
            _fail("units must contain objects")
        unit_id = _string(unit.get("unit_id"), "unit_id")
        entity_id = _string(unit.get("source_entity_id"), "source_entity_id")
        if unit_id in unit_ids or entity_id in by_entity:
            _fail(f"units contain duplicate unit_id or source_entity_id: {entity_id}")
        unit_ids.add(unit_id)
        if unit.get("snapshot_cutoff") != snapshot_cutoff:
            _fail(f"unit {unit_id} does not match snapshot_cutoff")
        by_entity[entity_id] = unit
    return by_entity, list(range(len(units)))


def _verified_provenance(unit: dict) -> bool:
    provenance = unit.get("provenance")
    return bool(
        isinstance(provenance, dict)
        and isinstance(provenance.get("artifact_id"), str)
        and provenance["artifact_id"].strip()
        and isinstance(provenance.get("artifact_sha256"), str)
        and _SHA256.fullmatch(provenance["artifact_sha256"])
        and isinstance(provenance.get("source_locator"), str)
        and provenance["source_locator"].strip()
        and isinstance(provenance.get("source_content_hash"), str)
        and _SHA256.fullmatch(provenance["source_content_hash"])
    )


def _verified_version_content(unit: dict) -> bool:
    """Cho phép candidate chỉ khi proof cấu trúc khớp chính xác nội dung version."""
    status = unit.get("verification_status")
    if not isinstance(status, str):
        return False
    if status in _VERIFIED_VERSION_STATUSES:
        return True
    if status != "CANDIDATE_TRANSITION_UNRESOLVED":
        return False

    proof = unit.get("source_content_verification")
    provenance = unit.get("provenance")
    text = unit.get("text_raw")
    if (
        not isinstance(proof, dict)
        or set(proof) != _SOURCE_CONTENT_VERIFICATION_FIELDS
        or not isinstance(provenance, dict)
        or not isinstance(text, str)
        or not text.strip()
        or proof.get("status") != "SOURCE_CONTENT_VERIFIED"
        or proof.get("verification_basis") != "VALIDATED_STRUCTURE_STAGE_BINDING"
        or not _verified_provenance(unit)
    ):
        return False

    if any(
        proof.get(proof_field) != provenance.get(provenance_field)
        for proof_field, provenance_field in (
            ("artifact_id", "artifact_id"),
            ("artifact_sha256", "artifact_sha256"),
            ("source_content_sha256", "source_content_hash"),
            ("source_locator", "source_locator"),
        )
    ):
        return False

    indexes = proof.get("source_element_indexes")
    content_hash = proof.get("version_content_sha256")
    return bool(
        isinstance(indexes, list)
        and indexes
        and all(type(index) is int and index >= 0 for index in indexes)
        and isinstance(content_hash, str)
        and _SHA256.fullmatch(content_hash)
        and content_hash == hashlib.sha256(text.encode("utf-8")).hexdigest()
    )


def _proofs(
    value: object,
    units_by_entity: dict[str, dict],
) -> list[dict]:
    if not isinstance(value, list):
        _fail("source_spans must be a list")
    result = []
    for proof in value:
        if not isinstance(proof, dict) or set(proof) - _SOURCE_SPAN_FIELDS:
            _fail("source_spans has an invalid schema")
        required = _SOURCE_SPAN_FIELDS - {"source_span"}
        if not required <= set(proof):
            _fail("source_spans is missing a provenance binding")
        entity_id = _string(proof["source_entity_id"], "source_spans.source_entity_id")
        unit = units_by_entity.get(entity_id)
        if unit is None:
            _fail(f"source_spans references an unknown source_entity_id: {entity_id}")
        if not _verified_provenance(unit):
            _fail(f"unit {entity_id} lacks checksummed provenance for source_span validation")
        provenance = unit["provenance"]
        expected = {
            "artifact_id": provenance["artifact_id"],
            "artifact_sha256": provenance["artifact_sha256"],
            "source_locator": provenance["source_locator"],
            "source_content_hash": provenance["source_content_hash"],
        }
        actual = {key: proof.get(key) for key in expected}
        if actual != expected:
            _fail(f"source_span for {entity_id} does not match unit provenance")
        if "source_span" in proof:
            span = proof["source_span"]
            source_span = provenance.get("source_span")
            if (
                not isinstance(span, dict)
                or set(span) != {"start", "end", "text"}
                or type(span.get("start")) is not int
                or type(span.get("end")) is not int
                or span["start"] < 0
                or span["end"] <= span["start"]
                or not isinstance(span.get("text"), str)
                or not span["text"]
                or not isinstance(source_span, dict)
                or any(source_span.get(key) != span[key] for key in ("start", "end", "text"))
            ):
                _fail(f"source_span for {entity_id} does not match the stored source span")
        result.append(proof)
    return result


def _reviewed_window_candidate(unit: dict) -> bool:
    """Kiểm tra capability hẹp cho version có ngày bắt đầu đã biết, ngày kết thúc chưa rõ."""
    temporal = unit.get("temporal")
    interval = temporal.get("legal_interval") if isinstance(temporal, dict) else None
    if not isinstance(interval, dict) or not isinstance(temporal, dict):
        return False
    try:
        _iso_date(interval.get("valid_from"), "valid_from")
    except QueryEligibilityError:
        return False
    return bool(
        temporal.get("reviewed_window_candidate") is True
        and temporal.get("source_role") == "NORMATIVE_DOCUMENT"
        and temporal.get("upstream_temporal_disabled") is False
        and interval.get("start_bound_state") == "KNOWN"
        and interval.get("end_bound_state") == "UNKNOWN"
        and interval.get("valid_to") is None
        and interval.get("verification_status") in _REVIEWABLE_UNKNOWN_END_STATUSES
    )


def _reviewed_window_applies(unit: dict, issue: dict, coverage: dict) -> bool:
    """Chỉ dùng claim effectivity hữu hạn cho đúng version, role và khoảng truy vấn."""
    if not _reviewed_window_candidate(unit) or not isinstance(coverage, dict):
        return False
    if (
        coverage.get("transition_review") != "COMPLETE"
        or coverage.get("effectivity_review") != "VERIFIED_QUERY_WINDOW"
    ):
        return False
    try:
        start = _iso_date(coverage.get("start"), "reviewed_coverage.start")
        end = _iso_date(coverage.get("end"), "reviewed_coverage.end")
        valid_from = _iso_date(unit["temporal"]["legal_interval"].get("valid_from"), "valid_from")
    except (KeyError, QueryEligibilityError):
        return False
    if start > end or start < valid_from:
        return False
    if issue.get("legal_interval") is not None:
        query_start = issue["legal_interval"]["start"]
        query_end = issue["legal_interval"]["end"]
        return start <= query_start <= query_end <= end and valid_from <= query_end
    legal_as_of = issue.get("legal_as_of")
    return (
        isinstance(legal_as_of, str) and start <= legal_as_of <= end and valid_from <= legal_as_of
    )


def _validate_reviewed_coverage(value: object, field: str, snapshot_cutoff: str) -> dict:
    if not isinstance(value, dict) or set(value) != _REVIEWED_COVERAGE_FIELDS:
        _fail(f"{field} has an invalid schema")
    _string(value.get("policy_id"), f"{field}.policy_id")
    _string(value.get("reviewer"), f"{field}.reviewer")
    decided_at = _string(value.get("decided_at"), f"{field}.decided_at")
    if not re.search(r"(?:Z|[+-]\d{2}:\d{2})$", decided_at):
        _fail(f"{field}.decided_at must include an ISO timezone")
    try:
        parsed = datetime.fromisoformat(
            decided_at[:-1] + "+00:00" if decided_at.endswith("Z") else decided_at
        )
    except ValueError as error:
        raise QueryEligibilityError(f"{field}.decided_at is not a valid ISO timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        _fail(f"{field}.decided_at must include an ISO timezone")
    start = _iso_date(value.get("start"), f"{field}.start")
    end = _iso_date(value.get("end"), f"{field}.end")
    if (
        start > end
        or end > snapshot_cutoff
        or value.get("transition_review") != "COMPLETE"
        or value.get("effectivity_review") != "VERIFIED_QUERY_WINDOW"
    ):
        _fail(f"{field} does not certify a finite reviewed effectivity window")
    return value | {"start": start, "end": end}


def _decisions(
    envelope: dict | None,
    plan_hash: str,
    units_hash: str,
    snapshot_cutoff: str,
    issues: list[dict],
    units_by_entity: dict[str, dict],
) -> dict[tuple[str, str], dict]:
    if envelope is None:
        return {}
    if not isinstance(envelope, dict) or set(envelope) != _ENVELOPE_FIELDS:
        _fail("applicability_decisions has an invalid envelope schema")
    if (
        type(envelope.get("schema_version")) is not int
        or envelope["schema_version"] != 1
        or envelope.get("namespace") != "expand"
        or envelope.get("snapshot_cutoff") != snapshot_cutoff
        or envelope.get("query_plan_sha256") != plan_hash
        or envelope.get("logical_units_sha256") != units_hash
    ):
        _fail("applicability_decisions do not match namespace, snapshot, or input hashes")
    rows = envelope.get("decisions")
    if not isinstance(rows, list):
        _fail("applicability_decisions.decisions must be a list")
    issue_ids = {issue["issue_id"] for issue in issues}
    issues_by_id = {issue["issue_id"]: issue for issue in issues}
    index = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or not _DECISION_FIELDS <= set(row)
            or set(row) - _DECISION_FIELDS not in (set(), {"reviewed_coverage"})
        ):
            _fail("applicability decision row has an invalid schema")
        issue_id = _string(row.get("issue_id"), "decision.issue_id")
        entity_id = _string(row.get("source_entity_id"), "decision.source_entity_id")
        if issue_id not in issue_ids or entity_id not in units_by_entity:
            _fail("applicability decision references an unknown issue or unit")
        if (
            not isinstance(row.get("status"), str)
            or row["status"] not in _STATUSES
            or not isinstance(row.get("basis"), str)
            or row["basis"] not in _BASES
        ):
            _fail("applicability decision has an unsupported status or basis")
        issue = issues_by_id[issue_id]
        time_basis = _string(row.get("time_basis"), "decision.time_basis")
        if time_basis != issue["time_basis"]:
            _fail(f"applicability decision {issue_id}/{entity_id} has a mismatched time_basis")
        facts = _strings(row.get("case_fact_ids"), "decision.case_fact_ids")
        if not set(facts) <= set(issue.get("case_fact_ids", [])):
            _fail(
                f"applicability decision {issue_id}/{entity_id} has a case_fact outside the issue"
            )
        if not set(issue.get("time_basis_fact_ids", [])) <= set(facts):
            _fail(f"applicability decision {issue_id}/{entity_id} omits a time-basis fact")
        rules = _strings(row.get("rule_version_ids"), "decision.rule_version_ids")
        if any(rule_id not in units_by_entity for rule_id in rules):
            _fail(
                f"applicability decision {issue_id}/{entity_id} references an unknown rule version"
            )
        if row["basis"] != "TRANSITION" and rules:
            _fail(
                f"applicability decision {issue_id}/{entity_id} has rule_version_ids for the wrong basis"
            )
        reason_code = _string(row.get("reason_code"), "decision.reason_code")
        proofs = _proofs(row.get("source_spans"), units_by_entity)
        reviewed_coverage = None
        if "reviewed_coverage" in row:
            if row["status"] != "TRUE" or row["basis"] not in {"ORDINARY", "HISTORY"}:
                _fail("reviewed_coverage only supports TRUE ordinary or history decisions")
            reviewed_coverage = _validate_reviewed_coverage(
                row["reviewed_coverage"], "decision.reviewed_coverage", snapshot_cutoff
            )
            if not any(proof["source_entity_id"] == entity_id for proof in proofs):
                _fail("reviewed_coverage lacks a source proof for its exact target version")
        key = (issue_id, entity_id)
        if key in index:
            _fail(f"duplicate applicability decision: {issue_id}/{entity_id}")
        index[key] = row | {
            "case_fact_ids": facts,
            "rule_version_ids": rules,
            "source_spans": proofs,
            "reason_code": reason_code,
        }
        if reviewed_coverage is not None:
            index[key]["reviewed_coverage"] = reviewed_coverage
    return index


def _effectivity(unit: dict, snapshot_cutoff: str) -> tuple[str | None, str | None]:
    temporal = unit.get("temporal")
    if not isinstance(temporal, dict):
        return None, "UNKNOWN_EFFECTIVITY_BOUND"
    interval = temporal.get("legal_interval")
    if not isinstance(interval, dict):
        return None, "UNKNOWN_EFFECTIVITY_BOUND"
    start_state = interval.get("start_bound_state")
    end_state = interval.get("end_bound_state")
    interval_status = interval.get("verification_status")
    if start_state != "KNOWN" or not isinstance(interval.get("valid_from"), str):
        return None, "UNKNOWN_EFFECTIVITY_BOUND"
    try:
        start = _iso_date(interval["valid_from"], "valid_from")
    except QueryEligibilityError:
        return None, "UNKNOWN_EFFECTIVITY_BOUND"
    if end_state == "KNOWN" and isinstance(interval.get("valid_to"), str):
        try:
            end = _iso_date(interval["valid_to"], "valid_to")
        except QueryEligibilityError:
            return None, "UNKNOWN_EFFECTIVITY_BOUND"
        if (
            start >= end
            or not isinstance(interval_status, str)
            or interval_status not in _BOUNDED_INTERVAL_STATUSES
            or temporal.get("normative_temporal_query_eligible") is False
        ):
            return None, "UNKNOWN_EFFECTIVITY_BOUND"
        return start, end
    if (
        end_state == "OPEN_ENDED_VERIFIED"
        and interval.get("valid_to") is None
        and interval_status == "OPEN_ENDED_VERIFIED"
        and temporal.get("closure_verified_through") == snapshot_cutoff
        and isinstance(temporal.get("closure_basis"), str)
        and temporal["closure_basis"].strip()
        and isinstance(temporal.get("closure_certificate_id"), str)
        and temporal["closure_certificate_id"].strip()
        and temporal.get("normative_temporal_query_eligible") is not False
    ):
        return start, None
    return None, "UNKNOWN_EFFECTIVITY_BOUND"


def temporal_validity(unit: dict, issue: dict, *, snapshot_cutoff: str) -> dict:
    """Quan sát hiệu lực toàn cửa sổ; không suy điều kiện vụ việc hoặc đổi mask retrieval."""

    def result(status, reason):
        return {"status": status, "reason_code": reason}

    if (
        unit.get("unit_type") != "PROVISION_VERSION"
        or unit.get("source_entity_type") != "PROVISION_VERSION"
    ):
        return result("UNKNOWN", "UNSUPPORTED_ENTITY_TYPE")
    if not _verified_version_content(unit) or not _verified_provenance(unit):
        return result("UNKNOWN", "UNVERIFIED_VERSION")
    temporal = unit.get("temporal")
    if not isinstance(temporal, dict):
        return result("UNKNOWN", "UNKNOWN_EFFECTIVITY_BOUND")
    if (
        unit.get("normative_retrieval_eligible") is False
        or temporal.get("upstream_temporal_disabled") is True
        or temporal.get("blocking_transition_candidate_ids")
        or _document_interval_blocked(unit)
    ):
        return result("UNKNOWN", "UNRESOLVED_TEMPORAL_SOURCE_COVERAGE")
    cutoff = _iso_date(snapshot_cutoff, "snapshot_cutoff")
    interval = issue.get("legal_interval")
    if issue.get("time_basis") == "UNRESOLVED":
        return result("UNKNOWN", "MISSING_LEGAL_TIME")
    if isinstance(interval, dict) and issue.get("legal_as_of") is None:
        start = _iso_date(interval.get("start"), "legal_interval.start")
        end = _iso_date(interval.get("end"), "legal_interval.end")
        if start > end:
            _fail("legal_interval starts after it ends")
    elif issue.get("legal_as_of") is not None and interval is None:
        start = end = _iso_date(issue["legal_as_of"], "legal_as_of")
    else:
        return result("UNKNOWN", "MISSING_OR_AMBIGUOUS_LEGAL_TIME")
    if end > cutoff:
        return result("UNKNOWN", "SNAPSHOT_CUTOFF_IN_FUTURE")
    valid_from, valid_to = _effectivity(unit, cutoff)
    if valid_from is None:
        return result("UNKNOWN", valid_to or "UNKNOWN_EFFECTIVITY_BOUND")
    if end < valid_from or (valid_to is not None and start >= valid_to):
        return result("FALSE", "OUTSIDE_EFFECTIVITY")
    if start >= valid_from and (valid_to is None or end < valid_to):
        return result("TRUE", "WITHIN_VERIFIED_EFFECTIVITY")
    return result("UNKNOWN", "MIXED_EFFECTIVITY_WITHIN_QUERY_INTERVAL")


def resolve_alias_by_legal_time(
    units_by_document: dict[str, list[dict]],
    candidates: list[str],
    issue: dict,
    *,
    snapshot_cutoff: str,
) -> str | None:
    """Chọn văn bản duy nhất có provision `TRUE` tại thời điểm của issue, nếu không thì `None`.

    Mọi ứng viên phải có unit trong corpus: ứng viên không có dữ liệu không được coi là hết hiệu lực.
    Ứng viên còn lại chỉ có `FALSE`/`UNKNOWN` nên không thể vào normative retrieval ở thời điểm này.
    """
    in_force = []
    for number in candidates:
        units = units_by_document.get(number)
        if not units:
            return None
        if any(
            temporal_validity(unit, issue, snapshot_cutoff=snapshot_cutoff)["status"] == "TRUE"
            for unit in units
        ):
            in_force.append(number)
    return in_force[0] if len(in_force) == 1 else None


def query_applicable_segments(
    unit: dict,
    issue: dict,
    raw_decision: dict | None,
    *,
    snapshot_cutoff: str,
) -> list[dict[str, str]]:
    """Chiếu giao của query HISTORY với interval đã xác minh; không suy ra đầu mút."""
    from .support_evidence import SUPPORT_TYPES, support_segments

    if unit.get("unit_type") in SUPPORT_TYPES:
        if (
            not isinstance(raw_decision, dict)
            or raw_decision.get("status") != "TRUE"
            or raw_decision.get("basis") != "HISTORY"
            or raw_decision.get("issue_id") != issue.get("issue_id")
            or raw_decision.get("source_entity_id") != unit.get("source_entity_id")
            or raw_decision.get("time_basis") != issue.get("time_basis")
        ):
            return []
        return support_segments(unit, issue, snapshot_cutoff)[0]
    if (
        not isinstance(unit, dict)
        or unit.get("source_entity_type") != "PROVISION_VERSION"
        or unit.get("unit_type") != "PROVISION_VERSION"
        or not _verified_version_content(unit)
        or not _verified_provenance(unit)
        or not isinstance(issue, dict)
        or not isinstance(raw_decision, dict)
        or raw_decision.get("status") != "TRUE"
        or raw_decision.get("basis") != "HISTORY"
        or raw_decision.get("issue_id") != issue.get("issue_id")
        or raw_decision.get("source_entity_id") != unit.get("source_entity_id")
        or raw_decision.get("time_basis") != issue.get("time_basis")
        or not isinstance(issue.get("legal_interval"), dict)
    ):
        return []
    cutoff = _iso_date(snapshot_cutoff, "snapshot_cutoff")
    query_start = _iso_date(issue["legal_interval"].get("start"), "legal_interval.start")
    query_end = _iso_date(issue["legal_interval"].get("end"), "legal_interval.end")
    if query_start > query_end or query_end > cutoff:
        return []
    query_end_exclusive = (date.fromisoformat(query_end) + timedelta(days=1)).isoformat()

    coverage = raw_decision.get("reviewed_coverage")
    if isinstance(coverage, dict) and _reviewed_window_applies(unit, issue, coverage):
        effective_start = _iso_date(coverage.get("start"), "reviewed_coverage.start")
        effective_end = (
            date.fromisoformat(_iso_date(coverage.get("end"), "reviewed_coverage.end"))
            + timedelta(days=1)
        ).isoformat()
    else:
        effective_start, effective_end = _effectivity(unit, cutoff)
        if effective_start is None:
            return []
        if effective_end is None:
            effective_end = (date.fromisoformat(cutoff) + timedelta(days=1)).isoformat()

    start = max(query_start, effective_start)
    end = min(query_end_exclusive, effective_end)
    if start >= end:
        return []
    return [{"start_inclusive": start, "end_exclusive": end}]


def _official_status_at(
    unit: dict, legal_as_of: str, snapshot_cutoff: str
) -> tuple[str | None, str]:
    """Đánh giá trạng thái VBPL tại một ngày mà nguồn và snapshot cùng xác nhận."""
    temporal = unit.get("temporal")
    interval = temporal.get("legal_interval") if isinstance(temporal, dict) else None
    assertion = temporal.get("official_status_assertion") if isinstance(temporal, dict) else None
    provenance = unit.get("provenance")
    if (
        not isinstance(temporal, dict)
        or not isinstance(interval, dict)
        or not isinstance(assertion, dict)
        or not isinstance(provenance, dict)
        or temporal.get("ordinary_metadata_blocked") is not False
        or temporal.get("upstream_temporal_disabled") is not False
        or temporal.get("source_role") != "NORMATIVE_DOCUMENT"
        or interval.get("start_bound_state") != "KNOWN"
        or interval.get("end_bound_state") != "UNKNOWN"
        or interval.get("verification_status") not in _REVIEWABLE_UNKNOWN_END_STATUSES
        or interval.get("valid_to") is not None
        or not _verified_version_content(unit)
        or not _verified_provenance(unit)
    ):
        return None, "UNKNOWN_METADATA_TIME"
    try:
        query = date.fromisoformat(_iso_date(legal_as_of, "legal_as_of"))
        cutoff = date.fromisoformat(_iso_date(snapshot_cutoff, "snapshot_cutoff"))
        start = date.fromisoformat(_iso_date(interval.get("valid_from"), "valid_from"))
        updated_text = assertion.get("source_updated_at")
        if not isinstance(updated_text, str) or not updated_text.strip():
            return None, "UNKNOWN_METADATA_TIME"
        try:
            updated = date.fromisoformat(_iso_date(updated_text, "source_updated_at"))
        except QueryEligibilityError:
            updated = datetime.fromisoformat(updated_text).date()
        observed_text = assertion.get("observed_at")
        if not isinstance(observed_text, str) or not re.search(
            r"(?:Z|[+-]\d{2}:\d{2})$", observed_text
        ):
            return None, "UNKNOWN_METADATA_TIME"
        observed = datetime.fromisoformat(
            observed_text[:-1] + "+00:00" if observed_text.endswith("Z") else observed_text
        )
        if observed.tzinfo is None or observed.utcoffset() is None:
            return None, "UNKNOWN_METADATA_TIME"
        observed_date = min(observed.date(), cutoff)
    except (TypeError, ValueError, QueryEligibilityError):
        return None, "UNKNOWN_METADATA_TIME"

    if updated > query or query > observed_date or query > cutoff:
        return None, "UNKNOWN_METADATA_TIME"

    if (
        assertion.get("bound_scope") != "DOCUMENT"
        or assertion.get("artifact_locator") != "$.data.effStatus.name"
        or assertion.get("source_updated_at_locator") != "$.data.updatedDate"
        or assertion.get("source_role") != "NORMATIVE_DOCUMENT"
        or assertion.get("source_role") != temporal.get("source_role")
        or not isinstance(assertion.get("assertion_id"), str)
        or not assertion["assertion_id"].strip()
        or not isinstance(assertion.get("artifact_id"), str)
        or not assertion["artifact_id"].strip()
        or not isinstance(assertion.get("artifact_sha256"), str)
        or not _SHA256.fullmatch(assertion["artifact_sha256"])
    ):
        return None, "UNKNOWN_METADATA_TIME"

    same_artifact_id = assertion["artifact_id"] == provenance.get("artifact_id")
    same_artifact = same_artifact_id and assertion["artifact_sha256"] == provenance.get(
        "artifact_sha256"
    )
    if same_artifact_id and not same_artifact:
        return None, "UNKNOWN_METADATA_TIME"
    document_id = temporal.get("document_id")
    assertion_document_id = assertion.get("document_id")
    if same_artifact:
        if assertion_document_id is not None and assertion_document_id != document_id:
            return None, "UNKNOWN_METADATA_TIME"
    elif (
        not isinstance(document_id, str)
        or not document_id.strip()
        or assertion_document_id != document_id
    ):
        return None, "UNKNOWN_METADATA_TIME"

    if query < start:
        return "FALSE", "OUTSIDE_EFFECTIVITY"

    status = assertion.get("status_raw")
    if status == "Còn hiệu lực":
        return "TRUE", "ELIGIBLE_OFFICIAL_METADATA"
    if status == "Hết hiệu lực toàn bộ":
        return "FALSE", "OFFICIAL_METADATA_NOT_IN_FORCE"
    return None, "UNKNOWN_METADATA_TIME"


def _document_interval_blocked(unit: dict) -> bool:
    temporal = unit.get("temporal")
    interval = temporal.get("legal_interval") if isinstance(temporal, dict) else None
    return bool(
        isinstance(interval, dict)
        and interval.get("bound_scope") == "DOCUMENT"
        and isinstance(temporal, dict)
        and temporal.get("ordinary_metadata_blocked") is True
    )


def _unknown(
    row_id: int,
    unit: dict,
    issue: dict,
    reason: str,
    decision: dict | None = None,
) -> dict:
    return {
        "row_id": row_id,
        "unit_id": unit["unit_id"],
        "source_entity_id": unit["source_entity_id"],
        "issue_id": issue["issue_id"],
        "status": "UNKNOWN",
        "time_basis": issue["time_basis"],
        "case_fact_ids": [] if decision is None else decision["case_fact_ids"],
        "rule_version_ids": [] if decision is None else decision["rule_version_ids"],
        "source_spans": [] if decision is None else decision["source_spans"],
        "reason_code": reason,
    }


def _evaluate(
    row_id: int,
    unit: dict,
    issue: dict,
    decision: dict | None,
    snapshot_cutoff: str,
    units_by_entity: dict[str, dict],
) -> dict:
    from .support_evidence import SUPPORT_TYPES, support_decision

    if unit.get("unit_type") in SUPPORT_TYPES:
        if decision is None:
            return _unknown(row_id, unit, issue, "MISSING_APPLICABILITY_DECISION")
        if decision["status"] != "TRUE":
            return _unknown(row_id, unit, issue, decision["reason_code"], decision)
        expected = support_decision(unit, issue, snapshot_cutoff)
        if (
            decision["basis"] != "HISTORY"
            or decision["source_spans"] != expected["source_spans"]
            or expected["status"] != "TRUE"
        ):
            return _unknown(row_id, unit, issue, expected["reason_code"], decision)
        return {"row_id": row_id, "unit_id": unit["unit_id"], **expected}
    if (
        unit.get("source_entity_type") != "PROVISION_VERSION"
        or unit.get("unit_type") != "PROVISION_VERSION"
    ):
        return _unknown(row_id, unit, issue, "UNSUPPORTED_ENTITY_TYPE", decision)
    if decision is None:
        return _unknown(row_id, unit, issue, "MISSING_APPLICABILITY_DECISION")
    if issue["time_basis"] == "UNRESOLVED":
        return _unknown(row_id, unit, issue, "MISSING_LEGAL_TIME", decision)
    query_start = ""
    query_end = ""
    legal_as_of = issue.get("legal_as_of")
    legal_interval = issue.get("legal_interval")
    if decision["basis"] == "HISTORY":
        if legal_interval is None:
            return _unknown(row_id, unit, issue, "MISSING_LEGAL_TIME", decision)
        query_start, query_end = legal_interval["start"], legal_interval["end"]
        if query_end > snapshot_cutoff:
            return _unknown(row_id, unit, issue, "SNAPSHOT_CUTOFF_IN_FUTURE", decision)
    else:
        if not isinstance(legal_as_of, str):
            return _unknown(row_id, unit, issue, "MISSING_LEGAL_TIME", decision)
        if legal_as_of > snapshot_cutoff:
            return _unknown(row_id, unit, issue, "SNAPSHOT_CUTOFF_IN_FUTURE", decision)

    if decision["status"] in {"FALSE", "UNKNOWN"}:
        return {
            "row_id": row_id,
            "unit_id": unit["unit_id"],
            "source_entity_id": unit["source_entity_id"],
            "issue_id": issue["issue_id"],
            "status": decision["status"],
            "time_basis": issue["time_basis"],
            "case_fact_ids": decision["case_fact_ids"],
            "rule_version_ids": decision["rule_version_ids"],
            "source_spans": decision["source_spans"],
            "reason_code": decision["reason_code"],
        }

    if isinstance(unit.get("temporal"), dict) and unit["temporal"].get(
        "blocking_transition_candidate_ids"
    ):
        return _unknown(row_id, unit, issue, "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED", decision)
    reviewed_window_candidate = _reviewed_window_candidate(unit)
    if (
        isinstance(unit.get("temporal"), dict)
        and unit["temporal"].get("upstream_temporal_disabled") is True
    ):
        return _unknown(row_id, unit, issue, "NORMATIVE_RETRIEVAL_DISABLED", decision)
    metadata_status, metadata_reason = (
        _official_status_at(unit, legal_as_of, snapshot_cutoff)
        if decision["basis"] == "ORDINARY" and legal_as_of is not None
        else (None, "UNKNOWN_METADATA_TIME")
    )
    if metadata_status == "FALSE" and metadata_reason == "OFFICIAL_METADATA_NOT_IN_FORCE":
        return _unknown(row_id, unit, issue, "OFFICIAL_METADATA_CONFLICT", decision)
    if (
        unit.get("normative_retrieval_eligible") is False
        or isinstance(unit.get("temporal"), dict)
        and unit["temporal"].get("normative_temporal_query_eligible") is False
    ) and not reviewed_window_candidate:
        return _unknown(row_id, unit, issue, "NORMATIVE_RETRIEVAL_DISABLED", decision)
    if (
        unit.get("normative_retrieval_eligible") is not True
        and not reviewed_window_candidate
        or not _verified_version_content(unit)
        or not _verified_provenance(unit)
    ):
        return _unknown(row_id, unit, issue, "UNVERIFIED_VERSION", decision)
    if decision["basis"] in {"ORDINARY", "HISTORY"} and _document_interval_blocked(unit):
        return _unknown(row_id, unit, issue, "OFFICIAL_METADATA_BLOCKED", decision)

    proofs_by_entity = {proof["source_entity_id"] for proof in decision["source_spans"]}
    if unit["source_entity_id"] not in proofs_by_entity:
        return _unknown(row_id, unit, issue, "UNVERIFIED_VERSION", decision)
    if decision["basis"] == "TRANSITION":
        rule_ids = decision["rule_version_ids"]
        if not rule_ids or not set(rule_ids) <= proofs_by_entity:
            return _unknown(row_id, unit, issue, "UNVERIFIED_VERSION", decision)
        for rule_id in rule_ids:
            rule = units_by_entity[rule_id]
            if (
                rule.get("source_entity_type") != "PROVISION_VERSION"
                or rule.get("unit_type") != "PROVISION_VERSION"
                or not _verified_version_content(rule)
                or not _verified_provenance(rule)
            ):
                return _unknown(row_id, unit, issue, "UNVERIFIED_VERSION", decision)
            if rule.get("normative_retrieval_eligible") is False or (
                isinstance(rule.get("temporal"), dict)
                and rule["temporal"].get("normative_temporal_query_eligible") is False
            ):
                return _unknown(row_id, unit, issue, "NORMATIVE_RETRIEVAL_DISABLED", decision)

    if decision["basis"] in {"ORDINARY", "HISTORY"} and _reviewed_window_applies(
        unit, issue, decision.get("reviewed_coverage", {})
    ):
        reason = (
            "ELIGIBLE_REVIEWED_WINDOW"
            if decision["basis"] == "ORDINARY"
            else "HISTORY_REVIEWED_WINDOW"
        )
        return {
            "row_id": row_id,
            "unit_id": unit["unit_id"],
            "source_entity_id": unit["source_entity_id"],
            "issue_id": issue["issue_id"],
            "status": "TRUE",
            "time_basis": issue["time_basis"],
            "case_fact_ids": decision["case_fact_ids"],
            "rule_version_ids": decision["rule_version_ids"],
            "source_spans": decision["source_spans"],
            "reason_code": reason,
        }

    valid_from, valid_to_or_reason = _effectivity(unit, snapshot_cutoff)
    if valid_from is None:
        if metadata_status == "FALSE":
            return _unknown(row_id, unit, issue, "DECISION_CONTRADICTS_EFFECTIVITY", decision)
        return _unknown(
            row_id,
            unit,
            issue,
            valid_to_or_reason or "UNKNOWN_EFFECTIVITY_BOUND",
            decision,
        )
    valid_to = valid_to_or_reason
    if decision["basis"] == "HISTORY":
        overlaps = valid_from <= query_end and (valid_to is None or valid_to > query_start)
        if not overlaps:
            return _unknown(row_id, unit, issue, "DECISION_CONTRADICTS_EFFECTIVITY", decision)
        reason = "HISTORY_INTERVAL_OVERLAP"
    elif decision["basis"] == "TRANSITION":
        reason = "ELIGIBLE_TRANSITION"
    elif (
        isinstance(legal_as_of, str)
        and valid_from <= legal_as_of
        and (valid_to is None or legal_as_of < valid_to)
    ):
        reason = "ELIGIBLE_ORDINARY"
    else:
        return _unknown(row_id, unit, issue, "DECISION_CONTRADICTS_EFFECTIVITY", decision)

    return {
        "row_id": row_id,
        "unit_id": unit["unit_id"],
        "source_entity_id": unit["source_entity_id"],
        "issue_id": issue["issue_id"],
        "status": "TRUE",
        "time_basis": issue["time_basis"],
        "case_fact_ids": decision["case_fact_ids"],
        "rule_version_ids": decision["rule_version_ids"],
        "source_spans": decision["source_spans"],
        "reason_code": reason,
    }


def _containment_scopes(units: list[dict]) -> tuple[dict, dict]:
    """Lập chỉ mục đường cấu trúc trong cùng artifact, không nối các version theo tiêu đề."""
    from labor_law_rag.indexing.metadata import _parse_header

    ancestors, details = {}, {}
    for row_id, unit in enumerate(units):
        if unit.get("unit_type") != "PROVISION_VERSION":
            continue
        text, header = unit.get("text_raw"), unit.get("context_header")
        provenance = unit.get("provenance") or {}
        artifact, source_hash = provenance.get("artifact_id"), provenance.get("source_content_hash")
        if (
            not isinstance(text, str)
            or not text.strip()
            or not isinstance(header, str)
            or not isinstance(artifact, str)
            or not artifact
            or not isinstance(source_hash, str)
            or not _SHA256.fullmatch(source_hash)
        ):
            continue
        document, _, structure = _parse_header(header)
        path = tuple(structure["path"])
        if not path:
            continue
        source = (artifact, source_hash, (document or {}).get("number"))
        details[row_id] = (source, path, " ".join(text.split()))
        ancestors.setdefault((*source, path), []).append(row_id)
    return ancestors, details


def _guard_contained_temporal_unknowns(rows: list[dict], units: list[dict], scopes: tuple) -> None:
    """Không cho nguyên văn cha đi vòng qua biên thời gian chưa rõ của phần con cùng nguồn."""
    ancestors, details = scopes
    by_row = {row["row_id"]: row for row in rows}
    blocked = set()
    for row in rows:
        if row["status"] != "UNKNOWN" or row["row_id"] not in details:
            continue
        temporal = units[row["row_id"]].get("temporal") or {}
        interval = temporal.get("legal_interval") or {}
        if not (
            temporal.get("blocking_transition_candidate_ids")
            or interval.get("start_bound_state") in {"UNKNOWN", "CONFLICT"}
            or interval.get("end_bound_state") in {"UNKNOWN", "CONFLICT"}
        ):
            continue
        source, child_path, child_text = details[row["row_id"]]
        for depth in range(1, len(child_path)):
            for parent_id in ancestors.get((*source, child_path[:depth]), []):
                if by_row[parent_id]["status"] == "TRUE" and child_text in details[parent_id][2]:
                    blocked.add(parent_id)
    for parent_id in blocked:
        by_row[parent_id].update(status="UNKNOWN", reason_code="UNRESOLVED_CONTAINED_PROVISION")


def materialize_eligibility(
    query_plan: dict,
    units: list[dict],
    applicability_decisions: dict | None,
    *,
    snapshot_cutoff: str,
    units_sha256: str,
) -> dict:
    """Tạo mask theo issue từ biên nhận applicability đã bind vào input bất biến."""
    plan_hash = query_plan_sha256(query_plan)
    snapshot_cutoff = _iso_date(snapshot_cutoff, "snapshot_cutoff")
    if not isinstance(units_sha256, str) or not _SHA256.fullmatch(units_sha256):
        _fail("units_sha256 must be a lowercase SHA-256 hex digest")
    issues, _ = _plan_issues(query_plan)
    units_by_entity, row_ids = _units_by_entity(units, snapshot_cutoff)
    decisions = _decisions(
        applicability_decisions,
        plan_hash,
        units_sha256,
        snapshot_cutoff,
        issues,
        units_by_entity,
    )

    rows = []
    scopes = _containment_scopes(units)
    issue_ids_by_row_id: dict[str, list[str]] = {}
    for issue in issues:
        issue_rows = []
        for row_id in row_ids:
            unit = units[row_id]
            decision = decisions.get((issue["issue_id"], unit["source_entity_id"]))
            output = _evaluate(row_id, unit, issue, decision, snapshot_cutoff, units_by_entity)
            issue_rows.append(output)
        _guard_contained_temporal_unknowns(issue_rows, units, scopes)
        for output in issue_rows:
            output["temporal_validity"] = (
                {"status": "UNKNOWN", "reason_code": "UNRESOLVED_CONTAINED_PROVISION"}
                if output["reason_code"] == "UNRESOLVED_CONTAINED_PROVISION"
                else temporal_validity(
                    units[output["row_id"]], issue, snapshot_cutoff=snapshot_cutoff
                )
            )
        rows.extend(issue_rows)
        for output in issue_rows:
            if output["status"] == "TRUE":
                issue_ids_by_row_id.setdefault(str(output["row_id"]), []).append(issue["issue_id"])
    eligible_row_ids = sorted(int(row_id) for row_id in issue_ids_by_row_id)
    return {
        "schema_version": 1,
        "snapshot_cutoff": snapshot_cutoff,
        "query_plan_sha256": plan_hash,
        "logical_units_sha256": units_sha256,
        "eligible_row_ids": eligible_row_ids,
        "issue_ids_by_row_id": issue_ids_by_row_id,
        "decisions": rows,
    }
