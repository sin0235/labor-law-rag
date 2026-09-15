import csv
import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.temporal.manual_review_master import build_manual_review_master


def _write_json(path: Path, value: object) -> str:
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(directory: Path, name: str, checksum: str, run_name: str = "run.json") -> None:
    _write_json(
        directory / run_name,
        {"status": "SUCCEEDED", "output_sha256": {name: checksum}},
    )


def _fixture(tmp_path: Path) -> tuple[Path, Path]:
    directories = {
        name: tmp_path / name
        for name in ("identity", "adjudication", "relations", "boundary", "temporal")
    }
    for directory in directories.values():
        directory.mkdir()

    documents = [
        {
            "document_id": "document-source",
            "number_normalized": "01/2025/TT-X",
            "title": "Văn bản nguồn",
        },
        {
            "document_id": "document-target",
            "number_normalized": "02/2025/TT-X",
            "title": "Văn bản đích",
        },
    ]
    checksum = _write_jsonl(directories["identity"] / "documents.jsonl", documents)
    _run(directories["identity"], "documents.jsonl", checksum)

    adjudication = [
        {
            "review_item_id": "review-1",
            "subject_id": "action-1",
            "asserting_document": {
                "document_id": "document-source",
                "number": "01/2025/TT-X",
                "title": "Văn bản nguồn",
            },
            "candidate_target_documents": [
                {
                    "document_id": "document-target",
                    "number": "02/2025/TT-X",
                    "title": "Văn bản đích",
                }
            ],
            "action_type": "AMEND",
            "target_resolution_status": "AMBIGUOUS_EXACT_NUMBER",
            "artifact_id": "artifact-adjudication",
            "artifact_locator": "$.items[1]",
            "source_span_start": 0,
            "source_span_end": 4,
            "source_span_text": "Sửa",
            "source_context": "Sửa văn bản đích",
            "adjudication": {"decision": "CONFLICT", "notes": "Chưa rõ đích."},
        }
    ]
    checksum = _write_jsonl(
        directories["adjudication"] / "manual_review_required.jsonl", adjudication
    )
    _run(
        directories["adjudication"],
        "manual_review_required.jsonl",
        checksum,
        "decision_run.json",
    )

    relations = [
        {
            "relation_candidate_id": "relation-candidate-1",
            "source_document_id": "document-source",
            "target_document_id": "document-target",
            "relation_type_candidate": "REFERENCES",
            "relation_review_decision": "NEEDS_SOURCE_SPAN",
            "review_status": "UNREVIEWED",
            "artifact_id": "artifact-relation",
            "artifact_locator": "$.references[1]",
        }
    ]
    checksum = _write_jsonl(directories["relations"] / "domain_relation_decisions.jsonl", relations)
    _run(directories["relations"], "domain_relation_decisions.jsonl", checksum)

    boundary = [
        {
            "version_id": "version-1",
            "domain_origin": "DOMAIN_BOUNDARY",
            "provision_id": "provision-1",
            "target_document_id": "document-source",
            "target_document_number": "01/2025/TT-X",
            "target_document_title": "Văn bản nguồn",
            "review_status": "REVIEWED_UNRESOLVED",
            "review_reason": "UNKNOWN_END_BOUND",
            "version_content_hash": "hash-1",
            "source_artifact_id": "artifact-boundary",
            "source_artifact_locator": "$.items[2]",
            "unresolved_review": {
                "decision_status": "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
                "review_basis": "Không thấy căn cứ trực tiếp.",
            },
        },
        {
            "version_id": "version-2",
            "domain_origin": "DOMAIN_SCOPE",
            "provision_id": "provision-2",
            "target_document_id": "document-source",
            "target_document_number": "01/2025/TT-X",
            "target_document_title": "Văn bản nguồn",
            "review_status": "REVIEWED_UNRESOLVED",
            "review_reason": "DOCUMENT_EXPIRY_DATE_NOT_AFTER_VERSION_START",
            "version_content_hash": "hash-2",
            "source_artifact_id": "artifact-boundary",
            "source_artifact_locator": "$.items[2]",
            "unresolved_review": {
                "decision_status": "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
                "review_basis": "Metadata hiệu lực mâu thuẫn với transition muộn hơn.",
            },
        },
    ]
    checksum = _write_jsonl(
        directories["boundary"] / "domain_temporal_review_queue.jsonl", boundary
    )
    _run(directories["boundary"], "domain_temporal_review_queue.jsonl", checksum)

    temporal = [
        {
            "relation_id": "relation-1",
            "source_entity_id": "document-source",
            "target_entity_id": "document-target",
            "relation_type": "REFERENCES",
            "relation_temporal_decision": "SOURCE_VERSION_INTERVAL_CONFLICT",
            "review_status": "UNREVIEWED",
            "manual_review_priority": "CRITICAL",
            "manual_review_focus": "CONFLICTING_SOURCE_INTERVALS",
            "artifact_id": "artifact-temporal",
            "artifact_locator": "$.items[3]",
            "source_span_text": "Dẫn chiếu văn bản đích",
        }
    ]
    checksum = _write_jsonl(
        directories["temporal"] / "relation_temporal_review_queue.jsonl", temporal
    )
    _run(directories["temporal"], "relation_temporal_review_queue.jsonl", checksum)

    artifacts = []
    for suffix in ("adjudication", "relation", "boundary", "temporal"):
        artifacts.append(
            {
                "artifact_id": f"artifact-{suffix}",
                "artifact_key": f"vbpl-{suffix}",
                "sha256": f"sha-{suffix}",
                "source_url": f"https://vbpl.vn/{suffix}",
                "storage_path": f"data/raw/{suffix}.json",
            }
        )
    manifest = tmp_path / "manifest.json"
    manifest_sha = _write_json(manifest, {"artifacts": artifacts})
    report = tmp_path / "reconciliation.json"
    _write_json(
        report,
        {
            "status": "BLOCKED_FOR_RECONCILIATION",
            "snapshot_cutoff": "2026-08-04",
            "inputs": {
                "identity": {"path": str(directories["identity"])},
                "adjudication": {"path": str(directories["adjudication"])},
                "domain_relations": {"path": str(directories["relations"])},
                "domain_boundary": {"path": str(directories["boundary"])},
                "relation_intervals": {"path": str(directories["temporal"])},
                "source_manifest": {"path": str(manifest), "sha256": manifest_sha},
            },
        },
    )
    return report, directories["temporal"] / "relation_temporal_review_queue.jsonl"


