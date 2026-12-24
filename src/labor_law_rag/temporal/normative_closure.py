"""Chứng nhận corpus theo căn cứ nguồn; giữ đối soát A/B cho packet lịch sử."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import tempfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from labor_law_rag.temporal.manual_double_review import (
    _REVIEW_FIELDS,
    _REVIEWER_FIELDS,
    _case_checksum,
    _review_template_sha256,
)
from labor_law_rag.temporal.review_resolution import (
    CASE_OWNERS,
    TERMINAL_DECISIONS,
    is_fail_closed_decision,
)

_CHECK_FIELDS = (
    "identity_check",
    "artifact_checksum_check",
    "locator_and_span_check",
    "temporal_scope_check",
)
_CHECK_VALUES = {"PASS", "FAIL", "INSUFFICIENT", "NOT_APPLICABLE"}
_RESOLUTION_FIELDS = (
    "review_case_id",
    "case_checksum",
    "final_decision",
    "decision_basis",
    "decided_at",
    "reviewer",
)
_LEGACY_REVIEW_FIELDS = frozenset({"normative" + "_gold_eligible"})
_GOLD_ONLY_BLOCKERS = {
    "ADJUDICATIONS_BLOCKED_FROM_NORMATIVE_GOLD",
    "PROMOTED_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD",
    "DOMAIN_ELIGIBLE_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD",
    "DOMAIN_RELATIONS_BLOCKED_FROM_NORMATIVE_GOLD",
}
_DOMAINS = {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"}
_DEFERRED_STATUSES = {"DEFERRED_COVERAGE_GAP", "REVIEWED_UNRESOLVED"}
CORPUS_POLICY_REVISION = "SOURCE_GROUNDED_CORPUS_V1"
_POST_REVIEW_STAGES = (
    "identity",
    "structure",
    "relations",
    "legal_candidates",
    "action_targets",
    "adjudication",
    "reconstruction",
    "provision_targets",
    "transitions",
    "promotion",
    "domain_scope",
    "domain_relations",
    "domain_boundary",
    "relation_intervals",
    "vbpl",
)
_NORMATIVE_OUTPUTS = {
    "boundary_normative_effectivity_intervals.jsonl",
    "boundary_normative_legislative_actions.jsonl",
    "boundary_normative_provision_versions.jsonl",
    "domain_normative_effectivity_intervals.jsonl",
    "domain_normative_legislative_actions.jsonl",
    "domain_normative_provision_versions.jsonl",
    "normative_domain_relations.jsonl",
    "normative_effectivity_intervals.jsonl",
    "normative_legislative_actions.jsonl",
    "normative_provision_versions.jsonl",
}
_REVIEW_APPLICATION_OUTPUTS = {
    "ADJUDICATION_CONFLICT": ("adjudication", ("adjudications.jsonl",)),
    "ADJUDICATION_SOURCE_GAP": ("adjudication", ("adjudications.jsonl",)),
    "BASE_RULE_AUDIT": ("adjudication", ("rule_assisted_decisions.jsonl",)),
    "PROVISION_TARGET": ("provision_targets", ("action_provision_targets.jsonl",)),
    "RECONSTRUCTION_END_BOUND": ("reconstruction", ("effectivity_intervals.jsonl",)),
    "TRANSITION_CHAIN": ("transitions", ("provision_transition_candidates.jsonl",)),
    "TRANSITION_PROMOTION": ("promotion", ("transition_promotion_decisions.jsonl",)),
    "DOMAIN_TRANSITION": ("domain_scope", ("promoted_transition_domain_decisions.jsonl",)),
    "DOMAIN_SCOPE": ("domain_scope", ("provision_domain_decisions.jsonl",)),
    "DOMAIN_SCOPE_END_BOUND": (
        "domain_boundary",
        ("domain_temporal_effectivity_intervals.jsonl", "domain_temporal_review_queue.jsonl"),
    ),
    "BOUNDARY_END_BOUND": (
        "domain_boundary",
        ("boundary_normative_effectivity_intervals.jsonl", "boundary_temporal_review_queue.jsonl"),
    ),
    "DOMAIN_RELATION_SOURCE": (
        "domain_relations",
        ("domain_relation_decisions.jsonl", "source_verified_domain_relations.jsonl"),
    ),
    "RELATION_TEMPORAL": (
        "relation_intervals",
        ("relation_interval_decisions.jsonl", "normative_domain_relations.jsonl"),
    ),
    "SOURCE_COVERAGE": (
        "source_coverage",
        ("document_source_coverage.jsonl", "official_source_gap_queue.jsonl"),
    ),
}
_REVIEW_OUTPUT_IDS = {
    "ADJUDICATION_CONFLICT": ("subject_id", "review_item_id"),
    "ADJUDICATION_SOURCE_GAP": ("subject_id", "review_item_id"),
    "BASE_RULE_AUDIT": ("subject_id", "review_item_id"),
    "PROVISION_TARGET": ("source_action_candidate_id", "action_provision_target_id"),
    "RECONSTRUCTION_END_BOUND": ("version_id",),
    "TRANSITION_CHAIN": ("transition_candidate_id",),
    "TRANSITION_PROMOTION": ("transition_candidate_id",),
    "DOMAIN_TRANSITION": ("action_id",),
    "DOMAIN_SCOPE": ("provision_id",),
    "DOMAIN_SCOPE_END_BOUND": ("version_id",),
    "BOUNDARY_END_BOUND": ("version_id",),
    "DOMAIN_RELATION_SOURCE": ("relation_candidate_id",),
    "RELATION_TEMPORAL": ("relation_id",),
}
_REVIEW_OUTPUT_DECISION_FIELDS = (
    "decision",
    "review_decision",
    "final_decision",
    "reviewer_decision",
    "decision_status",
    "resolution_status",
    "domain_decision",
    "chain_status",
    "legal_transition_decision",
    "relation_review_decision",
    "relation_temporal_decision",
    "end_bound_state",
    "verification_status",
    "review_status",
)


class NormativeClosureError(ValueError):
    """Lỗi lineage hoặc bằng chứng chặn việc chốt normative snapshot."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise NormativeClosureError(f"không đọc được {label}: {path}") from error
    if not isinstance(value, dict):
        raise NormativeClosureError(f"{label} phải là JSON object: {path}")
    return value


def _read_csv(
    path: Path,
    label: str,
    required: set[str],
    *,
    exact_fields: tuple[str, ...] | None = None,
) -> list[dict[str, str]]:
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None or not required <= set(reader.fieldnames):
                raise NormativeClosureError(f"{label} thiếu cột bắt buộc: {path}")
            if exact_fields is not None:
                actual_fields = set(reader.fieldnames)
                expected_fields = set(exact_fields)
                extras = actual_fields - expected_fields
                if not expected_fields <= actual_fields or not extras <= _LEGACY_REVIEW_FIELDS:
                    raise NormativeClosureError(f"cột {label} không khớp schema packet: {path}")
            rows = list(reader)
    except OSError as error:
        raise NormativeClosureError(f"không đọc được {label}: {path}") from error
    return rows


def _read_jsonl(path: Path, label: str) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise NormativeClosureError(f"không đọc được {label}: {path}") from error
    rows = []
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise NormativeClosureError(f"JSONL sai cú pháp: {path}:{line_number}") from error
        if not isinstance(row, dict):
            raise NormativeClosureError(f"JSONL row phải là object: {path}:{line_number}")
        rows.append(row)
    return rows


def _utc_timestamp(value: str, label: str) -> None:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise NormativeClosureError(f"{label} không phải ISO 8601: {value}") from error
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise NormativeClosureError(f"{label} phải có múi giờ UTC: {value}")


def _allowed_decisions(row: dict[str, str]) -> set[str]:
    return {value.strip() for value in row.get("allowed_decisions", "").split("|") if value.strip()}


def _audit_selection_stratum(row: dict[str, str]) -> str | None:
    case_type = row.get("case_type")
    if case_type == "BASE_RULE_AUDIT":
        return row.get("selection_stratum") or None
    if case_type in {"BOUNDARY_END_BOUND", "DOMAIN_SCOPE_END_BOUND"}:
        return f"END_BOUND::{case_type}::{row.get('reason_code') or 'UNCLASSIFIED'}"
    if case_type == "DOMAIN_RELATION_SOURCE":
        return f"RELATION_SOURCE::{row.get('legal_object_type') or 'UNCLASSIFIED'}"
    if case_type == "RELATION_TEMPORAL":
        return (
            f"RELATION_TEMPORAL::{row.get('reason_code') or 'UNCLASSIFIED'}::"
            f"{row.get('legal_object_type') or 'UNCLASSIFIED'}"
        )
    return None


def _row_key(rows: list[dict[str, str]], label: str) -> dict[str, dict[str, str]]:
    result = {}
    for row in rows:
        case_id = row.get("review_case_id")
        if not case_id or case_id in result:
            raise NormativeClosureError(f"{label} có review_case_id thiếu hoặc trùng: {case_id}")
        result[case_id] = row
    return result


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _jsonl_bytes(rows: list[dict]) -> bytes:
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    ).encode("utf-8")


def _review_packet_template_sha256(rows: list[dict[str, str]]) -> str:
    """Hash packet sau khi xóa các cột reviewer được phép điền."""
    return _review_template_sha256(rows)


def _case_needs_reconciliation(a: dict[str, str], b: dict[str, str]) -> bool:
    if a["independent_decision"] != b["independent_decision"]:
        return True
    return any(a[field] in {"FAIL", "INSUFFICIENT"} for field in _CHECK_FIELDS) or any(
        b[field] in {"FAIL", "INSUFFICIENT"} for field in _CHECK_FIELDS
    )


def _review_evidence(a: dict[str, str], b: dict[str, str]) -> dict:
    fields = (
        "case_type",
        "subject_id",
        "legal_object_type",
        "source_version_id",
        "source_version_content_hash",
        "artifact_key",
        "artifact_sha256",
        "official_source_url",
        "storage_path",
        "artifact_locator",
        "source_span_start",
        "source_span_end",
        "source_span_text",
        "target_identity_candidates_json",
        "temporal_context_json",
        "counter_evidence_actions_json",
        "base_rule_context_json",
    )
    return {
        "input": {field: a.get(field, "") for field in fields},
        "checks": {
            slot: {field: row.get(field, "") for field in _CHECK_FIELDS}
            for slot, row in (("A", a), ("B", b))
        },
        "additional_official_source_urls": sorted(
            {
                url.strip()
                for row in (a, b)
                for url in row.get("additional_official_source_urls", "").split(";")
                if url.strip()
            }
        ),
    }


def _validate_reviewer_row(row: dict[str, str], slot: str, batch_id: str) -> bool:
    if row.get("reviewer_slot") != slot or row.get("review_batch_id") != batch_id:
        raise NormativeClosureError(f"reviewer {slot} có batch hoặc slot không khớp")
    if not row.get("review_case_id") or not row.get("reviewer_name"):
        return False
    if row.get("case_checksum") != _case_checksum(row):
        raise NormativeClosureError(f"case_checksum không khớp: {row.get('review_case_id')}")
    if not row.get("independent_decision") or not row.get("independent_basis"):
        return False
    if row["independent_decision"] not in _allowed_decisions(row):
        raise NormativeClosureError(
            f"quyết định reviewer {slot} không nằm trong allowed_decisions: {row['review_case_id']}"
        )
    checks = [row.get(field, "") for field in _CHECK_FIELDS]
    if any(value not in _CHECK_VALUES for value in checks) or not row.get("reviewed_at"):
        return False
    _utc_timestamp(row["reviewed_at"], f"reviewed_at reviewer {slot}")
    return True


