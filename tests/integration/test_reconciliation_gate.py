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


def test_target_semantic_replay_rejects_rehashed_wrong_subject(tmp_path):
    from labor_law_rag.cross_document.action_targets import resolve_action_targets
    from tests.integration.test_action_targets import _fixture, _relations_fixture

    catalog, legal, identity = _fixture(tmp_path)
    relations = _relations_fixture(tmp_path, catalog)
    target = tmp_path / "targets"
    receipt = resolve_action_targets(catalog, legal, identity, target, relations)
    directories = {"legal_candidates": legal, "identity": identity, "relations": relations}
    checksums = {
        "actions": receipt["input_action_candidates_sha256"],
        "identity_documents": receipt["input_identity_documents_sha256"],
        "relations": receipt["input_relation_candidates_sha256"],
        "action_targets": receipt["output_sha256"]["action_target_candidates.jsonl"],
    }
    reconciliation_module._verified_action_target_semantics(
        catalog, directories, receipt, checksums
    )
    path = target / "action_target_candidates.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows[0]["candidate_document_ids"] = ["wrong-subject"]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    checksums["action_targets"] = hashlib.sha256(path.read_bytes()).hexdigest()
    receipt["output_sha256"][path.name] = checksums["action_targets"]
    with pytest.raises(ReconciliationGateError, match="subject/number"):
        reconciliation_module._verified_action_target_semantics(
            catalog, directories, receipt, checksums
        )


def test_reviewed_unknown_relation_is_source_finding_not_global_integrity_failure():
    _, blockers = _relation_interval_report_fields(
        {
            "counts": {
                "source_verified_relations": 1,
                "relation_interval_decisions": 1,
                "normative_domain_relations": 0,
                "reviewed_unresolved": 1,
                "unreviewed": 0,
                "relation_temporal_decision:SOURCE_VERSION_END_UNKNOWN": 1,
            }
        }
    )
    finding = next(
        row for row in blockers if row["code"] == "DOMAIN_RELATION_TEMPORAL_REVIEW_UNRESOLVED"
    )
    assert finding["count"] == 1
    assert finding["code"] in reconciliation_module._SOURCE_FINDING_CODES
    assert (
        reconciliation_module.normalize_source_findings([finding])[0]["manual_review_required"]
        is False
    )


def test_locked_queue_producer_allows_consumer_change_but_rejects_rule_change(tmp_path):
    import labor_law_rag.cross_document.adjudication as adjudication_module
    from tests.integration.test_provision_domain_scope import _build

    _, _, queue, receipt = _build(tmp_path)
    producer = tmp_path / "queue_producer.py"
    original = Path(adjudication_module.__file__).read_text()
    producer.write_text(original + "\n# Code đã khóa tại lần dựng queue.\n")
    receipt["domain_processing_code_sha256"] = hashlib.sha256(producer.read_bytes()).hexdigest()
    adjudication_module.verify_domain_processing_partition(
        queue, receipt, queue_producer_code_path=producer
    )
    producer.write_text(
        original.replace('"early domain queue scope checksum mismatch"', '"đã đổi logic producer"')
    )
    # Sửa logic bên ngoài consumer phải bị từ chối dù hash khớp receipt.
    producer.write_text(producer.read_text() + "\nNEW_PRODUCER_RULE = True\n")
    receipt["domain_processing_code_sha256"] = hashlib.sha256(producer.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="producer logic mismatch"):
        adjudication_module.verify_domain_processing_partition(
            queue, receipt, queue_producer_code_path=producer
        )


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


def test_unresolved_provision_target_count_excludes_resolved_add_anchors(tmp_path):
    helper = getattr(reconciliation_module, "_unresolved_provision_target_count", None)
    assert callable(helper)
    rows = [
        {"resolution_status": "EXACT_UNIQUE"},
        {"resolution_status": "EXACT_ANCHOR_MATCH"},
        {
            "resolution_status": "EXACT_DOCUMENT_SCOPE",
            "reference_scope_complete": True,
            "scope_node_candidate_ids": ["node"],
        },
        {
            "resolution_status": "AGGREGATE_CHILD_ACTIONS",
            "reference_scope_complete": False,
            "aggregate_child_action_candidate_ids": ["child"],
        },
        {"resolution_status": "NO_STRUCTURE_MATCH"},
    ]
    (tmp_path / "action_provision_targets.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows)
    )
    assert helper(tmp_path) == 2


