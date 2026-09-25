import hashlib
import inspect
import json
from pathlib import Path

import pytest

import labor_law_rag.temporal.reconciliation_gate as reconciliation_module
from labor_law_rag.temporal.reconciliation_gate import (
    ReconciliationGateError,
    _blocked_transition_count,
    _domain_relation_report_fields,
    _domain_report_fields,
    _promotion_report_fields,
    _relation_interval_report_fields,
    _verified_domain_boundary,
    _verified_domain_relations,
    _verified_domain_scope,
    _verified_promotion,
    _verified_reconstruction,
    _verified_relation_intervals,
    reconciliation_gate,
)
from tests.integration.catalog_fixture import catalog_v2


def _acceptance_questions(tmp_path: Path, mutation: str) -> Path:
    path = tmp_path / "acceptance.jsonl"
    rows = [
        {
            "question_id": "Q-HDLD",
            "domain": "HDLD_LIFECYCLE",
            "question": "Quy định nào áp dụng?",
            "expected_evidence_ids": ["E-1"],
            "legal_as_of": "2026-09-04",
        },
        {
            "question_id": "Q-BHTN",
            "domain": "BHTN_TERMINATION",
            "question": "Điều kiện hưởng là gì?",
            "expected_evidence_ids": ["E-2"],
            "legal_as_of": "2026-09-04",
        },
        {
            "question_id": "Q-BHXH",
            "domain": "BHXH_HDLD",
            "question": "Đối tượng tham gia là ai?",
            "expected_evidence_ids": ["E-3"],
            "legal_as_of": "2026-09-04",
        },
    ]
    if mutation == "empty":
        rows = []
    elif mutation == "duplicate_id":
        rows[1]["question_id"] = rows[0]["question_id"]
    elif mutation == "missing_domain":
        rows[0]["domain"] = "UNKNOWN"
    elif mutation == "missing_time":
        rows[0].pop("legal_as_of")
    elif mutation == "outside_root":
        path = tmp_path.parent / "outside-acceptance.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def test_reconciliation_gate_supports_immutable_acceptance_input_and_reruns():
    assert "offline_acceptance_questions_path" in inspect.signature(reconciliation_gate).parameters


def _write_output(directory: Path, name: str, content: str, counts: dict, catalog_sha256: str):
    directory.mkdir()
    output = directory / name
    output.write_text(content, encoding="utf-8")
    (directory / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "counts": counts,
                "output_sha256": {name: hashlib.sha256(output.read_bytes()).hexdigest()},
            }
        ),
        encoding="utf-8",
    )


def _write_json_lines(path: Path, rows: list[dict]) -> str:
    content = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(content, encoding="utf-8")
    return hashlib.sha256(content.encode()).hexdigest()