def reconcile_manual_review(
    master_csv: str | Path,
    review_run_path: str | Path,
    reviewer_a_csv: str | Path,
    reviewer_b_csv: str | Path,
    output_dir: str | Path,
    *,
    decisions_path: str | Path | None = None,
    project_root: str | Path = ".",
) -> dict:
    """Join hai packet theo checksum; bất đồng cần quyết định người phụ trách."""
    root = Path(project_root).resolve()
    master_path = Path(master_csv).resolve()
    run_path = Path(review_run_path).resolve()
    reviewer_paths = {"A": Path(reviewer_a_csv).resolve(), "B": Path(reviewer_b_csv).resolve()}
    output_dir = Path(output_dir)
    review_run = _read_json(run_path, "double-review run")
    if review_run.get("status") != "READY_FOR_INDEPENDENT_REVIEW":
        raise NormativeClosureError("double-review run chưa sẵn sàng")
    expected_master = Path(str(review_run.get("master_csv", "")))
    if not expected_master.is_absolute():
        expected_master = root / expected_master
    if expected_master.resolve() != master_path:
        raise NormativeClosureError("master CSV khác master đã khóa trong packet run")
    reconciliation_value = review_run.get("reconciliation_report")
    if not isinstance(reconciliation_value, str):
        raise NormativeClosureError("double-review run thiếu pre-review gate path")
    pre_review_path = _rooted_path(root, reconciliation_value, "pre-review gate")
    pre_review_gate = _read_json(pre_review_path, "pre-review gate")
    pre_review_sha256 = _sha256(pre_review_path)
    if pre_review_sha256 != review_run.get("reconciliation_sha256") or pre_review_gate.get(
        "status"
    ) not in {"CONTENT_VALIDATED", "READY_FOR_MANUAL_REVIEW", "BLOCKED_FOR_RECONCILIATION"}:
        raise NormativeClosureError("pre-review gate không khớp packet run")
    catalog_sha256 = pre_review_gate.get("catalog_sha256")
    master_sha256 = _sha256(master_path)
    if review_run.get("master_sha256") != master_sha256:
        raise NormativeClosureError("master CSV checksum không khớp packet run")
    master_rows = _read_csv(master_path, "master CSV", {"review_case_id", "allowed_decisions"})
    master_by_id = _row_key(master_rows, "master CSV")
    snapshot = (
        review_run.get("snapshot_cutoff")
        or pre_review_gate.get("snapshot_cutoff")
        or (master_rows[0].get("snapshot_cutoff") if master_rows else None)
    )
    if not isinstance(snapshot, str) or any(
        row.get("snapshot_cutoff") != snapshot for row in master_rows
    ):
        raise NormativeClosureError("master CSV có snapshot không khớp packet run")
    reviewers = {}
    base_rule_by_id = {}
    input_hashes = {
        run_path.relative_to(root).as_posix(): _sha256(run_path),
        master_path.relative_to(root).as_posix(): master_sha256,
        pre_review_path.relative_to(root).as_posix(): pre_review_sha256,
    }
    base_rule_entry = review_run.get("base_rule_review")
    if base_rule_entry is not None:
        if not isinstance(base_rule_entry, dict) or not isinstance(
            base_rule_entry.get("path"), str
        ):
            raise NormativeClosureError("base-rule review path không hợp lệ")
        base_dir = _rooted_path(root, base_rule_entry["path"], "base-rule review")
        base_run_path = base_dir / "run.json"
        base_cases_path = base_dir / "base_rule_review_cases.jsonl"
        base_run = _read_json(base_run_path, "base-rule review run")
        expected_base_cases = (base_run.get("output_sha256") or {}).get(base_cases_path.name)
        if (
            _sha256(base_run_path) != base_rule_entry.get("run_sha256")
            or base_run.get("status") != "READY_FOR_DOUBLE_REVIEW"
            or base_run.get("source_decisions_blinded") is not True
            or not isinstance(expected_base_cases, str)
            or _sha256(base_cases_path) != expected_base_cases
        ):
            raise NormativeClosureError("base-rule review không khớp packet run")
        base_rule_by_id = _row_key(
            _read_jsonl(base_cases_path, "base-rule review cases"), "base-rule review cases"
        )
        if set(master_by_id) & set(base_rule_by_id):
            raise NormativeClosureError("review_case_id trùng master và base-rule review")
        input_hashes[base_run_path.relative_to(root).as_posix()] = _sha256(base_run_path)
        input_hashes[base_cases_path.relative_to(root).as_posix()] = expected_base_cases
    for slot, path in reviewer_paths.items():
        expected_hash = (review_run.get("output_sha256") or {}).get(path.name)
        rows = _read_csv(
            path,
            f"packet reviewer {slot}",
            set(_REVIEW_FIELDS),
            exact_fields=_REVIEW_FIELDS,
        )
        if (
            not isinstance(expected_hash, str)
            or _review_packet_template_sha256(rows) != expected_hash
        ):
            raise NormativeClosureError(f"checksum packet reviewer {slot} không khớp run")
        indexed = _row_key(rows, f"packet reviewer {slot}")
        reviewers[slot] = indexed
        input_hashes[path.relative_to(root).as_posix()] = _sha256(path)
        for row in rows:
            case_id = row["review_case_id"]
            if row.get("master_sha256") != master_sha256:
                raise NormativeClosureError(f"master_sha256 trong packet không khớp: {case_id}")
            if case_id not in master_by_id and case_id not in base_rule_by_id:
                raise NormativeClosureError(f"case không thuộc master: {case_id}")
            master_row = master_by_id.get(case_id) or base_rule_by_id[case_id]
            for field in set(master_row) & (set(_REVIEW_FIELDS) - set(_REVIEWER_FIELDS)):
                expected_value = "" if master_row[field] is None else str(master_row[field])
                if expected_value != row.get(field, ""):
                    raise NormativeClosureError(
                        f"cột đầu vào packet khác master: {case_id}:{field}"
                    )
    if set(reviewers["A"]) != set(reviewers["B"]):
        raise NormativeClosureError("reviewer A và B không có cùng case set")
    required_case_ids = {
        row["review_case_id"] for row in master_rows if row.get("requires_user_decision") == "true"
    }
    if not required_case_ids <= set(reviewers["A"]):
        raise NormativeClosureError("packet thiếu case bắt buộc quyết định trong master")
    case_ids = sorted(reviewers["A"])
    case_set_hash = hashlib.sha256("\n".join(case_ids).encode()).hexdigest()
    if review_run.get("case_set_sha256") not in {None, case_set_hash}:
        raise NormativeClosureError("case set không khớp double-review run")

    resolution_rows = []
    pending = []
    needs_resolution = []
    for case_id in case_ids:
        a, b = reviewers["A"][case_id], reviewers["B"][case_id]
        if _case_checksum(a) != _case_checksum(b) or a.get("case_checksum") != b.get(
            "case_checksum"
        ):
            raise NormativeClosureError(f"input hai reviewer không cùng case: {case_id}")
        if not _validate_reviewer_row(a, "A", review_run["review_batch_id"]):
            pending.append(case_id)
            continue
        if not _validate_reviewer_row(b, "B", review_run["review_batch_id"]):
            pending.append(case_id)
            continue
        if a["reviewer_name"] == b["reviewer_name"]:
            raise NormativeClosureError(f"hai worksheet không do reviewer độc lập: {case_id}")
        if a["audit_scope"] != b["audit_scope"] or a["selection_stratum"] != b["selection_stratum"]:
            raise NormativeClosureError(f"audit scope reviewer A/B không khớp: {case_id}")
        if _case_needs_reconciliation(a, b):
            needs_resolution.append(case_id)
        else:
            resolution_rows.append(
                {
                    "review_case_id": case_id,
                    "case_checksum": a["case_checksum"],
                    "case_type": a["case_type"],
                    "audit_scope": a["audit_scope"],
                    "selection_stratum": a["selection_stratum"],
                    "final_decision": a["independent_decision"],
                    "decision_source": "INDEPENDENT_AGREEMENT",
                    "decision_basis": (
                        f"A: {a['independent_basis']} | B: {b['independent_basis']}"
                    ),
                    "reviewers": [a["reviewer_name"], b["reviewer_name"]],
                    "decided_at": max(
                        datetime.fromisoformat(a["reviewed_at"]),
                        datetime.fromisoformat(b["reviewed_at"]),
                    ).isoformat(),
                    "review_evidence": _review_evidence(a, b),
                    "requires_upstream_validation": True,
                }
            )

    manual_decisions = {}
    if decisions_path is not None:
        decisions_path = Path(decisions_path).resolve()
        manual_decisions = _row_key(
            _read_csv(decisions_path, "human reconciliation", set(_RESOLUTION_FIELDS)),
            "human reconciliation",
        )
        input_hashes[decisions_path.relative_to(root).as_posix()] = _sha256(decisions_path)
    extra = set(manual_decisions) - set(needs_resolution)
    if extra:
        raise NormativeClosureError(
            f"human reconciliation có case không yêu cầu phân xử: {sorted(extra)[:3]}"
        )
    unresolved = []
    for case_id in needs_resolution:
        decision = manual_decisions.get(case_id)
        if decision is None:
            unresolved.append(case_id)
            continue
        source = reviewers["A"][case_id]
        if decision.get("case_checksum") != source.get("case_checksum"):
            raise NormativeClosureError(f"case_checksum phân xử không khớp: {case_id}")
        if decision.get("final_decision") not in _allowed_decisions(source):
            raise NormativeClosureError(f"quyết định phân xử ngoài allowed_decisions: {case_id}")
        if not decision.get("decision_basis") or decision.get("reviewer") != "Trần Phúc Toàn":
            raise NormativeClosureError(f"phân xử thiếu basis hoặc reviewer hợp lệ: {case_id}")
        _utc_timestamp(decision.get("decided_at", ""), "decided_at phân xử")
        resolution_rows.append(
            {
                "review_case_id": case_id,
                "case_checksum": source["case_checksum"],
                "case_type": source["case_type"],
                "audit_scope": source["audit_scope"],
                "selection_stratum": source["selection_stratum"],
                "final_decision": decision["final_decision"],
                "decision_source": "HUMAN_RECONCILIATION",
                "decision_basis": decision["decision_basis"],
                "reviewer": decision["reviewer"],
                "reviewers": [decision["reviewer"]],
                "decided_at": decision["decided_at"],
                "review_evidence": _review_evidence(
                    reviewers["A"][case_id], reviewers["B"][case_id]
                ),
                "requires_upstream_validation": True,
            }
        )

    qc_diagnostics = []
    for row in resolution_rows:
        if row["audit_scope"] in {"QUALITY_CONTROL_SAMPLE", "BASE_RULE_AUDIT_SAMPLE"}:
            source = master_by_id.get(row["review_case_id"]) or base_rule_by_id.get(
                row["review_case_id"], {}
            )
            checks = row["review_evidence"]["checks"]
            failed_checks = sorted(
                {
                    field
                    for reviewer_checks in checks.values()
                    for field, value in reviewer_checks.items()
                    if value in {"FAIL", "INSUFFICIENT"}
                }
            )
            existing_decision = source.get("existing_decision")
            if row["case_type"] != "BASE_RULE_AUDIT" and not existing_decision:
                raise NormativeClosureError(
                    f"master thiếu existing_decision: {row['review_case_id']}"
                )
            decision_changed = (
                bool(existing_decision) and row["final_decision"] != existing_decision
            )
            if failed_checks or decision_changed:
                # Bất thường cần khoanh ảnh hưởng, không tự chứng minh lỗi upstream.
                qc_diagnostics.append(
                    {
                        "review_case_id": row["review_case_id"],
                        "case_checksum": row["case_checksum"],
                        "selection_stratum": row["selection_stratum"],
                        "failed_checks": failed_checks,
                        "decision_changed": decision_changed,
                        "upstream_error_confirmed": False,
                        "automatic_review_required": False,
                    }
                )
    status = (
        "REVIEW_INCOMPLETE" if pending else "RECONCILIATION_REQUIRED" if unresolved else "SUCCEEDED"
    )
    output_rows = sorted(resolution_rows, key=lambda row: row["review_case_id"])
    output_path = output_dir / "review_resolution.jsonl"
    _atomic_write(output_path, _jsonl_bytes(output_rows))
    output_hash = _sha256(output_path)
    report_path = review_run.get("reconciliation_report")
    pre_review_gate_sha256 = review_run.get("reconciliation_sha256")
    if isinstance(report_path, str) and not Path(report_path).is_absolute():
        report_path = (root / report_path).as_posix()
    run = {
        "schema_version": 1,
        "status": status,
        "qc_policy_revision": "BOUNDED_QC_V1",
        "manual_review_complete": not pending and not unresolved,
        "normative_promotion_authorized": False,
        "snapshot_cutoff": snapshot,
        "catalog_sha256": catalog_sha256,
        "review_batch_id": review_run.get("review_batch_id"),
        "master_csv_path": master_path.relative_to(root).as_posix(),
        "review_run_path": run_path.relative_to(root).as_posix(),
        "human_decisions_path": (
            decisions_path.relative_to(root).as_posix() if decisions_path is not None else None
        ),
        "pre_review_gate_path": report_path,
        "pre_review_gate_sha256": pre_review_gate_sha256,
        "input_hashes": dict(sorted(input_hashes.items())),
        "counts": {
            "packet_cases": len(case_ids),
            "resolved_cases": len(output_rows),
            "pending_cases": len(pending),
            "needs_resolution": len(needs_resolution),
            "unresolved_disagreements": len(unresolved),
            "expansion_required": 0,
            "qc_diagnostics": len(qc_diagnostics),
        },
        "pending_case_ids": pending,
        "unresolved_case_ids": unresolved,
        # Giữ field cũ để consumer đọc được; chính sách mới không sinh expansion.
        "expansion_case_ids": [],
        "expansion_stratum_case_ids": [],
        "expansion_scope_complete": True,
        "expansion_strata": [],
        "qc_diagnostics": qc_diagnostics,
        "output_sha256": {output_path.name: output_hash},
    }
    _atomic_write(
        output_dir / "run.json",
        (json.dumps(run, ensure_ascii=False, indent=2) + "\n").encode(),
    )
    return run