def test_reconciliation_gate_keeps_source_gaps_without_blocking_corpus_integrity(tmp_path):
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

    assert report["status"] == "CONTENT_VALIDATED"
    assert "normative_snapshot_status" not in report
    assert report["verified_effectivity_intervals"] == 0
    assert report["labor_domain_eligible_provisions"] == 0
    assert report["domain_normative_versions"] == 0
    assert report["counts"]["bootstrap_scope_selection_candidates"] == 1
    assert report["hard_blockers"] == report["blockers"] == []
    assert {item["code"] for item in report["source_findings"]} == {
        "IDENTITY_CONFLICTS",
        "STRUCTURE_GAPS",
        "UNRESOLVED_RELATION_ENDPOINTS",
        "UNADJUDICATED_ACTION_CANDIDATES",
        "UNADJUDICATED_EFFECTIVITY_CANDIDATES",
        "ACTION_TARGETS_UNRESOLVED",
    }
    assert {item["code"]: item["count"] for item in report["source_findings"]} == {
        "IDENTITY_CONFLICTS": 2,
        "STRUCTURE_GAPS": 7,
        "UNRESOLVED_RELATION_ENDPOINTS": 5,
        "UNADJUDICATED_ACTION_CANDIDATES": 6,
        "UNADJUDICATED_EFFECTIVITY_CANDIDATES": 7,
        "ACTION_TARGETS_UNRESOLVED": 6,
    }
    assert report["benchmark_gold_authorized"] is False
    assert all(item["manual_review_required"] is False for item in report["source_findings"])
    for finding in report["source_findings"]:
        if source_output := finding.get("source_output"):
            assert (
                hashlib.sha256(Path(source_output["path"]).read_bytes()).hexdigest()
                == (source_output["sha256"])
            )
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


