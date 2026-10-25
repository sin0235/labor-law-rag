"""Gate thời gian theo vai trò cho Action và text chứng minh quan hệ."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta

SUPPORT_TYPES = {"LEGISLATIVE_ACTION": "LEGISLATIVE_ACTION", "RELATION_SUMMARY": "RELATION"}


def support_segments(unit: dict, issue: dict, cutoff: str) -> tuple[list[dict], str | None]:
    """Chỉ giữ nguồn đã xác minh; Action lịch sử là sự kiện, không phải interval áp dụng."""
    from .eligibility import _effectivity, _verified_provenance

    kind = unit.get("unit_type")
    if kind not in SUPPORT_TYPES or unit.get("source_entity_type") != SUPPORT_TYPES[kind]:
        return [], "UNSUPPORTED_ENTITY_TYPE"
    provenance = unit.get("provenance", {})
    span = provenance.get("source_span") if isinstance(provenance, dict) else None
    text, retrieval = unit.get("text_raw"), unit.get("retrieval_text")
    if (
        not _verified_provenance(unit)
        or not isinstance(text, str)
        or not text.strip()
        or not isinstance(retrieval, str)
        or hashlib.sha256(retrieval.encode()).hexdigest() != unit.get("content_hash")
        or not isinstance(span, dict)
        or type(span.get("start")) is not int
        or type(span.get("end")) is not int
        or not 0 <= span["start"] < span["end"]
        or not isinstance(span.get("text"), str)
        or not span["text"]
        or span["text"] not in text
    ):
        return [], "UNVERIFIED_SUPPORT_SOURCE"
    if unit.get("normative_retrieval_eligible") is not True:
        return [], "NORMATIVE_RETRIEVAL_DISABLED"
    if issue.get("time_basis") == "UNRESOLVED":
        return [], "MISSING_LEGAL_TIME"
    interval = issue.get("legal_interval")
    if not isinstance(interval, dict):
        return [], "UNSUPPORTED_SUPPORT_ROLE"
    try:
        start, end, bound = map(date.fromisoformat, (interval["start"], interval["end"], cutoff))
        if start > end or end > bound:
            return [], "SNAPSHOT_CUTOFF_IN_FUTURE"
        temporal = unit.get("temporal") or {}
        if kind == "LEGISLATIVE_ACTION":
            if (
                unit.get("verification_status") != "VERIFIED_LEGISLATIVE_TRANSITION"
                or unit.get("action_type") not in {"AMEND", "ADD", "REPEAL", "REPLACE"}
                or not unit.get("target_entity_type")
                or not unit.get("target_entity_id")
                or temporal.get("effective_date_bound_state") != "KNOWN"
            ):
                return [], "UNVERIFIED_ACTION_BINDING"
            event = date.fromisoformat(temporal["effective_date"])
            if not start <= event <= end:
                return [], "ACTION_OUTSIDE_HISTORY"
            return [
                {
                    "start_inclusive": event.isoformat(),
                    "end_exclusive": (event + timedelta(days=1)).isoformat(),
                }
            ], None
        if unit.get("verification_status") not in {"VERIFIED", "VERIFIED_RELATION"}:
            return [], "UNVERIFIED_RELATION"
        lower, upper = _effectivity(unit, cutoff)
        if lower is None or upper is None:
            return [], "UNKNOWN_EFFECTIVITY_BOUND"
        left, right = (
            max(start, date.fromisoformat(lower)),
            min(end + timedelta(days=1), date.fromisoformat(upper)),
        )
        if left >= right:
            return [], "NO_HISTORICAL_OVERLAP"
        return [{"start_inclusive": left.isoformat(), "end_exclusive": right.isoformat()}], None
    except (KeyError, TypeError, ValueError, OverflowError):
        return [], "UNKNOWN_SUPPORT_TIME"


def support_decision(unit: dict, issue: dict, cutoff: str) -> dict:
    """Tạo receipt HISTORY bind đúng source span, chưa thay thế kiểm graph endpoint."""
    segments, reason = support_segments(unit, issue, cutoff)
    provenance = unit.get("provenance") or {}
    return {
        "issue_id": issue["issue_id"],
        "source_entity_id": unit["source_entity_id"],
        "status": "TRUE" if segments else "UNKNOWN",
        "basis": "HISTORY" if issue.get("legal_interval") is not None else "ORDINARY",
        "time_basis": issue["time_basis"],
        "case_fact_ids": list(issue.get("time_basis_fact_ids", [])),
        "rule_version_ids": [],
        "source_spans": [
            {
                "source_entity_id": unit["source_entity_id"],
                **{
                    key: provenance[key]
                    for key in (
                        "artifact_id",
                        "artifact_sha256",
                        "source_locator",
                        "source_content_hash",
                    )
                },
                "source_span": {
                    key: provenance["source_span"][key] for key in ("start", "end", "text")
                },
            }
        ]
        if segments
        else [],
        "reason_code": reason or "VERIFIED_HISTORY_SUPPORT",
    }