def _fixture(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
    catalog_path = tmp_path / "catalog.json"
    catalog = {
        "schema_version": 1,
        "snapshot_cutoff": "2026-08-04",
        "sources": {
            "vbpl": {
                "source_url": "https://vbpl.example.test/",
                "access": "public_ungated",
                "license": "not_declared",
                "revision": None,
                "limitations": ["Test source."],
                "allowed_hosts": ["vbpl.example.test"],
            }
        },
        "artifacts": [
            {
                "artifact_key": "vbpl-1",
                "source": "vbpl",
                "url": "https://vbpl.example.test/1",
                "selection_reason": "relation_candidate",
            }
        ],
    }
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    directories = {
        name: tmp_path / name
        for name in ("identity", "structure", "relations", "legal_candidates", "action_targets")
    }
    _write_output(
        directories["identity"],
        "documents.jsonl",
        "{}\n",
        {
            "identity_conflicts": 2,
        },
        sha256,
    )
    identity_run = json.loads((directories["identity"] / "run.json").read_text())
    conflicts = directories["identity"] / "identity_conflicts.jsonl"
    conflicts.write_text("{}\n", encoding="utf-8")
    identity_run["output_sha256"][conflicts.name] = hashlib.sha256(
        conflicts.read_bytes()
    ).hexdigest()
    (directories["identity"] / "run.json").write_text(json.dumps(identity_run), encoding="utf-8")
    _write_output(
        directories["structure"],
        "document_parse_status.jsonl",
        "{}\n",
        {
            "documents_without_structure": 3,
            "documents_without_embedded_fulltext": 4,
        },
        sha256,
    )
    structure_run = json.loads((directories["structure"] / "run.json").read_text())
    candidates = directories["structure"] / "structure_candidates.jsonl"
    candidates.write_text("{}\n", encoding="utf-8")
    structure_run["output_sha256"][candidates.name] = hashlib.sha256(
        candidates.read_bytes()
    ).hexdigest()
    (directories["structure"] / "run.json").write_text(json.dumps(structure_run), encoding="utf-8")
    _write_output(
        directories["relations"],
        "document_relation_candidates.jsonl",
        "{}\n",
        {
            "unresolved_target": 5,
        },
        sha256,
    )
    _write_output(
        directories["legal_candidates"],
        "legislative_action_candidates.jsonl",
        "{}\n",
        {
            "action_candidates": {"AMEND": 6},
            "effectivity_candidates": 7,
        },
        sha256,
    )
    legal_run = json.loads((directories["legal_candidates"] / "run.json").read_text())
    effectivity = directories["legal_candidates"] / "effectivity_candidates.jsonl"
    effectivity.write_text("{}\n", encoding="utf-8")
    legal_run["output_sha256"][effectivity.name] = hashlib.sha256(
        effectivity.read_bytes()
    ).hexdigest()
    (directories["legal_candidates"] / "run.json").write_text(
        json.dumps(legal_run), encoding="utf-8"
    )
    _write_output(
        directories["action_targets"],
        "action_target_candidates.jsonl",
        "{}\n",
        {
            "action_candidates": 6,
        },
        sha256,
    )
    return catalog_path, directories


def test_unresolved_provision_target_count_excludes_resolved_add_anchors():
    helper = getattr(reconciliation_module, "_unresolved_provision_target_count", None)
    assert callable(helper)
    assert (
        helper(
            {
                "action_document_targets": 507,
                "resolution_status:EXACT_UNIQUE": 355,
                "resolution_status:EXACT_ANCHOR_MATCH": 72,
            }
        )
        == 80
    )


def test_reconciliation_gate_blocks_candidate_only_snapshot(tmp_path):
    catalog_path, directories = _fixture(tmp_path)
    output = tmp_path / "readiness.json"

    report = reconciliation_gate(
        catalog_path,
        directories["identity"],
        directories["structure"],
        directories["relations"],
        directories["legal_candidates"],
        directories["action_targets"],
        output,
    )

    assert report["status"] == "BLOCKED_FOR_RECONCILIATION"
    assert report["normative_snapshot_status"] == "NOT_READY"
    assert report["verified_effectivity_intervals"] == 0
    assert report["labor_domain_eligible_provisions"] == 0
    assert report["domain_normative_versions"] == 0
    assert report["counts"]["bootstrap_scope_selection_candidates"] == 1
    assert {item["code"] for item in report["blockers"]} == {
        "IDENTITY_CONFLICTS",
        "STRUCTURE_GAPS",
        "UNRESOLVED_RELATION_ENDPOINTS",
    }
    assert {item["code"] for item in report["manual_review"]} == {
        "UNADJUDICATED_ACTION_CANDIDATES",
        "UNADJUDICATED_EFFECTIVITY_CANDIDATES",
        "ACTION_TARGETS_NEED_REVIEW",
    }
    assert {item["code"] for item in report["non_blocking_diagnostics"]} == {
        "BOOTSTRAP_SCOPE_SELECTION_CANDIDATES"
    }
    assert (
        json.loads(output.read_text())["reconciliation_gate_run_id"]
        == report["reconciliation_gate_run_id"]
    )


def test_reconciliation_gate_binds_post_review_resolution(tmp_path):
    catalog_path, directories = _fixture(tmp_path)
    catalog = json.loads(catalog_path.read_text())
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    resolution_dir = tmp_path / "resolution"
    resolution_dir.mkdir()
    resolution_path = resolution_dir / "review_resolution.jsonl"
    resolution_path.write_text('{"review_case_id":"CASE-1"}\n', encoding="utf-8")
    resolution_sha256 = hashlib.sha256(resolution_path.read_bytes()).hexdigest()
    (resolution_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": catalog["snapshot_cutoff"],
                "catalog_sha256": catalog_sha256,
                "counts": {
                    "pending_cases": 0,
                    "unresolved_disagreements": 0,
                    "expansion_required": 0,
                },
                "output_sha256": {resolution_path.name: resolution_sha256},
            }
        ),
        encoding="utf-8",
    )

    report = reconciliation_gate(
        catalog_path,
        directories["identity"],
        directories["structure"],
        directories["relations"],
        directories["legal_candidates"],
        directories["action_targets"],
        tmp_path / "post_review_gate.json",
        review_resolution_path=resolution_path,
    )

    assert report["inputs"]["review_resolution"] == {
        "path": resolution_path.as_posix(),
        "sha256": resolution_sha256,
    }
    assert report["review_decision_application"]["status"] == "BLOCKED"
    assert any(
        blocker["code"] == "REVIEW_RESOLUTION_APPLICATION_BLOCKED"
        for blocker in report["hard_blockers"]
    )
    resolution_run = json.loads((resolution_dir / "run.json").read_text())
    resolution_run["status"] = "EXPANSION_REQUIRED"
    (resolution_dir / "run.json").write_text(json.dumps(resolution_run), encoding="utf-8")

    with pytest.raises(ReconciliationGateError, match="review resolution chưa hoàn tất"):
        reconciliation_gate(
            catalog_path,
            directories["identity"],
            directories["structure"],
            directories["relations"],
            directories["legal_candidates"],
            directories["action_targets"],
            tmp_path / "blocked_post_review_gate.json",
            review_resolution_path=resolution_path,
        )


def test_verified_reconstruction_accepts_hash_bound_review_resolution(tmp_path):
    reconstruction = tmp_path / "reconstruction"
    reconstruction.mkdir()
    review_resolution = tmp_path / "review_resolution.jsonl"
    review_resolution.write_text("resolution\n", encoding="utf-8")
    review_sha256 = hashlib.sha256(review_resolution.read_bytes()).hexdigest()
    output_names = (
        "provision_identities.jsonl",
        "provision_versions.jsonl",
        "document_effectivity.jsonl",
        "effectivity_intervals.jsonl",
        "legislative_actions.jsonl",
        "relations.jsonl",
    )
    output_sha256 = {}
    for name in output_names:
        (reconstruction / name).write_text("", encoding="utf-8")
        output_sha256[name] = hashlib.sha256(b"").hexdigest()
    upstream = {"identity_documents": "identity-sha"}
    (reconstruction / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "inputs": {
                    **upstream,
                    "review_resolution": {
                        "path": review_resolution.as_posix(),
                        "sha256": review_sha256,
                    },
                },
                "normative_snapshot_status": "NOT_READY",
                "output_sha256": output_sha256,
            }
        ),
        encoding="utf-8",
    )

    binding = {"path": review_resolution.resolve().as_posix(), "sha256": review_sha256}
    run, checksums = _verified_reconstruction(reconstruction, "catalog-sha", upstream, binding)

    assert run["status"] == "SUCCEEDED"
    assert checksums == output_sha256
    with pytest.raises(ReconciliationGateError, match="current inputs"):
        _verified_reconstruction(reconstruction, "catalog-sha", upstream, None)
    other_resolution = tmp_path / "other_resolution.jsonl"
    other_resolution.write_text("different\n", encoding="utf-8")
    with pytest.raises(ReconciliationGateError, match="current inputs"):
        _verified_reconstruction(
            reconstruction,
            "catalog-sha",
            upstream,
            {
                "path": other_resolution.resolve().as_posix(),
                "sha256": hashlib.sha256(other_resolution.read_bytes()).hexdigest(),
            },
        )