def test_corpus_seal_revalidates_stage_gate_without_review_packets(tmp_path):
    from labor_law_rag.temporal.normative_closure import (
        NormativeClosureError,
        _revalidate_corpus_gate,
    )

    catalog, directories = _fixture(tmp_path)
    gate = reconciliation_gate(
        catalog,
        directories["identity"],
        directories["structure"],
        directories["relations"],
        directories["legal_candidates"],
        directories["action_targets"],
        tmp_path / "gate.json",
    )
    _revalidate_corpus_gate(tmp_path, gate)
    gate["counts"]["identity"]["identity_conflicts"] = 0
    with pytest.raises(NormativeClosureError, match="validator hiện hành: counts"):
        _revalidate_corpus_gate(tmp_path, gate)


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
        item["code"] for item in report["source_findings"]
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
        item["code"] for item in reconstructed_report["source_findings"]
    }
    assert "RECONSTRUCTION_EFFECTIVITY_END_UNKNOWN" in {
        item["code"] for item in reconstructed_report["source_findings"]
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


@pytest.mark.parametrize("source_base", [False, True])
def test_domain_scope_gate_keeps_unresolved_and_gold_separate(tmp_path, source_base):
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
    rec = None
    inputs = {"promotion_normative_legislative_actions.jsonl": "promotion-sha"}
    if source_base:
        rec = tmp_path / "reconstruction"
        rec.mkdir()
        base = {
            "version_id": "base-1",
            "provision_id": "provision-1",
            "text_normalized": "Nội dung nguồn trước khi sửa.",
        }
        rows["domain_normative_provision_versions.jsonl"] = [base]
        rows["domain_normative_legislative_actions.jsonl"][0]["ends_version_id"] = "base-1"
        inputs["reconstruction_provision_versions.jsonl"] = _write_json_lines(
            rec / "provision_versions.jsonl", [base]
        )
    output_sha256 = {
        name: _write_json_lines(directory / name, content) for name, content in rows.items()
    }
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

    run, checksums = _verified_domain_scope(directory, "catalog-sha", inputs, rec)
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
    if source_base:
        rows["domain_normative_provision_versions.jsonl"][0]["text_normalized"] = (
            "Nội dung bị sửa ngoài nguồn."
        )
        digest = _write_json_lines(
            directory / "domain_normative_provision_versions.jsonl",
            rows["domain_normative_provision_versions.jsonl"],
        )
        path = directory / "run.json"
        receipt = json.loads(path.read_text())
        receipt["output_sha256"]["domain_normative_provision_versions.jsonl"] = digest
        path.write_text(json.dumps(receipt))
        with pytest.raises(ReconciliationGateError, match="invalid domain normative row"):
            _verified_domain_scope(directory, "catalog-sha", inputs, rec)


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
    assert "DOMAIN_RELATION_PRIORITY_QUEUE" in reconciliation_module._SOURCE_FINDING_CODES


@pytest.mark.parametrize(
    "pending_reason", ["SOURCE_VERSION_END_UNKNOWN", "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED"]
)
def test_relation_interval_gate_verifies_partition_and_rejects_eligibility_leak(
    tmp_path, pending_reason
):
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
            "relation_temporal_decision": pending_reason,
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
        f"relation_temporal_decision:{pending_reason}": 1,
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


def test_rehashed_partial_repeal_transition_cannot_drop_or_change_its_scope_proof(tmp_path):
    from labor_law_rag.temporal.reconciliation_gate import _verified_transitions

    reference = {
        "structure_key": ["ARTICLE:3", "CLAUSE:3", "POINT:e"],
        "candidate_provision_ids": ["p"],
        "source_node_candidate_ids": ["node"],
    }
    mapping = {
        "source_action_candidate_id": "a",
        "candidate_provision_ids": ["p"],
        "action_type": "REPEAL",
        "resolution_status": "PARTIAL_EXACT_MATCH",
        "reference_scope_complete": False,
        "target_references_raw": ["điểm e khoản 3 Điều 3 và Phụ lục kèm theo"],
        "parsed_references": [reference],
    }
    transition = {
        "source_action_candidate_id": "a",
        "provision_id": "p",
        "action_type": "REPEAL",
        "target_resolution_status": "EXACT_UNIQUE",
        "reference_scope_complete": True,
        "target_provision_scope": reference,
        "source_target_resolution_status": "PARTIAL_EXACT_MATCH",
        "source_reference_scope_complete": False,
        "chain_status": "CHAIN_READY_REPEAL",
    }
    targets = tmp_path / "targets"
    targets.mkdir()
    (targets / "action_provision_targets.jsonl").write_text(json.dumps(mapping) + "\n")
    output = tmp_path / "transitions"
    output.mkdir()
    names = (
        "addition_version_candidates.jsonl",
        "successor_version_candidates.jsonl",
        "interval_adjustment_candidates.jsonl",
    )
    for name in names:
        (output / name).write_text("")

    def write(candidate):
        (output / "provision_transition_candidates.jsonl").write_text(json.dumps(candidate) + "\n")
        run = {
            "status": "SUCCEEDED",
            "catalog_sha256": "catalog",
            "inputs": {},
            "output_sha256": {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in output.glob("*.jsonl")
            },
            "counts": {
                "transition_candidates": 1,
                "successor_version_candidates": 0,
                "interval_adjustment_candidates": 0,
                "chain_status:CHAIN_READY_REPEAL": 1,
            },
        }
        (output / "run.json").write_text(json.dumps(run))

    write(transition)
    _verified_transitions(output, "catalog", {}, targets)
    changed = transition | {"target_provision_scope": reference | {"structure_key": ["ARTICLE:9"]}}
    missing = {
        key: value
        for key, value in transition.items()
        if key
        not in {
            "target_provision_scope",
            "source_target_resolution_status",
            "source_reference_scope_complete",
        }
    }
    for candidate in (changed, missing):
        write(candidate)
        with pytest.raises(ReconciliationGateError, match="Phạm vi bãi bỏ"):
            _verified_transitions(output, "catalog", {}, targets)


@pytest.mark.parametrize("tamper", [None, "instruction", "successor", "predecessor", "scope"])
def test_text_replacement_gate_replays_source_and_predecessor(tmp_path, tamper):
    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.temporal.reconciliation_gate import _verify_text_replacement_event
    from labor_law_rag.temporal.transitions import _text_replacement_instruction

    source_text = 'Thay thế cụm từ "cũ" bằng cụm từ "mới".'
    instruction = _text_replacement_instruction(source_text)
    assert instruction is not None
    previous = {
        "version_id": "previous",
        "provision_id": "p",
        "text_normalized": "Nội dung cũ.",
        "content_hash": hashlib.sha256("Nội dung cũ.".encode()).hexdigest(),
    }
    evidence = {
        "source_node_candidate_id": "node",
        "artifact_id": "artifact",
        "artifact_locator": "locator",
        "source_content_sha256": "source-hash",
        "source_action_candidate_id": "action",
        "source_adjudication_id": "adjudication",
        "replacement_span_start": instruction["source_span_start"],
        "replacement_span_end": instruction["source_span_end"],
    }
    text = "Nội dung mới." if tamper != "successor" else "Nội dung sai."
    digest = hashlib.sha256(text.encode()).hexdigest()
    successor = {
        "version_id": _stable_id("provision-version", "p", digest),
        "provision_id": "p",
        "text_normalized": text,
        "content_hash": digest,
        "evidence": [
            evidence
            | {
                "text_replacement_instruction": instruction,
                "predecessor_version_id": "previous",
                "predecessor_content_hash": previous["content_hash"],
            }
        ],
    }
    event = {
        "provision_id": "p",
        "source_action_candidate_id": "action",
        "source_adjudication_id": "adjudication",
        "predecessor_version_id": "previous",
        "successor_version_id": successor["version_id"],
        "content_status": "FULL_TEXT_REPLACEMENT_EXTRACTED",
        "text_replacement_instruction": instruction,
        "text_replacement_evidence": evidence,
    }
    if tamper == "instruction":
        event["text_replacement_instruction"] = instruction | {"new_text": "sai"}
    if tamper == "predecessor":
        previous["text_normalized"] = "Nội dung không có từ cũ cũ."
        previous["content_hash"] = hashlib.sha256(previous["text_normalized"].encode()).hexdigest()
    payloads = {
        "structure/structure_candidates.jsonl": {
            "node_candidate_id": "node",
            "artifact_id": "artifact",
            "source_locator": "locator",
            "source_content_sha256": "source-hash",
            "direct_content": source_text,
        },
        "targets/action_provision_targets.jsonl": {
            "source_action_candidate_id": "action",
            "candidate_provision_ids": ["p"],
            "resolution_status": "EXACT_UNIQUE" if tamper != "scope" else "PARTIAL_EXACT_MATCH",
            "action_type": "AMEND",
            "artifact_id": "artifact",
            "artifact_locator": "locator",
        },
        "reconstruction/provision_versions.jsonl": previous,
        "transitions/successor_version_candidates.jsonl": successor,
    }
    for name, row in payloads.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(row) + "\n")
    args = (
        event,
        *(tmp_path / name for name in ("structure", "reconstruction", "transitions", "targets")),
    )
    if tamper is None:
        _verify_text_replacement_event(*args)
    else:
        with pytest.raises(ReconciliationGateError):
            _verify_text_replacement_event(*args)