def test_manual_review_master_is_one_fail_closed_table(tmp_path):
    report, _ = _fixture(tmp_path)
    output = tmp_path / "master.csv"

    result = build_manual_review_master(report, output, tmp_path)
    with output.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    assert result["rows"] == 5
    assert result["requires_user_decision"] == 3
    assert {row["case_type"] for row in rows} == {
        "ADJUDICATION_CONFLICT",
        "BOUNDARY_END_BOUND",
        "DOMAIN_SCOPE_END_BOUND",
        "DOMAIN_RELATION_SOURCE",
        "RELATION_TEMPORAL",
    }
    assert all(row["normative_graph_eligible"] == "false" for row in rows)
    assert all(row["normative_gold_eligible"] == "false" for row in rows)
    assert [row["priority"] for row in rows[:3]] == ["CRITICAL", "CRITICAL", "CRITICAL"]
    conflict = next(row for row in rows if row["case_type"] == "DOMAIN_SCOPE_END_BOUND")
    assert conflict["workflow_action"] == "REVIEW_OFFICIAL_TEMPORAL_CONFLICT"


def test_manual_review_master_rejects_stale_queue(tmp_path):
    report, temporal_path = _fixture(tmp_path)
    temporal_path.write_text(temporal_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="checksum output không khớp"):
        build_manual_review_master(report, tmp_path / "master.csv", tmp_path)


def test_manual_review_master_uses_explicit_source_coverage_queue(tmp_path):
    report, _ = _fixture(tmp_path)
    source_coverage_queue = (
        tmp_path / "expand" / "source_coverage" / "official_source_gap_queue.jsonl"
    )
    source_coverage_queue.parent.mkdir(parents=True)
    source_coverage_queue.write_text(
        json.dumps({"source_id": "source-gap-1", "selection_reason": "missing_official"}) + "\n",
        encoding="utf-8",
    )

    output = tmp_path / "master.csv"
    result = build_manual_review_master(
        report,
        output,
        tmp_path,
        source_coverage_queue=source_coverage_queue,
    )

    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert result["by_case_type"]["SOURCE_COVERAGE"] == 1
    assert any(row["case_type"] == "SOURCE_COVERAGE" for row in rows)