def test_reconciliation_gate_rejects_changed_input(tmp_path):
    catalog_path, directories = _fixture(tmp_path)
    with (directories["relations"] / "document_relation_candidates.jsonl").open(
        "a", encoding="utf-8"
    ) as file:
        file.write("changed\n")

    with pytest.raises(ReconciliationGateError, match="relation candidates"):
        reconciliation_gate(
            catalog_path,
            directories["identity"],
            directories["structure"],
            directories["relations"],
            directories["legal_candidates"],
            directories["action_targets"],
            tmp_path / "readiness.json",
        )


def test_reconciliation_gate_rerun_is_byte_idempotent_and_rejects_conflict(tmp_path):
    catalog_path, directories = _fixture(tmp_path)
    output = tmp_path / "final_gate.json"
    first = reconciliation_gate(
        catalog_path,
        directories["identity"],
        directories["structure"],
        directories["relations"],
        directories["legal_candidates"],
        directories["action_targets"],
        output,
    )
    first_bytes = output.read_bytes()
    second = reconciliation_gate(
        catalog_path,
        directories["identity"],
        directories["structure"],
        directories["relations"],
        directories["legal_candidates"],
        directories["action_targets"],
        output,
    )
    assert second == first
    assert output.read_bytes() == first_bytes
    identity_run_path = directories["identity"] / "run.json"
    identity_run = json.loads(identity_run_path.read_text())
    identity_run["identity_run_id"] = "changed"
    identity_run_path.write_text(json.dumps(identity_run), encoding="utf-8")
    with pytest.raises(ReconciliationGateError, match="output path mới"):
        reconciliation_gate(
            catalog_path,
            directories["identity"],
            directories["structure"],
            directories["relations"],
            directories["legal_candidates"],
            directories["action_targets"],
            output,
        )


@pytest.mark.parametrize(
    "mutation", ["empty", "duplicate_id", "missing_domain", "missing_time", "outside_root"]
)
def test_reconciliation_gate_rejects_invalid_acceptance_questions(tmp_path, mutation):
    catalog_path, directories = _fixture(tmp_path)
    questions = _acceptance_questions(tmp_path, mutation)
    with pytest.raises(ReconciliationGateError, match="acceptance"):
        reconciliation_gate(
            catalog_path,
            directories["identity"],
            directories["structure"],
            directories["relations"],
            directories["legal_candidates"],
            directories["action_targets"],
            tmp_path / f"gate-{mutation}.json",
            offline_acceptance_questions_path=questions,
            project_root=tmp_path,
        )


def test_reconciliation_gate_reports_verified_current_adjudication(tmp_path):
    catalog_path, directories = _fixture(tmp_path)
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    adjudication = tmp_path / "adjudication"
    adjudication.mkdir()
    normalized = (
        '{"subject_type":"LEGISLATIVE_ACTION_CANDIDATE","decision":"VERIFIED",'
        '"normative_use_status":"BLOCKED_PENDING_VERSION_RELATION_EFFECTIVITY_RECONCILIATION"}\n'
    )
    queue = "{}\n"
    decisions = "{}\n"
    (adjudication / "priority_review_queue.jsonl").write_text(queue)
    (adjudication / "rule_assisted_decisions.jsonl").write_text(decisions)
    (adjudication / "adjudications.jsonl").write_text(normalized)
    upstream = {
        "identity_documents_sha256": hashlib.sha256(
            (directories["identity"] / "documents.jsonl").read_bytes()
        ).hexdigest(),
        "action_candidates_sha256": hashlib.sha256(
            (directories["legal_candidates"] / "legislative_action_candidates.jsonl").read_bytes()
        ).hexdigest(),
        "effectivity_candidates_sha256": hashlib.sha256(
            (directories["legal_candidates"] / "effectivity_candidates.jsonl").read_bytes()
        ).hexdigest(),
        "action_targets_sha256": hashlib.sha256(
            (directories["action_targets"] / "action_target_candidates.jsonl").read_bytes()
        ).hexdigest(),
    }
    queue_sha256 = hashlib.sha256(queue.encode()).hexdigest()
    (adjudication / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "inputs": upstream,
                "counts": {"subjects": {"LEGISLATIVE_ACTION_CANDIDATE": 1}},
                "output_sha256": {"priority_review_queue.jsonl": queue_sha256},
            }
        )
    )
    (adjudication / "decision_run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "queue_sha256": queue_sha256,
                "counts": {"VERIFIED": 1},
                "validation": {"status": "SUCCEEDED"},
                "output_sha256": {
                    "rule_assisted_decisions.jsonl": hashlib.sha256(decisions.encode()).hexdigest(),
                    "adjudications.jsonl": hashlib.sha256(normalized.encode()).hexdigest(),
                },
            }
        )
    )

    report = reconciliation_gate(
        catalog_path,
        directories["identity"],
        directories["structure"],
        directories["relations"],
        directories["legal_candidates"],
        directories["action_targets"],
        tmp_path / "readiness.json",
        adjudication,
    )

    codes = {item["code"] for item in report["blockers"]}
    assert "UNADJUDICATED_ACTION_CANDIDATES" not in codes
    assert "ADJUDICATIONS_BLOCKED_FROM_NORMATIVE_GOLD" not in codes
    assert "ADJUDICATIONS_BLOCKED_FROM_NORMATIVE_GOLD" in {
        item["code"] for item in report["manual_review"]
    }
    assert "normative_gold_eligible" not in report["counts"]["adjudication"]

    reconstruction = tmp_path / "reconstruction"
    reconstruction.mkdir()
    output_sha256 = {}
    for name in (
        "provision_identities.jsonl",
        "provision_versions.jsonl",
        "document_effectivity.jsonl",
        "effectivity_intervals.jsonl",
        "legislative_actions.jsonl",
        "relations.jsonl",
    ):
        (reconstruction / name).write_text("")
        output_sha256[name] = hashlib.sha256(b"").hexdigest()
    (reconstruction / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "inputs": report["output_sha256"],
                "normative_snapshot_status": "NOT_READY",
                "reconstruction_run_id": "reconstruction-test",
                "verified_normative_versions": 0,
                "verified_effectivity_intervals": 0,
                "verified_graph_edges": 0,
                "counts": {
                    "provision_versions": 1,
                    "relations": 1,
                    "effectivity_intervals:UNKNOWN": 1,
                    "effectivity_intervals:PARTIAL_START_VERIFIED_END_UNKNOWN": 1,
                },
                "output_sha256": output_sha256,
            }
        )
    )
    reconstructed_report = reconciliation_gate(
        catalog_path,
        directories["identity"],
        directories["structure"],
        directories["relations"],
        directories["legal_candidates"],
        directories["action_targets"],
        tmp_path / "reconstructed-readiness.json",
        adjudication,
        reconstruction,
    )

    reconstructed_codes = {item["code"] for item in reconstructed_report["blockers"]}
    assert "RECONSTRUCTION_EFFECTIVITY_START_UNKNOWN" in {
        item["code"] for item in reconstructed_report["manual_review"]
    }
    assert "RECONSTRUCTION_EFFECTIVITY_END_UNKNOWN" in {
        item["code"] for item in reconstructed_report["manual_review"]
    }
    assert "RECONSTRUCTION_RELATIONS_CANDIDATE_ONLY" not in reconstructed_codes
    assert "RECONSTRUCTION_RELATIONS_CANDIDATE_ONLY" in {
        item["code"] for item in reconstructed_report["non_blocking_diagnostics"]
    }
    assert reconstructed_report["inputs"]["reconstruction"]["run_id"] == ("reconstruction-test")