@pytest.mark.parametrize("tamper", [None, "date", "missing_proof", "partial_scope"])
def test_addition_document_end_replays_genesis_and_full_document_scope(tmp_path, tamper):
    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.temporal.reconciliation_gate import _verify_addition_document_end

    addition = {
        "provision_id": "added-provision:p",
        "version_id": "new",
        "target_document_id": "d",
        "source_action_candidate_id": "add",
        "structure_key": ["ARTICLE:7", "CLAUSE:2", "POINT:c"],
        "effective_date": "2015-11-25",
    }
    mapping = {
        "action_provision_target_id": "mapping",
        "source_action_candidate_id": "end",
        "target_document_id": "d",
        "source_adjudication_id": "adjudication",
        "action_type": "REPEAL",
        "target_scope_kind": "DOCUMENT",
        "document_scope_operation": "REPEAL",
        "resolution_status": "EXACT_DOCUMENT_SCOPE",
        "reference_scope_complete": True,
        "scope_node_candidate_ids": ["n"],
        "parsed_references": [],
        "artifact_id": "raw",
        "artifact_locator": "locator",
    }
    creator_id = _stable_id("provision-transition-candidate", "add", "d", addition["provision_id"])
    event = {
        "transition_candidate_id": _stable_id(
            "provision-transition-candidate", "end", "d", addition["provision_id"]
        ),
        "provision_id": addition["provision_id"],
        "predecessor_version_id": "new",
        "successor_version_id": None,
        "action_id": "action",
        "source_action_candidate_id": "end",
        "source_adjudication_id": "adjudication",
        "action_type": "REPEAL",
        "effective_date": "2020-04-15",
        "artifact_id": "raw",
        "artifact_locator": "locator",
        "chain_status": "CHAIN_READY_REPEAL",
        "content_status": "REPEAL_END_ONLY",
        "target_resolution_status": "EXACT_DOCUMENT_SCOPE",
        "target_scope_kind": "DOCUMENT",
        "document_scope_operation": "REPEAL",
        "reference_scope_complete": True,
        "addition_document_end_evidence": {
            "creating_transition_candidate_id": creator_id,
            "creating_source_action_candidate_id": "add",
            "ending_action_provision_target_id": "mapping",
        },
    }
    if tamper == "date":
        event["effective_date"] = "2021-01-01"
    if tamper == "missing_proof":
        event.pop("addition_document_end_evidence")
    if tamper == "partial_scope":
        mapping["reference_scope_complete"] = False
    rows = {
        "transitions/addition_version_candidates.jsonl": [addition],
        "transitions/provision_transition_candidates.jsonl": [
            {
                "transition_candidate_id": creator_id,
                "chain_status": "CHAIN_READY_ADDITION",
                "successor_version_id": "new",
                "effective_date": "2015-11-25",
            },
            event,
        ],
        "targets/action_provision_targets.jsonl": [
            mapping,
            {
                "source_action_candidate_id": "add",
                "target_document_id": "d",
                "action_type": "ADD",
                "reference_scope_complete": True,
                "addition_anchors": [{"new_structure_key": addition["structure_key"]}],
                "resolution_status": "EXACT_ANCHOR_MATCH",
                "parsed_references": [],
            },
        ],
        "reconstruction/legislative_actions.jsonl": [
            {
                "action_id": "action",
                "source_action_candidate_id": "end",
                "target_entity_id": "d",
                "effective_date": "2020-04-15",
            }
        ],
    }
    for name, payload in rows.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in payload))
    addition_path = tmp_path / "transitions/addition_version_candidates.jsonl"
    (addition_path.parent / "run.json").write_text(
        json.dumps(
            {
                "output_sha256": {
                    addition_path.name: hashlib.sha256(addition_path.read_bytes()).hexdigest(),
                }
            }
        )
    )
    args = (event, *(tmp_path / name for name in ("transitions", "reconstruction", "targets")))
    if tamper is None:
        _verify_addition_document_end(*args)
    else:
        with pytest.raises(ReconciliationGateError, match="Chuỗi ADD"):
            _verify_addition_document_end(*args)