def _case_ids_hash(case_ids: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(case_ids)).encode()).hexdigest()


def _rooted_path(root: Path, value: str, label: str) -> Path:
    path = Path(value)
    resolved = (path if path.is_absolute() else root / path).resolve()
    if not resolved.is_relative_to(root):
        raise NormativeClosureError(f"{label} nằm ngoài project root")
    return resolved


def _record_hash(root: Path, hashes: dict[str, str], path: Path) -> str:
    digest = _sha256(path)
    hashes[path.relative_to(root).as_posix()] = digest
    return digest


def _verify_output_hashes(
    root: Path,
    directory: Path,
    run: dict,
    label: str,
    hashes: dict[str, str],
) -> None:
    outputs = run.get("output_sha256")
    if not isinstance(outputs, dict) or not outputs:
        raise NormativeClosureError(f"{label} thiếu output checksums")
    for name, expected in outputs.items():
        if (
            not isinstance(name, str)
            or Path(name).name != name
            or not isinstance(expected, str)
            or len(expected) != 64
        ):
            raise NormativeClosureError(f"{label} có output checksum không hợp lệ")
        path = directory / name
        if not path.is_file() or _sha256(path) != expected:
            raise NormativeClosureError(f"{label} output checksum không khớp: {name}")
        hashes[path.relative_to(root).as_posix()] = expected
        if name in _NORMATIVE_OUTPUTS:
            for row in _read_jsonl(path, label):
                status = str(row.get("verification_status") or "").upper()
                if row.get("normative_graph_eligible") is True and (
                    status in {"UNKNOWN", "CONFLICT"}
                    or row.get("end_bound_state") in {"UNKNOWN", "CONFLICT"}
                    or row.get("start_bound_state") in {"UNKNOWN", "CONFLICT"}
                ):
                    raise NormativeClosureError(f"UNKNOWN/CONFLICT lọt vào normative output {name}")


def _verify_post_review_lineage(
    root: Path,
    post_gate: dict,
    snapshot: str,
    catalog_sha256: str,
    resolution_path: Path | None,
    resolution_sha256: str | None,
    hashes: dict[str, str],
) -> dict[str, str]:
    inputs = post_gate.get("inputs")
    if not isinstance(inputs, dict):
        raise NormativeClosureError("post-review gate thiếu inputs")
    resolution_input = inputs.get("review_resolution")
    if resolution_path is not None and (
        not isinstance(resolution_input, dict)
        or not isinstance(resolution_input.get("path"), str)
        or not isinstance(resolution_input.get("sha256"), str)
        or _rooted_path(root, resolution_input["path"], "review resolution") != resolution_path
        or resolution_input["sha256"] != resolution_sha256
    ):
        raise NormativeClosureError("post-review gate không gắn đúng review resolution")
    if resolution_path is None and resolution_input is not None:
        raise NormativeClosureError("gate có resolution phải xác minh và áp dụng resolution đó")

    missing = set(_POST_REVIEW_STAGES) - inputs.keys()
    if missing:
        raise NormativeClosureError("post-review gate thiếu stage: " + ", ".join(sorted(missing)))
    run_hashes = {}
    for stage in _POST_REVIEW_STAGES:
        entry = inputs[stage]
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise NormativeClosureError(f"post-review gate thiếu path stage {stage}")
        directory = _rooted_path(root, entry["path"], f"stage {stage}")
        run_path = directory / "run.json"
        run = _read_json(run_path, f"stage {stage} run")
        if (
            run.get("status") != "SUCCEEDED"
            or run.get("snapshot_cutoff") != snapshot
            or run.get("catalog_sha256") != catalog_sha256
        ):
            raise NormativeClosureError(f"stage {stage} không khớp snapshot/catalog")
        run_hashes[stage] = _record_hash(root, hashes, run_path)
        _verify_output_hashes(root, directory, run, stage, hashes)
        if stage == "adjudication":
            decision_run_path = directory / "decision_run.json"
            decision_run = _read_json(decision_run_path, "adjudication decision run")
            if (
                decision_run.get("status") != "SUCCEEDED"
                or decision_run.get("validation", {}).get("status") != "SUCCEEDED"
            ):
                raise NormativeClosureError("adjudication decision run chưa SUCCEEDED")
            run_hashes["adjudication_decisions"] = _record_hash(root, hashes, decision_run_path)
            _verify_output_hashes(root, directory, decision_run, "adjudication", hashes)

    if "source_coverage" in inputs:
        entry = inputs["source_coverage"]
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise NormativeClosureError("post-review gate thiếu path stage source_coverage")
        directory = _rooted_path(root, entry["path"], "stage source_coverage")
        run_path = directory / "run.json"
        run = _read_json(run_path, "stage source_coverage run")
        if (
            run.get("status") != "SUCCEEDED"
            or run.get("snapshot_cutoff") != snapshot
            or run.get("catalog_sha256") != catalog_sha256
        ):
            raise NormativeClosureError("stage source_coverage không khớp snapshot/catalog")
        run_hashes["source_coverage"] = _record_hash(root, hashes, run_path)
        _verify_output_hashes(root, directory, run, "source_coverage", hashes)

    catalog_path_value = post_gate.get("catalog_path")
    if not isinstance(catalog_path_value, str):
        raise NormativeClosureError("post-review gate thiếu catalog_path")
    catalog_path = _rooted_path(root, catalog_path_value, "catalog")
    if _record_hash(root, hashes, catalog_path) != catalog_sha256:
        raise NormativeClosureError("catalog checksum không khớp post-review gate")

    manifest_entry = inputs.get("source_manifest")
    if (
        not isinstance(manifest_entry, dict)
        or not isinstance(manifest_entry.get("path"), str)
        or not isinstance(manifest_entry.get("sha256"), str)
    ):
        raise NormativeClosureError("post-review gate thiếu source manifest checksum")
    manifest_path = _rooted_path(root, manifest_entry["path"], "source manifest")
    manifest = _read_json(manifest_path, "source manifest")
    manifest_catalog = manifest.get("active_catalog_sha256") or manifest.get("catalog_sha256")
    if (
        _record_hash(root, hashes, manifest_path) != manifest_entry["sha256"]
        or manifest.get("snapshot_cutoff") != snapshot
        or manifest.get("status") != "SUCCEEDED"
        or manifest_catalog != catalog_sha256
    ):
        raise NormativeClosureError("source manifest không khớp snapshot/catalog")
    return run_hashes


def _review_stage_rows(
    root: Path, post_gate: dict, stage: str, output_names: tuple[str, ...]
) -> list[tuple[str, str, dict]]:
    entry = post_gate.get("inputs", {}).get(stage)
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
        raise NormativeClosureError(f"post-review gate thiếu stage {stage}")
    directory = _rooted_path(root, entry["path"], f"stage {stage}")
    rows = []
    run_names = ("run.json", "decision_run.json") if stage == "adjudication" else ("run.json",)
    for run_name in run_names:
        run_path = directory / run_name
        if not run_path.is_file():
            continue
        run = _read_json(run_path, f"stage {stage} {run_name}")
        outputs = run.get("output_sha256", {})
        for name in output_names:
            if name in outputs:
                rows.extend(
                    (run_name, name, row)
                    for row in _read_jsonl(directory / name, f"{stage}:{name}")
                )
    return rows


def _stage_application_hashes(
    root: Path, post_gate: dict, stage: str, run_name: str, output_names: set[str]
) -> tuple[str, dict[str, str]]:
    entry = post_gate.get("inputs", {}).get(stage)
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
        raise NormativeClosureError(f"post-review gate thiếu stage {stage}")
    directory = _rooted_path(root, entry["path"], f"stage {stage}")
    run_path = directory / run_name
    run = _read_json(run_path, f"stage {stage} {run_name}")
    outputs = run.get("output_sha256")
    if not isinstance(outputs, dict):
        raise NormativeClosureError(f"stage {stage} thiếu output hashes")
    hashes = {}
    for name in sorted(output_names):
        expected = outputs.get(name)
        path = directory / name
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise NormativeClosureError(f"stage {stage} output checksum không khớp: {name}")
        hashes[name] = expected
    return _sha256(run_path), hashes