def test_verified_promotion_keeps_gold_blocked(tmp_path):
    promotion = tmp_path / "promotion"
    promotion.mkdir()
    rows = {
        "transition_promotion_decisions.jsonl": [
            {
                "legal_transition_decision": "VERIFIED",
                "normative_transition_eligible": True,
                "normative_gold_eligible": False,
            }
        ],
        "normative_provision_versions.jsonl": [
            {"normative_transition_eligible": True, "normative_gold_eligible": False}
        ],
        "normative_effectivity_intervals.jsonl": [
            {"normative_transition_eligible": True, "normative_gold_eligible": False},
            {"normative_transition_eligible": True, "normative_gold_eligible": False},
        ],
        "normative_legislative_actions.jsonl": [
            {"normative_graph_eligible": True, "normative_gold_eligible": False}
        ],
    }
    output_sha256 = {
        name: _write_json_lines(promotion / name, content) for name, content in rows.items()
    }
    inputs = {"transition_provision_transition_candidates.jsonl": "transition-sha"}
    (promotion / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "inputs": inputs,
                "counts": {
                    "legal_transition_decision:VERIFIED": 1,
                    "transition_promotion_decisions": 1,
                    "normative_provision_versions": 1,
                    "normative_effectivity_intervals": 2,
                    "normative_legislative_actions": 1,
                },
                "output_sha256": output_sha256,
            }
        )
    )

    run, checksums = _verified_promotion(promotion, "catalog-sha", inputs)

    assert run["counts"]["legal_transition_decision:VERIFIED"] == 1
    assert checksums == output_sha256


def test_promotion_report_replaces_chain_ready_blocker_without_unlocking_gold():
    fields, blockers = _promotion_report_fields(
        {
            "counts": {
                "legal_transition_decision:VERIFIED": 3,
                "legal_transition_decision:NEEDS_REVIEW": 1,
                "normative_provision_versions": 2,
                "normative_effectivity_intervals": 5,
                "normative_legislative_actions": 3,
            }
        },
        chain_ready=4,
    )

    assert fields == {
        "verified_normative_versions": 2,
        "verified_effectivity_intervals": 5,
        "verified_graph_edges": 3,
    }
    assert {item["code"]: item["count"] for item in blockers} == {
        "CHAIN_READY_TRANSITIONS_NEED_REVIEW": 1,
        "PROMOTED_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD": 3,
    }


def test_no_content_change_is_resolved_without_a_version_transition():
    assert (
        _blocked_transition_count(
            {
                "transition_candidates": 10,
                "chain_status:CHAIN_READY_REPLACEMENT": 2,
                "chain_status:CHAIN_READY_REPEAL": 1,
                "chain_status:CHAIN_NO_CONTENT_CHANGE": 2,
            }
        )
        == 5
    )


