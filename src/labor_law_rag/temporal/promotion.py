"""Thăng hạng các chuyển tiếp quy định đã xác minh nguồn mà không suy diễn miền hoặc trạng thái vàng."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.parsing.vbpl import _date, _sha256, _stable_id, _write_line
from labor_law_rag.temporal.reconstruct import _SOURCE_DATE_STATUSES
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)


class TransitionPromotionError(ValueError):
    """Đầu vào thăng hạng không nhất quán hoặc thiếu bằng chứng đã xác minh bắt buộc."""


_TRANSITION_OUTPUTS = (
    "provision_transition_candidates.jsonl",
    "successor_version_candidates.jsonl",
    "interval_adjustment_candidates.jsonl",
)


_RECONSTRUCTION_INPUTS = (
    "provision_identities.jsonl",
    "provision_versions.jsonl",
    "document_effectivity.jsonl",
    "effectivity_intervals.jsonl",
    "legislative_actions.jsonl",
)


_OUTPUTS = (
    "transition_promotion_decisions.jsonl",
    "normative_provision_versions.jsonl",
    "normative_effectivity_intervals.jsonl",
    "normative_legislative_actions.jsonl",
)
_LEGACY_FIELDS = (
    "token_count",
    "token_count" + "_status",
    "index" + "_status",
    "normative" + "_gold_eligible",
    "normative" + "_gold_status",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _run(path: Path, label: str) -> dict:
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise TransitionPromotionError(f"invalid {label}: {path}") from error
    if not isinstance(run, dict) or run.get("status") != "SUCCEEDED":
        raise TransitionPromotionError(f"unsuccessful {label}: {path}")
    return run


def _verified_output(directory: Path, run: dict, name: str) -> str:
    path = directory / name
    expected = run.get("output_sha256", {}).get(name)
    if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
        raise TransitionPromotionError(f"unverified input: {path}")
    return expected


def _require_inputs(run: dict, expected: dict, label: str) -> None:
    """Chặn trộn output từ các lần chạy có cùng catalog nhưng khác input."""
    for name, digest in expected.items():
        if run.get("inputs", {}).get(name) != digest:
            raise ValueError(f"{label} dependency checksum mismatch: {name}")


def _action_endpoint_key(action: dict) -> tuple[str, str, str]:
    """Một Action có thể đóng hoặc tạo nhiều version trong các chuyển tiếp riêng."""
    values = tuple(
        action.get(name) for name in ("action_id", "creates_version_id", "ends_version_id")
    )
    if not isinstance(values[0], str) or any(
        value is not None and not isinstance(value, str) for value in values[1:]
    ):
        raise ValueError("Action thiếu định danh hoặc endpoint không hợp lệ")
    return values[0], values[1] or "", values[2] or ""


def _index_action_endpoints(rows: list[dict], label: str) -> dict[tuple[str, str, str], dict]:
    result = {}
    for row in rows:
        key = _action_endpoint_key(row)
        if key in result:
            raise ValueError(f"{label} có endpoint Action trùng: {key}")
        result[key] = row
    return result


def _load_selected(path: Path, key: str, selected: set[str] | None = None) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise TransitionPromotionError(f"invalid JSON at {path}:{line_number}") from error
            if not isinstance(row, dict):
                raise TransitionPromotionError(f"invalid record at {path}:{line_number}")
            if selected is None or row.get(key) in selected:
                rows.append(row)
    return rows


def _review_transition(
    transition: dict,
    action: dict,
    adjudication: dict,
    effectivity: dict,
    adjustments: list[dict],
) -> dict:
    """Trả về quyết định pháp lý thận trọng, độc lập với lựa chọn phạm vi của danh mục."""

    reasons = []
    replacement = transition.get("chain_status") == "CHAIN_READY_REPLACEMENT"
    addition = transition.get("chain_status") == "CHAIN_READY_ADDITION"
    repeal = transition.get("chain_status") == "CHAIN_READY_REPEAL"
    if not replacement and not repeal and not addition:
        reasons.append("TRANSITION_NOT_CHAIN_READY")
    target_status = transition.get("target_resolution_status")
    exact_document_end = (
        repeal
        and target_status == "EXACT_DOCUMENT_SCOPE"
        and transition.get("target_scope_kind") == "DOCUMENT"
        and transition.get("document_scope_operation") in {"REPEAL", "REPLACE"}
        and transition.get("action_type") == transition.get("document_scope_operation")
        and transition.get("reference_scope_complete") is True
    )
    exact_document_addition = (
        addition
        and target_status == "EXACT_DOCUMENT_ANCHOR"
        and transition.get("addition_anchor_kind") == "DOCUMENT"
        and transition.get("reference_scope_complete") is True
    )
    if (
        target_status != ("EXACT_ANCHOR_MATCH" if addition else "EXACT_UNIQUE")
        and not exact_document_end
        and not exact_document_addition
    ):
        reasons.append("PROVISION_TARGET_NOT_EXACT_UNIQUE")
    if replacement and transition.get("content_status") not in {
        "FULL_REPLACEMENT_EXTRACTED",
        "FULL_TEXT_REPLACEMENT_EXTRACTED",
    }:
        reasons.append("REPLACEMENT_CONTENT_NOT_COMPLETE")
    if repeal and transition.get("content_status") != "REPEAL_END_ONLY":
        reasons.append("REPEAL_CONTENT_STATUS_INVALID")
    if addition and (
        transition.get("action_type") != "ADD"
        or transition.get("content_status") != "FULL_ADDITION_EXTRACTED"
        or transition.get("predecessor_version_id") is not None
    ):
        reasons.append("ADDITION_GENESIS_INVALID")
    if not addition and not transition.get("predecessor_version_id"):
        reasons.append("PREDECESSOR_VERSION_MISSING")
    if (replacement or addition) != bool(transition.get("successor_version_id")):
        reasons.append("SUCCESSOR_VERSION_INCONSISTENT")

    source_action_id = transition.get("source_action_candidate_id")
    if action.get("subject_id") != source_action_id:
        reasons.append("ACTION_REVIEW_ITEM_MISMATCH")
    if (
        adjudication.get("subject_id") != source_action_id
        or adjudication.get("adjudication_id") != transition.get("source_adjudication_id")
        or adjudication.get("decision") != "VERIFIED"
    ):
        reasons.append("ACTION_ADJUDICATION_NOT_VERIFIED")

    review_evidence = adjudication.get("review_evidence") or {}
    if (
        review_evidence.get("artifact_id") != transition.get("artifact_id")
        or action.get("artifact_id") != transition.get("artifact_id")
        or review_evidence.get("artifact_locator") != transition.get("artifact_locator")
    ):
        reasons.append("ACTION_SOURCE_EVIDENCE_MISMATCH")

    document_id = (action.get("asserting_document") or {}).get("document_id")
    if effectivity.get("document_id") != document_id:
        reasons.append("EFFECTIVITY_DOCUMENT_MISMATCH")
    dates = effectivity.get("verified_dates") or []
    if effectivity.get("reconciliation_status") not in _SOURCE_DATE_STATUSES or len(dates) != 1:
        reasons.append("EFFECTIVITY_NOT_UNIQUE_VERIFIED")
    elif dates[0] != transition.get("effective_date"):
        reasons.append("ACTION_EFFECTIVE_DATE_MISMATCH")
    if not effectivity.get("evidence"):
        reasons.append("EFFECTIVITY_EVIDENCE_MISSING")
    if effectivity.get("reconciliation_status") == "VERIFIED_OFFICIAL_METADATA_DATE":
        evidence = effectivity.get("evidence") or []
        document = action.get("asserting_document") or {}
        metadata = evidence[0] if len(evidence) == 1 else {}
        artifact_id = metadata.get("artifact_id")
        if (
            metadata.get("source_evidence_kind") != "OFFICIAL_METADATA_ASSERTION"
            or metadata.get("verification_status") != "VERIFIED_SOURCE_ATTRIBUTE"
            or metadata.get("artifact_locator") != "$.data.effFrom"
            or metadata.get("source_attribute") != "effFrom"
            or not isinstance(artifact_id, str)
            or artifact_id != document.get("artifact_id")
            or metadata.get("source_assertion_id")
            != _stable_id("assertion", artifact_id, "$.data.effFrom")
            or metadata.get("normalized_value") != transition.get("effective_date")
            or document.get("effective_from_asserted") != transition.get("effective_date")
            or _date(metadata.get("source_value")) != transition.get("effective_date")
            or not isinstance(metadata.get("artifact_sha256"), str)
            or len(metadata["artifact_sha256"]) != 64
        ):
            reasons.append("OFFICIAL_METADATA_DATE_EVIDENCE_INVALID")

    expected = set()
    if not addition and transition.get("predecessor_effectivity_status") != "NEVER_EFFECTIVE":
        expected.add(
            (
                transition.get("predecessor_version_id"),
                "END_AT",
                None,
                transition.get("effective_date"),
                "UNCHANGED",
                "KNOWN",
            )
        )
    if replacement or addition:
        expected.add(
            (
                transition.get("successor_version_id"),
                "START_AT",
                transition.get("effective_date"),
                None,
                "KNOWN",
                "UNKNOWN",
            )
        )
    actual = {
        (
            item.get("version_id"),
            item.get("adjustment_type"),
            item.get("valid_from"),
            item.get("valid_to"),
            item.get("start_bound_state"),
            item.get("end_bound_state"),
        )
        for item in adjustments
        if item.get("transition_candidate_id") == transition.get("transition_candidate_id")
    }
    adjustment_rows = [
        (
            item.get("version_id"),
            item.get("adjustment_type"),
            item.get("valid_from"),
            item.get("valid_to"),
            item.get("start_bound_state"),
            item.get("end_bound_state"),
        )
        for item in adjustments
        if item.get("transition_candidate_id") == transition.get("transition_candidate_id")
    ]
    if len(adjustment_rows) != len(set(adjustment_rows)):
        reasons.append("DUPLICATE_INTERVAL_ADJUSTMENTS")
    if actual != expected:
        reasons.append("INTERVAL_ADJUSTMENTS_INCONSISTENT")

    decision = "NEEDS_REVIEW" if reasons else "VERIFIED"
    return {
        "promotion_decision_id": _stable_id(
            "transition-promotion-decision", transition["transition_candidate_id"]
        ),
        "transition_candidate_id": transition["transition_candidate_id"],
        "action_id": transition.get("action_id"),
        "legal_transition_decision": decision,
        "reason_codes": reasons or ["OFFICIAL_ACTION_EFFECTIVITY_CHAIN_VERIFIED"],
        "action_adjudication_id": adjudication.get("adjudication_id"),
        "effectivity_adjudication_ids": sorted(
            item["adjudication_id"]
            for item in effectivity.get("evidence", [])
            if isinstance(item.get("adjudication_id"), str)
        ),
        "effectivity_source_assertion_ids": sorted(
            item["source_assertion_id"]
            for item in effectivity.get("evidence", [])
            if isinstance(item.get("source_assertion_id"), str)
        ),
        "catalog_selection_reason": action.get("selection_reason"),
        "catalog_selection_basis": action.get("selection_basis"),
        "labor_domain_status": "REQUIRES_SEPARATE_SOURCE_REVIEW",
        "normative_transition_eligible": decision == "VERIFIED",
    }


def _unique_by(rows: list[dict], key: str) -> dict[str, dict]:
    indexed = {}
    for row in rows:
        value = row.get(key)
        if not isinstance(value, str) or value in indexed:
            raise TransitionPromotionError(f"invalid or duplicate {key}: {value}")
        indexed[value] = row
    return indexed


def _drop_legacy_fields(row: dict) -> dict:
    """Không sao chép cờ tiến trình/gold cũ từ input migration sang output."""
    return {key: value for key, value in row.items() if key not in _LEGACY_FIELDS}


def _materialize(
    decisions: list[dict],
    transitions: list[dict],
    successor_candidates: list[dict],
    adjustments: list[dict],
    base_intervals: list[dict],
    legislative_actions: list[dict],
) -> tuple[list[dict], list[dict], list[dict]]:
    """Hiện thực hóa các phiên bản đã xác minh, khoảng nửa mở và hành vi pháp lý."""

    transition_by_id = _unique_by(transitions, "transition_candidate_id")
    successors = _unique_by(successor_candidates, "version_id")
    base_by_version = _unique_by(base_intervals, "version_id")
    actions_by_id = _unique_by(legislative_actions, "action_id")

    verified = [
        transition_by_id[decision["transition_candidate_id"]]
        for decision in decisions
        if decision["legal_transition_decision"] == "VERIFIED"
    ]
    creators: dict[str, set[str]] = {}
    for transition in verified:
        successor_id = transition.get("successor_version_id")
        source_action_id = transition.get("source_action_candidate_id")
        if isinstance(successor_id, str) and isinstance(source_action_id, str):
            creators.setdefault(successor_id, set()).add(source_action_id)
    versions = {}
    actions = []
    for transition in verified:
        predecessor_id = transition["predecessor_version_id"]
        successor_id = transition.get("successor_version_id")
        if successor_id:
            candidate = successors.get(successor_id)
            if candidate is None:
                raise TransitionPromotionError(f"missing successor version: {successor_id}")
            candidate = _drop_legacy_fields(candidate)
            if candidate.get("provision_id") != transition.get("provision_id"):
                raise TransitionPromotionError(f"successor provision mismatch: {successor_id}")
            text = candidate.get("text_normalized")
            content_hash = candidate.get("content_hash")
            if not isinstance(text, str) or not text or not isinstance(content_hash, str):
                raise TransitionPromotionError(f"successor content is incomplete: {successor_id}")
            if hashlib.sha256(text.encode()).hexdigest() != content_hash:
                raise TransitionPromotionError(f"successor content hash mismatch: {successor_id}")
            if (
                successor_id.startswith("provision-version:")
                and _stable_id("provision-version", candidate["provision_id"], content_hash)
                != successor_id
            ):
                raise TransitionPromotionError(f"successor version id mismatch: {successor_id}")
            if not isinstance(candidate.get("evidence"), list) or not candidate["evidence"]:
                raise TransitionPromotionError(f"successor evidence is missing: {successor_id}")
            promoted = candidate | {
                "version_kind": "ADDING_SOURCE_NEW_PROVISION"
                if transition.get("action_type") == "ADD"
                else "AMENDING_SOURCE_TEXT_REPLACEMENT"
                if transition.get("content_status") == "FULL_TEXT_REPLACEMENT_EXTRACTED"
                else "AMENDING_SOURCE_FULL_REPLACEMENT",
                "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
                "normative_transition_eligible": True,
            }
            if "evidence" in candidate:
                promoted["evidence"] = [
                    evidence
                    for evidence in candidate["evidence"]
                    if evidence.get("source_action_candidate_id")
                    in creators.get(successor_id, set())
                ]
                if not promoted["evidence"]:
                    raise TransitionPromotionError(
                        f"successor version lacks creator evidence: {successor_id}"
                    )
            versions[successor_id] = promoted

        source_action = actions_by_id.get(transition["action_id"])
        if source_action is None:
            raise TransitionPromotionError(f"missing legislative action: {transition['action_id']}")
        source_action = _drop_legacy_fields(source_action)
        actions.append(
            source_action
            | {
                "creates_version_id": successor_id,
                "ends_version_id": predecessor_id,
                "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
                "normative_graph_eligible": True,
            }
        )

    intervals = []
    by_provision: dict[str, list[dict]] = {}
    for transition in verified:
        by_provision.setdefault(transition["provision_id"], []).append(transition)

    def add_interval(
        version_id: str,
        valid_from: str,
        valid_to: str | None,
        start_action_id: str | None,
        start_provision_id: str | None,
        end_action_id: str | None,
    ) -> None:
        if valid_to is not None and valid_from >= valid_to:
            raise TransitionPromotionError(f"non-positive interval for {version_id}")
        end_state = "KNOWN" if valid_to is not None else "UNKNOWN"
        intervals.append(
            {
                "interval_id": _stable_id(
                    "normative-effectivity-interval", version_id, valid_from, valid_to or "UNKNOWN"
                ),
                "version_id": version_id,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "start_bound_state": "KNOWN",
                "end_bound_state": end_state,
                "legal_basis_start_action_id": start_action_id,
                "legal_basis_start_provision_id": start_provision_id,
                "legal_basis_end_action_id": end_action_id,
                "verification_status": (
                    "VERIFIED_BOUNDED" if end_state == "KNOWN" else "VERIFIED_START_END_UNKNOWN"
                ),
                "normative_transition_eligible": True,
            }
        )

    for provision_id, events in sorted(by_provision.items()):
        events.sort(key=lambda row: (row["effective_date"], row["action_id"]))
        if events[0].get("chain_status") == "CHAIN_READY_ADDITION":
            if events[0]["predecessor_version_id"] is not None:
                raise TransitionPromotionError(f"invalid addition genesis: {provision_id}")
            event = events[0]
            current_version_id = event["successor_version_id"]
            current_start = event["effective_date"]
            start_action_id, start_provision_id = event["action_id"], None
            events = events[1:]
        else:
            current_version_id = events[0]["predecessor_version_id"]
            base = base_by_version.get(current_version_id)
            if (
                base is None
                or base.get("start_bound_state") != "KNOWN"
                or not isinstance(base.get("valid_from"), str)
            ):
                raise TransitionPromotionError(f"missing known base interval for {provision_id}")
            current_start = base["valid_from"]
            first_effective_date = events[0]["effective_date"]
            if isinstance(base.get("valid_to"), str) and first_effective_date > base["valid_to"]:
                raise TransitionPromotionError(
                    f"transition starts after known base end: {provision_id}"
                )
            start_action_id = None
            start_provision_id = base.get("legal_basis_provision_id")
        for event in events:
            if event["predecessor_version_id"] != current_version_id:
                raise TransitionPromotionError(f"broken promoted chain for {provision_id}")
            if event.get("predecessor_effectivity_status") == "NEVER_EFFECTIVE":
                if current_start != event["effective_date"]:
                    raise TransitionPromotionError(
                        f"invalid never-effective predecessor for {provision_id}"
                    )
            else:
                add_interval(
                    current_version_id,
                    current_start,
                    event["effective_date"],
                    start_action_id,
                    start_provision_id,
                    event["action_id"],
                )
            current_version_id = event.get("successor_version_id")
            current_start = event["effective_date"]
            start_action_id = event["action_id"]
            start_provision_id = None
            if current_version_id is None:
                break
        if current_version_id is not None:
            add_interval(
                current_version_id,
                current_start,
                None,
                start_action_id,
                start_provision_id,
                None,
            )
    return (
        [versions[key] for key in sorted(versions)],
        sorted(intervals, key=lambda row: (row["version_id"], row["valid_from"])),
        sorted(actions, key=lambda row: row["action_id"]),
    )


def _atomic_outputs(output_dir: Path, output_rows: dict[str, list[dict]]) -> None:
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


def promote_transitions(
    adjudication_dir: str | Path,
    reconstruction_dir: str | Path,
    transitions_dir: str | Path,
    output_dir: str | Path,
    *,
    review_resolution_path: str | Path | None = None,
) -> dict:
    """Rà soát mọi chuyển tiếp sẵn sàng theo chuỗi và ghi các kết quả hiện thực hóa đã xác minh nguồn."""

    started_at = _utc_now()
    adjudication_dir = Path(adjudication_dir)
    reconstruction_dir = Path(reconstruction_dir)
    transitions_dir = Path(transitions_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    transition_run = _run(transitions_dir / "run.json", "transition run")
    reconstruction_run = _run(reconstruction_dir / "run.json", "reconstruction run")
    adjudication_run = _run(adjudication_dir / "run.json", "adjudication run")
    decision_run = _run(adjudication_dir / "decision_run.json", "adjudication decision run")
    catalog_sha256 = transition_run.get("catalog_sha256")
    scope_config_sha256 = reconstruction_run.get("scope_config_sha256")
    if not isinstance(catalog_sha256, str) or {
        reconstruction_run.get("catalog_sha256"),
        adjudication_run.get("catalog_sha256"),
    } != {catalog_sha256}:
        raise TransitionPromotionError("promotion inputs do not share one catalog snapshot")
    if not isinstance(scope_config_sha256, str) or scope_config_sha256 != adjudication_run.get(
        "scope_config_sha256"
    ):
        raise TransitionPromotionError("promotion inputs do not share one scope configuration")
    resolution = (
        load_resolution(
            review_resolution_path,
            snapshot_cutoff=transition_run["snapshot_cutoff"],
            catalog_sha256=catalog_sha256,
        )
        if review_resolution_path is not None
        else None
    )

    input_checksums = {}
    for name in _TRANSITION_OUTPUTS:
        input_checksums[f"transition_{name}"] = _verified_output(
            transitions_dir, transition_run, name
        )
    for name in _RECONSTRUCTION_INPUTS:
        checksum = _verified_output(reconstruction_dir, reconstruction_run, name)
        if transition_run.get("inputs", {}).get(f"reconstruction_{name}") != checksum:
            raise TransitionPromotionError(f"transition run does not match reconstruction {name}")
        input_checksums[f"reconstruction_{name}"] = checksum
    coverage_checksum = transition_run.get("inputs", {}).get("reconstruction_action_coverage.jsonl")
    if isinstance(coverage_checksum, str):
        if reconstruction_run.get("inputs", {}).get("action_coverage.jsonl") != coverage_checksum:
            raise TransitionPromotionError(
                "transition run does not match reconstruction action coverage"
            )
        input_checksums["reconstruction_action_coverage.jsonl"] = coverage_checksum

    queue_sha256 = _verified_output(
        adjudication_dir, adjudication_run, "priority_review_queue.jsonl"
    )
    adjudications_sha256 = _verified_output(adjudication_dir, decision_run, "adjudications.jsonl")
    if (
        decision_run.get("queue_sha256") != queue_sha256
        or transition_run.get("inputs", {}).get("adjudication_queue") != queue_sha256
        or transition_run.get("inputs", {}).get("adjudication_adjudications.jsonl")
        != adjudications_sha256
    ):
        raise TransitionPromotionError("transition run does not match adjudication inputs")
    input_checksums["adjudication_queue"] = queue_sha256
    input_checksums["adjudication_adjudications.jsonl"] = adjudications_sha256

    transitions = [
        row
        for row in _load_selected(
            transitions_dir / "provision_transition_candidates.jsonl",
            "transition_candidate_id",
        )
        if row.get("chain_status")
        in {"CHAIN_READY_REPLACEMENT", "CHAIN_READY_REPEAL", "CHAIN_READY_ADDITION"}
    ]
    transition_ids = {row["transition_candidate_id"] for row in transitions}
    source_action_ids = {row["source_action_candidate_id"] for row in transitions}
    action_ids = {row["action_id"] for row in transitions}
    version_ids = {
        version_id
        for row in transitions
        for version_id in (row.get("predecessor_version_id"), row.get("successor_version_id"))
        if isinstance(version_id, str)
    }
    successor_ids = {
        row["successor_version_id"]
        for row in transitions
        if isinstance(row.get("successor_version_id"), str)
    }

    adjustments = _load_selected(
        transitions_dir / "interval_adjustment_candidates.jsonl",
        "transition_candidate_id",
        transition_ids,
    )
    successors = _load_selected(
        transitions_dir / "successor_version_candidates.jsonl", "version_id", successor_ids
    )
    action_items = _load_selected(
        adjudication_dir / "priority_review_queue.jsonl", "subject_id", source_action_ids
    )
    adjudications = _load_selected(
        adjudication_dir / "adjudications.jsonl", "subject_id", source_action_ids
    )
    action_item_by_id = _unique_by(action_items, "subject_id")
    adjudication_by_id = _unique_by(adjudications, "subject_id")
    document_ids = {
        row.get("asserting_document", {}).get("document_id") for row in action_items
    } - {None}
    effectivity_rows = _load_selected(
        reconstruction_dir / "document_effectivity.jsonl", "document_id", document_ids
    )
    effectivity_by_document = _unique_by(effectivity_rows, "document_id")
    base_intervals = _load_selected(
        reconstruction_dir / "effectivity_intervals.jsonl", "version_id", version_ids
    )
    legislative_actions = _load_selected(
        reconstruction_dir / "legislative_actions.jsonl", "action_id", action_ids
    )
    adjustments_by_transition: dict[str, list[dict]] = {}
    for row in adjustments:
        adjustments_by_transition.setdefault(row["transition_candidate_id"], []).append(row)

    decisions = []
    for transition in transitions:
        source_action_id = transition["source_action_candidate_id"]
        action = action_item_by_id.get(source_action_id, {})
        document_id = action.get("asserting_document", {}).get("document_id")
        decisions.append(
            _review_transition(
                transition,
                action,
                adjudication_by_id.get(source_action_id, {}),
                effectivity_by_document.get(document_id, {}),
                adjustments_by_transition.get(transition["transition_candidate_id"], []),
            )
        )
    decisions.sort(key=lambda row: row["transition_candidate_id"])
    if resolution is not None:
        try:
            apply_owned_resolutions(
                decisions,
                resolution,
                "promotion",
                case_fields={"TRANSITION_PROMOTION": ("transition_candidate_id",)},
                positive_predicates={
                    "TRANSITION_PROMOTION": lambda row: (
                        row.get("legal_transition_decision") == "VERIFIED"
                    )
                },
                case_types={"TRANSITION_PROMOTION"},
            )
        except ReviewResolutionError as error:
            raise TransitionPromotionError(str(error)) from error
    versions, intervals, actions = _materialize(
        decisions,
        transitions,
        successors,
        adjustments,
        base_intervals,
        legislative_actions,
    )
    output_rows = {
        "transition_promotion_decisions.jsonl": decisions,
        "normative_provision_versions.jsonl": versions,
        "normative_effectivity_intervals.jsonl": intervals,
        "normative_legislative_actions.jsonl": actions,
    }
    _atomic_outputs(output_dir, output_rows)

    counts = Counter(
        f"legal_transition_decision:{row['legal_transition_decision']}" for row in decisions
    )
    counts.update(
        {
            "transition_promotion_decisions": len(decisions),
            "normative_provision_versions": len(versions),
            "normative_effectivity_intervals": len(intervals),
            "normative_legislative_actions": len(actions),
        }
    )
    run = {
        "schema_version": 1,
        "transition_promotion_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": transition_run.get("snapshot_cutoff"),
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": scope_config_sha256,
        "inputs": {
            **dict(sorted(input_checksums.items())),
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
    parser.add_argument("adjudication_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("transitions_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--review-resolution")
    args = parser.parse_args(argv)
    try:
        result = promote_transitions(
            args.adjudication_dir,
            args.reconstruction_dir,
            args.transitions_dir,
            args.output_dir,
            review_resolution_path=args.review_resolution,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