def _verified_source_coverage(
    root: Path, post_gate: dict
) -> tuple[dict[str, dict], dict[str, str], str]:
    inputs = post_gate.get("inputs", {})
    entry = inputs.get("source_coverage")
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
        raise NormativeClosureError("SOURCE_COVERAGE stage is missing from post-review gate")
    directory = _rooted_path(root, entry["path"], "SOURCE_COVERAGE stage")
    run_path = directory / "run.json"
    run = _read_json(run_path, "SOURCE_COVERAGE run")
    required_outputs = {
        "document_source_coverage.jsonl",
        "official_source_gap_queue.jsonl",
        "source_coverage_report.json",
    }
    outputs = run.get("output_sha256")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("snapshot_cutoff") != post_gate.get("snapshot_cutoff")
        or run.get("catalog_sha256") != post_gate.get("catalog_sha256")
        or entry.get("run_id") is not None
        and entry.get("run_id") != run.get("source_coverage_run_id")
        or not isinstance(outputs, dict)
        or not required_outputs <= outputs.keys()
    ):
        raise NormativeClosureError("SOURCE_COVERAGE stage run không khớp post-review snapshot")
    if "collection_gap_queue.jsonl" in outputs:
        required_outputs.add("collection_gap_queue.jsonl")
    for name in required_outputs:
        path = directory / name
        if not path.is_file() or outputs.get(name) != _sha256(path):
            raise NormativeClosureError(f"SOURCE_COVERAGE output checksum không khớp: {name}")
    report = _read_json(directory / "source_coverage_report.json", "SOURCE_COVERAGE report")
    hashes = {name: outputs[name] for name in sorted(required_outputs)}
    if (
        report.get("status") != "SUCCEEDED"
        or report.get("snapshot_cutoff") != post_gate.get("snapshot_cutoff")
        or report.get("catalog_sha256") != post_gate.get("catalog_sha256")
        or report.get("output_sha256")
        != {name: hashes[name] for name in required_outputs - {"source_coverage_report.json"}}
    ):
        raise NormativeClosureError("SOURCE_COVERAGE report không khớp outputs/snapshot")
    manifest_entry = inputs.get("source_manifest")
    source_manifest_input = run.get("inputs", {}).get("source_manifest")
    if (
        not isinstance(manifest_entry, dict)
        or not isinstance(manifest_entry.get("path"), str)
        or not isinstance(manifest_entry.get("sha256"), str)
        or not isinstance(source_manifest_input, dict)
        or not isinstance(source_manifest_input.get("path"), str)
        or _rooted_path(root, source_manifest_input["path"], "SOURCE_COVERAGE source manifest")
        != _rooted_path(root, manifest_entry["path"], "source manifest")
        or source_manifest_input.get("sha256") != manifest_entry["sha256"]
        or report.get("manifest_sha256") != manifest_entry["sha256"]
    ):
        raise NormativeClosureError("SOURCE_COVERAGE không gắn đúng source manifest")
    manifest_path = _rooted_path(root, manifest_entry["path"], "source manifest")
    manifest = _read_json(manifest_path, "SOURCE_COVERAGE source manifest")
    manifest_artifacts = manifest.get("artifacts")
    if not isinstance(manifest_artifacts, list):
        raise NormativeClosureError("SOURCE_COVERAGE source manifest thiếu artifacts")
    artifacts = {}
    for artifact in manifest_artifacts:
        artifact_key = artifact.get("artifact_key") if isinstance(artifact, dict) else None
        if not isinstance(artifact_key, str) or artifact_key in artifacts:
            raise NormativeClosureError("SOURCE_COVERAGE manifest artifact_key thiếu hoặc trùng")
        artifacts[artifact_key] = artifact
    resolution_entry = inputs.get("review_resolution")
    resolution_input = run.get("inputs", {}).get("review_resolution")
    if (
        not isinstance(resolution_entry, dict)
        or not isinstance(resolution_entry.get("path"), str)
        or not isinstance(resolution_entry.get("sha256"), str)
        or not isinstance(resolution_input, dict)
        or not isinstance(resolution_input.get("path"), str)
        or _rooted_path(root, resolution_input["path"], "SOURCE_COVERAGE review resolution")
        != _rooted_path(root, resolution_entry["path"], "review resolution")
        or resolution_input.get("sha256") != resolution_entry["sha256"]
        or report.get("review_resolution_sha256") != resolution_entry["sha256"]
    ):
        raise NormativeClosureError("SOURCE_COVERAGE không gắn đúng review resolution")
    coverage_rows = _read_jsonl(directory / "document_source_coverage.jsonl", "source coverage")
    by_key = {}
    for row in coverage_rows:
        artifact_key = row.get("artifact_key")
        if not isinstance(artifact_key, str) or not artifact_key or artifact_key in by_key:
            raise NormativeClosureError("source coverage có artifact_key thiếu hoặc trùng")
        status = row.get("source_coverage_status")
        support = row.get("official_source_support")
        if status not in {
            "DIRECT_OFFICIAL_CORROBORATION",
            "OFFICIAL_FALLBACK_ONLY",
            "UNRESOLVED",
        } or not isinstance(support, list):
            raise NormativeClosureError("source coverage status/support sai schema")
        support_sources = set()
        for source in support:
            if not isinstance(source, dict):
                raise NormativeClosureError("source coverage support row sai schema")
            source_key = source.get("artifact_key")
            source_name = source.get("source")
            if not isinstance(source_key, str) or not isinstance(source_name, str):
                raise NormativeClosureError("source coverage support thiếu artifact_key/source")
            artifact = artifacts.get(source_key)
            storage_value = artifact.get("storage_path") if artifact else None
            if (
                artifact is None
                or artifact.get("quality_status") != "PASSED"
                or source_name != artifact.get("source")
                or source_name not in {"phapdien", "congbao", "chinhphu", "moit"}
                or source.get("artifact_sha256") != artifact.get("sha256")
                or not isinstance(storage_value, str)
            ):
                raise NormativeClosureError(
                    f"SOURCE_COVERAGE support không khớp source manifest: {artifact_key}"
                )
            storage_path = _rooted_path(root, storage_value, "SOURCE_COVERAGE source artifact")
            if not storage_path.is_file() or _sha256(storage_path) != artifact.get("sha256"):
                raise NormativeClosureError(
                    f"SOURCE_COVERAGE source artifact checksum không khớp: {artifact_key}"
                )
            support_sources.add(source_name)
        if (
            status == "UNRESOLVED"
            and support_sources
            or status == "DIRECT_OFFICIAL_CORROBORATION"
            and not support_sources & {"phapdien", "congbao"}
            or status == "OFFICIAL_FALLBACK_ONLY"
            and not support_sources & {"chinhphu", "moit"}
        ):
            raise NormativeClosureError(
                f"SOURCE_COVERAGE status không khớp source support: {artifact_key}"
            )
        by_key[artifact_key] = row
    coverage_counts = Counter(row["source_coverage_status"] for row in coverage_rows)
    gap_rows = _read_jsonl(directory / "official_source_gap_queue.jsonl", "source coverage gaps")
    gap_keys = [row.get("artifact_key") for row in gap_rows]
    if (
        any(not isinstance(key, str) or not key for key in gap_keys)
        or len(gap_keys) != len(set(gap_keys))
        or any(
            key not in by_key or by_key[key].get("source_coverage_status") != "UNRESOLVED"
            for key, row in zip(gap_keys, gap_rows, strict=True)
        )
        or report.get("coverage_status_counts") != dict(sorted(coverage_counts.items()))
        or report.get("unresolved_artifacts") != coverage_counts["UNRESOLVED"]
        or report.get("fallback_candidate_count") != len(gap_rows)
    ):
        raise NormativeClosureError("SOURCE_COVERAGE report/queue không khớp coverage rows")
    return by_key, hashes, _sha256(run_path)


def _has_review_marker(row: dict, decision: str) -> bool:
    return decision in {row.get(field) for field in _REVIEW_OUTPUT_DECISION_FIELDS}


def _review_decision_is_applied(case_type: str, decision: str, rows: list[dict]) -> bool:
    if decision == "VERIFIED_END_BOUND":
        return any(
            row.get("end_bound_state") == "KNOWN"
            and isinstance(row.get("valid_to"), str)
            and bool(row["valid_to"])
            and str(row.get("verification_status", "")).startswith("VERIFIED")
            and isinstance(row.get("end_bound_artifact_id"), str)
            and bool(row["end_bound_artifact_id"])
            and isinstance(row.get("end_bound_artifact_locator"), str)
            and bool(row["end_bound_artifact_locator"])
            for row in rows
        )
    if (
        decision in {"REVIEWED_NO_DIRECT_END_BOUND_FOUND", "KEEP_UNKNOWN"}
        and "END_BOUND" in case_type
    ):
        return any(
            row.get("end_bound_state") == "UNKNOWN"
            and row.get("normative_temporal_query_eligible") is not True
            and (
                _has_review_marker(row, decision)
                or (
                    decision != "KEEP_UNKNOWN" and row.get("review_status") == "REVIEWED_UNRESOLVED"
                )
            )
            for row in rows
        )
    if decision == "VERIFIED" and case_type == "TRANSITION_CHAIN":
        return any(
            str(row.get("chain_status", "")).startswith("CHAIN_READY")
            or row.get("chain_status")
            in {"CHAIN_NO_CONTENT_CHANGE", "CHAIN_DUPLICATE_SOURCE_EVENT"}
            for row in rows
        )
    if decision == "VERIFIED_TARGET":
        return any(
            row.get("review_status") == decision
            or (
                row.get("decision") == "VERIFIED"
                and row.get("resolution_status") in {"EXACT_UNIQUE", "EXACT_ANCHOR_MATCH"}
            )
            for row in rows
        )
    if decision == "ACQUIRE_DIRECT_OFFICIAL_EVIDENCE":
        return any(
            row.get("decision") == "VERIFIED"
            and str(row.get("verification_status", "")).startswith("VERIFIED")
            for row in rows
        )
    if decision == "VERIFIED_DIRECT_OFFICIAL_SOURCE":
        return any(
            row.get("relation_review_decision") == decision
            or (
                str(row.get("verification_status", "")).startswith("VERIFIED")
                and row.get("normative_graph_eligible") is not True
            )
            for row in rows
        )
    if decision == "VERIFIED_INTERVAL_OR_ACTION":
        return any(
            row.get("normative_graph_eligible") is True
            or row.get("verification_status") == "ACTION_PATH_ONLY"
            for row in rows
        )
    if decision == "IN_SCOPE_TARGET_PROVISION_SOURCE":
        return any(row.get("domain_decision") == decision for row in rows)
    if decision == "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED":
        return any(row.get("domain_decision") == decision for row in rows)
    if decision == "KEEP_UNKNOWN":
        if case_type == "TRANSITION_CHAIN":
            return any(
                str(row.get("chain_status", "")).startswith("BLOCKED")
                and row.get("normative_transition_eligible") is not True
                and _has_review_marker(row, decision)
                for row in rows
            )
        return any(
            (row.get("verification_status") == "UNKNOWN" or row.get("domain_decision") == "UNKNOWN")
            and row.get("normative_graph_eligible") is not True
            and row.get("normative_temporal_query_eligible") is not True
            and _has_review_marker(row, decision)
            for row in rows
        )
    if decision == "KEEP_UNRESOLVED":
        return any(
            str(row.get("review_status", "")).startswith("REVIEWED_UNRESOLVED")
            or row.get("review_status") == "UNRESOLVED"
            for row in rows
        )
    if decision == "REVIEWED_NO_DIRECT_INTERVAL_FOUND":
        return any(
            row.get("review_status") == "REVIEWED_UNRESOLVED"
            and row.get("normative_graph_eligible") is not True
            for row in rows
        )
    decision_fields = {
        "ADJUDICATION_CONFLICT": ("review_status",),
        "ADJUDICATION_SOURCE_GAP": ("review_status",),
        "BASE_RULE_AUDIT": ("decision", "reviewer_decision"),
        "PROVISION_TARGET": ("resolution_status", "review_status"),
        "TRANSITION_PROMOTION": ("legal_transition_decision", "review_status"),
        "DOMAIN_TRANSITION": ("domain_decision", "review_status"),
        "DOMAIN_SCOPE": ("domain_decision", "review_status"),
        "DOMAIN_RELATION_SOURCE": ("relation_review_decision", "review_status"),
        "RELATION_TEMPORAL": ("relation_temporal_decision", "review_status"),
    }
    fields = decision_fields.get(case_type, ())
    if not fields:
        return False
    matched = [row for row in rows if any(row.get(field) == decision for field in fields)]
    if not matched:
        return False
    if decision in {"KEEP_UNKNOWN", "REVIEWED_OUT", "KEEP_UNRESOLVED"}:
        return any(
            row.get("normative_graph_eligible") is not True
            and row.get("normative_temporal_query_eligible") is not True
            and row.get("normative_transition_eligible") is not True
            and (
                _has_review_marker(row, decision)
                or (
                    decision != "KEEP_UNKNOWN" and row.get("review_status") == "REVIEWED_UNRESOLVED"
                )
            )
            for row in matched
        )
    return True