def test_domain_scope_gate_keeps_unresolved_and_gold_separate(tmp_path):
    directory = tmp_path / "domain"
    directory.mkdir()
    rows = {
        "domain_documents.jsonl": [
            {"labor_domain_eligible": True, "normative_gold_eligible": False}
        ],
        "verified_action_domain_decisions.jsonl": [
            {
                "domain_decision": "IN_SCOPE_SOURCE_BACKED",
                "labor_domain_eligible": True,
                "normative_gold_eligible": False,
            }
        ],
        "promoted_transition_domain_decisions.jsonl": [
            {
                "domain_decision": "IN_SCOPE_SOURCE_BACKED",
                "labor_domain_eligible": True,
                "normative_transition_eligible": True,
                "normative_gold_eligible": False,
            },
            {
                "domain_decision": "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED",
                "labor_domain_eligible": False,
                "normative_transition_eligible": True,
                "normative_gold_eligible": False,
            },
        ],
        "provision_domain_decisions.jsonl": [
            {
                "domain_decision": "IN_SCOPE_PROVISION_TEXT_SOURCE",
                "labor_domain_eligible": True,
                "normative_gold_eligible": False,
            },
            {
                "domain_decision": "OUT_OF_SCOPE_PROVISION_REVIEWED",
                "labor_domain_eligible": False,
                "normative_gold_eligible": False,
            },
        ],
        "domain_normative_provision_versions.jsonl": [
            {
                "domain_decision": "IN_SCOPE_VERIFIED_ACTION_PATH",
                "labor_domain_eligible": True,
                "normative_transition_eligible": True,
                "normative_gold_eligible": False,
            }
        ],
        "domain_normative_effectivity_intervals.jsonl": [
            {
                "domain_decision": "IN_SCOPE_VERIFIED_ACTION_PATH",
                "labor_domain_eligible": True,
                "normative_transition_eligible": True,
                "normative_gold_eligible": False,
            }
        ],
        "domain_normative_legislative_actions.jsonl": [
            {
                "domain_decision": "IN_SCOPE_VERIFIED_ACTION_PATH",
                "labor_domain_eligible": True,
                "normative_graph_eligible": True,
                "normative_gold_eligible": False,
            }
        ],
    }
    output_sha256 = {
        name: _write_json_lines(directory / name, content) for name, content in rows.items()
    }
    inputs = {"promotion_normative_legislative_actions.jsonl": "promotion-sha"}
    (directory / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "inputs": inputs,
                "counts": {
                    "domain_documents": 1,
                    "verified_action_domain_decisions": 1,
                    "promoted_transition_domain_decisions": 2,
                    "promoted_transition_domain:IN_SCOPE_SOURCE_BACKED": 1,
                    "promoted_transition_domain:OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED": 1,
                    "provision_domain_decisions": 2,
                    "provision_domain:IN_SCOPE_PROVISION_TEXT_SOURCE": 1,
                    "provision_domain:OUT_OF_SCOPE_PROVISION_REVIEWED": 1,
                    "domain_normative_provision_versions": 1,
                    "domain_normative_effectivity_intervals": 1,
                    "domain_normative_legislative_actions": 1,
                },
                "output_sha256": output_sha256,
            }
        )
    )

    run, checksums = _verified_domain_scope(directory, "catalog-sha", inputs)
    fields, blockers = _domain_report_fields(run, promoted_count=2)

    assert checksums == output_sha256
    assert fields == {
        "labor_domain_eligible_transitions": 1,
        "labor_domain_deferred_boundary_transitions": 0,
        "labor_domain_reviewed_out_transitions": 1,
        "labor_domain_eligible_provisions": 1,
        "labor_domain_reviewed_out_provisions": 1,
        "domain_normative_versions": 1,
        "domain_effectivity_intervals": 1,
        "domain_graph_edges": 1,
    }
    assert {item["code"]: item["count"] for item in blockers} == {
        "PROMOTED_TRANSITIONS_DOMAIN_UNRESOLVED": 0,
        "DOMAIN_BOUNDARY_TRANSITIONS_DEFERRED": 0,
        "DOMAIN_ELIGIBLE_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD": 1,
        "DOMAIN_PROVISIONS_UNRESOLVED": 0,
    }


