import json

import pytest

from labor_law_rag.temporal.manual_double_review import (
    _case_checksum,
    _load_base_rule_selection,
    _packet_rows,
    _select_cases,
    _unique_action_rows,
    build_double_review_packets,
)
from labor_law_rag.temporal.manual_review_master import _sha256


def _row(case_id: str, case_type: str, *, reason="R", object_type="", critical=False):
    return {
        "review_case_id": case_id,
        "case_type": case_type,
        "requires_user_decision": "true" if critical else "false",
        "priority": "CRITICAL" if critical else "AUDITED",
        "reason_code": reason,
        "legal_object_type": object_type,
        "normative_graph_eligible": "false",
        "existing_decision": "UPSTREAM_VALUE_MUST_NOT_LEAK",
        "existing_basis": "UPSTREAM_BASIS_MUST_NOT_LEAK",
    }


def test_double_review_selects_each_risk_stratum_and_blinds_upstream_decision():
    rows = [
        _row("critical", "ADJUDICATION_CONFLICT", critical=True),
        _row("end-1", "BOUNDARY_END_BOUND", reason="FULL_EXPIRY_DATE_MISSING"),
        _row("end-2", "BOUNDARY_END_BOUND", reason="FULL_EXPIRY_DATE_MISSING"),
        _row("source-a", "DOMAIN_RELATION_SOURCE", object_type="AMENDS"),
        _row("source-r", "DOMAIN_RELATION_SOURCE", object_type="REFERENCES"),
        _row(
            "temporal-a",
            "RELATION_TEMPORAL",
            reason="NEEDS_VERIFIED_ACTION_BINDING",
            object_type="AMENDS",
        ),
        _row(
            "temporal-r",
            "RELATION_TEMPORAL",
            reason="SOURCE_VERSION_END_UNKNOWN",
            object_type="REFERENCES",
        ),
    ]
    selected = _select_cases(rows, "a" * 64)
    assert len(selected) == 6
    evidence = {
        row[0]["review_case_id"]: {
            "target_identity_candidates_json": "[]",
            "temporal_context_json": "{}",
            "counter_evidence_actions_json": "[]",
        }
        for row in selected
    }
    packet_a = _packet_rows(selected, evidence, "a" * 64, "batch", "A")
    packet_b = _packet_rows(selected, evidence, "a" * 64, "batch", "B")

    assert {row["review_case_id"] for row in packet_a} == {
        row["review_case_id"] for row in packet_b
    }
    assert {row["case_checksum"] for row in packet_a} == {row["case_checksum"] for row in packet_b}
    assert all(row["reviewer_slot"] == "A" for row in packet_a)
    assert all(row["reviewer_slot"] == "B" for row in packet_b)
    assert all(row["independent_decision"] == "" for row in packet_a + packet_b)
    assert all("existing_decision" not in row and "existing_basis" not in row for row in packet_a)


def test_double_review_loads_only_blinded_checksum_verified_base_rule_cases(tmp_path):
    directory = tmp_path / "base-rule"
    directory.mkdir()
    case = {
        "review_case_id": "BASE_RULE:item",
        "audit_scope": "BASE_RULE_AUDIT_SAMPLE",
        "selection_stratum": "BASE_RULE::TEST::opaque",
        "normative_graph_eligible": "false",
        "target_identity_candidates_json": "[]",
        "temporal_context_json": "{}",
        "counter_evidence_actions_json": "[]",
        "base_rule_context_json": "{}",
    }
    output_path = directory / "base_rule_review_cases.jsonl"
    output_path.write_text(json.dumps(case) + "\n", encoding="utf-8")
    run = {
        "status": "READY_FOR_DOUBLE_REVIEW",
        "reconciliation_sha256": "a" * 64,
        "source_decisions_blinded": True,
        "counts": {"base_rule_review_cases": 1},
        "output_sha256": {output_path.name: _sha256(output_path)},
    }
    (directory / "run.json").write_text(json.dumps(run), encoding="utf-8")

    selected, evidence, run_sha = _load_base_rule_selection(tmp_path, directory, "a" * 64)

    assert selected == [(case, "BASE_RULE_AUDIT_SAMPLE", "BASE_RULE::TEST::opaque")]
    assert evidence["BASE_RULE:item"]["base_rule_context_json"] == "{}"
    assert run_sha == _sha256(directory / "run.json")


def test_unique_action_rows_collapses_multi_provision_action():
    common = {
        "action_id": "action-1",
        "action_type": "AMEND",
        "artifact_id": "artifact-1",
        "artifact_locator": "$.data[0]",
        "source_span_start": 0,
        "source_span_end": 2,
        "asserted_by_provision_id": "provision-1",
        "target_entity_id": "document-1",
    }
    result = _unique_action_rows(
        [common | {"creates_version_id": "version-1"}, common | {"creates_version_id": "version-2"}]
    )
    assert list(result) == ["action-1"]


def test_base_rule_checksum_survives_csv_roundtrip_types():
    row = {
        "case_type": "BASE_RULE_AUDIT",
        "target_document_number": None,
        "target_document_title": None,
        "source_span_start": 0,
        "source_span_end": 12,
        "source_span_text": None,
        "base_rule_context_json": "{}",
    }
    csv_row = {key: "" if value is None else str(value) for key, value in row.items()}

    assert _case_checksum(row) == _case_checksum(csv_row)


def test_build_refuses_to_overwrite_existing_review_packet(tmp_path):
    output_dir = tmp_path / "packet"
    output_dir.mkdir()
    reviewer_a = output_dir / "reviewer_A.csv"
    reviewer_a.write_text("đã review\n", encoding="utf-8")

    with pytest.raises(ValueError, match="không ghi đè"):
        build_double_review_packets(
            "missing_master.csv",
            "missing_gate.json",
            output_dir,
            project_root=tmp_path,
        )

    assert reviewer_a.read_text(encoding="utf-8") == "đã review\n"