@pytest.mark.parametrize(
    "tamper", [None, "missing_proof", "new_state_promoted", "wrong_date", "prior_blocker"]
)
def test_same_date_repeal_certifies_old_end_and_keeps_new_state_blocked(tmp_path, tamper):
    from labor_law_rag.temporal.reconciliation_gate import _verified_transitions

    ending = {
        "transition_candidate_id": "ending",
        "provision_id": "p",
        "source_action_candidate_id": "end",
        "effective_date": "2009-07-10",
        "action_type": "REPEAL",
        "content_status": "REPEAL_END_ONLY",
        "target_resolution_status": "EXACT_UNIQUE",
        "reference_scope_complete": True,
        "predecessor_version_id": "old",
        "successor_version_id": None,
        "chain_status": "CHAIN_READY_REPEAL",
        "same_date_end_evidence": ["amendment"],
    }
    amendment = ending | {
        "transition_candidate_id": "amendment",
        "source_action_candidate_id": "amend",
        "action_type": "AMEND",
        "content_status": "FULL_REPLACEMENT_EXTRACTED",
        "successor_version_id": "new",
        "chain_status": "BLOCKED_SAME_DATE_MULTIPLE_ACTIONS",
    }
    amendment.pop("same_date_end_evidence")
    if tamper == "missing_proof":
        ending.pop("same_date_end_evidence")
    if tamper == "new_state_promoted":
        amendment["chain_status"] = "CHAIN_READY_REPLACEMENT"
    if tamper == "wrong_date":
        ending["effective_date"] = "2010-01-01"
    events = [ending, amendment]
    if tamper == "prior_blocker":
        events.append(
            amendment
            | {
                "transition_candidate_id": "prior",
                "effective_date": "2008-01-01",
                "chain_status": "BLOCKED_UNSUPPORTED_EVENT",
            }
        )
    output, targets = tmp_path / "transitions", tmp_path / "targets"
    output.mkdir()
    targets.mkdir()
    (targets / "action_provision_targets.jsonl").write_text(
        json.dumps(
            {
                "source_action_candidate_id": "end",
                "candidate_provision_ids": ["p"],
                "resolution_status": "EXACT_UNIQUE",
            }
        )
        + "\n"
    )
    (output / "provision_transition_candidates.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in events)
    )
    for name in ("successor_version_candidates.jsonl", "interval_adjustment_candidates.jsonl"):
        (output / name).write_text("")
    counts = {
        "transition_candidates": len(events),
        "successor_version_candidates": 0,
        "interval_adjustment_candidates": 0,
    }
    for event in events:
        key = "chain_status:" + event["chain_status"]
        counts[key] = counts.get(key, 0) + 1
    (output / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog",
                "inputs": {},
                "counts": counts,
                "output_sha256": {
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in output.glob("*.jsonl")
                },
            }
        )
    )
    if tamper is None:
        _verified_transitions(output, "catalog", {}, targets)
    else:
        with pytest.raises(ReconciliationGateError, match="Cận cuối cùng ngày"):
            _verified_transitions(output, "catalog", {}, targets)