def test_domain_relation_gate_keeps_source_verification_out_of_graph(tmp_path):
    directory = tmp_path / "domain-relations"
    directory.mkdir()
    decisions = [
        {
            "domain_slice": "DOMAIN_PRIORITY_BOUNDARY",
            "relation_review_decision": "VERIFIED_ACTION_BACKED",
            "review_status": "AUTO_VERIFIED",
            "source_relation_verified": True,
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "domain_slice": "DOMAIN_INTERNAL",
            "relation_review_decision": "VERIFIED_SOURCE_SPAN",
            "review_status": "AUTO_VERIFIED",
            "source_relation_verified": True,
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "domain_slice": "DOMAIN_INTERNAL",
            "relation_review_decision": "VERIFIED_SOURCE_SPAN_TYPE_CORRECTED",
            "review_status": "AUTO_VERIFIED",
            "source_relation_verified": True,
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "domain_slice": "DOMAIN_INTERNAL",
            "relation_review_decision": "VERIFIED_DIRECT_OFFICIAL_SOURCE",
            "review_status": "REVIEWED_VERIFIED",
            "source_relation_verified": True,
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "domain_slice": "DOMAIN_PRIORITY_BOUNDARY",
            "relation_review_decision": "NEEDS_SOURCE_SPAN",
            "review_status": "UNREVIEWED",
            "source_relation_verified": False,
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "domain_slice": "DOMAIN_PRIORITY_BOUNDARY",
            "relation_review_decision": "REVIEWED_OUT_RELATION_TYPE_FALSE_POSITIVE",
            "review_status": "REVIEWED_OUT",
            "source_relation_verified": False,
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "domain_slice": "DOMAIN_INTERNAL",
            "relation_review_decision": "REVIEWED_NO_DIRECT_SOURCE_FOUND",
            "review_status": "REVIEWED_UNRESOLVED",
            "source_relation_verified": False,
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
    ]
    verified = [
        {
            "verification_status": status,
            "valid_from": None,
            "valid_to": None,
            "start_bound_state": "UNKNOWN",
            "end_bound_state": "UNKNOWN",
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        }
        for status in (
            "VERIFIED_ACTION_BACKED_RELATION",
            "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
            "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
            "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
        )
    ]
    queue = [
        decisions[4]
        | {
            "review_priority": "CRITICAL",
        }
    ]
    rows = {
        "domain_relation_decisions.jsonl": decisions,
        "source_verified_domain_relations.jsonl": verified,
        "priority_relation_review_queue.jsonl": queue,
        "deferred_transition_relation_decisions.jsonl": [
            {
                "relation_metadata_status": "ACTION_RELATION_VERIFIED_METADATA_ABSENT",
                "relation_path_verification_status": "VERIFIED_ACTION_BACKED_RELATION_PATH",
                "effective_date": "2025-01-01",
                "effective_date_bound_state": "KNOWN",
                "labor_domain_relation_path_eligible": True,
                "normative_graph_eligible": False,
                "normative_gold_eligible": False,
            }
        ],
    }
    output_sha256 = {
        name: _write_json_lines(directory / name, content) for name, content in rows.items()
    }
    inputs = {"domain_documents.jsonl": "domain-sha"}
    counts = {
        "domain_relation_decisions": 7,
        "source_verified_domain_relations": 4,
        "priority_relation_review_queue": 1,
        "deferred_transition_relation_decisions": 1,
        "domain_slice:DOMAIN_PRIORITY_BOUNDARY": 3,
        "domain_slice:DOMAIN_INTERNAL": 4,
        "relation_review:VERIFIED_ACTION_BACKED": 1,
        "relation_review:VERIFIED_SOURCE_SPAN": 1,
        "relation_review:VERIFIED_SOURCE_SPAN_TYPE_CORRECTED": 1,
        "relation_review:VERIFIED_DIRECT_OFFICIAL_SOURCE": 1,
        "relation_review:NEEDS_SOURCE_SPAN": 1,
        "relation_review:REVIEWED_OUT_RELATION_TYPE_FALSE_POSITIVE": 1,
        "relation_review:REVIEWED_NO_DIRECT_SOURCE_FOUND": 1,
        "review_status:AUTO_VERIFIED": 3,
        "review_status:REVIEWED_VERIFIED": 1,
        "review_status:UNREVIEWED": 1,
        "review_status:REVIEWED_OUT": 1,
        "review_status:REVIEWED_UNRESOLVED": 1,
        "priority_boundary_source_verified": 1,
        "priority_boundary_unresolved": 1,
        "priority_boundary_reviewed_out": 1,
        "deferred_transition_relation:ACTION_RELATION_VERIFIED_METADATA_ABSENT": 1,
    }
    (directory / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "inputs": inputs,
                "normative_graph_status": ("BLOCKED_PENDING_TEMPORAL_RELATION_RECONCILIATION"),
                "normative_gold_status": "BLOCKED_PENDING_BENCHMARK_ADJUDICATION",
                "counts": counts,
                "output_sha256": output_sha256,
            }
        )
    )

    run, checksums = _verified_domain_relations(directory, "catalog-sha", inputs)
    fields, blockers = _domain_relation_report_fields(run)

    assert checksums == output_sha256
    assert fields == {
        "domain_relation_candidates_reviewed": 7,
        "domain_relation_decisions_source_verified": 4,
        "domain_relation_candidates_reviewed_out": 1,
        "domain_relation_candidates_reviewed_unresolved": 1,
        "domain_relation_candidates_unreviewed": 1,
        "domain_source_verified_relations": 4,
        "domain_priority_boundary_relations_source_verified": 1,
        "domain_priority_boundary_relations_unresolved": 1,
        "domain_priority_boundary_relations_reviewed_out": 1,
        "domain_deferred_transition_relation_paths_verified": 1,
        "domain_deferred_transition_relations_with_metadata": 0,
        "domain_deferred_transition_relations_action_only": 1,
    }
    assert {item["code"]: item["count"] for item in blockers} == {
        "DOMAIN_RELATIONS_NOT_SOURCE_VERIFIED": 2,
        "DOMAIN_RELATION_PRIORITY_QUEUE": 1,
        "DOMAIN_RELATION_SOURCE_REVIEWED_UNRESOLVED": 1,
        "DOMAIN_PRIORITY_BOUNDARY_RELATIONS_UNRESOLVED": 1,
        "DOMAIN_SOURCE_VERIFIED_RELATIONS_TEMPORAL_UNRESOLVED": 4,
        "DOMAIN_BOUNDARY_TRANSITIONS_RELATION_VERIFIED_NOT_MATERIALIZED": 1,
    }