def _verify_review_decisions_applied(
    root: Path,
    post_gate: dict,
    resolution_rows: list[dict],
    unresolved_ledger: list[dict] | None,
) -> dict:
    ledger_ids = {row["review_case_id"] for row in unresolved_ledger or []}
    resolution_input = post_gate.get("inputs", {}).get("review_resolution")
    resolution_sha256 = (
        resolution_input.get("sha256") if isinstance(resolution_input, dict) else None
    )
    if resolution_rows and not isinstance(resolution_sha256, str):
        raise NormativeClosureError("post-review gate thiếu review resolution hash")
    source_coverage_rows = None
    source_coverage_hashes = None
    source_coverage_run_sha256 = None
    applied = []
    for resolution in resolution_rows:
        case_type = resolution.get("case_type")
        decision = resolution.get("final_decision")
        case_id = resolution.get("review_case_id")
        evidence = resolution.get("review_evidence")
        source = evidence.get("input") if isinstance(evidence, dict) else None
        if (
            not isinstance(case_type, str)
            or not isinstance(decision, str)
            or not isinstance(case_id, str)
            or not isinstance(source, dict)
        ):
            raise NormativeClosureError(f"review resolution thiếu stage binding: {case_id}")
        if case_type == "SOURCE_COVERAGE":
            if not case_id.startswith("SOURCE_COVERAGE:"):
                raise NormativeClosureError(f"SOURCE_COVERAGE review_case_id sai schema: {case_id}")
            if source_coverage_rows is None:
                (
                    source_coverage_rows,
                    source_coverage_hashes,
                    source_coverage_run_sha256,
                ) = _verified_source_coverage(root, post_gate)
            artifact_key = case_id.removeprefix("SOURCE_COVERAGE:")
            row = source_coverage_rows.get(artifact_key)
            support = row.get("official_source_support") if isinstance(row, dict) else None
            if (
                row is None
                or row.get("review_case_id") != case_id
                or row.get("case_checksum") != resolution.get("case_checksum")
                or row.get("final_decision") != decision
                or row.get("decision_basis") != resolution.get("decision_basis")
                or row.get("decided_at") != resolution.get("decided_at")
                or row.get("reviewers") != resolution.get("reviewers")
                or not isinstance(support, list)
            ):
                raise NormativeClosureError(
                    f"review decision not applied in stage output: {case_id}"
                )
            support_sources = {item["source"] for item in support}
            expected_status = {
                "VERIFIED_DIRECT_OFFICIAL_SOURCE": "DIRECT_OFFICIAL_CORROBORATION",
                "OFFICIAL_FALLBACK_ONLY": "OFFICIAL_FALLBACK_ONLY",
                "KEEP_UNRESOLVED": "UNRESOLVED",
            }.get(decision)
            if row.get("source_coverage_status") != expected_status:
                raise NormativeClosureError(
                    f"review decision not supported by source coverage: {case_id}"
                )
            if decision == "VERIFIED_DIRECT_OFFICIAL_SOURCE" and not (
                support_sources & {"phapdien", "congbao"}
            ):
                raise NormativeClosureError(f"direct official source is missing: {case_id}")
            if decision == "OFFICIAL_FALLBACK_ONLY" and not (
                support_sources & {"chinhphu", "moit"}
            ):
                raise NormativeClosureError(f"official fallback source is missing: {case_id}")
            if decision == "KEEP_UNRESOLVED" and (
                support_sources or (unresolved_ledger is not None and case_id not in ledger_ids)
            ):
                raise NormativeClosureError(
                    f"unresolved source gap is not excluded in ledger: {case_id}"
                )
            applied.append(
                {
                    "review_case_id": case_id,
                    "case_checksum": resolution.get("case_checksum"),
                    "case_type": case_type,
                    "final_decision": decision,
                    "stage": "source_coverage",
                    "stage_run_sha256": {"run.json": source_coverage_run_sha256},
                    "stage_output_sha256": source_coverage_hashes,
                    "observed_decisions": [row["final_decision"]],
                }
            )
            continue
        if case_type not in CASE_OWNERS or decision not in TERMINAL_DECISIONS.get(
            case_type, frozenset()
        ):
            raise NormativeClosureError(f"review case type/decision chưa có contract: {case_id}")
        binding = _REVIEW_APPLICATION_OUTPUTS.get(case_type)
        if binding is None:
            raise NormativeClosureError(f"review case type chưa có stage input: {case_type}")
        stage, output_names = binding
        if CASE_OWNERS[case_type] != stage:
            raise NormativeClosureError(f"review case owner không khớp stage: {case_id}")
        stage_rows = _review_stage_rows(root, post_gate, stage, output_names)
        identity = (
            source.get("source_version_id")
            if "END_BOUND" in case_type
            else source.get("subject_id")
        )
        if not isinstance(identity, str) or not identity:
            raise NormativeClosureError(f"review decision thiếu subject để kiểm stage: {case_id}")
        id_fields = _REVIEW_OUTPUT_IDS[case_type]
        matched_bindings = [
            (run_name, name, row)
            for run_name, name, row in stage_rows
            if any(row.get(field) == identity for field in id_fields)
            or row.get("review_case_id") == case_id
        ]
        matched = [row for _, _, row in matched_bindings]
        if is_fail_closed_decision(decision) and any(
            row.get(field) is True
            for row in matched
            for field in (
                "normative_retrieval_eligible",
                "normative_graph_eligible",
                "normative_temporal_query_eligible",
                "normative_transition_eligible",
            )
        ):
            raise NormativeClosureError(f"record bị loại vẫn ở normative path: {case_id}")
        if not matched or not _review_decision_is_applied(case_type, decision, matched):
            raise NormativeClosureError(f"review decision not applied in stage output: {case_id}")
        stage_run_hashes = {}
        stage_output_hashes = {}
        for run_name in sorted({run_name for run_name, _, _ in matched_bindings}):
            output_names = {
                name for matched_run, name, _ in matched_bindings if matched_run == run_name
            }
            run_hash, output_hashes = _stage_application_hashes(
                root, post_gate, stage, run_name, output_names
            )
            stage_run_hashes[run_name] = run_hash
            stage_output_hashes.update(output_hashes)
        observed = sorted(
            {
                str(row.get(field))
                for row in matched
                for field in _REVIEW_OUTPUT_DECISION_FIELDS
                if isinstance(row.get(field), str)
            }
        )
        applied.append(
            {
                "review_case_id": case_id,
                "case_checksum": resolution.get("case_checksum"),
                "case_type": case_type,
                "final_decision": decision,
                "stage": stage,
                "stage_run_sha256": stage_run_hashes,
                "stage_output_sha256": stage_output_hashes,
                "observed_decisions": observed,
            }
        )
    return {
        "review_resolution_sha256": resolution_sha256,
        "applied_cases": len(applied),
        "case_ids_sha256": _case_ids_hash([row["review_case_id"] for row in applied]),
        "by_case_type": dict(sorted(Counter(row["case_type"] for row in applied).items())),
        "cases": sorted(applied, key=lambda row: row["review_case_id"]),
    }


def verify_review_decisions_applied(
    root: Path,
    post_gate: dict,
    resolution_rows: list[dict],
    unresolved_ledger: list[dict] | None,
) -> dict:
    """API nội bộ cho gate gọi proof áp dụng từ output stage thật."""

    return _verify_review_decisions_applied(root, post_gate, resolution_rows, unresolved_ledger)


