"""Hợp nhất các hàng đợi hiện hành thành một bảng rà soát thủ công duy nhất."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import tempfile
from collections import Counter
from pathlib import Path

from labor_law_rag.temporal.review_resolution import is_fail_closed_decision

_FIELDS = (
    "snapshot_cutoff",
    "reconciliation_sha256",
    "input_bundle_sha256",
    "review_case_id",
    "case_type",
    "requires_user_decision",
    "review_status",
    "priority",
    "reason_code",
    "workflow_action",
    "source_document_id",
    "source_document_number",
    "source_document_title",
    "target_document_id",
    "target_document_number",
    "target_document_title",
    "subject_id",
    "legal_object_type",
    "source_version_id",
    "source_version_content_hash",
    "artifact_id",
    "artifact_key",
    "artifact_sha256",
    "official_source_url",
    "storage_path",
    "artifact_locator",
    "source_span_start",
    "source_span_end",
    "source_span_text",
    "existing_decision",
    "existing_basis",
    "allowed_decisions",
    "normative_graph_eligible",
    "final_decision",
    "decision_basis",
    "decided_at",
)
_PRIORITY = {"CRITICAL": 0, "HIGH": 1, "NORMAL": 2, "AUDITED": 3, "DEFERRED": 4}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"JSON không phải object: {path}")
    return value


def _load_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"JSONL chứa row không hợp lệ: {path}")
    return rows


def _resolve(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def _verified_output(directory: Path, name: str, run_name: str = "run.json") -> tuple[Path, str]:
    run = _load_json(directory / run_name)
    if run.get("status") != "SUCCEEDED":
        raise ValueError(f"run chưa SUCCEEDED: {directory / run_name}")
    expected = run.get("output_sha256", {}).get(name)
    path = directory / name
    if not isinstance(expected, str) or _sha256(path) != expected:
        raise ValueError(f"checksum output không khớp: {path}")
    return path, expected


def _artifact_fields(artifacts: dict[str, dict], artifact_id: str | None) -> dict:
    artifact = artifacts.get(artifact_id)
    if artifact is None:
        raise ValueError(f"artifact không thuộc manifest: {artifact_id}")
    return {
        "artifact_id": artifact_id,
        "artifact_key": artifact.get("artifact_key"),
        "artifact_sha256": artifact.get("sha256"),
        "official_source_url": artifact.get("source_url"),
        "storage_path": artifact.get("storage_path"),
    }


def _document_fields(prefix: str, document: dict | None) -> dict:
    document = document or {}
    return {
        f"{prefix}_document_id": document.get("document_id"),
        f"{prefix}_document_number": document.get("number_normalized") or document.get("number"),
        f"{prefix}_document_title": document.get("title"),
    }


def _append_generic_case(
    rows: list[dict],
    *,
    snapshot_cutoff: str,
    reconciliation_sha256: str,
    input_bundle_sha256: str,
    artifacts: dict[str, dict],
    documents: dict[str, dict],
    case_id: str,
    case_type: str,
    requires_user_decision: bool,
    review_status: str,
    priority: str,
    reason_code: str,
    workflow_action: str,
    subject_id: str | None = None,
    legal_object_type: str | None = None,
    source_document_id: str | None = None,
    target_document_id: str | None = None,
    artifact_id: str | None = None,
    artifact_locator: str | None = None,
    source_span_start: int | None = None,
    source_span_end: int | None = None,
    source_span_text: str | None = None,
    existing_decision: str | None = None,
    existing_basis: str | None = None,
    allowed_decisions: str = "KEEP_FAIL_CLOSED",
) -> None:
    """Đưa một hàng đợi kỹ thuật đã cô lập vào cùng master review."""

    row = _base(
        snapshot_cutoff=snapshot_cutoff,
        reconciliation_sha256=reconciliation_sha256,
        input_bundle_sha256=input_bundle_sha256,
        case_id=case_id,
        case_type=case_type,
        requires_user_decision=requires_user_decision,
        review_status=review_status,
        priority=priority,
        reason_code=reason_code,
        workflow_action=workflow_action,
    )
    row |= _document_fields("source", documents.get(source_document_id))
    row |= _document_fields("target", documents.get(target_document_id))
    row |= {
        "subject_id": subject_id,
        "legal_object_type": legal_object_type,
        "artifact_locator": artifact_locator,
        "source_span_start": source_span_start,
        "source_span_end": source_span_end,
        "source_span_text": source_span_text,
        "existing_decision": existing_decision,
        "existing_basis": existing_basis,
        "allowed_decisions": allowed_decisions,
    }
    if isinstance(artifact_id, str) and artifact_id in artifacts:
        row |= _artifact_fields(artifacts, artifact_id)
    rows.append(row)


def _base(
    *,
    snapshot_cutoff: str,
    reconciliation_sha256: str,
    input_bundle_sha256: str,
    case_id: str,
    case_type: str,
    requires_user_decision: bool,
    review_status: str,
    priority: str,
    reason_code: str,
    workflow_action: str,
) -> dict:
    return {field: "" for field in _FIELDS} | {
        "snapshot_cutoff": snapshot_cutoff,
        "reconciliation_sha256": reconciliation_sha256,
        "input_bundle_sha256": input_bundle_sha256,
        "review_case_id": case_id,
        "case_type": case_type,
        "requires_user_decision": "true" if requires_user_decision else "false",
        "review_status": review_status,
        "priority": priority,
        "reason_code": reason_code,
        "workflow_action": workflow_action,
        "normative_graph_eligible": "false",
    }


def _joined(values: list[str | None]) -> str:
    return " | ".join(value for value in values if isinstance(value, str) and value)


def _review_package_key(row: dict) -> tuple[str, ...]:
    """Gom evidence rows thành package review mà không xoá các dòng provenance."""

    case_type = row.get("case_type", "")
    if case_type in {"DOMAIN_SCOPE", "RECONSTRUCTION_END_BOUND", "DOMAIN_SCOPE_END_BOUND"}:
        return case_type, row.get("source_document_id", "")
    if case_type == "DOMAIN_TRANSITION":
        return case_type, row.get("subject_id", ""), row.get("target_document_id", "")
    if case_type == "SOURCE_COVERAGE":
        return case_type, row.get("subject_id", "")
    return case_type, row.get("subject_id") or row.get("review_case_id", "")


def build_manual_review_master(
    reconciliation_report: str | Path,
    output_csv: str | Path,
    project_root: str | Path = ".",
    source_coverage_queue: str | Path | None = None,
) -> dict:
    """Tạo một CSV duy nhất; các hàng đợi kỹ thuật chỉ còn là thông tin truy nguyên nội bộ."""

    root = Path(project_root).resolve()
    report_path = _resolve(root, str(reconciliation_report))
    output_path = _resolve(root, str(output_csv))
    report = _load_json(report_path)
    if report.get("status") not in {
        "CONTENT_VALIDATED",
        "BLOCKED_FOR_RECONCILIATION",
        "READY_FOR_MANUAL_REVIEW",
    }:
        raise ValueError("reconciliation report không có trạng thái đối soát hợp lệ")
    inputs = report.get("inputs", {})
    required_inputs = {
        "identity",
        "adjudication",
        "domain_relations",
        "domain_boundary",
        "relation_intervals",
        "source_manifest",
    }
    if not required_inputs <= inputs.keys():
        raise ValueError("reconciliation report thiếu input cho master review")

    identity_dir = _resolve(root, inputs["identity"]["path"])
    adjudication_dir = _resolve(root, inputs["adjudication"]["path"])
    domain_relations_dir = _resolve(root, inputs["domain_relations"]["path"])
    domain_boundary_dir = _resolve(root, inputs["domain_boundary"]["path"])
    relation_intervals_dir = _resolve(root, inputs["relation_intervals"]["path"])
    extra_stage_keys = {
        "reconstruction",
        "provision_targets",
        "transitions",
        "promotion",
        "domain_scope",
    }
    extra_stages_available = extra_stage_keys <= inputs.keys()
    reconstruction_dir = (
        _resolve(root, inputs["reconstruction"]["path"]) if extra_stages_available else None
    )
    provision_targets_dir = (
        _resolve(root, inputs["provision_targets"]["path"]) if extra_stages_available else None
    )
    transitions_dir = (
        _resolve(root, inputs["transitions"]["path"]) if extra_stages_available else None
    )
    promotion_dir = _resolve(root, inputs["promotion"]["path"]) if extra_stages_available else None
    domain_scope_dir = (
        _resolve(root, inputs["domain_scope"]["path"]) if extra_stages_available else None
    )
    manifest_path = _resolve(root, inputs["source_manifest"]["path"])
    if _sha256(manifest_path) != inputs["source_manifest"]["sha256"]:
        raise ValueError("source manifest không khớp reconciliation report")

    documents_path, documents_sha = _verified_output(identity_dir, "documents.jsonl")
    adjudication_run = _load_json(adjudication_dir / "decision_run.json")
    adjudication_outputs = adjudication_run.get("output_sha256", {})
    # `manual_review_required.jsonl` chỉ là queue conflict cũ; `adjudications.jsonl`
    # mới là output đầy đủ gồm cả NEEDS_SOURCE và CONFLICT.
    finalized_adjudications = "adjudications.jsonl" in adjudication_outputs
    adjudication_name = (
        "adjudications.jsonl" if finalized_adjudications else "manual_review_required.jsonl"
    )
    adjudication_path, adjudication_sha = _verified_output(
        adjudication_dir, adjudication_name, "decision_run.json"
    )
    relation_path, relation_sha = _verified_output(
        domain_relations_dir, "domain_relation_decisions.jsonl"
    )
    domain_temporal_path, domain_temporal_sha = _verified_output(
        domain_boundary_dir, "domain_temporal_review_queue.jsonl"
    )
    temporal_path, temporal_sha = _verified_output(
        relation_intervals_dir, "relation_temporal_review_queue.jsonl"
    )
    if extra_stages_available:
        reconstruction_path, reconstruction_sha = _verified_output(
            reconstruction_dir, "effectivity_intervals.jsonl"
        )
        provision_targets_path, provision_targets_sha = _verified_output(
            provision_targets_dir, "action_provision_targets.jsonl"
        )
        transitions_path, transitions_sha = _verified_output(
            transitions_dir, "provision_transition_candidates.jsonl"
        )
        promotion_path, promotion_sha = _verified_output(
            promotion_dir, "transition_promotion_decisions.jsonl"
        )
        domain_scope_path, domain_scope_sha = _verified_output(
            domain_scope_dir, "provision_domain_decisions.jsonl"
        )
    else:
        empty_stage_dir = output_path.parent / ".empty-review-stage"
        empty_stage_dir.mkdir(parents=True, exist_ok=True)
        for name in (
            "effectivity_intervals.jsonl",
            "action_provision_targets.jsonl",
            "provision_transition_candidates.jsonl",
            "transition_promotion_decisions.jsonl",
            "provision_domain_decisions.jsonl",
            "provision_identities.jsonl",
            "provision_versions.jsonl",
            "domain_documents.jsonl",
            "promoted_transition_domain_decisions.jsonl",
        ):
            (empty_stage_dir / name).touch()
        reconstruction_dir = provision_targets_dir = transitions_dir = promotion_dir = (
            domain_scope_dir
        ) = empty_stage_dir
        reconstruction_path = empty_stage_dir / "effectivity_intervals.jsonl"
        provision_targets_path = empty_stage_dir / "action_provision_targets.jsonl"
        transitions_path = empty_stage_dir / "provision_transition_candidates.jsonl"
        promotion_path = empty_stage_dir / "transition_promotion_decisions.jsonl"
        domain_scope_path = empty_stage_dir / "provision_domain_decisions.jsonl"
        reconstruction_sha = provision_targets_sha = transitions_sha = None
        promotion_sha = domain_scope_sha = None
    reconciliation_sha = _sha256(report_path)
    snapshot_cutoff = report["snapshot_cutoff"]
    input_hashes = {
        "adjudication": adjudication_sha,
        "domain_temporal": domain_temporal_sha,
        "documents": documents_sha,
        "domain_relations": relation_sha,
        "manifest": inputs["source_manifest"]["sha256"],
        "reconciliation": reconciliation_sha,
        "relation_temporal": temporal_sha,
    }
    if extra_stages_available:
        input_hashes |= {
            "reconstruction_intervals": reconstruction_sha,
            "provision_targets": provision_targets_sha,
            "transitions": transitions_sha,
            "promotion": promotion_sha,
            "domain_scope": domain_scope_sha,
        }
    source_gap_path = (
        _resolve(root, str(source_coverage_queue))
        if source_coverage_queue is not None
        else root
        / "data/processed/expand"
        / snapshot_cutoff
        / "offline/source_coverage"
        / "official_source_gap_queue.jsonl"
    )
    source_gap_sha = _sha256(source_gap_path) if source_gap_path.is_file() else None
    if source_gap_sha is not None:
        input_hashes["source_coverage_queue"] = source_gap_sha
    input_bundle_sha = hashlib.sha256(
        json.dumps(input_hashes, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    documents = {row["document_id"]: row for row in _load_jsonl(documents_path)}
    manifest = _load_json(manifest_path)
    artifacts = {row["artifact_id"]: row for row in manifest.get("artifacts", [])}
    rows = []

    if finalized_adjudications:
        for item in _load_jsonl(adjudication_path):
            if item.get("decision") not in {"CONFLICT", "NEEDS_SOURCE"}:
                continue
            evidence = item.get("review_evidence") or {}
            case_type = (
                "ADJUDICATION_CONFLICT"
                if item.get("decision") == "CONFLICT"
                else "ADJUDICATION_SOURCE_GAP"
            )
            row = _base(
                snapshot_cutoff=snapshot_cutoff,
                reconciliation_sha256=reconciliation_sha,
                input_bundle_sha256=input_bundle_sha,
                case_id=f"{case_type}:{item.get('review_item_id') or item['adjudication_id']}",
                case_type=case_type,
                requires_user_decision=True,
                review_status="UNREVIEWED_CONFLICT",
                priority="CRITICAL",
                reason_code=item.get("evidence_gate_reason") or "ADJUDICATION_REQUIRES_SOURCE",
                workflow_action="ACQUIRE_DIRECT_OFFICIAL_EVIDENCE",
            )
            row |= {
                "subject_id": item.get("subject_id"),
                "legal_object_type": item.get("subject_type"),
                "artifact_locator": evidence.get("artifact_locator"),
                "source_span_start": evidence.get("source_span_start"),
                "source_span_end": evidence.get("source_span_end"),
                "source_span_text": evidence.get("source_span_text"),
                "existing_decision": item.get("decision"),
                "existing_basis": item.get("notes") or item.get("legal_basis"),
                "allowed_decisions": "ACQUIRE_DIRECT_OFFICIAL_EVIDENCE | REVIEWED_OUT",
            }
            row |= _artifact_fields(artifacts, evidence.get("artifact_id"))
            rows.append(row)
    else:
        for item in _load_jsonl(adjudication_path):
            source = item["asserting_document"]
            targets = item.get("candidate_target_documents") or []
            target_references = _joined(item.get("target_references_raw") or [])
            row = _base(
                snapshot_cutoff=snapshot_cutoff,
                reconciliation_sha256=reconciliation_sha,
                input_bundle_sha256=input_bundle_sha,
                case_id=f"ADJUDICATION_CONFLICT:{item['review_item_id']}",
                case_type="ADJUDICATION_CONFLICT",
                requires_user_decision=True,
                review_status="UNREVIEWED_CONFLICT",
                priority="CRITICAL",
                reason_code=item.get("target_resolution_status") or "AMBIGUOUS_TARGET",
                workflow_action="CHOOSE_EXACT_TARGET_OR_KEEP_CONFLICT",
            )
            row |= _document_fields("source", source)
            row |= {
                "target_document_id": _joined([target.get("document_id") for target in targets]),
                "target_document_number": _joined([target.get("number") for target in targets]),
                "target_document_title": _joined([target.get("title") for target in targets]),
                "subject_id": item.get("subject_id"),
                "legal_object_type": item.get("action_type"),
                "artifact_locator": item.get("artifact_locator"),
                "source_span_start": item.get("source_span_start"),
                "source_span_end": item.get("source_span_end"),
                "source_span_text": _joined(
                    [
                        item.get("asserting_heading_text"),
                        item.get("source_context") or item.get("source_span_text"),
                        f"Target reference: {target_references}" if target_references else None,
                    ]
                ),
                "existing_decision": item.get("adjudication", {}).get("decision"),
                "existing_basis": item.get("adjudication", {}).get("notes"),
                "allowed_decisions": "VERIFIED_TARGET | REVIEWED_OUT | NEEDS_SOURCE",
            }
            row |= _artifact_fields(artifacts, item.get("artifact_id"))
            rows.append(row)

    provision_rows = _load_jsonl(reconstruction_dir / "provision_identities.jsonl")
    provision_by_id = {row.get("provision_id"): row for row in provision_rows}
    version_rows = _load_jsonl(reconstruction_dir / "provision_versions.jsonl")
    version_by_id = {row.get("version_id"): row for row in version_rows}
    domain_rows = _load_jsonl(domain_scope_path)
    domain_by_provision = {row.get("provision_id"): row for row in domain_rows}
    domain_documents = {
        row.get("document_id")
        for row in _load_jsonl(domain_scope_dir / "domain_documents.jsonl")
        if isinstance(row.get("document_id"), str)
    }
    eligible_domains = {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD", "BOUNDARY"}

    for item in domain_rows:
        if item.get("domain_decision") != "UNKNOWN":
            continue
        _append_generic_case(
            rows,
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            artifacts=artifacts,
            documents=documents,
            case_id=f"DOMAIN_SCOPE:{item['provision_id']}",
            case_type="DOMAIN_SCOPE",
            requires_user_decision=False,
            review_status="DEFERRED_COVERAGE_GAP",
            priority="DEFERRED",
            reason_code="UNKNOWN_DOMAIN_PROVISION",
            workflow_action="KEEP_FAIL_CLOSED_DEFER_COVERAGE_GAP",
            subject_id=item.get("provision_id"),
            legal_object_type="PROVISION",
            source_document_id=item.get("document_id"),
            existing_decision="UNKNOWN",
            existing_basis="Không đủ tín hiệu domain ở cấp provision; không dùng làm normative evidence.",
            allowed_decisions="HDLD_LIFECYCLE | BHTN_TERMINATION | BHXH_HDLD | OUT_OF_SCOPE | KEEP_UNKNOWN",
        )

    for index, item in enumerate(_load_jsonl(provision_targets_path)):
        if item.get("resolution_status") in {"EXACT_UNIQUE", "EXACT_ANCHOR_MATCH"}:
            continue
        case_key = item.get("action_provision_target_id") or f"row-{index}"
        _append_generic_case(
            rows,
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            artifacts=artifacts,
            documents=documents,
            case_id=f"PROVISION_TARGET:{case_key}",
            case_type="PROVISION_TARGET",
            requires_user_decision=True,
            review_status="UNREVIEWED",
            priority="HIGH",
            reason_code=item.get("resolution_status") or "UNRESOLVED_TARGET",
            workflow_action="RESOLVE_TARGET_OR_KEEP_UNKNOWN",
            subject_id=item.get("source_action_candidate_id"),
            legal_object_type=item.get("action_type"),
            source_document_id=item.get("asserting_document_id"),
            target_document_id=item.get("target_document_id"),
            artifact_id=item.get("artifact_id"),
            artifact_locator=item.get("artifact_locator"),
            source_span_start=item.get("source_span_start"),
            source_span_end=item.get("source_span_end"),
            source_span_text=_joined(item.get("target_references_raw") or []),
            existing_decision=item.get("resolution_status"),
            existing_basis=item.get("resolution_basis"),
            allowed_decisions="EXACT_UNIQUE | EXACT_ANCHOR_MATCH | REVIEWED_OUT | KEEP_UNKNOWN",
        )

    for item in _load_jsonl(reconstruction_path):
        if item.get("end_bound_state") != "UNKNOWN":
            continue
        version = version_by_id.get(item.get("version_id"), {})
        provision = provision_by_id.get(version.get("provision_id"), {})
        domain = domain_by_provision.get(version.get("provision_id"), {}).get("domain_decision")
        if domain not in eligible_domains:
            continue
        _append_generic_case(
            rows,
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            artifacts=artifacts,
            documents=documents,
            case_id=f"RECONSTRUCTION_END_BOUND:{item['version_id']}",
            case_type="RECONSTRUCTION_END_BOUND",
            requires_user_decision=False,
            review_status="DEFERRED_COVERAGE_GAP",
            priority="DEFERRED",
            reason_code="UNKNOWN_END_BOUND",
            workflow_action="KEEP_FAIL_CLOSED_DEFER_COVERAGE_GAP",
            subject_id=item.get("version_id"),
            legal_object_type="PROVISION_VERSION",
            source_document_id=provision.get("document_id"),
            artifact_id=version.get("artifact_id"),
            artifact_locator=version.get("artifact_locator"),
            source_span_text=item.get("verification_status"),
            existing_decision=item.get("end_bound_state"),
            existing_basis=item.get("verification_status"),
            allowed_decisions="VERIFIED_END_BOUND | REVIEWED_NO_DIRECT_END_BOUND_FOUND | KEEP_UNKNOWN",
        )

    transition_rows = _load_jsonl(transitions_path)
    transition_by_id = {row.get("transition_candidate_id"): row for row in transition_rows}
    resolved_chain_statuses = {
        "CHAIN_READY_REPLACEMENT",
        "CHAIN_READY_REPEAL",
        "CHAIN_READY_ADDITION",
        "CHAIN_NO_CONTENT_CHANGE",
        "CHAIN_DUPLICATE_SOURCE_EVENT",
    }
    for item in transition_rows:
        provision = provision_by_id.get(item.get("provision_id"), {})
        if (
            item.get("chain_status") in resolved_chain_statuses
            or provision.get("document_id") not in domain_documents
        ):
            continue
        _append_generic_case(
            rows,
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            artifacts=artifacts,
            documents=documents,
            case_id=f"TRANSITION_CHAIN:{item['transition_candidate_id']}",
            case_type="TRANSITION_CHAIN",
            requires_user_decision=True,
            review_status="UNREVIEWED",
            priority="HIGH",
            reason_code=item.get("chain_status") or "BLOCKED_TRANSITION",
            workflow_action="RECONCILE_TRANSITION_OR_KEEP_UNKNOWN",
            subject_id=item.get("transition_candidate_id"),
            legal_object_type=item.get("action_type"),
            source_document_id=provision.get("document_id"),
            artifact_id=item.get("artifact_id"),
            artifact_locator=item.get("artifact_locator"),
            source_span_start=item.get("source_span_start"),
            source_span_end=item.get("source_span_end"),
            source_span_text=item.get("source_span_text"),
            existing_decision=item.get("chain_status"),
            allowed_decisions="VERIFIED | REVIEWED_OUT | KEEP_UNKNOWN",
        )

    for item in _load_jsonl(promotion_path):
        if item.get("legal_transition_decision") != "NEEDS_REVIEW":
            continue
        transition = transition_by_id.get(item.get("transition_candidate_id"), {})
        provision = provision_by_id.get(transition.get("provision_id"), {})
        if provision.get("document_id") not in domain_documents:
            continue
        _append_generic_case(
            rows,
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            artifacts=artifacts,
            documents=documents,
            case_id=f"TRANSITION_PROMOTION:{item['promotion_decision_id']}",
            case_type="TRANSITION_PROMOTION",
            requires_user_decision=True,
            review_status="UNREVIEWED",
            priority="HIGH",
            reason_code="CHAIN_READY_TRANSITIONS_NEED_REVIEW",
            workflow_action="VERIFY_TRANSITION_OR_KEEP_UNKNOWN",
            subject_id=item.get("transition_candidate_id"),
            legal_object_type=transition.get("action_type"),
            source_document_id=provision.get("document_id"),
            artifact_id=transition.get("artifact_id"),
            artifact_locator=transition.get("artifact_locator"),
            source_span_start=transition.get("source_span_start"),
            source_span_end=transition.get("source_span_end"),
            source_span_text=transition.get("source_span_text"),
            existing_decision=item.get("legal_transition_decision"),
            existing_basis=_joined(item.get("reason_codes") or []),
            allowed_decisions="VERIFIED | REVIEWED_OUT | KEEP_UNKNOWN",
        )

    for index, item in enumerate(
        _load_jsonl(domain_scope_dir / "promoted_transition_domain_decisions.jsonl")
    ):
        if item.get("domain_decision") != "UNRESOLVED_NO_SOURCE_PATH":
            continue
        asserted_document = provision_by_id.get(item.get("asserted_by_provision_id"), {}).get(
            "document_id"
        )
        target_document = item.get("target_entity_id")
        if asserted_document not in domain_documents and target_document not in domain_documents:
            continue
        case_key = (
            f"{item.get('action_id') or 'row'}:{item.get('target_entity_id') or 'unknown'}:{index}"
        )
        _append_generic_case(
            rows,
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            artifacts=artifacts,
            documents=documents,
            case_id=f"DOMAIN_TRANSITION:{case_key}",
            case_type="DOMAIN_TRANSITION",
            requires_user_decision=True,
            review_status="UNREVIEWED",
            priority="HIGH",
            reason_code="UNRESOLVED_NO_SOURCE_PATH",
            workflow_action="RESOLVE_DOMAIN_SOURCE_PATH_OR_KEEP_UNKNOWN",
            subject_id=item.get("action_id"),
            legal_object_type=item.get("action_type"),
            source_document_id=asserted_document,
            target_document_id=target_document if target_document in documents else None,
            artifact_id=item.get("artifact_id"),
            artifact_locator=item.get("artifact_locator"),
            source_span_start=item.get("source_span_start"),
            source_span_end=item.get("source_span_end"),
            existing_decision=item.get("domain_decision"),
            allowed_decisions="IN_SCOPE_TARGET_PROVISION_SOURCE | OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED | KEEP_UNKNOWN",
        )

    if source_gap_path.is_file():
        artifacts_by_key = {row.get("artifact_key"): row for row in artifacts.values()}
        artifacts_by_source = {row.get("source_id"): row for row in artifacts.values()}
        for item in _load_jsonl(source_gap_path):
            if item.get("requires_collection") is False:
                continue
            artifact = artifacts_by_source.get(item.get("source_id")) or artifacts_by_key.get(
                item.get("artifact_key")
            )
            _append_generic_case(
                rows,
                snapshot_cutoff=snapshot_cutoff,
                reconciliation_sha256=reconciliation_sha,
                input_bundle_sha256=input_bundle_sha,
                artifacts=artifacts,
                documents=documents,
                case_id=f"SOURCE_COVERAGE:{item.get('artifact_key') or item.get('source_id')}",
                case_type="SOURCE_COVERAGE",
                requires_user_decision=False,
                review_status="DEFERRED_COVERAGE_GAP",
                priority="DEFERRED",
                reason_code="UNRESOLVED_OFFICIAL_SOURCE_COVERAGE",
                workflow_action="KEEP_OUT_OF_NORMATIVE_PATH_DEFER_COVERAGE_GAP",
                subject_id=item.get("source_id"),
                legal_object_type="SOURCE_ARTIFACT",
                artifact_id=artifact.get("artifact_id") if artifact else None,
                existing_decision="UNRESOLVED",
                existing_basis=item.get("selection_reason"),
                allowed_decisions="VERIFIED_DIRECT_OFFICIAL_SOURCE | OFFICIAL_FALLBACK_ONLY | KEEP_UNRESOLVED",
            )

    for item in _load_jsonl(relation_path):
        if item.get("review_status") not in {"UNREVIEWED", "REVIEWED_UNRESOLVED"}:
            continue
        reviewed = item["review_status"] == "REVIEWED_UNRESOLVED"
        review = item.get("reviewed_unresolved_decision") or {}
        row = _base(
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            case_id=f"DOMAIN_RELATION_SOURCE:{item['relation_candidate_id']}",
            case_type="DOMAIN_RELATION_SOURCE",
            requires_user_decision=False,
            review_status=item["review_status"],
            priority="AUDITED" if reviewed else "DEFERRED",
            reason_code=item.get("relation_review_decision"),
            workflow_action=(
                "KEEP_FAIL_CLOSED"
                if reviewed
                else "ACQUIRE_ENDPOINT"
                if item.get("relation_review_decision") == "NEEDS_ENDPOINT"
                else "DEFERRED_OUTSIDE_PRIORITY_SLICE"
            ),
        )
        row |= _document_fields("source", documents.get(item.get("source_document_id")))
        target = documents.get(item.get("target_document_id")) or {
            "document_id": item.get("target_document_id"),
            "number": item.get("target_number_raw"),
            "title": item.get("target_title_raw"),
        }
        row |= _document_fields("target", target)
        row |= {
            "subject_id": item.get("relation_candidate_id"),
            "legal_object_type": item.get("relation_type_candidate"),
            "artifact_locator": item.get("artifact_locator"),
            "existing_decision": item.get("relation_review_decision"),
            "existing_basis": review.get("review_basis"),
            "allowed_decisions": (
                "VERIFIED_DIRECT_OFFICIAL_SOURCE | REVIEWED_OUT | REVIEWED_NO_DIRECT_SOURCE_FOUND"
            ),
        }
        row |= _artifact_fields(artifacts, item.get("artifact_id"))
        rows.append(row)

    for item in _load_jsonl(domain_temporal_path):
        review = item.get("unresolved_review") or {}
        origin = item.get("domain_origin")
        if origin not in {"DOMAIN_SCOPE", "DOMAIN_BOUNDARY"}:
            raise ValueError("domain temporal review thiếu domain_origin hợp lệ")
        serious_conflict = (
            item.get("review_reason") == "DOCUMENT_EXPIRY_DATE_NOT_AFTER_VERSION_START"
        )
        case_type = (
            "BOUNDARY_END_BOUND" if origin == "DOMAIN_BOUNDARY" else "DOMAIN_SCOPE_END_BOUND"
        )
        source = {
            "document_id": item.get("target_document_id"),
            "number": item.get("target_document_number"),
            "title": item.get("target_document_title"),
        }
        row = _base(
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            case_id=f"{case_type}:{item['version_id']}",
            case_type=case_type,
            requires_user_decision=serious_conflict or item.get("review_status") == "UNREVIEWED",
            review_status=(
                "UNREVIEWED_CONFLICT" if serious_conflict else item.get("review_status")
            ),
            priority="CRITICAL" if serious_conflict else "AUDITED",
            reason_code=item.get("review_reason"),
            workflow_action=(
                "REVIEW_OFFICIAL_TEMPORAL_CONFLICT" if serious_conflict else "KEEP_FAIL_CLOSED"
            ),
        )
        row |= _document_fields("source", source)
        row |= {
            "subject_id": item.get("provision_id"),
            "legal_object_type": "PROVISION_VERSION",
            "source_version_id": item.get("version_id"),
            "source_version_content_hash": item.get("version_content_hash"),
            "artifact_locator": item.get("source_artifact_locator"),
            "existing_decision": review.get("decision_status") or item.get("review_status"),
            "existing_basis": review.get("review_basis"),
            "allowed_decisions": (
                "KEEP_CONFLICT | VERIFIED_END_BOUND | FIX_UPSTREAM_TRANSITION"
                if serious_conflict
                else "VERIFIED_END_BOUND | REVIEWED_NO_DIRECT_END_BOUND_FOUND"
            ),
        }
        row |= _artifact_fields(artifacts, item.get("source_artifact_id"))
        rows.append(row)

    for item in _load_jsonl(temporal_path):
        reviewed = item.get("review_status") != "UNREVIEWED"
        review = item.get("unresolved_review") or item.get("temporal_review") or {}
        row = _base(
            snapshot_cutoff=snapshot_cutoff,
            reconciliation_sha256=reconciliation_sha,
            input_bundle_sha256=input_bundle_sha,
            case_id=f"RELATION_TEMPORAL:{item['relation_id']}",
            case_type="RELATION_TEMPORAL",
            requires_user_decision=not reviewed,
            review_status=item.get("review_status"),
            priority="AUDITED" if reviewed else item.get("manual_review_priority", "NORMAL"),
            reason_code=item.get("relation_temporal_decision"),
            workflow_action="KEEP_FAIL_CLOSED" if reviewed else item.get("manual_review_focus"),
        )
        row |= _document_fields("source", documents.get(item.get("source_entity_id")))
        row |= _document_fields("target", documents.get(item.get("target_entity_id")))
        row |= {
            "subject_id": item.get("relation_id"),
            "legal_object_type": item.get("relation_type"),
            "source_version_id": item.get("source_version_id"),
            "source_version_content_hash": item.get("source_version_content_hash"),
            "artifact_locator": item.get("artifact_locator"),
            "source_span_start": item.get("normalized_text_span_start"),
            "source_span_end": item.get("normalized_text_span_end"),
            "source_span_text": item.get("source_span_text"),
            "existing_decision": item.get("relation_temporal_decision"),
            "existing_basis": review.get("review_basis"),
            "allowed_decisions": (
                "VERIFIED_INTERVAL_OR_ACTION | REVIEWED_NO_DIRECT_INTERVAL_FOUND | "
                "PARSER_OR_BINDING_BUG"
            ),
        }
        row |= _artifact_fields(artifacts, item.get("artifact_id"))
        rows.append(row)

    case_ids = [row["review_case_id"] for row in rows]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("master review chứa review_case_id trùng")
    if any(row["normative_graph_eligible"] != "false" for row in rows):
        raise ValueError("master review chứa case đủ điều kiện normative")
    rows.sort(key=lambda row: (_PRIORITY[row["priority"]], row["review_case_id"]))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="", dir=output_path.parent, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            writer = csv.DictWriter(temporary, fieldnames=_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    counts = Counter(row["case_type"] for row in rows)
    priorities = Counter(row["priority"] for row in rows)
    package_rows: dict[tuple[str, ...], bool] = {}
    for row in rows:
        key = _review_package_key(row)
        package_rows[key] = package_rows.get(key, False) or row["requires_user_decision"] == "true"
    package_types = Counter(key[0] for key in package_rows)
    result = {
        "status": "SUCCEEDED",
        "output_path": str(output_path),
        "output_sha256": _sha256(output_path),
        "rows": len(rows),
        "requires_user_decision": sum(row["requires_user_decision"] == "true" for row in rows),
        "review_packages": len(package_rows),
        "review_packages_requires_user_decision": sum(package_rows.values()),
        "review_packages_by_case_type": dict(sorted(package_types.items())),
        "by_case_type": dict(sorted(counts.items())),
        "by_priority": dict(sorted(priorities.items(), key=lambda item: _PRIORITY[item[0]])),
        "input_bundle_sha256": input_bundle_sha,
    }
    return result


_POST_REVIEW_FIELDS = _FIELDS + (
    "impact_scope",
    "normative_path_excluded",
    "blocker_codes",
)
_IMPACT_SCOPE = {
    "SOURCE_COVERAGE": "official source coverage",
    "DOMAIN_SCOPE": "domain scope eligibility",
    "DOMAIN_TRANSITION": "domain transition eligibility",
    "DOMAIN_RELATION_SOURCE": "domain relation source path",
    "DOMAIN_SCOPE_END_BOUND": "domain temporal eligibility",
    "BOUNDARY_END_BOUND": "boundary temporal eligibility",
    "RELATION_TEMPORAL": "relation temporal eligibility",
    "RECONSTRUCTION_END_BOUND": "reconstruction temporal eligibility",
}


def _post_review_rows(path: Path) -> list[dict[str, str]]:
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None or not set(_FIELDS) <= set(reader.fieldnames):
                raise ValueError(f"post-review master input thiếu schema: {path}")
            rows = list(reader)
    except OSError as error:
        raise ValueError(f"không đọc được pre-review master: {path}") from error
    if any(not row.get("review_case_id") for row in rows):
        raise ValueError("pre-review master có review_case_id thiếu")
    if len({row["review_case_id"] for row in rows}) != len(rows):
        raise ValueError("pre-review master có review_case_id trùng")
    return rows


def build_post_review_master(
    post_review_gate: str | Path,
    review_resolution: str | Path,
    output_csv: str | Path,
    *,
    project_root: str | Path = ".",
) -> dict:
    """Tạo master sau review từ resolution và proof stage, không sửa master đầu vào."""

    root = Path(project_root).resolve()
    gate_path = _resolve(root, str(post_review_gate)).resolve()
    resolution_path = _resolve(root, str(review_resolution)).resolve()
    output_path = _resolve(root, str(output_csv)).resolve()
    if not gate_path.is_relative_to(root) or not resolution_path.is_relative_to(root):
        raise ValueError("post-review input nằm ngoài project root")
    gate = _load_json(gate_path)
    application = gate.get("review_decision_application")
    if gate.get("status") != "READY_FOR_MANUAL_REVIEW" or not isinstance(application, dict):
        raise ValueError("post-review gate chưa có application proof")
    if application.get("status") != "APPLIED" or not resolution_path.is_file():
        raise ValueError("post-review gate chưa ở trạng thái APPLIED")
    resolution_run = _load_json(resolution_path.parent / "run.json")
    expected_hash = (resolution_run.get("output_sha256") or {}).get(resolution_path.name)
    if (
        resolution_run.get("status") != "SUCCEEDED"
        or not isinstance(expected_hash, str)
        or _sha256(resolution_path) != expected_hash
        or resolution_run.get("counts", {}).get("pending_cases", 0) != 0
        or resolution_run.get("counts", {}).get("unresolved_disagreements", 0) != 0
        or resolution_run.get("counts", {}).get("expansion_required", 0) != 0
    ):
        raise ValueError("review resolution chưa hoàn tất")
    input_resolution = gate.get("inputs", {}).get("review_resolution")
    if (
        not isinstance(input_resolution, dict)
        or input_resolution.get("sha256") != expected_hash
        or input_resolution.get("path") not in {resolution_path.as_posix(), str(review_resolution)}
    ):
        raise ValueError("post-review gate không khóa đúng review resolution")
    master_value = resolution_run.get("master_csv_path")
    if not isinstance(master_value, str):
        raise TypeError("review resolution thiếu master_csv_path")
    master_path = _resolve(root, master_value).resolve()
    if not master_path.is_relative_to(root):
        raise ValueError("master review nằm ngoài project root")
    rows = _post_review_rows(master_path)
    resolution_rows = _load_jsonl(resolution_path)
    resolution_by_id = {row.get("review_case_id"): row for row in resolution_rows}
    if len(resolution_by_id) != len(resolution_rows) or any(
        not isinstance(case_id, str) for case_id in resolution_by_id
    ):
        raise ValueError("review resolution có case ID thiếu hoặc trùng")
    applied_cases = application.get("cases")
    if not isinstance(applied_cases, list):
        raise TypeError("post-review gate thiếu application cases")
    applied_ids = {row.get("review_case_id") for row in applied_cases if isinstance(row, dict)}
    if applied_ids != set(resolution_by_id):
        raise ValueError("application proof không bao phủ toàn bộ review resolution")
    by_id = {row["review_case_id"]: row for row in rows}
    unknown_ids = set(resolution_by_id) - set(by_id)
    if unknown_ids:
        raise ValueError(f"review resolution không thuộc master: {sorted(unknown_ids)[:3]}")
    reconciliation_sha = _sha256(gate_path)
    unresolved_ledger = []
    remaining_required = 0
    output_rows = []
    for row in rows:
        case_id = row["review_case_id"]
        resolution = resolution_by_id.get(case_id)
        case_type = row.get("case_type") or "UNKNOWN"
        if resolution is None:
            if row.get("requires_user_decision") == "true":
                remaining_required += 1
                final_decision = ""
                decision_basis = ""
                reviewed_status = "UNREVIEWED"
            else:
                final_decision = row.get("existing_decision") or "KEEP_UNKNOWN"
                decision_basis = row.get("existing_basis") or "Chưa có resolution; giữ fail-closed."
                reviewed_status = "REVIEWED_UNRESOLVED"
            blocker_codes = [row["reason_code"]] if row.get("reason_code") else []
            normative_excluded = "true"
            decided_at = ""
        else:
            final_decision = resolution.get("final_decision") or ""
            decision_basis = resolution.get("decision_basis") or ""
            decided_at = resolution.get("decided_at") or ""
            reviewed_status = (
                "REVIEWED_UNRESOLVED" if is_fail_closed_decision(final_decision) else "APPLIED"
            )
            normative_excluded = "true" if reviewed_status == "REVIEWED_UNRESOLVED" else "false"
            blocker_codes = (
                [row["reason_code"]]
                if normative_excluded == "true" and row.get("reason_code")
                else []
            )
        row.update(
            {
                "requires_user_decision": "false",
                "review_status": reviewed_status,
                "final_decision": final_decision,
                "decision_basis": decision_basis,
                "decided_at": decided_at,
                "reconciliation_sha256": reconciliation_sha,
                "impact_scope": _IMPACT_SCOPE.get(case_type, "offline review record"),
                "normative_path_excluded": normative_excluded,
                "blocker_codes": json.dumps(blocker_codes, ensure_ascii=False),
            }
        )
        if reviewed_status == "REVIEWED_UNRESOLVED":
            unresolved_ledger.append(
                {
                    "review_case_id": case_id,
                    "impact_scope": row["impact_scope"],
                    "normative_path_excluded": True,
                    "blocker_codes": blocker_codes,
                }
            )
        output_rows.append(row)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="", dir=output_path.parent, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            writer = csv.DictWriter(
                temporary, fieldnames=_POST_REVIEW_FIELDS, extrasaction="ignore"
            )
            writer.writeheader()
            writer.writerows(output_rows)
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return {
        "status": "SUCCEEDED",
        "output_path": output_path.as_posix(),
        "output_sha256": _sha256(output_path),
        "rows": len(output_rows),
        "remaining_required_decisions": remaining_required,
        "unresolved_ledger": unresolved_ledger,
        "reconciliation_sha256": reconciliation_sha,
    }


def post_review_main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Tạo master sau review từ application proof.")
    parser.add_argument("post_review_gate")
    parser.add_argument("review_resolution")
    parser.add_argument("output_csv")
    parser.add_argument("--project-root", default=".")
    args = parser.parse_args(argv)
    try:
        result = build_post_review_master(
            args.post_review_gate,
            args.review_resolution,
            args.output_csv,
            project_root=args.project_root,
        )
    except (OSError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Hợp nhất mọi case review hiện hành thành một CSV duy nhất."
    )
    parser.add_argument("reconciliation_report")
    parser.add_argument("output_csv")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--source-coverage-queue")
    args = parser.parse_args(argv)
    try:
        result = build_manual_review_master(
            args.reconciliation_report,
            args.output_csv,
            args.project_root,
            args.source_coverage_queue,
        )
    except (OSError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