def test_relation_interval_gate_verifies_partition_and_rejects_eligibility_leak(tmp_path):
    directory = tmp_path / "relation-intervals"
    directory.mkdir()
    source_path = tmp_path / "source-relations.jsonl"
    source_rows = [{"relation_id": f"relation-{index}"} for index in range(1, 4)]
    source_sha = _write_json_lines(source_path, source_rows)
    common = {
        "source_interval_start_bound_state": "UNKNOWN",
        "source_interval_end_bound_state": "UNKNOWN",
        "normative_gold_eligible": False,
    }
    decisions = [
        common
        | {
            "relation_id": "relation-1",
            "relation_temporal_decision": "VERIFIED_SOURCE_VERSION_INTERVAL",
            "valid_from": "2020-01-01",
            "valid_to": "2025-01-01",
            "start_bound_state": "KNOWN",
            "end_bound_state": "KNOWN",
            "review_status": "NOT_APPLICABLE",
            "normative_graph_eligible": True,
        },
        common
        | {
            "relation_id": "relation-2",
            "relation_temporal_decision": "ACTION_PATH_ONLY",
            "valid_from": None,
            "valid_to": None,
            "start_bound_state": "UNKNOWN",
            "end_bound_state": "UNKNOWN",
            "review_status": "NOT_APPLICABLE",
            "normative_graph_eligible": False,
        },
        common
        | {
            "relation_id": "relation-3",
            "relation_temporal_decision": "SOURCE_VERSION_END_UNKNOWN",
            "valid_from": None,
            "valid_to": None,
            "start_bound_state": "UNKNOWN",
            "end_bound_state": "UNKNOWN",
            "review_status": "REVIEWED_UNRESOLVED",
            "normative_graph_eligible": False,
        },
    ]
    normative = [
        decisions[0]
        | {
            "temporal_verification_status": "VERIFIED_SOURCE_VERSION_INTERVAL",
        }
    ]
    queue = [decisions[2]]
    output_sha256 = {
        "relation_interval_decisions.jsonl": _write_json_lines(
            directory / "relation_interval_decisions.jsonl", decisions
        ),
        "normative_domain_relations.jsonl": _write_json_lines(
            directory / "normative_domain_relations.jsonl", normative
        ),
        "relation_temporal_review_queue.jsonl": _write_json_lines(
            directory / "relation_temporal_review_queue.jsonl", queue
        ),
    }
    inputs = {"source_verified_relations": source_sha}
    counts = {
        "source_verified_relations": 3,
        "relation_interval_decisions": 3,
        "normative_domain_relations": 1,
        "relation_temporal_review_queue": 1,
        "relation_temporal_decision:VERIFIED_SOURCE_VERSION_INTERVAL": 1,
        "relation_temporal_decision:ACTION_PATH_ONLY": 1,
        "relation_temporal_decision:SOURCE_VERSION_END_UNKNOWN": 1,
        "review_status:NOT_APPLICABLE": 2,
        "review_status:REVIEWED_UNRESOLVED": 1,
        "reviewed_unresolved": 1,
        "unreviewed": 0,
        "relations_with_source_version": 2,
        "relations_without_source_version": 1,
    }
    run_path = directory / "run.json"
    run_path.write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "inputs": inputs,
                "normative_graph_status": "PARTIAL_TEMPORAL_CLOSURE",
                "normative_gold_status": "BLOCKED_PENDING_BENCHMARK_ADJUDICATION",
                "counts": counts,
                "output_sha256": output_sha256,
            }
        ),
        encoding="utf-8",
    )

    run, checksums = _verified_relation_intervals(directory, "catalog-sha", inputs, source_path)
    fields, blockers = _relation_interval_report_fields(run)

    assert checksums == output_sha256
    assert fields == {
        "domain_relation_temporal_audited": 3,
        "domain_relation_temporal_action_only": 1,
        "domain_relations_with_source_version": 2,
        "domain_relations_without_source_version": 1,
        "domain_relation_temporal_known": 1,
        "domain_relation_temporal_conflict": 0,
        "domain_relation_temporal_reviewed_unknown": 1,
        "domain_relation_temporal_unreviewed": 0,
        "domain_relation_normative_graph_eligible": 1,
        "details_or_guides_review_batch_total": 0,
        "details_or_guides_review_batch_reviewed_or_verified": 0,
        "details_or_guides_review_batch_unreviewed": 0,
    }
    assert {item["code"]: item["count"] for item in blockers} == {
        "DOMAIN_RELATION_TEMPORAL_REVIEW_UNRESOLVED": 1,
        "DOMAIN_RELATION_TEMPORAL_REVIEW_PENDING": 0,
        "DOMAIN_RELATION_INTERVAL_CONFLICT": 0,
        "DOMAIN_RELATION_ACTION_PATH_ONLY": 1,
        "DOMAIN_RELATIONS_BLOCKED_FROM_NORMATIVE_GOLD": 1,
    }

    decisions[2]["normative_graph_eligible"] = True
    output_sha256["relation_interval_decisions.jsonl"] = _write_json_lines(
        directory / "relation_interval_decisions.jsonl", decisions
    )
    run_data = json.loads(run_path.read_text(encoding="utf-8"))
    run_data["output_sha256"] = output_sha256
    run_path.write_text(json.dumps(run_data), encoding="utf-8")
    with pytest.raises(ReconciliationGateError, match="invalid relation temporal decision"):
        _verified_relation_intervals(directory, "catalog-sha", inputs, source_path)