def _verify_review_resolution(
    root: Path,
    resolution_run: dict,
    resolution_path: Path,
    resolution_rows: list[dict],
) -> set[str]:
    master_value = resolution_run.get("master_csv_path")
    review_run_value = resolution_run.get("review_run_path")
    if not isinstance(master_value, str) or not isinstance(review_run_value, str):
        raise NormativeClosureError("review resolution thiếu path input")
    master_path = _rooted_path(root, master_value, "master review")
    review_run_path = _rooted_path(root, review_run_value, "double-review run")
    expected_inputs = resolution_run.get("input_hashes")
    if not isinstance(expected_inputs, dict):
        raise NormativeClosureError("review resolution thiếu input hashes")
    for relative_path, expected in expected_inputs.items():
        path = _rooted_path(root, relative_path, "review input")
        if not path.is_file() or _sha256(path) != expected:
            raise NormativeClosureError(f"review input checksum không khớp: {relative_path}")
    if expected_inputs.get(master_path.relative_to(root).as_posix()) != _sha256(master_path):
        raise NormativeClosureError("master review không khớp reconciliation")

    review_run = _read_json(review_run_path, "double-review run")
    if (
        review_run.get("status") != "READY_FOR_INDEPENDENT_REVIEW"
        or review_run.get("master_sha256") != _sha256(master_path)
        or review_run.get("reconciliation_sha256") != resolution_run.get("pre_review_gate_sha256")
    ):
        raise NormativeClosureError("double-review run không khớp pre-review lineage")
    master_rows = _read_csv(
        master_path,
        "master review",
        {"review_case_id", "requires_user_decision", "allowed_decisions"},
    )
    master_by_id = _row_key(master_rows, "master review")
    decision_cases = dict(master_by_id)
    base_entry = review_run.get("base_rule_review")
    if base_entry is not None:
        if not isinstance(base_entry, dict) or not isinstance(base_entry.get("path"), str):
            raise NormativeClosureError("base-rule review path không hợp lệ")
        base_dir = _rooted_path(root, base_entry["path"], "base-rule review")
        base_run_path = base_dir / "run.json"
        base_run = _read_json(base_run_path, "base-rule review run")
        expected_cases_hash = (base_run.get("output_sha256") or {}).get(
            "base_rule_review_cases.jsonl"
        )
        base_cases_path = base_dir / "base_rule_review_cases.jsonl"
        if (
            _sha256(base_run_path) != base_entry.get("run_sha256")
            or base_run.get("status") != "READY_FOR_DOUBLE_REVIEW"
            or base_run.get("source_decisions_blinded") is not True
            or not isinstance(expected_cases_hash, str)
            or _sha256(base_cases_path) != expected_cases_hash
            or expected_inputs.get(base_run_path.relative_to(root).as_posix())
            != base_entry.get("run_sha256")
            or expected_inputs.get(base_cases_path.relative_to(root).as_posix())
            != expected_cases_hash
        ):
            raise NormativeClosureError("base-rule review lineage không khớp")
        base_cases = _row_key(_read_jsonl(base_cases_path, "base-rule review cases"), "base-rule")
        if set(decision_cases) & set(base_cases):
            raise NormativeClosureError("review_case_id trùng master và base-rule")
        decision_cases.update(base_cases)
    resolution_by_id = _row_key(resolution_rows, "review resolution")
    required_ids = {
        row["review_case_id"] for row in master_rows if row.get("requires_user_decision") == "true"
    }
    if not required_ids <= set(resolution_by_id):
        raise NormativeClosureError("review resolution thiếu case bắt buộc quyết định")
    if set(resolution_by_id) != set(resolution_by_id.keys()):
        raise NormativeClosureError("review resolution case set không hợp lệ")
    for case_id, row in resolution_by_id.items():
        master = decision_cases.get(case_id)
        if master is None or row.get("final_decision") not in _allowed_decisions(master):
            raise NormativeClosureError(f"review decision không hợp lệ: {case_id}")
        if (
            not isinstance(row.get("decision_basis"), str)
            or not row["decision_basis"].strip()
            or not isinstance(row.get("reviewers"), list)
            or not row["reviewers"]
            or any(not isinstance(name, str) or not name.strip() for name in row["reviewers"])
        ):
            raise NormativeClosureError(f"review decision thiếu provenance: {case_id}")
        _utc_timestamp(row.get("decided_at", ""), "review resolution decided_at")
        if row.get("requires_upstream_validation") is not True:
            raise NormativeClosureError(f"review decision thiếu cổng stage: {case_id}")

    reviewer_packets = {}
    for slot in ("A", "B"):
        packet_path = review_run_path.parent / f"reviewer_{slot}.csv"
        expected_hash = (review_run.get("output_sha256") or {}).get(packet_path.name)
        packet_rows = _read_csv(
            packet_path,
            f"packet reviewer {slot}",
            set(_REVIEW_FIELDS),
            exact_fields=_REVIEW_FIELDS,
        )
        if (
            not isinstance(expected_hash, str)
            or _review_packet_template_sha256(packet_rows) != expected_hash
            or expected_inputs.get(packet_path.relative_to(root).as_posix()) != _sha256(packet_path)
        ):
            raise NormativeClosureError(f"packet reviewer {slot} không khớp run")
        reviewer_packets[slot] = _row_key(packet_rows, f"packet reviewer {slot}")
    case_ids = sorted(reviewer_packets["A"])
    if set(case_ids) != set(reviewer_packets["B"]) or review_run.get(
        "case_set_sha256"
    ) != _case_ids_hash(case_ids):
        raise NormativeClosureError("double-review case set không khớp packet")
    for case_id, row in resolution_by_id.items():
        packet_a = reviewer_packets["A"].get(case_id)
        packet_b = reviewer_packets["B"].get(case_id)
        if (
            packet_a is None
            or packet_b is None
            or row.get("case_checksum") != packet_a.get("case_checksum")
            or row.get("case_checksum") != packet_b.get("case_checksum")
        ):
            raise NormativeClosureError(f"review resolution checksum không khớp packet: {case_id}")
        if row.get("review_evidence") != _review_evidence(packet_a, packet_b):
            raise NormativeClosureError(f"review evidence không khớp packet: {case_id}")
        if row.get("decision_source") == "INDEPENDENT_AGREEMENT" and (
            packet_a.get("independent_decision") != row.get("final_decision")
            or packet_b.get("independent_decision") != row.get("final_decision")
            or _case_needs_reconciliation(packet_a, packet_b)
            or row.get("reviewers")
            != [packet_a.get("reviewer_name"), packet_b.get("reviewer_name")]
            or row.get("decided_at")
            != max(
                datetime.fromisoformat(packet_a["reviewed_at"]),
                datetime.fromisoformat(packet_b["reviewed_at"]),
            ).isoformat()
        ):
            raise NormativeClosureError(f"agreement trong review resolution không khớp: {case_id}")
        if row.get("decision_source") == "HUMAN_RECONCILIATION" and (
            row.get("reviewer") != "Trần Phúc Toàn" or row.get("reviewers") != ["Trần Phúc Toàn"]
        ):
            raise NormativeClosureError(f"human reconciliation provenance không hợp lệ: {case_id}")
        if row.get("decision_source") not in {
            "INDEPENDENT_AGREEMENT",
            "HUMAN_RECONCILIATION",
        }:
            raise NormativeClosureError(f"review decision source không hợp lệ: {case_id}")

    human_resolution_rows = {
        case_id: row
        for case_id, row in resolution_by_id.items()
        if row.get("decision_source") == "HUMAN_RECONCILIATION"
    }
    human_decisions_value = resolution_run.get("human_decisions_path")
    if human_decisions_value is None:
        if human_resolution_rows:
            raise NormativeClosureError("review resolution thiếu human decision source")
    else:
        human_decisions_path = _rooted_path(root, human_decisions_value, "human reconciliation")
        expected_hash = expected_inputs.get(human_decisions_path.relative_to(root).as_posix())
        if not isinstance(expected_hash, str) or _sha256(human_decisions_path) != expected_hash:
            raise NormativeClosureError("human reconciliation checksum không khớp")
        human_decisions = _row_key(
            _read_csv(
                human_decisions_path,
                "human reconciliation",
                set(_RESOLUTION_FIELDS),
            ),
            "human reconciliation",
        )
        if set(human_decisions) != set(human_resolution_rows):
            raise NormativeClosureError("human reconciliation không khớp resolved disagreements")
        for case_id, decision in human_decisions.items():
            resolution = human_resolution_rows[case_id]
            if any(decision.get(field) != resolution.get(field) for field in _RESOLUTION_FIELDS):
                raise NormativeClosureError(f"human reconciliation không khớp: {case_id}")
    return required_ids


def _verify_resolution_evidence(
    root: Path, resolution_rows: list[dict], manifest_path: Path
) -> None:
    """Đối chiếu artifact và span được review với manifest nguồn hiện hành."""
    from labor_law_rag.temporal.pre_review import _artifact_check, _official_url

    manifest = _read_json(manifest_path, "source manifest")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list):
        raise NormativeClosureError("source manifest thiếu danh sách artifacts")
    by_key = {
        row.get("artifact_key"): row
        for row in artifacts
        if isinstance(row, dict) and isinstance(row.get("artifact_key"), str)
    }

    def verify_artifact(artifact: dict, source_url: str) -> None:
        stored_url = artifact.get("source_url") or artifact.get("url")
        digest = artifact.get("sha256")
        storage_value = artifact.get("storage_path")
        parsed = urlsplit(source_url)
        if (
            stored_url != source_url
            or not _official_url(source_url)
            or not parsed.hostname
            or not isinstance(digest, str)
            or len(digest) != 64
            or not isinstance(storage_value, str)
        ):
            raise NormativeClosureError("review evidence không khớp artifact chính thức")
        storage_path = _rooted_path(root, storage_value, "review source artifact")
        if not storage_path.is_file() or _sha256(storage_path) != digest:
            raise NormativeClosureError(
                f"review source artifact checksum không khớp: {storage_value}"
            )

    for row in resolution_rows:
        evidence = row.get("review_evidence")
        source = evidence.get("input") if isinstance(evidence, dict) else None
        checks = evidence.get("checks") if isinstance(evidence, dict) else None
        if (
            not isinstance(evidence, dict)
            or not isinstance(source, dict)
            or not isinstance(checks, dict)
        ):
            raise NormativeClosureError(
                f"review decision thiếu source evidence: {row.get('review_case_id')}"
            )
        artifact_key = source.get("artifact_key")
        source_url = source.get("official_source_url")
        locator = source.get("artifact_locator")
        span_text = source.get("source_span_text")
        missing_span = not isinstance(span_text, str) or not span_text.strip()
        allow_missing_span = is_fail_closed_decision(row.get("final_decision"))
        if (
            not isinstance(artifact_key, str)
            or not artifact_key
            or not isinstance(source_url, str)
            or (not allow_missing_span and (not isinstance(locator, str) or not locator))
            or (missing_span and not allow_missing_span)
        ):
            raise NormativeClosureError(
                f"review decision thiếu source locator/span: {row.get('review_case_id')}"
            )
        artifact = by_key.get(artifact_key)
        if (
            artifact is None
            or source.get("artifact_sha256") != artifact.get("sha256")
            or source.get("storage_path") != artifact.get("storage_path")
        ):
            raise NormativeClosureError(
                f"review evidence artifact không khớp manifest: {row.get('review_case_id')}"
            )
        verify_artifact(artifact, source_url)
        if not allow_missing_span:
            source_checks = _artifact_check(root, source, {})
            if (
                source_checks.get("artifact_checksum_check") != "PASS"
                or source_checks.get("official_source_url_check") != "PASS"
                or source_checks.get("locator_and_span_check") != "PASS"
            ):
                raise NormativeClosureError(
                    f"review source span không khớp artifact/locator: {row.get('review_case_id')}"
                )
        for slot in ("A", "B"):
            reviewer_checks = checks.get(slot)
            if not isinstance(reviewer_checks, dict) or any(
                reviewer_checks.get(field) not in _CHECK_VALUES for field in _CHECK_FIELDS
            ):
                raise NormativeClosureError(
                    f"review checks không hợp lệ: {row.get('review_case_id')}:{slot}"
                )
            if not allow_missing_span and (
                any(reviewer_checks.get(field) != "PASS" for field in ("artifact_checksum_check",))
                or reviewer_checks.get("locator_and_span_check") != "PASS"
            ):
                raise NormativeClosureError(
                    f"review source check chưa PASS: {row.get('review_case_id')}:{slot}"
                )
        extra_urls = evidence.get("additional_official_source_urls")
        if not isinstance(extra_urls, list):
            raise NormativeClosureError("additional official source URLs không hợp lệ")
        for extra_url in extra_urls:
            extra_artifact = next(
                (
                    item
                    for item in artifacts
                    if isinstance(item, dict)
                    and (item.get("source_url") or item.get("url")) == extra_url
                ),
                None,
            )
            if extra_artifact is None:
                raise NormativeClosureError(
                    f"review có nguồn bổ sung chưa nằm trong manifest: {row.get('review_case_id')}"
                )
            verify_artifact(extra_artifact, extra_url)