def test_manual_review_master_keeps_transition_source_evidence(tmp_path):
    report, _ = _fixture(tmp_path)
    stages = {
        "reconstruction": {
            "provision_identities.jsonl": [
                {"provision_id": "provision-1", "document_id": "document-source"}
            ],
            "provision_versions.jsonl": [
                {"version_id": "version-1", "provision_id": "provision-1"}
            ],
            "effectivity_intervals.jsonl": [],
        },
        "provision_targets": {"action_provision_targets.jsonl": []},
        "transitions": {
            "provision_transition_candidates.jsonl": [
                {
                    "transition_candidate_id": "transition-1",
                    "provision_id": "provision-1",
                    "action_type": "AMEND",
                    "chain_status": "BLOCKED_UNSUPPORTED_EVENT",
                    "artifact_id": "artifact-adjudication",
                    "artifact_locator": "$.items[1]",
                }
            ]
        },
        "promotion": {
            "transition_promotion_decisions.jsonl": [
                {
                    "promotion_decision_id": "promotion-1",
                    "transition_candidate_id": "transition-1",
                    "legal_transition_decision": "NEEDS_REVIEW",
                    "reason_codes": ["EFFECTIVITY_EVIDENCE_MISSING"],
                }
            ]
        },
        "domain_scope": {
            "provision_domain_decisions.jsonl": [
                {
                    "provision_id": "provision-1",
                    "document_id": "document-source",
                    "domain_decision": "HDLD_LIFECYCLE",
                }
            ],
            "domain_documents.jsonl": [{"document_id": "document-source"}],
            "promoted_transition_domain_decisions.jsonl": [],
        },
    }
    payload = json.loads(report.read_text(encoding="utf-8"))
    for stage, files in stages.items():
        stage_dir = tmp_path / stage
        stage_dir.mkdir()
        payload["inputs"][stage] = {"path": str(stage_dir)}
        output_hashes = {}
        for name, rows in files.items():
            output_hashes[name] = _write_jsonl(stage_dir / name, rows)
        _write_json(stage_dir / "run.json", {"status": "SUCCEEDED", "output_sha256": output_hashes})
    _write_json(report, payload)

    output = tmp_path / "master.csv"
    build_manual_review_master(report, output, tmp_path)

    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    transition = next(
        row for row in rows if row["review_case_id"] == "TRANSITION_CHAIN:transition-1"
    )
    assert transition["artifact_key"] == "vbpl-adjudication"
    assert transition["artifact_locator"] == "$.items[1]"
    assert transition["official_source_url"] == "https://vbpl.vn/adjudication"


def test_manual_review_master_accepts_finalized_adjudication_output(tmp_path):
    report, _ = _fixture(tmp_path)
    adjudication_dir = tmp_path / "adjudication"
    adjudications = [
        {
            "review_item_id": "review-1",
            "subject_type": "LEGISLATIVE_ACTION_CANDIDATE",
            "subject_id": "action-1",
            "decision": "NEEDS_SOURCE",
            "legal_basis": "Nguồn chính thức cần bổ sung.",
            "notes": "Thiếu target chính thức.",
            "review_evidence": {
                "artifact_id": "artifact-adjudication",
                "artifact_locator": "$.items[1]",
                "asserting_source_url": "https://vbpl.vn/adjudication",
                "source_span_start": 0,
                "source_span_end": 4,
                "source_span_text": "Sửa",
            },
            "evidence_gate_reason": "official source span incomplete",
        }
    ]
    adjudications_path = adjudication_dir / "adjudications.jsonl"
    adjudications_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in adjudications),
        encoding="utf-8",
    )
    checksum = hashlib.sha256(adjudications_path.read_bytes()).hexdigest()
    (adjudication_dir / "manual_review_required.jsonl").unlink()
    _write_json(
        adjudication_dir / "decision_run.json",
        {"status": "SUCCEEDED", "output_sha256": {"adjudications.jsonl": checksum}},
    )

    output = tmp_path / "finalized-master.csv"
    result = build_manual_review_master(report, output, tmp_path)
    with output.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    assert result["rows"] == 5
    gap = next(row for row in rows if row["case_type"] == "ADJUDICATION_SOURCE_GAP")
    assert gap["requires_user_decision"] == "true"
    assert gap["reason_code"] == "official source span incomplete"