def test_domain_boundary_gate_keeps_unknown_end_out_of_temporal_retrieval(tmp_path):
    directory = tmp_path / "domain-boundary"
    directory.mkdir()
    common = {
        "domain_decision": "IN_SCOPE_VERIFIED_RELATION_PATH",
        "labor_domain_eligible": True,
        "normative_gold_eligible": False,
    }
    rows = {
        "boundary_transition_domain_decisions.jsonl": [
            common
            | {
                "action_id": "action-1",
                "verified_relation_id": "relation-1",
                "normative_transition_eligible": True,
            }
        ],
        "boundary_domain_documents.jsonl": [
            common | {"document_id": "document-1", "whole_document_normative_eligible": False}
        ],
        "boundary_provision_domain_decisions.jsonl": [common | {"provision_id": "provision-1"}],
        "boundary_normative_legislative_actions.jsonl": [
            common
            | {
                "action_id": "action-1",
                "verified_relation_id": "relation-1",
                "normative_graph_eligible": True,
            }
        ],
        "boundary_normative_provision_versions.jsonl": [
            common
            | {
                "version_id": version_id,
                "content_hash": f"hash-{version_id}",
                "domain_action_ids": ["action-1"],
                "normative_transition_eligible": True,
                "boundary_temporal_status": status,
                "normative_temporal_query_eligible": eligible,
            }
            for version_id, status, eligible in (
                ("version-1", "VERIFIED_BOUNDED", True),
                ("version-2", "UNKNOWN_END_BOUND", False),
            )
        ],
        "boundary_normative_effectivity_intervals.jsonl": [
            common
            | {
                "version_id": "version-1",
                "domain_action_ids": ["action-1"],
                "normative_transition_eligible": True,
                "boundary_temporal_status": "VERIFIED_BOUNDED",
                "normative_temporal_query_eligible": True,
                "valid_from": "2024-01-01",
                "valid_to": "2025-01-01",
                "start_bound_state": "KNOWN",
                "end_bound_state": "KNOWN",
                "verification_status": "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
                "end_bound_source": "VBPL_OFFICIAL_EFFECTIVE_TO_ASSERTION",
                "end_bound_assertion_id": "date-1",
                "end_bound_artifact_id": "artifact-1",
                "end_bound_artifact_locator": "$.data.effTo",
                "end_bound_status_assertion_id": "status-1",
                "end_bound_status_artifact_locator": "$.data.effStatus.name",
            },
            common
            | {
                "version_id": "version-2",
                "domain_action_ids": ["action-1"],
                "normative_transition_eligible": True,
                "boundary_temporal_status": "UNKNOWN_END_BOUND",
                "normative_temporal_query_eligible": False,
                "valid_from": "2025-01-01",
                "valid_to": None,
                "start_bound_state": "KNOWN",
                "end_bound_state": "UNKNOWN",
                "verification_status": "VERIFIED_START_END_UNKNOWN",
            },
        ],
        "boundary_temporal_review_queue.jsonl": [
            {
                "version_id": "version-2",
                "review_reason": "CURRENT_NO_LATER_END_ASSERTION",
                "review_status": "REVIEWED_UNRESOLVED",
                "unresolved_review": {
                    "review_id": "review-1",
                    "decision_status": "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
                    "version_id": "version-2",
                    "target_document_id": "document-1",
                    "target_version_content_hash": "hash-version-2",
                    "review_reason": "CURRENT_NO_LATER_END_ASSERTION",
                },
                "candidate_action_ids": [],
                "candidate_resolution_statuses": [],
                "candidate_actions": [],
                "document_later_actions": [],
                "target_document_id": "document-1",
                "target_document_number": "1/2025/NĐ-CP",
                "target_document_title": "Nghị định thử nghiệm",
                "target_document_issue_date": "2025-01-01",
                "target_document_effectivity_status": "Còn hiệu lực",
                "official_source_url": "https://vbpl.example.test/1",
                "provision_path": ["ARTICLE:1"],
                "source_node_candidate_id": "node-1",
                "source_artifact_id": "artifact-1",
                "source_artifact_locator": "$.data.content[1]",
                "source_content_sha256": "source-sha",
                "version_content_hash": "hash-version-2",
                "valid_to": None,
                "end_bound_state": "UNKNOWN",
                "normative_temporal_query_eligible": False,
                "normative_gold_eligible": False,
            }
        ],
    }
    rows["domain_temporal_provision_versions.jsonl"] = [
        item
        | {
            "domain_origin": "DOMAIN_BOUNDARY",
            "domain_temporal_status": item["boundary_temporal_status"],
        }
        for item in rows["boundary_normative_provision_versions.jsonl"]
    ]
    rows["domain_temporal_effectivity_intervals.jsonl"] = [
        item
        | {
            "domain_origin": "DOMAIN_BOUNDARY",
            "domain_temporal_status": item["boundary_temporal_status"],
        }
        for item in rows["boundary_normative_effectivity_intervals.jsonl"]
    ]
    rows["domain_temporal_review_queue.jsonl"] = [
        item | {"domain_origin": "DOMAIN_BOUNDARY"}
        for item in rows["boundary_temporal_review_queue.jsonl"]
    ]
    output_sha256 = {
        name: _write_json_lines(directory / name, content) for name, content in rows.items()
    }
    inputs = {"domain_relation_decisions.jsonl": "relation-sha"}
    (directory / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "inputs": inputs,
                "normative_overlay_status": "PARTIAL_TEMPORAL_CLOSURE",
                "normative_gold_status": "BLOCKED_PENDING_BENCHMARK_ADJUDICATION",
                "counts": {
                    "boundary_transition_domain_decisions": 1,
                    "boundary_domain_documents": 1,
                    "boundary_existing_documents_reused": 0,
                    "boundary_provision_domain_decisions": 1,
                    "boundary_existing_provisions_reused": 0,
                    "boundary_normative_legislative_actions": 1,
                    "boundary_normative_provision_versions": 2,
                    "boundary_normative_effectivity_intervals": 2,
                    "boundary_temporal_review_queue": 1,
                    "boundary_temporal_review_documents": 1,
                    "boundary_temporal_reviewed_unknown": 1,
                    "boundary_temporal_unreviewed": 0,
                    "boundary_temporal:VERIFIED_BOUNDED": 1,
                    "boundary_temporal:UNKNOWN_END_BOUND": 1,
                    "boundary_temporal_official_document_expiry": 1,
                    "boundary_temporal_review:CURRENT_NO_LATER_END_ASSERTION": 1,
                    "boundary_temporal_review_status:REVIEWED_UNRESOLVED": 1,
                    "domain_temporal_provision_versions": 2,
                    "domain_temporal_effectivity_intervals": 2,
                    "domain_temporal_review_queue": 1,
                    "domain_temporal_review_documents": 1,
                    "domain_temporal_query_eligible": 1,
                    "domain_temporal_reviewed_unknown": 1,
                    "domain_temporal_unreviewed": 0,
                    "domain_temporal:VERIFIED_BOUNDED": 1,
                    "domain_temporal:UNKNOWN_END_BOUND": 1,
                    "domain_temporal_review:CURRENT_NO_LATER_END_ASSERTION": 1,
                    "domain_temporal_review_status:REVIEWED_UNRESOLVED": 1,
                },
                "output_sha256": output_sha256,
            }
        )
    )
    source_assertions = tmp_path / "source_assertions.jsonl"
    _write_json_lines(
        source_assertions,
        [
            {
                "assertion_id": "date-1",
                "subject_id": "vbpl:1",
                "field": "effective_to",
                "normalized_value": "2025-01-01",
                "artifact_id": "artifact-1",
                "artifact_locator": "$.data.effTo",
            },
            {
                "assertion_id": "status-1",
                "subject_id": "vbpl:1",
                "field": "effectivity_status",
                "normalized_value": "Hết hiệu lực toàn bộ",
                "artifact_id": "artifact-1",
                "artifact_locator": "$.data.effStatus.name",
            },
        ],
    )
    structure_candidates = tmp_path / "structure_candidates.jsonl"
    _write_json_lines(
        structure_candidates,
        [
            {
                "node_candidate_id": "node-1",
                "document_id": "document-1",
                "artifact_id": "artifact-1",
                "source_locator": "$.data.content[1]",
                "source_content_sha256": "source-sha",
            }
        ],
    )

    run, checksums = _verified_domain_boundary(
        directory,
        "catalog-sha",
        inputs,
        source_assertions,
        structure_candidates,
    )

    assert run["counts"]["boundary_temporal_review_queue"] == 1
    assert checksums == output_sha256

    with (directory / "boundary_temporal_review_queue.jsonl").open("a") as file:
        file.write("{}\n")
    with pytest.raises(ReconciliationGateError, match="not verified"):
        _verified_domain_boundary(
            directory,
            "catalog-sha",
            inputs,
            source_assertions,
            structure_candidates,
        )