def _verify_corpus_exclusions(
    root: Path,
    gate: dict,
    master: list[dict],
    deferred_ids: set[str],
    hashes: dict[str, str],
) -> None:
    """Đối chiếu ledger với projection normative thật, không tin cờ loại trong prose."""
    excluded: dict[str, str] = {}
    for row in master:
        if row["review_case_id"] not in deferred_ids:
            continue
        identities = [row.get(field) for field in ("subject_id", "source_version_id")]
        if not any(isinstance(value, str) and value for value in identities):
            raise NormativeClosureError(f"case loại trừ thiếu identity: {row['review_case_id']}")
        for value in identities:
            if isinstance(value, str) and value:
                excluded[value] = row["review_case_id"]

    manifest_path = _rooted_path(root, gate["inputs"]["source_manifest"]["path"], "manifest")
    manifest = _read_json(manifest_path, "source manifest")
    artifacts = {
        row["artifact_id"]: row
        for row in manifest.get("artifacts", [])
        if isinstance(row, dict) and isinstance(row.get("artifact_id"), str)
    }
    from labor_law_rag.temporal.pre_review import _official_url

    def identity_fields(value: object):
        if isinstance(value, dict):
            for field, child in value.items():
                if field.endswith(("_id", "_ids")):
                    for identity in child if isinstance(child, list) else [child]:
                        if isinstance(identity, str):
                            yield field, identity
                if isinstance(child, (dict, list)):
                    yield from identity_fields(child)
        elif isinstance(value, list):
            for child in value:
                yield from identity_fields(child)

    checked_artifacts = set()
    for stage in _POST_REVIEW_STAGES:
        directory = _rooted_path(root, gate["inputs"][stage]["path"], stage)
        run = _read_json(directory / "run.json", stage)
        temporal_versions = set()
        interval_path = directory / "domain_temporal_effectivity_intervals.jsonl"
        if interval_path.name in run["output_sha256"]:
            temporal_versions = {
                row["version_id"]
                for row in _read_jsonl(interval_path, interval_path.name)
                if row.get("normative_temporal_query_eligible") is True
            }
        for name in run["output_sha256"]:
            if name not in _NORMATIVE_OUTPUTS | {
                "domain_temporal_effectivity_intervals.jsonl",
                "domain_temporal_provision_versions.jsonl",
            }:
                continue
            for row in _read_jsonl(directory / name, name):
                if (
                    name.startswith("domain_temporal_")
                    and row.get("version_id") not in temporal_versions
                ):
                    continue
                if row.get("start_bound_state") in {"UNKNOWN", "CONFLICT"} or row.get(
                    "end_bound_state"
                ) in {"UNKNOWN", "CONFLICT"}:
                    raise NormativeClosureError(f"UNKNOWN/CONFLICT lọt vào normative output {name}")
                for field, identity in identity_fields(row):
                    if identity in excluded:
                        raise NormativeClosureError(
                            f"record bị loại vẫn ở normative path: {excluded[identity]}"
                        )
                    if "artifact" not in field or identity in checked_artifacts:
                        continue
                    artifact = artifacts.get(identity)
                    if artifact is None or not _official_url(artifact.get("source_url", "")):
                        raise NormativeClosureError(
                            f"nguồn normative không thuộc manifest: {identity}"
                        )
                    path = _rooted_path(root, artifact["storage_path"], "normative artifact")
                    if _record_hash(root, hashes, path) != artifact.get("sha256"):
                        raise NormativeClosureError(f"normative artifact checksum sai: {identity}")
                    checked_artifacts.add(identity)


def _revalidate_corpus_gate(root: Path, gate: dict) -> None:
    """Chạy lại validator của stage owner; không tin status hoặc counts tự khai."""
    from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate

    arguments = {
        "catalog_path": _rooted_path(root, gate["catalog_path"], "catalog"),
        "project_root": root,
    }
    input_arguments = {
        **{stage: f"{stage}_dir" for stage in _POST_REVIEW_STAGES},
        "domain_relations": "domain_relation_review_dir",
        "source_manifest": "source_manifest_path",
        "source_coverage": "source_coverage_dir",
        "domain_relation_review_decisions": "domain_relation_decisions_path",
        "domain_boundary_temporal_decisions": "domain_boundary_temporal_decisions",
        "relation_temporal_reviews": "relation_temporal_reviews_path",
        "offline_acceptance_questions": "offline_acceptance_questions_path",
        "adjudication_producer_code": "adjudication_producer_code_path",
    }
    for name, argument in input_arguments.items():
        entry = gate["inputs"].get(name)
        if entry is not None:
            if name == "domain_relation_review_decisions":
                stage_dir = _rooted_path(root, gate["inputs"]["domain_relations"]["path"], name)
                stage_run = _read_json(stage_dir / "run.json", name)
                # Gate cũ nhầm output JSONL với input review; chỉ nhận diện lỗi đã chứng minh.
                if (
                    "domain_relation_review_decisions.json" not in stage_run.get("inputs", {})
                    and _rooted_path(root, entry["path"], name)
                    == stage_dir / "domain_relation_decisions.jsonl"
                ):
                    continue
            arguments[argument] = _rooted_path(root, entry["path"], name)
    with tempfile.TemporaryDirectory(prefix="tlcn-corpus-validation-") as directory:
        rebuilt = reconciliation_gate(output_path=Path(directory) / "gate.json", **arguments)
    for field in ("status", "counts", "output_sha256", "hard_blockers", "source_findings"):
        if rebuilt.get(field) != gate.get(field):
            raise NormativeClosureError(f"corpus gate không khớp validator hiện hành: {field}")


