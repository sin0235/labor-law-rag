import csv
import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from labor_law_rag.temporal.manual_double_review import (
    _REVIEW_FIELDS,
    _REVIEWER_FIELDS,
    _case_checksum,
)
from labor_law_rag.temporal.normative_closure import (
    NormativeClosureError,
    _audit_selection_stratum,
    _review_decision_is_applied,
    _review_packet_template_sha256,
    _verify_resolution_evidence,
    _verify_review_decisions_applied,
    reconcile_manual_review,
    seal_normative_snapshot,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_csv(path: Path, fieldnames: Sequence[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _review_packet(
    tmp_path: Path,
    decisions: tuple[str, str],
    *,
    resolution: bool,
    audit_scope: str = "CRITICAL_DECISION",
    existing_decision: str = "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
    include_source_evidence: bool = True,
    case_type: str = "DOMAIN_SCOPE_END_BOUND",
    allowed_decisions: str = "VERIFIED_END_BOUND | REVIEWED_NO_DIRECT_END_BOUND_FOUND",
) -> tuple:
    fields = list(_REVIEW_FIELDS)
    master_path = tmp_path / "master.csv"
    master_fields = [
        "snapshot_cutoff",
        "review_case_id",
        "case_type",
        "requires_user_decision",
        "review_status",
        "priority",
        "reason_code",
        "workflow_action",
        "allowed_decisions",
        "existing_decision",
        "normative_graph_eligible",
    ]
    _write_csv(
        master_path,
        master_fields,
        [
            {
                "snapshot_cutoff": "2026-09-04",
                "review_case_id": "CASE-1",
                "case_type": case_type,
                "requires_user_decision": "true",
                "review_status": "UNREVIEWED",
                "priority": "CRITICAL",
                "reason_code": "UNKNOWN_END_BOUND",
                "workflow_action": "REVIEW_OFFICIAL_TEMPORAL_CONFLICT",
                "allowed_decisions": allowed_decisions,
                "existing_decision": existing_decision,
                "normative_graph_eligible": "false",
            }
        ],
    )
    master_hash = _sha256(master_path)
    catalog_path = tmp_path / "data/processed/expand/2026-09-04/offline/catalog/expanded.json"
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_text('{"snapshot_cutoff":"2026-09-04"}\n', encoding="utf-8")
    catalog_hash = _sha256(catalog_path)
    artifact_path = tmp_path / "data/raw/vbpl/2026-09-04/law1.txt"
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    source_span = "Văn bản xác nhận mốc hiệu lực."
    artifact_path.write_text(source_span, encoding="utf-8")
    artifact_sha256 = _sha256(artifact_path)
    manifest_path = tmp_path / "data/manifests/expand/official_sources_2026-09-04.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(
            {
                "snapshot_cutoff": "2026-09-04",
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_hash,
                "artifacts": [
                    {
                        "artifact_key": "vbpl-1",
                        "sha256": artifact_sha256,
                        "source_url": "https://vbpl.vn/law1",
                        "storage_path": artifact_path.relative_to(tmp_path).as_posix(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    common: dict[str, Any] = {
        "review_batch_id": "BATCH-1",
        "master_sha256": master_hash,
        "snapshot_cutoff": "2026-09-04",
        "review_case_id": "CASE-1",
        "case_type": case_type,
        "source_version_id": "version-1",
        "priority": "CRITICAL",
        "reason_code": "UNKNOWN_END_BOUND",
        "workflow_action": "REVIEW_OFFICIAL_TEMPORAL_CONFLICT",
        "audit_scope": audit_scope,
        "selection_stratum": (
            "END_BOUND::DOMAIN_SCOPE_END_BOUND::UNKNOWN_END_BOUND"
            if audit_scope == "QUALITY_CONTROL_SAMPLE"
            else "base-rule:8f790a"
            if audit_scope == "BASE_RULE_AUDIT_SAMPLE"
            else ""
        ),
        "allowed_decisions": allowed_decisions,
        "normative_graph_eligible": "false",
        "identity_check": "PASS",
        "artifact_checksum_check": "PASS",
        "locator_and_span_check": "PASS",
        "temporal_scope_check": "PASS",
        "independent_basis": "Đối chiếu span nguồn chính thức.",
        "additional_official_source_urls": "",
        "reviewed_at": "2026-09-24T12:00:00Z",
    }
    if case_type == "BASE_RULE_AUDIT":
        common["target_document_number"] = None
        common["target_document_title"] = None
        common["source_span_start"] = 0
        common["source_span_end"] = len(source_span)
    if include_source_evidence:
        common |= {
            "artifact_key": "vbpl-1",
            "artifact_sha256": artifact_sha256,
            "official_source_url": "https://vbpl.vn/law1",
            "storage_path": artifact_path.relative_to(tmp_path).as_posix(),
            "artifact_locator": "content.txt",
            "source_span_start": "0",
            "source_span_end": str(len(source_span)),
            "source_span_text": source_span,
        }
    reviewer_paths = []
    output_hashes = {}
    for slot, decision in zip(("A", "B"), decisions, strict=True):
        path = tmp_path / f"reviewer_{slot}.csv"
        row = common | {
            "reviewer_slot": slot,
        }
        row["case_checksum"] = _case_checksum(row)
        template_row = row | {field: "" for field in _REVIEWER_FIELDS}
        template_path = tmp_path / f"template_{slot}.csv"
        _write_csv(template_path, fields, [template_row])
        output_hashes[path.name] = _sha256(template_path)
        reviewed_row = template_row | {
            "reviewer_name": f"Reviewer {slot}",
            "identity_check": "PASS",
            "artifact_checksum_check": "PASS",
            "locator_and_span_check": "PASS",
            "temporal_scope_check": "PASS",
            "independent_decision": decision,
            "independent_basis": "Đối chiếu span nguồn chính thức.",
            "reviewed_at": "2026-09-24T12:00:00Z",
        }
        _write_csv(path, fields, [reviewed_row])
        reviewer_paths.append(path)
    pre_gate_path = tmp_path / "pre_gate.json"
    pre_gate_path.write_text(
        json.dumps(
            {
                "status": "READY_FOR_MANUAL_REVIEW",
                "snapshot_cutoff": "2026-09-04",
                "catalog_path": catalog_path.relative_to(tmp_path).as_posix(),
                "catalog_sha256": catalog_hash,
                "inputs": {
                    "source_manifest": {
                        "path": manifest_path.relative_to(tmp_path).as_posix(),
                        "sha256": _sha256(manifest_path),
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    run_path = tmp_path / "double_review_run.json"
    run_path.write_text(
        json.dumps(
            {
                "status": "READY_FOR_INDEPENDENT_REVIEW",
                "snapshot_cutoff": "2026-09-04",
                "master_csv": "master.csv",
                "master_sha256": master_hash,
                "review_batch_id": "BATCH-1",
                "case_set_sha256": hashlib.sha256(b"CASE-1").hexdigest(),
                "catalog_sha256": catalog_hash,
                "reconciliation_report": "pre_gate.json",
                "reconciliation_sha256": _sha256(pre_gate_path),
                "output_sha256": output_hashes,
            }
        ),
        encoding="utf-8",
    )
    decisions_path = None
    if resolution:
        decisions_path = tmp_path / "decisions.csv"
        _write_csv(
            decisions_path,
            [
                "review_case_id",
                "case_checksum",
                "final_decision",
                "decision_basis",
                "decided_at",
                "reviewer",
            ],
            [
                {
                    "review_case_id": "CASE-1",
                    "case_checksum": _case_checksum(
                        common
                        | {
                            "reviewer_slot": "A",
                            "reviewer_name": "Trần Phúc Toàn",
                            "independent_decision": decisions[0],
                        }
                    ),
                    "final_decision": "VERIFIED_END_BOUND",
                    "decision_basis": "Hai nguồn chính thức xác nhận ngày.",
                    "decided_at": "2026-09-24T13:00:00Z",
                    "reviewer": "Trần Phúc Toàn",
                }
            ],
        )
    return master_path, run_path, reviewer_paths, decisions_path


def test_reconcile_manual_review_accepts_agreement_and_hashes_inputs(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path, ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"), resolution=False
    )

    result = reconcile_manual_review(
        master,
        run,
        reviewers[0],
        reviewers[1],
        tmp_path / "resolution",
        project_root=tmp_path,
    )

    assert result["status"] == "SUCCEEDED"
    row = json.loads((tmp_path / "resolution" / "review_resolution.jsonl").read_text())
    assert row["final_decision"] == "VERIFIED_END_BOUND"
    assert row["decision_source"] == "INDEPENDENT_AGREEMENT"
    assert row["reviewers"] == ["Reviewer A", "Reviewer B"]
    assert row["decided_at"] == "2026-09-24T12:00:00+00:00"


def test_reconcile_accepts_legacy_gold_column_without_propagating_it(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path, ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"), resolution=False
    )
    legacy_field = "normative" + "_gold_eligible"
    run_data = json.loads(run.read_text(encoding="utf-8"))
    for path in reviewers:
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            row[legacy_field] = "false"
        _write_csv(path, list(rows[0]), rows)
    run_data["output_sha256"] = {
        path.name: _review_packet_template_sha256(
            list(csv.DictReader(path.open(encoding="utf-8", newline="")))
        )
        for path in reviewers
    }
    run.write_text(json.dumps(run_data), encoding="utf-8")

    result = reconcile_manual_review(
        master,
        run,
        reviewers[0],
        reviewers[1],
        tmp_path / "resolution",
        project_root=tmp_path,
    )

    assert result["status"] == "SUCCEEDED"
    assert legacy_field not in json.loads(
        (tmp_path / "resolution" / "review_resolution.jsonl").read_text()
    )


def test_reconcile_accepts_base_rule_json_values_serialized_through_csv(tmp_path: Path) -> None:
    master, run, reviewer_paths, _ = _review_packet(
        tmp_path,
        ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"),
        resolution=False,
    )
    packet_rows = []
    for path in reviewer_paths:
        with path.open(encoding="utf-8", newline="") as handle:
            packet_rows.append(list(csv.DictReader(handle)))
    base_row = dict(packet_rows[0][0])
    base_row.update(
        {
            "review_case_id": "BASE-1",
            "case_type": "BASE_RULE_AUDIT",
            "audit_scope": "BASE_RULE_AUDIT_SAMPLE",
            "selection_stratum": "base-rule:8f790a",
            "allowed_decisions": "VERIFIED | NEEDS_SOURCE",
            "independent_decision": "VERIFIED",
            "target_document_number": "",
            "target_document_title": "",
            "reviewer_slot": "A",
        }
    )
    base_row["case_checksum"] = _case_checksum(base_row)
    base_json = {
        key: value
        for key, value in base_row.items()
        if key not in {"review_batch_id", "reviewer_slot", "review_order", "master_sha256"}
    }
    base_json.update(
        {
            "target_document_number": None,
            "target_document_title": None,
            "source_span_start": 0,
            "source_span_end": len(base_row["source_span_text"]),
        }
    )
    base_dir = tmp_path / "base_rule"
    base_dir.mkdir()
    base_json_path = base_dir / "base_rule_review_cases.jsonl"
    base_json_path.write_text(json.dumps(base_json) + "\n", encoding="utf-8")
    base_run_path = base_dir / "run.json"
    base_run_path.write_text(
        json.dumps(
            {
                "status": "READY_FOR_DOUBLE_REVIEW",
                "source_decisions_blinded": True,
                "counts": {"base_rule_review_cases": 1},
                "output_sha256": {
                    base_json_path.name: _sha256(base_json_path),
                },
            }
        ),
        encoding="utf-8",
    )

    for slot, rows in zip(("A", "B"), packet_rows, strict=True):
        reviewer_base_row = dict(rows[0])
        reviewer_base_row.update(
            {
                "review_case_id": "BASE-1",
                "case_type": "BASE_RULE_AUDIT",
                "audit_scope": "BASE_RULE_AUDIT_SAMPLE",
                "selection_stratum": "base-rule:8f790a",
                "allowed_decisions": "VERIFIED | NEEDS_SOURCE",
                "independent_decision": "VERIFIED",
            }
        )
        reviewer_base_row["case_checksum"] = _case_checksum(reviewer_base_row)
        rows.append(reviewer_base_row)
        _write_csv(reviewer_paths[0 if slot == "A" else 1], _REVIEW_FIELDS, rows)

    run_data = json.loads(run.read_text(encoding="utf-8"))
    run_data["base_rule_review"] = {
        "path": "base_rule",
        "run_sha256": _sha256(base_run_path),
    }
    run_data["case_set_sha256"] = hashlib.sha256(b"BASE-1\nCASE-1").hexdigest()
    run_data["output_sha256"] = {
        path.name: _review_packet_template_sha256(
            list(csv.DictReader(path.open(encoding="utf-8", newline="")))
        )
        for path in reviewer_paths
    }
    run.write_text(json.dumps(run_data), encoding="utf-8")

    result = reconcile_manual_review(
        master,
        run,
        reviewer_paths[0],
        reviewer_paths[1],
        tmp_path / "resolution",
        project_root=tmp_path,
    )

    assert result["status"] == "SUCCEEDED"


def test_reconcile_manual_review_requires_human_resolution_for_disagreement(
    tmp_path: Path,
) -> None:
    master, run, reviewers, decisions = _review_packet(
        tmp_path,
        ("VERIFIED_END_BOUND", "REVIEWED_NO_DIRECT_END_BOUND_FOUND"),
        resolution=True,
    )

    result = reconcile_manual_review(
        master,
        run,
        reviewers[0],
        reviewers[1],
        tmp_path / "resolution",
        decisions_path=decisions,
        project_root=tmp_path,
    )

    assert result["status"] == "SUCCEEDED"
    row = json.loads((tmp_path / "resolution" / "review_resolution.jsonl").read_text())
    assert row["final_decision"] == "VERIFIED_END_BOUND"
    assert row["decision_source"] == "HUMAN_RECONCILIATION"
    assert row["reviewer"] == "Trần Phúc Toàn"
    assert row["reviewers"] == ["Trần Phúc Toàn"]
    assert row["decided_at"] == "2026-09-24T13:00:00Z"
    assert decisions.relative_to(tmp_path).as_posix() in result["input_hashes"]


def test_reconcile_requires_distinct_independent_reviewers(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path, ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"), resolution=False
    )
    with reviewers[1].open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0]["reviewer_name"] = "Reviewer A"
    _write_csv(reviewers[1], list(rows[0]), rows)

    try:
        reconcile_manual_review(
            master, run, reviewers[0], reviewers[1], tmp_path / "resolution", project_root=tmp_path
        )
    except NormativeClosureError as error:
        assert "độc lập" in str(error)
    else:
        raise AssertionError("expected reconciliation to reject a reused reviewer")


def test_reconcile_rejects_added_packet_input_column(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path, ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"), resolution=False
    )
    with reviewers[0].open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0]["unlocked_source"] = "https://example.test/changed"
    _write_csv(reviewers[0], list(rows[0]), rows)

    with pytest.raises(NormativeClosureError, match="cột packet reviewer A"):
        reconcile_manual_review(
            master, run, reviewers[0], reviewers[1], tmp_path / "resolution", project_root=tmp_path
        )


def test_reconcile_rejects_changed_case_checksum(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path, ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"), resolution=False
    )
    with reviewers[0].open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0]["case_checksum"] = "0" * 64
    _write_csv(reviewers[0], list(rows[0]), rows)

    with pytest.raises(NormativeClosureError, match="checksum packet reviewer A"):
        reconcile_manual_review(
            master, run, reviewers[0], reviewers[1], tmp_path / "resolution", project_root=tmp_path
        )


def test_reconcile_rejects_changed_pre_review_gate_hash(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path, ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"), resolution=False
    )
    run_data = json.loads(run.read_text(encoding="utf-8"))
    gate_path = tmp_path / run_data["reconciliation_report"]
    gate_data = json.loads(gate_path.read_text(encoding="utf-8"))
    gate_data["status"] = "BLOCKED_FOR_RECONCILIATION"
    gate_path.write_text(json.dumps(gate_data), encoding="utf-8")

    output_dir = tmp_path / "resolution"
    with pytest.raises(NormativeClosureError, match="pre-review gate không khớp packet run"):
        reconcile_manual_review(
            master, run, reviewers[0], reviewers[1], output_dir, project_root=tmp_path
        )

    assert not output_dir.exists()


def test_reconcile_rejects_timestamp_without_utc_timezone(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path, ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"), resolution=False
    )
    with reviewers[0].open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0]["reviewed_at"] = "2026-09-24T12:00:00+07:00"
    _write_csv(reviewers[0], list(rows[0]), rows)

    with pytest.raises(NormativeClosureError, match="phải có múi giờ UTC"):
        reconcile_manual_review(
            master, run, reviewers[0], reviewers[1], tmp_path / "resolution", project_root=tmp_path
        )


def test_reconcile_records_changed_audit_without_expansion(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path,
        ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"),
        resolution=False,
        audit_scope="QUALITY_CONTROL_SAMPLE",
    )
    result = reconcile_manual_review(
        master, run, reviewers[0], reviewers[1], tmp_path / "resolution", project_root=tmp_path
    )

    assert result["status"] == "SUCCEEDED"
    assert result["expansion_strata"] == []
    assert result["expansion_stratum_case_ids"] == []
    assert result["counts"]["expansion_required"] == 0
    assert result["qc_diagnostics"][0]["decision_changed"] is True
    assert result["normative_promotion_authorized"] is False


def test_reconcile_records_failed_audit_check_without_expansion(tmp_path: Path) -> None:
    master, run, reviewers, decisions = _review_packet(
        tmp_path,
        ("VERIFIED_END_BOUND", "VERIFIED_END_BOUND"),
        resolution=True,
        audit_scope="QUALITY_CONTROL_SAMPLE",
        existing_decision="VERIFIED_END_BOUND",
    )
    with reviewers[0].open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0]["artifact_checksum_check"] = "FAIL"
    _write_csv(reviewers[0], list(rows[0]), rows)

    result = reconcile_manual_review(
        master,
        run,
        reviewers[0],
        reviewers[1],
        tmp_path / "resolution",
        decisions_path=decisions,
        project_root=tmp_path,
    )

    assert result["status"] == "SUCCEEDED"
    assert result["expansion_strata"] == []
    assert result["expansion_stratum_case_ids"] == []
    assert result["qc_diagnostics"][0]["failed_checks"] == ["artifact_checksum_check"]
    assert result["qc_diagnostics"][0]["upstream_error_confirmed"] is False


def test_base_rule_audit_keeps_opaque_stratum_for_diagnostics() -> None:
    row = {
        "case_type": "BASE_RULE_AUDIT",
        "selection_stratum": "base-rule:8f790a",
    }

    assert _audit_selection_stratum(row) == "base-rule:8f790a"


def test_base_rule_audit_rejection_does_not_require_full_stratum_review(tmp_path: Path) -> None:
    master, run, reviewers, _ = _review_packet(
        tmp_path,
        ("REJECTED", "REJECTED"),
        resolution=False,
        audit_scope="BASE_RULE_AUDIT_SAMPLE",
        existing_decision="",
        case_type="BASE_RULE_AUDIT",
        allowed_decisions="VERIFIED | REJECTED | NEEDS_SOURCE | CONFLICT",
    )

    result = reconcile_manual_review(
        master, run, reviewers[0], reviewers[1], tmp_path / "resolution", project_root=tmp_path
    )

    assert result["status"] == "SUCCEEDED"
    assert result["expansion_strata"] == []
    assert result["expansion_scope_complete"] is True
    assert result["qc_diagnostics"] == []


def test_end_bound_resolution_cannot_be_applied_by_review_status_alone() -> None:
    assert not _review_decision_is_applied(
        "RECONSTRUCTION_END_BOUND",
        "VERIFIED_END_BOUND",
        [
            {
                "review_status": "VERIFIED_END_BOUND",
                "end_bound_state": "UNKNOWN",
                "verification_status": "UNKNOWN_END_BOUND",
                "normative_temporal_query_eligible": False,
            }
        ],
    )


def _seal_fixture(
    tmp_path: Path,
    *,
    missing_source_evidence: bool = False,
    final_decision: str = "VERIFIED_END_BOUND",
) -> tuple[Path, Path, Path, Path, Path, Path]:
    master, review_run, reviewers, _ = _review_packet(
        tmp_path,
        (final_decision, final_decision),
        resolution=False,
        include_source_evidence=not missing_source_evidence,
    )
    resolution_dir = tmp_path / "resolution"
    resolution_run = reconcile_manual_review(
        master,
        review_run,
        reviewers[0],
        reviewers[1],
        resolution_dir,
        project_root=tmp_path,
    )
    assert resolution_run["status"] == "SUCCEEDED"
    pre_gate_path = tmp_path / "pre_gate.json"
    pre_gate = json.loads(pre_gate_path.read_text(encoding="utf-8"))
    snapshot = pre_gate["snapshot_cutoff"]
    catalog_hash = pre_gate["catalog_sha256"]
    post_root = tmp_path / "data/processed/expand/2026-09-04/offline"
    stage_names = (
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
    inputs = {
        "review_resolution": {
            "path": (resolution_dir / "review_resolution.jsonl").relative_to(tmp_path).as_posix(),
            "sha256": _sha256(resolution_dir / "review_resolution.jsonl"),
        }
    }
    for stage in stage_names:
        stage_dir = post_root / stage
        stage_dir.mkdir(parents=True, exist_ok=True)
        marker = stage_dir / "stage_output.jsonl"
        marker.write_text("{}\n", encoding="utf-8")
        stage_outputs = {marker.name: _sha256(marker)}
        if stage == "domain_boundary":
            interval = stage_dir / "domain_temporal_effectivity_intervals.jsonl"
            if final_decision == "VERIFIED_END_BOUND":
                interval_row = {
                    "version_id": "version-1",
                    "valid_from": "2019-01-01",
                    "valid_to": "2020-01-01",
                    "end_bound_state": "KNOWN",
                    "verification_status": "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT",
                    "end_bound_artifact_id": "artifact-vbpl-1",
                    "end_bound_artifact_locator": "content.txt",
                    "normative_temporal_query_eligible": True,
                }
            else:
                interval_row = {
                    "version_id": "version-1",
                    "valid_from": "2019-01-01",
                    "valid_to": None,
                    "end_bound_state": "UNKNOWN",
                    "verification_status": "UNKNOWN_END_BOUND",
                    "review_status": "REVIEWED_UNRESOLVED",
                    "normative_temporal_query_eligible": False,
                }
            interval.write_text(json.dumps(interval_row) + "\n", encoding="utf-8")
            stage_outputs[interval.name] = _sha256(interval)
        stage_run = {
            "status": "SUCCEEDED",
            "snapshot_cutoff": snapshot,
            "catalog_sha256": catalog_hash,
            "output_sha256": stage_outputs,
        }
        (stage_dir / "run.json").write_text(json.dumps(stage_run), encoding="utf-8")
        inputs[stage] = {"path": stage_dir.relative_to(tmp_path).as_posix()}
        if stage == "adjudication":
            for name in ("adjudications.jsonl", "rule_assisted_decisions.jsonl"):
                (stage_dir / name).write_text("{}\n", encoding="utf-8")
            decision_run = {
                "status": "SUCCEEDED",
                "validation": {"status": "SUCCEEDED"},
                "output_sha256": {
                    name: _sha256(stage_dir / name)
                    for name in ("adjudications.jsonl", "rule_assisted_decisions.jsonl")
                },
            }
            (stage_dir / "decision_run.json").write_text(json.dumps(decision_run), encoding="utf-8")
    questions = post_root / "acceptance/2026-09-04/questions.jsonl"
    questions.parent.mkdir(parents=True, exist_ok=True)
    questions.write_text('{"question_id":"Q-1"}\n', encoding="utf-8")
    inputs["offline_acceptance_questions"] = {
        "path": questions.relative_to(tmp_path).as_posix(),
        "sha256": _sha256(questions),
    }
    manifest_path = tmp_path / "data/manifests/expand/official_sources_2026-09-04.json"
    inputs["source_manifest"] = {
        "path": manifest_path.relative_to(tmp_path).as_posix(),
        "sha256": _sha256(manifest_path),
    }
    post_gate = tmp_path / "post_review_gate.json"
    post_gate_data = {
        "status": "READY_FOR_MANUAL_REVIEW",
        "snapshot_cutoff": snapshot,
        "catalog_path": pre_gate["catalog_path"],
        "catalog_sha256": catalog_hash,
        "hard_blockers": [],
        "manual_review": [],
        "inputs": inputs,
    }
    resolution_rows = [
        json.loads(line)
        for line in (resolution_dir / "review_resolution.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    post_gate_data["review_decision_application"] = {
        "status": "APPLIED",
        **_verify_review_decisions_applied(tmp_path, post_gate_data, resolution_rows, []),
    }
    post_gate.write_text(json.dumps(post_gate_data), encoding="utf-8")
    post_master = tmp_path / "post_review_master.csv"
    resolution_row = json.loads(
        (resolution_dir / "review_resolution.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    _write_csv(
        post_master,
        [
            "review_case_id",
            "requires_user_decision",
            "review_status",
            "final_decision",
            "reconciliation_sha256",
        ],
        [
            {
                "review_case_id": "CASE-1",
                "requires_user_decision": "false",
                "review_status": (
                    "VERIFIED_END_BOUND"
                    if final_decision == "VERIFIED_END_BOUND"
                    else "REVIEWED_UNRESOLVED"
                ),
                "final_decision": resolution_row["final_decision"],
                "reconciliation_sha256": _sha256(post_gate),
            }
        ],
    )
    assessment = tmp_path / "closure_assessment.json"
    assessment.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "status": "PASSED",
                "snapshot_cutoff": snapshot,
                "catalog_sha256": catalog_hash,
                "question_set_path": inputs["offline_acceptance_questions"]["path"],
                "question_set_sha256": inputs["offline_acceptance_questions"]["sha256"],
                "deferred_coverage_status": "NONE",
                "deferred_case_count": 0,
                "deferred_case_ids_sha256": hashlib.sha256(b"").hexdigest(),
                "unresolved_ledger": [],
                "reviewer": "Trần Phúc Toàn",
                "reviewed_at": "2026-09-24T14:00:00Z",
                "basis": "Tập acceptance đã đối chiếu nguồn cho đủ ba domain.",
                "domain_coverage": {
                    domain: {"case_count": 1, "passed": 1, "source_grounded": 1}
                    for domain in ("HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD")
                },
                "coverage_gaps": [],
            }
        ),
        encoding="utf-8",
    )
    return pre_gate_path, resolution_dir, post_gate, post_master, assessment, tmp_path


def test_seal_normative_snapshot_writes_separate_gate_without_gold_eligibility(
    tmp_path: Path,
) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)

    gate = seal_normative_snapshot(
        pre_gate,
        resolution_dir,
        post_gate,
        post_master,
        assessment,
        root / "normative_closure",
        project_root=root,
    )

    assert gate["status"] == "READY"
    assert "normative_snapshot_status" not in gate
    assert "normative_gold_status" not in gate
    assert gate["review_decision_application"]["status"] == "APPLIED"
    application = gate["review_decision_application"]
    assert application["review_resolution_sha256"] == gate["review_resolution_sha256"]
    assert application["cases"][0]["case_checksum"]
    assert application["cases"][0]["stage_run_sha256"]["run.json"]
    assert application["cases"][0]["stage_output_sha256"][
        "domain_temporal_effectivity_intervals.jsonl"
    ]
    assert "normative_snapshot_status" not in json.loads(pre_gate.read_text())
    assert (root / "normative_closure" / "normative_gate.json").is_file()


@pytest.mark.parametrize("mutation", [None, "raw_checksum", "temporal_unknown"])
def test_corpus_seal_does_not_require_review_packets(tmp_path: Path, monkeypatch, mutation) -> None:
    # Fixture seal cô lập contract chứng nhận; validator producer được test riêng.
    monkeypatch.setattr(
        "labor_law_rag.temporal.normative_closure._revalidate_corpus_gate", lambda *_: None
    )
    pre, resolution, post, master, assessment, root = _seal_fixture(tmp_path)
    post_data = json.loads(post.read_text())
    post_data["inputs"].pop("review_resolution")
    post_data.pop("review_decision_application")
    post.write_text(json.dumps(post_data))
    rows = _read_csv_rows(master)
    rows[0]["reconciliation_sha256"] = _sha256(post)
    _write_csv(master, list(rows[0]), rows)
    manifest_path = root / post_data["inputs"]["source_manifest"]["path"]
    manifest = json.loads(manifest_path.read_text())
    manifest["artifacts"][0]["artifact_id"] = "artifact-vbpl-1"
    manifest_path.write_text(json.dumps(manifest))
    post_data["inputs"]["source_manifest"]["sha256"] = _sha256(manifest_path)
    post.write_text(json.dumps(post_data))
    rows[0]["reconciliation_sha256"] = _sha256(post)
    _write_csv(master, list(rows[0]), rows)
    for path in (root / "reviewer_A.csv", root / "reviewer_B.csv", root / "double_review_run.json"):
        path.unlink()
    for path in resolution.iterdir():
        path.unlink()
    if mutation == "raw_checksum":
        artifact = root / manifest["artifacts"][0]["storage_path"]
        artifact.write_text("Nguồn đã thay đổi.")
        with pytest.raises(NormativeClosureError, match="artifact checksum sai"):
            seal_normative_snapshot(
                pre, None, post, master, assessment, root / "certificate", project_root=root
            )
        return
    if mutation == "temporal_unknown":
        stage = root / post_data["inputs"]["domain_boundary"]["path"]
        interval = stage / "domain_temporal_effectivity_intervals.jsonl"
        row = json.loads(interval.read_text())
        row["end_bound_state"] = "UNKNOWN"
        interval.write_text(json.dumps(row) + "\n")
        stage_run = json.loads((stage / "run.json").read_text())
        stage_run["output_sha256"][interval.name] = _sha256(interval)
        (stage / "run.json").write_text(json.dumps(stage_run))
        with pytest.raises(NormativeClosureError, match="UNKNOWN/CONFLICT"):
            seal_normative_snapshot(
                pre, None, post, master, assessment, root / "certificate", project_root=root
            )
        return
    gate = seal_normative_snapshot(
        pre, None, post, master, assessment, root / "certificate", project_root=root
    )
    from labor_law_rag.graph.materialize import _verify_normative_gate

    verified, _ = _verify_normative_gate(
        root / "certificate/normative_gate.json", root, "2026-09-04"
    )
    assert verified == gate
    # Audit nhận certificate thật ngay cả khi không có packet A/B.
    from labor_law_rag.temporal.offline_state import audit_offline_state

    active_files = {
        root / "data/processed/expand/2026-09-04/offline/catalog/expanded.json": root
        / post_data["catalog_path"],
        root / "data/manifests/expand/augmented/official_sources_2026-09-04.json": manifest_path,
        root / "data/processed/expand/2026-09-04/offline/reconciliation/final_gate.json": pre,
        root
        / "data/processed/expand/2026-09-04/offline/normative_closure/normative_gate.json": root
        / "certificate/normative_gate.json",
    }
    for destination, source in active_files.items():
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
    report, code = audit_offline_state(root)
    assert code == 0
    assert report["corpus_manual_review_required"] is False
    assert report["historical_review_findings_used"] is False
    assert "normative_snapshot_status" not in gate
    assert gate["corpus_policy_revision"] == "SOURCE_GROUNDED_CORPUS_V1"
    assert gate["double_review_required"] is False
    assert gate["benchmark_gold_authorized"] is False
    assert gate["counts"]["reviewed_cases"] == 0
    assert not any("reviewer_" in path for path in gate["input_hashes"])


def test_corpus_seal_keeps_unresolved_records_out_of_consumer(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "labor_law_rag.temporal.normative_closure._revalidate_corpus_gate", lambda *_: None
    )
    pre, _, post, master, assessment, root = _seal_fixture(tmp_path)
    post_data = json.loads(post.read_text())
    post_data["inputs"].pop("review_resolution")
    post_data.pop("review_decision_application")
    post.write_text(json.dumps(post_data))
    rows = _read_csv_rows(master)
    rows[0].update(
        requires_user_decision="true",
        review_status="UNREVIEWED",
        case_type="DOMAIN_SCOPE_END_BOUND",
        source_version_id="version-1",
        subject_id="provision-1",
        reconciliation_sha256=_sha256(post),
    )
    _write_csv(master, list(rows[0]), rows)
    data = json.loads(assessment.read_text())
    data.update(
        deferred_coverage_status="KNOWN_COVERAGE_GAP",
        deferred_case_count=1,
        deferred_case_ids_sha256=hashlib.sha256(b"CASE-1").hexdigest(),
        unresolved_ledger=[
            {
                "review_case_id": "CASE-1",
                "impact_scope": "version-1",
                "normative_path_excluded": True,
            }
        ],
    )
    assessment.write_text(json.dumps(data))
    with pytest.raises(NormativeClosureError, match="vẫn ở normative path"):
        seal_normative_snapshot(
            pre, None, post, master, assessment, root / "certificate", project_root=root
        )


def test_seal_requires_post_review_gate_to_bind_applied_decisions(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)
    post_gate_data = json.loads(post_gate.read_text(encoding="utf-8"))
    post_gate_data.pop("review_decision_application", None)
    post_gate.write_text(json.dumps(post_gate_data), encoding="utf-8")
    post_rows = _read_csv_rows(post_master)
    post_rows[0]["reconciliation_sha256"] = _sha256(post_gate)
    _write_csv(post_master, list(post_rows[0]), post_rows)

    with pytest.raises(
        NormativeClosureError, match="post-review gate thiếu review decision application"
    ):
        seal_normative_snapshot(
            pre_gate,
            resolution_dir,
            post_gate,
            post_master,
            assessment,
            root / "normative_closure",
            project_root=root,
        )


def test_seal_normative_snapshot_blocks_unreviewed_post_review_master(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)
    rows = _read_csv_rows(post_master)
    rows[0]["requires_user_decision"] = "true"
    _write_csv(post_master, list(rows[0]), rows)

    try:
        seal_normative_snapshot(
            pre_gate,
            resolution_dir,
            post_gate,
            post_master,
            assessment,
            root / "normative_closure",
            project_root=root,
        )
    except NormativeClosureError as error:
        assert "bắt buộc quyết định" in str(error)
    else:
        raise AssertionError("expected seal to reject pending decisions")
    assert not (root / "normative_closure" / "normative_gate.json").exists()


def test_seal_requires_each_required_decision_to_match_post_review_output(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)
    rows = _read_csv_rows(post_master)
    rows[0]["final_decision"] = "REVIEWED_NO_DIRECT_END_BOUND_FOUND"
    _write_csv(post_master, list(rows[0]), rows)

    with pytest.raises(NormativeClosureError, match="post-review decision not applied"):
        seal_normative_snapshot(
            pre_gate,
            resolution_dir,
            post_gate,
            post_master,
            assessment,
            root / "normative_closure",
            project_root=root,
        )

    assert not (root / "normative_closure" / "normative_gate.json").exists()


def test_seal_requires_stage_output_to_reflect_the_review_decision(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)
    stage_dir = root / "data/processed/expand/2026-09-04/offline/domain_boundary"
    output = stage_dir / "domain_temporal_effectivity_intervals.jsonl"
    output.write_text(
        '{"version_id":"version-1","end_bound_state":"UNKNOWN",'
        '"valid_to":null,"normative_temporal_query_eligible":false}\n',
        encoding="utf-8",
    )
    run_path = stage_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][output.name] = _sha256(output)
    run_path.write_text(json.dumps(run), encoding="utf-8")

    with pytest.raises(NormativeClosureError, match="review decision not applied in stage output"):
        seal_normative_snapshot(
            pre_gate,
            resolution_dir,
            post_gate,
            post_master,
            assessment,
            root / "normative_closure",
            project_root=root,
        )

    assert not (root / "normative_closure" / "normative_gate.json").exists()


def test_keep_unknown_requires_review_marker_not_only_old_unknown_state() -> None:
    assert not _review_decision_is_applied(
        "DOMAIN_SCOPE",
        "KEEP_UNKNOWN",
        [
            {
                "provision_id": "provision-1",
                "domain_decision": "UNKNOWN",
                "normative_graph_eligible": False,
                "normative_temporal_query_eligible": False,
                "normative_transition_eligible": False,
            }
        ],
    )
    assert not _review_decision_is_applied(
        "DOMAIN_SCOPE",
        "KEEP_UNKNOWN",
        [
            {
                "provision_id": "provision-1",
                "domain_decision": "UNKNOWN",
                "review_status": "REVIEWED_UNRESOLVED",
                "normative_graph_eligible": False,
                "normative_temporal_query_eligible": False,
                "normative_transition_eligible": False,
            }
        ],
    )
    assert _review_decision_is_applied(
        "DOMAIN_SCOPE",
        "KEEP_UNKNOWN",
        [
            {
                "provision_id": "provision-1",
                "domain_decision": "UNKNOWN",
                "final_decision": "KEEP_UNKNOWN",
                "normative_graph_eligible": False,
                "normative_temporal_query_eligible": False,
                "normative_transition_eligible": False,
            }
        ],
    )


def test_source_coverage_review_requires_a_bound_stage_output(tmp_path: Path) -> None:
    case_id = "SOURCE_COVERAGE:artifact-1"
    resolution = {
        "review_case_id": case_id,
        "case_type": "SOURCE_COVERAGE",
        "final_decision": "KEEP_UNRESOLVED",
        "review_evidence": {"input": {"subject_id": "source-1"}},
    }

    with pytest.raises(NormativeClosureError, match="SOURCE_COVERAGE stage"):
        _verify_review_decisions_applied(
            tmp_path,
            {
                "snapshot_cutoff": "2026-09-04",
                "catalog_sha256": "a" * 64,
                "inputs": {
                    "review_resolution": {
                        "path": "review_resolution.jsonl",
                        "sha256": "b" * 64,
                    }
                },
            },
            [resolution],
            [
                {
                    "review_case_id": case_id,
                    "impact_scope": "source coverage only",
                    "normative_path_excluded": True,
                    "blocker_codes": [],
                }
            ],
        )


def test_seal_blocks_review_decision_without_source_evidence(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(
        tmp_path, missing_source_evidence=True
    )

    with pytest.raises(NormativeClosureError, match="source locator/span"):
        seal_normative_snapshot(
            pre_gate,
            resolution_dir,
            post_gate,
            post_master,
            assessment,
            root / "normative_closure",
            project_root=root,
        )


def test_resolution_evidence_allows_missing_span_only_for_fail_closed_decision(
    tmp_path: Path,
) -> None:
    master, review_run, reviewers, _ = _review_packet(
        tmp_path,
        ("KEEP_UNKNOWN", "KEEP_UNKNOWN"),
        resolution=False,
        existing_decision="KEEP_UNKNOWN",
        allowed_decisions="KEEP_UNKNOWN | VERIFIED_END_BOUND",
    )
    resolution_dir = tmp_path / "resolution"
    reconcile_manual_review(
        master,
        review_run,
        reviewers[0],
        reviewers[1],
        resolution_dir,
        project_root=tmp_path,
    )
    resolution_path = resolution_dir / "review_resolution.jsonl"
    resolution_rows = [json.loads(line) for line in resolution_path.read_text().splitlines()]
    resolution_rows[0]["review_evidence"]["input"]["source_span_text"] = ""
    for slot in ("A", "B"):
        resolution_rows[0]["review_evidence"]["checks"][slot]["locator_and_span_check"] = (
            "INSUFFICIENT"
        )
    manifest_path = tmp_path / "data/manifests/expand/official_sources_2026-09-04.json"

    _verify_resolution_evidence(tmp_path, resolution_rows, manifest_path)

    resolution_rows[0]["final_decision"] = "VERIFIED_END_BOUND"
    with pytest.raises(NormativeClosureError, match="source locator/span"):
        _verify_resolution_evidence(tmp_path, resolution_rows, manifest_path)


def test_seal_blocks_any_unresolved_coverage_gap(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)
    assessment_data = json.loads(assessment.read_text(encoding="utf-8"))
    assessment_data["coverage_gaps"] = [
        {"review_case_id": "GAP-1", "impact_scope": "outside normative path"}
    ]
    assessment.write_text(json.dumps(assessment_data), encoding="utf-8")

    with pytest.raises(NormativeClosureError, match="coverage gap còn tồn tại"):
        seal_normative_snapshot(
            pre_gate,
            resolution_dir,
            post_gate,
            post_master,
            assessment,
            root / "normative_closure",
            project_root=root,
        )


def test_seal_rejects_malformed_coverage_gap_case_id(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)
    assessment_data = json.loads(assessment.read_text(encoding="utf-8"))
    assessment_data["coverage_gaps"] = [
        {"review_case_id": [], "impact_scope": "outside normative path"}
    ]
    assessment.write_text(json.dumps(assessment_data), encoding="utf-8")

    with pytest.raises(NormativeClosureError, match="coverage gap còn tồn tại"):
        seal_normative_snapshot(
            pre_gate,
            resolution_dir,
            post_gate,
            post_master,
            assessment,
            root / "normative_closure",
            project_root=root,
        )


def test_seal_allows_ledgered_coverage_gap_outside_normative_path(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)
    post_rows = _read_csv_rows(post_master)
    gap_id = "GAP-1"
    impact_scope = "Nguồn phụ không thuộc evidence path của ba domain."
    post_rows.append(
        dict.fromkeys(post_rows[0], "")
        | {
            "review_case_id": gap_id,
            "requires_user_decision": "false",
            "review_status": "DEFERRED_COVERAGE_GAP",
            "reconciliation_sha256": _sha256(post_gate),
        }
    )
    _write_csv(post_master, list(post_rows[0]), post_rows)
    assessment_data = json.loads(assessment.read_text(encoding="utf-8"))
    assessment_data.update(
        {
            "deferred_coverage_status": "KNOWN_COVERAGE_GAP",
            "deferred_case_count": 1,
            "deferred_case_ids_sha256": hashlib.sha256(gap_id.encode()).hexdigest(),
            "unresolved_ledger": [
                {
                    "review_case_id": gap_id,
                    "impact_scope": impact_scope,
                    "normative_path_excluded": True,
                    "blocker_codes": [],
                }
            ],
            "coverage_gaps": [
                {
                    "review_case_id": gap_id,
                    "impact_scope": impact_scope,
                    "normative_path_excluded": True,
                }
            ],
        }
    )
    assessment.write_text(json.dumps(assessment_data), encoding="utf-8")

    gate = seal_normative_snapshot(
        pre_gate,
        resolution_dir,
        post_gate,
        post_master,
        assessment,
        root / "normative_closure",
        project_root=root,
    )

    assert "normative_snapshot_status" not in gate
    assert gate["counts"]["unresolved_excluded_cases"] == 1


def test_seal_allows_scoped_unknown_excluded_from_normative_path(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(
        tmp_path, final_decision="REVIEWED_NO_DIRECT_END_BOUND_FOUND"
    )
    gate_data = json.loads(post_gate.read_text(encoding="utf-8"))
    gate_data["manual_review"] = [{"code": "DOMAIN_TEMPORAL_END_BOUNDS_UNKNOWN", "count": 1}]
    post_gate.write_text(json.dumps(gate_data), encoding="utf-8")
    post_rows = _read_csv_rows(post_master)
    post_rows[0]["review_status"] = "REVIEWED_UNRESOLVED"
    post_rows[0]["reconciliation_sha256"] = _sha256(post_gate)
    _write_csv(post_master, list(post_rows[0]), post_rows)
    assessment_data = json.loads(assessment.read_text(encoding="utf-8"))
    assessment_data.update(
        {
            "deferred_coverage_status": "KNOWN_COVERAGE_GAP",
            "deferred_case_count": 1,
            "deferred_case_ids_sha256": hashlib.sha256(b"CASE-1").hexdigest(),
            "unresolved_ledger": [
                {
                    "review_case_id": "CASE-1",
                    "impact_scope": "Chỉ ảnh hưởng interval ngoài tập normative evidence.",
                    "normative_path_excluded": True,
                    "blocker_codes": ["DOMAIN_TEMPORAL_END_BOUNDS_UNKNOWN"],
                }
            ],
        }
    )
    assessment.write_text(json.dumps(assessment_data), encoding="utf-8")

    gate = seal_normative_snapshot(
        pre_gate,
        resolution_dir,
        post_gate,
        post_master,
        assessment,
        root / "normative_closure",
        project_root=root,
    )

    assert "normative_snapshot_status" not in gate
    assert gate["counts"]["unresolved_excluded_cases"] == 1


def test_seal_rejects_unknown_row_marked_normative_eligible(tmp_path: Path) -> None:
    pre_gate, resolution_dir, post_gate, post_master, assessment, root = _seal_fixture(tmp_path)
    stage_dir = root / "data/processed/expand/2026-09-04/offline/promotion"
    stage_output = stage_dir / "normative_effectivity_intervals.jsonl"
    stage_output.write_text(
        '{"verification_status":"UNKNOWN","normative_graph_eligible":true}\n',
        encoding="utf-8",
    )
    stage_run_path = stage_dir / "run.json"
    stage_run = json.loads(stage_run_path.read_text(encoding="utf-8"))
    stage_run["output_sha256"][stage_output.name] = _sha256(stage_output)
    stage_run_path.write_text(json.dumps(stage_run), encoding="utf-8")

    with pytest.raises(NormativeClosureError, match="UNKNOWN/CONFLICT lọt vào normative output"):
        seal_normative_snapshot(
            pre_gate,
            resolution_dir,
            post_gate,
            post_master,
            assessment,
            root / "normative_closure",
            project_root=root,
        )

    assert not (root / "normative_closure" / "normative_gate.json").exists()


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))
