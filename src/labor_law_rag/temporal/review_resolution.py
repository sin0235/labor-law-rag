"""Hợp đồng chung cho resolution review và trạng thái lifecycle offline."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


class ReviewResolutionError(ValueError):
    """Resolution không đủ tin cậy để truyền vào stage owner."""


@dataclass(frozen=True)
class StatusContract:
    """Mô tả owner và trạng thái kết thúc của một field lifecycle."""

    taxonomy: str
    owner: str
    terminal_values: frozenset[str]


@dataclass(frozen=True)
class ResolutionBundle:
    """Resolution đã khóa checksum và lineage của một snapshot."""

    path: Path
    sha256: str
    rows: tuple[dict, ...]


CASE_OWNERS = {
    "ADJUDICATION_CONFLICT": "adjudication",
    "ADJUDICATION_SOURCE_GAP": "adjudication",
    "BASE_RULE_AUDIT": "adjudication",
    "PROVISION_TARGET": "provision_targets",
    "RECONSTRUCTION_END_BOUND": "reconstruction",
    "TRANSITION_CHAIN": "transitions",
    "TRANSITION_PROMOTION": "promotion",
    "DOMAIN_TRANSITION": "domain_scope",
    "DOMAIN_SCOPE": "domain_scope",
    "DOMAIN_SCOPE_END_BOUND": "domain_boundary",
    "BOUNDARY_END_BOUND": "domain_boundary",
    "DOMAIN_RELATION_SOURCE": "domain_relations",
    "RELATION_TEMPORAL": "relation_intervals",
    "SOURCE_COVERAGE": "source_coverage",
}

TERMINAL_DECISIONS = {
    "ADJUDICATION_CONFLICT": frozenset(
        {"VERIFIED_TARGET", "ACQUIRE_DIRECT_OFFICIAL_EVIDENCE", "REVIEWED_OUT", "NEEDS_SOURCE"}
    ),
    "ADJUDICATION_SOURCE_GAP": frozenset(
        {"VERIFIED_TARGET", "ACQUIRE_DIRECT_OFFICIAL_EVIDENCE", "REVIEWED_OUT", "NEEDS_SOURCE"}
    ),
    "BASE_RULE_AUDIT": frozenset({"VERIFIED", "REJECTED", "NEEDS_SOURCE", "CONFLICT"}),
    "PROVISION_TARGET": frozenset(
        {"EXACT_UNIQUE", "EXACT_ANCHOR_MATCH", "VERIFIED_TARGET", "REVIEWED_OUT", "KEEP_UNKNOWN"}
    ),
    "RECONSTRUCTION_END_BOUND": frozenset(
        {
            "VERIFIED_END_BOUND",
            "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
            "KEEP_UNKNOWN",
            "KEEP_CONFLICT",
        }
    ),
    "TRANSITION_CHAIN": frozenset({"VERIFIED", "REVIEWED_OUT", "KEEP_UNKNOWN"}),
    "TRANSITION_PROMOTION": frozenset({"VERIFIED", "REVIEWED_OUT", "KEEP_UNKNOWN"}),
    "DOMAIN_TRANSITION": frozenset(
        {
            "IN_SCOPE_TARGET_PROVISION_SOURCE",
            "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED",
            "KEEP_UNKNOWN",
        }
    ),
    "DOMAIN_SCOPE": frozenset(
        {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD", "OUT_OF_SCOPE", "KEEP_UNKNOWN"}
    ),
    "DOMAIN_SCOPE_END_BOUND": frozenset(
        {
            "VERIFIED_END_BOUND",
            "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
            "KEEP_CONFLICT",
            "FIX_UPSTREAM_TRANSITION",
        }
    ),
    "BOUNDARY_END_BOUND": frozenset(
        {
            "VERIFIED_END_BOUND",
            "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
            "KEEP_CONFLICT",
            "FIX_UPSTREAM_TRANSITION",
        }
    ),
    "DOMAIN_RELATION_SOURCE": frozenset(
        {"VERIFIED_DIRECT_OFFICIAL_SOURCE", "REVIEWED_OUT", "REVIEWED_NO_DIRECT_SOURCE_FOUND"}
    ),
    "RELATION_TEMPORAL": frozenset(
        {
            "VERIFIED_INTERVAL_OR_ACTION",
            "VERIFIED_DIRECT_OFFICIAL_SOURCE_INTERVAL",
            "REVIEWED_NO_DIRECT_INTERVAL_FOUND",
            "PARSER_OR_BINDING_BUG",
        }
    ),
    "SOURCE_COVERAGE": frozenset(
        {"VERIFIED_DIRECT_OFFICIAL_SOURCE", "OFFICIAL_FALLBACK_ONLY", "KEEP_UNRESOLVED"}
    ),
}

STATUS_CONTRACTS = {
    "verification_status": StatusContract(
        "SCIENTIFIC_FACT", "owning_stage", frozenset({"VERIFIED", "UNKNOWN", "CONFLICT"})
    ),
    "parse_status": StatusContract(
        "SCIENTIFIC_FACT", "parsing", frozenset({"PARSED", "FAILED", "UNKNOWN"})
    ),
    "end_bound_state": StatusContract(
        "SCIENTIFIC_FACT", "reconstruction", frozenset({"KNOWN", "UNKNOWN", "CONFLICT"})
    ),
    "normative_retrieval_eligible": StatusContract(
        "ELIGIBILITY", "temporal", frozenset({"true", "false"})
    ),
    "normative_graph_eligible": StatusContract(
        "ELIGIBILITY", "graph", frozenset({"true", "false"})
    ),
    "normative_temporal_query_eligible": StatusContract(
        "ELIGIBILITY", "temporal", frozenset({"true", "false"})
    ),
    "normative_transition_eligible": StatusContract(
        "ELIGIBILITY", "promotion", frozenset({"true", "false"})
    ),
    "review_status": StatusContract(
        "WORK_QUEUE", "manual_review", frozenset({"UNREVIEWED", "REVIEWED_UNRESOLVED", "APPLIED"})
    ),
    "status": StatusContract(
        "GATE",
        "gate_owner",
        frozenset({"SUCCEEDED", "READY", "BLOCKED", "READY_FOR_MANUAL_REVIEW"}),
    ),
    "normative_snapshot_status": StatusContract(
        "GATE", "normative_closure", frozenset({"READY", "NOT_READY"})
    ),
}

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_FAIL_CLOSED_DECISIONS = frozenset(
    {
        "KEEP_UNKNOWN",
        "KEEP_UNRESOLVED",
        "KEEP_CONFLICT",
        "FIX_UPSTREAM_TRANSITION",
        "PARSER_OR_BINDING_BUG",
        "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED",
        "REVIEWED_NO_DIRECT_SOURCE_FOUND",
        "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
        "REVIEWED_NO_DIRECT_INTERVAL_FOUND",
        "REVIEWED_OUT",
        "NEEDS_SOURCE",
        "REJECTED",
        "CONFLICT",
        "OUT_OF_SCOPE",
    }
)


def is_fail_closed_decision(decision: object) -> bool:
    """Trả về true khi resolution phải giữ record ngoài normative path."""

    return isinstance(decision, str) and (
        decision in _FAIL_CLOSED_DECISIONS
        or decision.startswith(("REVIEWED_OUT_", "REVIEWED_NO_DIRECT_"))
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _utc_timestamp(value: object) -> None:
    if not isinstance(value, str):
        raise ReviewResolutionError("review resolution thiếu decided_at")
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError as error:
        raise ReviewResolutionError("review resolution decided_at không phải ISO 8601") from error
    if timestamp.tzinfo is None or timestamp.utcoffset() != timedelta(0):
        raise ReviewResolutionError("review resolution decided_at phải có múi giờ UTC")


def load_resolution(
    path: str | Path,
    *,
    snapshot_cutoff: str,
    catalog_sha256: str,
    allow_legacy: bool = False,
) -> ResolutionBundle:
    """Đọc resolution đã khóa; không diễn giải `decision_basis`."""

    resolution_path = Path(path)
    if not resolution_path.is_file():
        raise ReviewResolutionError(f"review resolution không tồn tại: {resolution_path}")
    try:
        run = json.loads((resolution_path.parent / "run.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ReviewResolutionError("không đọc được review resolution run") from error
    counts = run.get("counts", {})
    expected_hash = (run.get("output_sha256") or {}).get(resolution_path.name)
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("snapshot_cutoff") != snapshot_cutoff
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_hash, str)
        or not _HEX64.fullmatch(expected_hash)
        or expected_hash != _sha256(resolution_path)
        or (
            not allow_legacy
            and (
                not isinstance(counts, dict)
                or any(
                    counts.get(name) != 0
                    for name in ("pending_cases", "unresolved_disagreements", "expansion_required")
                )
            )
        )
    ):
        raise ReviewResolutionError("review resolution chưa hoàn tất hoặc khác snapshot/catalog")
    rows: list[dict] = []
    seen: set[str] = set()
    for line_number, line in enumerate(resolution_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ReviewResolutionError(
                f"review resolution JSON sai tại dòng {line_number}"
            ) from error
        if not isinstance(row, dict):
            raise ReviewResolutionError(
                f"review resolution row không phải object tại dòng {line_number}"
            )
        case_id = row.get("review_case_id")
        case_type = row.get("case_type")
        decision = row.get("final_decision")
        if (
            not isinstance(case_id, str)
            or not case_id
            or case_id in seen
            or not isinstance(case_type, str)
            or case_type not in CASE_OWNERS
            or decision not in TERMINAL_DECISIONS[case_type]
            or not isinstance(row.get("case_checksum"), str)
            or not _HEX64.fullmatch(row["case_checksum"])
            or not isinstance(row.get("decision_basis"), str)
            or not row["decision_basis"].strip()
            or not isinstance(row.get("reviewers"), list)
            or not row["reviewers"]
            or any(not isinstance(name, str) or not name.strip() for name in row["reviewers"])
            or (not allow_legacy and row.get("requires_upstream_validation") is not True)
        ):
            raise ReviewResolutionError(f"review resolution row không hợp lệ: {case_id!r}")
        _utc_timestamp(row.get("decided_at"))
        seen.add(case_id)
        rows.append(row)
    return ResolutionBundle(resolution_path, expected_hash, tuple(rows))


def owned_cases(bundle: ResolutionBundle, owner: str) -> tuple[dict, ...]:
    """Lọc case theo owner mà không thay đổi resolution."""

    return tuple(row for row in bundle.rows if CASE_OWNERS[row["case_type"]] == owner)


def application_marker(row: dict) -> dict:
    """Tạo marker provenance để stage chứng minh quyết định đã được áp dụng."""

    return {
        "review_case_id": row["review_case_id"],
        "case_type": row["case_type"],
        "case_checksum": row["case_checksum"],
        "final_decision": row["final_decision"],
        "decision_basis": row["decision_basis"],
        "decided_at": row["decided_at"],
        "reviewers": row["reviewers"],
    }


def apply_owned_resolutions(
    rows: list[dict],
    bundle: ResolutionBundle,
    owner: str,
    *,
    case_fields: dict[str, tuple[str, ...]],
    positive_predicates: dict[str, Callable[[dict], bool]] | None = None,
    case_types: set[str] | None = None,
) -> list[dict]:
    """Gắn resolution vào đúng một row đã có; không suy dữ liệu từ prose."""

    positive_predicates = positive_predicates or {}
    for resolution in owned_cases(bundle, owner):
        case_type = resolution["case_type"]
        if case_types is not None and case_type not in case_types:
            continue
        case_id = resolution["review_case_id"]
        suffix = case_id.split(":", 1)[1] if ":" in case_id else case_id
        fields = case_fields.get(case_type, ())
        matches = [
            row
            for row in rows
            if row.get("review_case_id") == case_id
            or any(
                suffix == str(row.get(field)) or suffix.startswith(f"{row.get(field)}:")
                for field in fields
            )
        ]
        if len(matches) != 1:
            raise ReviewResolutionError(f"review resolution không khớp đúng một record: {case_id}")
        row = matches[0]
        decision = resolution["final_decision"]
        if not is_fail_closed_decision(decision):
            predicate = positive_predicates.get(case_type)
            if predicate is None or not predicate(row):
                raise ReviewResolutionError(f"STRUCTURED_PAYLOAD_REQUIRED: {case_id}")
        row.update(application_marker(resolution))
        row["review_status"] = decision
        if is_fail_closed_decision(decision):
            for field in (
                "normative_retrieval_eligible",
                "normative_graph_eligible",
                "normative_temporal_query_eligible",
                "normative_transition_eligible",
                "labor_domain_eligible",
            ):
                row[field] = False
    return rows