def seal_normative_snapshot(
    pre_review_gate_path: str | Path,
    resolution_dir: str | Path | None,
    post_review_gate_path: str | Path,
    post_review_master_csv: str | Path,
    closure_assessment_path: str | Path,
    output_dir: str | Path,
    *,
    project_root: str | Path = ".",
) -> dict:
    """Chứng nhận corpus; resolution tùy chọn vẫn phải được xác minh đầy đủ."""
    root = Path(project_root).resolve()
    pre_path = Path(pre_review_gate_path).resolve()
    post_path = Path(post_review_gate_path).resolve()
    if (
        pre_path == post_path
        or not pre_path.is_relative_to(root)
        or not post_path.is_relative_to(root)
    ):
        raise NormativeClosureError(
            "post-review gate phải là file riêng, không ghi đè pre-review gate"
        )
    corpus_only = resolution_dir is None
    master_path = Path(post_review_master_csv).resolve()
    assessment_path = Path(closure_assessment_path).resolve()
    output_dir = Path(output_dir)
    pre_gate = _read_json(pre_path, "pre-review gate")
    post_gate = _read_json(post_path, "post-review gate")
    pre_gate_hash = _sha256(pre_path)
    resolution_run_path: Path | None = None
    resolution_path: Path | None = None
    expected_resolution_hash = None
    resolution_rows = []
    resolution_run = {}
    if not corpus_only:
        resolution_dir = Path(resolution_dir).resolve()
        resolution_run_path = resolution_dir / "run.json"
        resolution_path = resolution_dir / "review_resolution.jsonl"
        resolution_run = _read_json(resolution_run_path, "review resolution run")
        if (
            resolution_run.get("status") != "SUCCEEDED"
            or resolution_run.get("counts", {}).get("pending_cases") != 0
            or resolution_run.get("counts", {}).get("unresolved_disagreements") != 0
            or resolution_run.get("counts", {}).get("expansion_required") != 0
        ):
            raise NormativeClosureError("review resolution chưa SUCCEEDED")
        expected_resolution_hash = (resolution_run.get("output_sha256") or {}).get(
            resolution_path.name
        )
        if (
            not isinstance(expected_resolution_hash, str)
            or not resolution_path.is_file()
            or _sha256(resolution_path) != expected_resolution_hash
        ):
            raise NormativeClosureError("review resolution checksum không khớp run")
        if resolution_run.get("pre_review_gate_sha256") != pre_gate_hash:
            raise NormativeClosureError("pre-review gate không khớp packet review đã khóa")
    snapshot = pre_gate.get("snapshot_cutoff")
    catalog_sha256 = pre_gate.get("catalog_sha256")
    if (
        not isinstance(snapshot, str)
        or not isinstance(catalog_sha256, str)
        or pre_gate.get("status")
        not in (
            {"CONTENT_VALIDATED", "READY_FOR_MANUAL_REVIEW"}
            if corpus_only
            else {"READY_FOR_MANUAL_REVIEW"}
        )
        or post_gate.get("snapshot_cutoff") != snapshot
        or post_gate.get("catalog_sha256") != catalog_sha256
    ):
        raise NormativeClosureError("pre/post-review gate khác snapshot hoặc catalog")
    allowed_gate_statuses = (
        {"CONTENT_VALIDATED", "READY_FOR_MANUAL_REVIEW"}
        if corpus_only
        else {"READY_FOR_MANUAL_REVIEW"}
    )
    if post_gate.get("status") not in allowed_gate_statuses or post_gate.get("hard_blockers"):
        raise NormativeClosureError(
            "post-review gate còn hard blocker hoặc chưa qua integrity gate"
        )
    if corpus_only:
        _revalidate_corpus_gate(root, post_gate)
    post_application = post_gate.get("review_decision_application")
    if not corpus_only and (
        not isinstance(post_application, dict) or post_application.get("status") != "APPLIED"
    ):
        raise NormativeClosureError("post-review gate thiếu review decision application")
    if not corpus_only and (
        not isinstance(resolution_run.get("catalog_sha256"), str)
        or resolution_run.get("catalog_sha256") != catalog_sha256
    ):
        raise NormativeClosureError("review resolution khác catalog của snapshot")

    input_hashes = {}
    required_ids = set()
    if not corpus_only:
        if resolution_path is None or resolution_run_path is None:
            raise NormativeClosureError("thiếu đường dẫn review resolution")
        resolution_rows = _read_jsonl(resolution_path, "review resolution")
        input_hashes = dict(resolution_run.get("input_hashes") or {})
        required_ids = _verify_review_resolution(
            root, resolution_run, resolution_path, resolution_rows
        )
        _record_hash(root, input_hashes, resolution_run_path)
        _record_hash(root, input_hashes, resolution_path)
    _record_hash(root, input_hashes, pre_path)

    post_gate_hash = _sha256(post_path)
    post_master = _read_csv(
        master_path,
        "post-review master CSV",
        {
            "review_case_id",
            "requires_user_decision",
            "review_status",
            "final_decision",
            "reconciliation_sha256",
        },
    )
    if any(row.get("reconciliation_sha256") != post_gate_hash for row in post_master):
        raise NormativeClosureError("post-review master không gắn với post-review gate hiện hành")
    post_master_by_id = _row_key(post_master, "post-review master")
    if not corpus_only and any(
        row.get("requires_user_decision", "").lower() == "true" for row in post_master
    ):
        raise NormativeClosureError("post-review master còn case bắt buộc quyết định")
    if not required_ids <= set(post_master_by_id):
        raise NormativeClosureError("post-review master thiếu case đã review bắt buộc")
    resolution_by_id = _row_key(resolution_rows, "review resolution")
    for case_id in required_ids:
        if post_master_by_id[case_id].get("final_decision") != resolution_by_id[case_id].get(
            "final_decision"
        ):
            raise NormativeClosureError(f"post-review decision not applied: {case_id}")
    deferred_ids = sorted(
        row["review_case_id"]
        for row in post_master
        if row.get("review_status") in _DEFERRED_STATUSES
        or (corpus_only and row.get("requires_user_decision", "").lower() == "true")
    )

    assessment = _read_json(assessment_path, "closure assessment")
    if (
        assessment.get("schema_version") != 1
        or assessment.get("status") != "PASSED"
        or assessment.get("snapshot_cutoff") != snapshot
        or assessment.get("catalog_sha256") != catalog_sha256
        or assessment.get("deferred_coverage_status")
        != ("NONE" if not deferred_ids else "KNOWN_COVERAGE_GAP")
        or assessment.get("deferred_case_count") != len(deferred_ids)
        or assessment.get("deferred_case_ids_sha256") != _case_ids_hash(deferred_ids)
        or not isinstance(assessment.get("question_set_sha256"), str)
        or len(assessment["question_set_sha256"]) != 64
    ):
        raise NormativeClosureError("closure assessment không khớp snapshot hoặc deferred coverage")
    if assessment.get("reviewer") != "Trần Phúc Toàn" or not assessment.get("basis"):
        raise NormativeClosureError("closure assessment thiếu reviewer hoặc basis")
    _utc_timestamp(assessment.get("reviewed_at", ""), "closure assessment reviewed_at")
    domain_coverage = assessment.get("domain_coverage")
    if not isinstance(domain_coverage, dict) or set(domain_coverage) != _DOMAINS:
        raise NormativeClosureError("closure assessment phải bao phủ đủ ba domain")
    for domain, values in domain_coverage.items():
        if (
            not isinstance(values, dict)
            or type(values.get("case_count")) is not int
            or values["case_count"] <= 0
            or values.get("passed") != values["case_count"]
            or values.get("source_grounded") != values["case_count"]
        ):
            raise NormativeClosureError(f"closure acceptance chưa đạt domain {domain}")

    unresolved_ledger = assessment.get("unresolved_ledger")
    if not isinstance(unresolved_ledger, list):
        raise NormativeClosureError("closure assessment thiếu unresolved ledger")
    ledger_ids = [row.get("review_case_id") for row in unresolved_ledger if isinstance(row, dict)]
    if len(ledger_ids) != len(unresolved_ledger) or any(
        not isinstance(case_id, str) or not case_id for case_id in ledger_ids
    ):
        raise NormativeClosureError("unresolved ledger không giải thích đủ các case UNKNOWN")
    verified_ledger_ids = [case_id for case_id in ledger_ids if isinstance(case_id, str)]
    if sorted(verified_ledger_ids) != deferred_ids or any(
        not isinstance(row.get("impact_scope"), str)
        or not row["impact_scope"].strip()
        or row.get("normative_path_excluded") is not True
        or not isinstance(row.get("blocker_codes", []), list)
        or any(
            not isinstance(code, str) or not code.strip() for code in row.get("blocker_codes", [])
        )
        for row in unresolved_ledger
    ):
        raise NormativeClosureError("unresolved ledger không giải thích đủ các case UNKNOWN")
    coverage_gaps = assessment.get("coverage_gaps")
    if not isinstance(coverage_gaps, list):
        raise NormativeClosureError("closure assessment thiếu coverage gap ledger")
    ledger_by_id = {row["review_case_id"]: row for row in unresolved_ledger}
    coverage_ids = [row.get("review_case_id") for row in coverage_gaps if isinstance(row, dict)]
    deferred_gap_ids = {
        row["review_case_id"]
        for row in post_master
        if row.get("review_status") == "DEFERRED_COVERAGE_GAP"
    }
    if (
        len(coverage_ids) != len(coverage_gaps)
        or any(not isinstance(case_id, str) or not case_id for case_id in coverage_ids)
        or len(set(coverage_ids)) != len(coverage_ids)
        or set(coverage_ids) != deferred_gap_ids
        or any(
            not isinstance(gap.get("review_case_id"), str)
            or not isinstance(gap.get("impact_scope"), str)
            or not gap["impact_scope"].strip()
            or gap.get("normative_path_excluded") is not True
            or gap["review_case_id"] not in ledger_by_id
            or gap["impact_scope"] != ledger_by_id[gap["review_case_id"]].get("impact_scope")
            or ledger_by_id[gap["review_case_id"]].get("normative_path_excluded") is not True
            for gap in coverage_gaps
        )
    ):
        raise NormativeClosureError(
            "coverage gap còn tồn tại ngoài unresolved ledger hoặc chưa bị loại khỏi normative path"
        )
    manual_review = post_gate.get("manual_review", [])
    if not isinstance(manual_review, list):
        raise NormativeClosureError("post-review gate manual_review không hợp lệ")
    unresolved_blockers = [
        item
        for item in manual_review
        if isinstance(item, dict)
        and item.get("count", 0)
        and item.get("code") not in _GOLD_ONLY_BLOCKERS
    ]
    ledger_blocker_counts: dict[str, int] = {}
    for item in unresolved_ledger:
        for code in set(item.get("blocker_codes", [])):
            ledger_blocker_counts[code] = ledger_blocker_counts.get(code, 0) + 1
    uncovered_blockers: list[str] = []
    for item in unresolved_blockers:
        code = item.get("code")
        count = item.get("count")
        if (
            not isinstance(code, str)
            or type(count) is not int
            or ledger_blocker_counts.get(code, 0) < count
        ):
            uncovered_blockers.append(str(code))
    if uncovered_blockers:
        raise NormativeClosureError(
            "post-review gate còn case chưa áp dụng: " + ", ".join(sorted(uncovered_blockers))
        )

    question_input = post_gate.get("inputs", {}).get("offline_acceptance_questions")
    if (
        not isinstance(question_input, dict)
        or not isinstance(question_input.get("path"), str)
        or not isinstance(question_input.get("sha256"), str)
    ):
        raise NormativeClosureError("post-review gate thiếu khóa tập câu hỏi nghiệm thu")
    question_path = _rooted_path(root, question_input["path"], "acceptance question set")
    if (
        _record_hash(root, input_hashes, question_path) != question_input["sha256"]
        or assessment.get("question_set_sha256") != question_input["sha256"]
        or assessment.get("question_set_path") != question_input["path"]
    ):
        raise NormativeClosureError("tập câu hỏi nghiệm thu không khớp hash đã khóa")

    run_hashes = _verify_post_review_lineage(
        root,
        post_gate,
        snapshot,
        catalog_sha256,
        resolution_path,
        expected_resolution_hash,
        input_hashes,
    )
    review_application = _verify_review_decisions_applied(
        root, post_gate, resolution_rows, unresolved_ledger
    )
    expected_application = {"status": "APPLIED", **review_application}
    if not corpus_only and post_application != expected_application:
        raise NormativeClosureError("review decision application không khớp post-review gate")
    if corpus_only:
        _verify_corpus_exclusions(root, post_gate, post_master, set(deferred_ids), input_hashes)
    source_manifest_input = post_gate["inputs"]["source_manifest"]
    _verify_resolution_evidence(
        root,
        resolution_rows,
        _rooted_path(root, source_manifest_input["path"], "source manifest"),
    )
    _record_hash(root, input_hashes, post_path)
    _record_hash(root, input_hashes, master_path)
    _record_hash(root, input_hashes, assessment_path)
    unresolved_ledger_sha256 = hashlib.sha256(
        json.dumps(
            unresolved_ledger, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()

    gate = {
        "schema_version": 1,
        "corpus_policy_revision": CORPUS_POLICY_REVISION if corpus_only else "LEGACY_DOUBLE_REVIEW",
        "double_review_required": not corpus_only,
        "benchmark_gold_authorized": False,
        "status": "READY",
        "snapshot_cutoff": snapshot,
        "catalog_sha256": catalog_sha256,
        "pre_review_gate_sha256": pre_gate_hash,
        "post_review_gate_sha256": post_gate_hash,
        "review_resolution_sha256": expected_resolution_hash,
        "review_decision_application": expected_application,
        "post_review_stage_run_sha256": dict(sorted(run_hashes.items())),
        "offline_acceptance_question_set_sha256": question_input["sha256"],
        "unresolved_ledger_sha256": unresolved_ledger_sha256,
        "input_hashes": dict(sorted(input_hashes.items())),
        "counts": {
            "reviewed_cases": len(resolution_rows),
            "required_decisions": len(required_ids),
            "unresolved_excluded_cases": len(deferred_ids),
            "accepted_cases": sum(value["case_count"] for value in domain_coverage.values()),
        },
        "known_gap_blocker_codes": [],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    gate_path = output_dir / "normative_gate.json"
    _atomic_write(gate_path, (json.dumps(gate, ensure_ascii=False, indent=2) + "\n").encode())
    run = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "snapshot_cutoff": snapshot,
        "catalog_sha256": catalog_sha256,
        "normative_gate_sha256": _sha256(gate_path),
        "input_hashes": gate["input_hashes"],
    }
    _atomic_write(
        output_dir / "run.json",
        (json.dumps(run, ensure_ascii=False, indent=2) + "\n").encode(),
    )
    return gate


def reconcile_main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Đối soát packet double-review A/B.")
    parser.add_argument("master_csv")
    parser.add_argument("review_run")
    parser.add_argument("reviewer_a_csv")
    parser.add_argument("reviewer_b_csv")
    parser.add_argument("output_dir")
    parser.add_argument("--decisions")
    parser.add_argument("--project-root", default=".")
    args = parser.parse_args(argv)
    try:
        run = reconcile_manual_review(
            args.master_csv,
            args.review_run,
            args.reviewer_a_csv,
            args.reviewer_b_csv,
            args.output_dir,
            decisions_path=args.decisions,
            project_root=args.project_root,
        )
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(run, ensure_ascii=False, indent=2))


def seal_main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Chốt chứng nhận normative snapshot.")
    parser.add_argument("pre_review_gate")
    parser.add_argument("review_resolution_dir")
    parser.add_argument("post_review_gate")
    parser.add_argument("post_review_master_csv")
    parser.add_argument("closure_assessment")
    parser.add_argument("output_dir")
    parser.add_argument("--project-root", default=".")
    args = parser.parse_args(argv)
    try:
        gate = seal_normative_snapshot(
            args.pre_review_gate,
            args.review_resolution_dir,
            args.post_review_gate,
            args.post_review_master_csv,
            args.closure_assessment,
            args.output_dir,
            project_root=args.project_root,
        )
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(gate, ensure_ascii=False, indent=2))


def corpus_seal_main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Chứng nhận corpus từ nguồn, không yêu cầu A/B.")
    parser.add_argument("pre_gate")
    parser.add_argument("corpus_gate")
    parser.add_argument("corpus_master_csv")
    parser.add_argument("closure_assessment")
    parser.add_argument("output_dir")
    parser.add_argument("--project-root", default=".")
    args = parser.parse_args(argv)
    try:
        gate = seal_normative_snapshot(
            args.pre_gate,
            None,
            args.corpus_gate,
            args.corpus_master_csv,
            args.closure_assessment,
            args.output_dir,
            project_root=args.project_root,
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(gate, ensure_ascii=False, indent=2))
