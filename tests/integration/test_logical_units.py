import hashlib
import json
from pathlib import Path

from labor_law_rag.chunking.logical_units import (
    _bound_official_status_assertion,
    _reviewed_window_candidate,
    _source_content_verification,
    _temporal_eligible,
    _unit,
    build_logical_units,
)
from labor_law_rag.temporal.applicability import produce_applicability
from labor_law_rag.temporal.eligibility import materialize_eligibility


def test_explicit_false_temporal_flag_overrides_verified_interval():
    interval = {
        "valid_from": "2025-01-01",
        "valid_to": "2026-01-01",
        "start_bound_state": "KNOWN",
        "end_bound_state": "KNOWN",
        "verification_status": "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
    }
    assert _temporal_eligible({}, interval) is True
    assert _temporal_eligible({"normative_temporal_query_eligible": False}, interval) is False
    assert _temporal_eligible({}, interval | {"normative_temporal_query_eligible": False}) is False


def test_reviewed_window_candidate_requires_verified_content_and_ordinary_unknown_end():
    text_raw = "Nội dung đã xác minh"
    provenance = {
        "artifact_id": "artifact-1",
        "artifact_sha256": "a" * 64,
        "source_content_hash": "b" * 64,
        "source_locator": "$.data.content",
    }
    proof = {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": provenance["artifact_id"],
        "artifact_sha256": provenance["artifact_sha256"],
        "source_content_sha256": provenance["source_content_hash"],
        "version_content_sha256": hashlib.sha256(text_raw.encode()).hexdigest(),
        "source_locator": provenance["source_locator"],
        "source_element_indexes": [1],
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }
    version = {
        "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
        "source_content_verification": proof,
    }
    interval = {
        "valid_from": "2024-01-02",
        "valid_to": None,
        "start_bound_state": "KNOWN",
        "end_bound_state": "UNKNOWN",
        "verification_status": "VERIFIED_START_END_UNKNOWN",
        "source_role": "NORMATIVE_DOCUMENT",
    }
    assert _reviewed_window_candidate(version, interval, provenance, text_raw, proof) is True
    assert (
        _reviewed_window_candidate(
            version, interval | {"source_role": "CONSOLIDATED_TEXT"}, provenance, text_raw, proof
        )
        is False
    )
    assert (
        _reviewed_window_candidate(
            version | {"normative_temporal_query_eligible": False},
            interval,
            provenance,
            text_raw,
            proof,
        )
        is False
    )
    assert (
        _reviewed_window_candidate(
            version,
            interval | {"normative_temporal_query_eligible": False},
            provenance,
            text_raw,
            proof,
        )
        is False
    )
    assert (
        _reviewed_window_candidate(
            version,
            interval | {"verification_status": "UNKNOWN"},
            provenance,
            text_raw,
            proof,
        )
        is False
    )
    assert (
        _reviewed_window_candidate(
            version,
            interval | {"end_bound_state": "CONFLICT"},
            provenance,
            text_raw,
            proof,
        )
        is False
    )
    assert (
        _reviewed_window_candidate(
            version, interval | {"valid_from": "2024-02-30"}, provenance, text_raw, proof
        )
        is False
    )
    assert (
        _reviewed_window_candidate(
            version,
            interval,
            provenance,
            text_raw + " ",
            proof,
        )
        is False
    )


def test_legacy_verified_content_can_be_window_candidate_with_checked_provenance():
    provenance = {
        "artifact_id": "artifact-1",
        "artifact_sha256": "a" * 64,
        "source_content_hash": "b" * 64,
        "source_locator": "$.data.content",
    }
    interval = {
        "valid_from": "2024-01-02",
        "valid_to": None,
        "start_bound_state": "KNOWN",
        "end_bound_state": "UNKNOWN",
        "verification_status": "PARTIAL_START_VERIFIED_END_UNKNOWN",
        "source_role": "NORMATIVE_DOCUMENT",
    }
    assert (
        _reviewed_window_candidate(
            {"verification_status": "VERIFIED"},
            interval,
            provenance,
            "Nội dung đã xác minh",
            None,
        )
        is True
    )
    assert (
        _reviewed_window_candidate(
            {"verification_status": "VERIFIED"},
            interval,
            provenance | {"source_content_hash": None},
            "Nội dung đã xác minh",
            None,
        )
        is False
    )


def test_status_assertion_copy_requires_document_artifact_binding():
    assertion = {
        "status_raw": "Còn hiệu lực",
        "assertion_id": "status-1",
        "artifact_id": "artifact-1",
        "artifact_sha256": "a" * 64,
        "artifact_locator": "$.data.effStatus.name",
        "bound_scope": "DOCUMENT",
        "observed_at": None,
        "source_role": "CONSOLIDATED_TEXT",
    }
    provenance = {"artifact_id": "artifact-1", "artifact_sha256": "a" * 64}
    interval = {
        "official_status_assertion": assertion,
        "source_role": "CONSOLIDATED_TEXT",
    }

    assert _bound_official_status_assertion(interval, provenance) is assertion
    assert _bound_official_status_assertion(interval, provenance | {"artifact_id": "other"}) is None
    assert (
        _bound_official_status_assertion(
            interval,
            provenance | {"artifact_sha256": "c" * 64},
        )
        is None
    )
    assert (
        _bound_official_status_assertion(
            interval | {"source_role": "NORMATIVE_DOCUMENT"},
            provenance,
        )
        is None
    )
    assert _bound_official_status_assertion(
        interval
        | {
            "source_role": "SOURCE_REFERENCE_ONLY",
            "official_status_assertion": assertion | {"source_role": "SOURCE_REFERENCE_ONLY"},
        },
        provenance,
    ) == assertion | {"source_role": "SOURCE_REFERENCE_ONLY"}


def test_status_assertion_can_bind_canonical_document_metadata_artifact():
    assertion = {
        "status_raw": "Còn hiệu lực",
        "assertion_id": "status-source-artifact",
        "document_id": "document-source",
        "artifact_id": "metadata-artifact",
        "artifact_sha256": "b" * 64,
        "artifact_locator": "$.data.effStatus.name",
        "bound_scope": "DOCUMENT",
        "observed_at": None,
        "source_role": "CONSOLIDATED_TEXT",
        "source_updated_at": "not-a-date",
        "source_updated_at_locator": "$.data.updatedDate",
    }
    interval = {
        "document_id": "document-source",
        "source_role": "CONSOLIDATED_TEXT",
        "official_status_assertion": assertion,
    }
    provenance = {"artifact_id": "content-attachment", "artifact_sha256": "a" * 64}
    artifacts = {"metadata-artifact": {"sha256": "b" * 64}}

    assert _bound_official_status_assertion(interval, provenance, artifacts) is assertion
    assert (
        _bound_official_status_assertion(
            interval | {"document_id": "document-other"}, provenance, artifacts
        )
        is None
    )
    assert (
        _bound_official_status_assertion(
            interval, provenance, {"metadata-artifact": {"sha256": "c" * 64}}
        )
        is None
    )


def test_source_content_proof_binds_unit_text_and_official_provenance():
    text_raw = "Nội dung quy phạm"
    proof = {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": "artifact-1",
        "artifact_sha256": "a" * 64,
        "source_content_sha256": "b" * 64,
        "version_content_sha256": hashlib.sha256(text_raw.encode()).hexdigest(),
        "source_locator": "$.data.content.elements[4]",
        "source_element_indexes": [4],
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }
    version = {
        "source_content_verification": proof,
        "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
    }
    provenance = {
        "artifact_id": "artifact-1",
        "artifact_sha256": "a" * 64,
        "source_content_hash": "b" * 64,
        "source_locator": "$.data.content.elements[4]",
    }

    assert _source_content_verification(version, text_raw, provenance) == proof
    assert _source_content_verification(version, text_raw + " ", provenance) is None
    assert (
        _source_content_verification(version, text_raw, provenance | {"artifact_sha256": "c" * 64})
        is None
    )


def test_logical_unit_forwards_source_proof_without_changing_retrieval_hash():
    text_raw = "Nội dung quy phạm"
    proof = {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": "artifact-1",
        "artifact_sha256": "a" * 64,
        "source_content_sha256": "b" * 64,
        "version_content_sha256": hashlib.sha256(text_raw.encode()).hexdigest(),
        "source_locator": "$.data.content.elements[4]",
        "source_element_indexes": [4],
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }
    unit = _unit(
        source_type="PROVISION_VERSION",
        source_id="version-1",
        unit_type="PROVISION_VERSION",
        header_lines=["[UNIT_TYPE] PROVISION_VERSION"],
        text_raw=text_raw,
        provenance={},
        temporal={},
        snapshot_cutoff="2026-09-04",
        verification_status="CANDIDATE_TRANSITION_UNRESOLVED",
        normative_retrieval_eligible=True,
        source_content_verification=proof,
    )

    assert unit["text_raw"] == text_raw
    assert unit["source_content_verification"] == proof
    assert unit["verification_status"] == "CANDIDATE_TRANSITION_UNRESOLVED"
    assert unit["content_hash"] == hashlib.sha256(unit["retrieval_text"].encode()).hexdigest()
    assert unit["content_hash"] != proof["version_content_sha256"]


from labor_law_rag.temporal.reconstruct import _partial_document_open_ended
from tests.integration.catalog_fixture import catalog_v2


def _write_json(path: Path, value: object) -> str:
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stage(directory: Path, catalog_sha: str, outputs: dict[str, list[dict]], inputs=None) -> dict:
    checksums = {name: _write_jsonl(directory / name, rows) for name, rows in outputs.items()}
    _write_json(
        directory / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": catalog_sha,
            "inputs": inputs or {},
            "output_sha256": checksums,
        },
    )
    return checksums


def test_partial_document_requires_complete_action_coverage_before_opening_interval():
    document = {
        "document_id": "document-partial",
        "artifact_id": "artifact-1",
        "artifact_locator": "$.data",
        "effectivity_status_raw": "Hết hiệu lực một phần",
    }
    version = {"version_id": "version-1", "artifact_id": "artifact-1"}
    interval = {
        "valid_from": "2021-01-01",
        "valid_to": None,
        "end_bound_state": "UNKNOWN",
        "verification_status": "PARTIAL_START_VERIFIED_END_UNKNOWN",
    }

    assert _partial_document_open_ended(document, version, interval, None, "2026-09-04") is None
    assert (
        _partial_document_open_ended(
            document,
            version,
            interval,
            {
                "coverage_status": "INCOMPLETE",
                "snapshot_cutoff": "2026-09-04",
            },
            "2026-09-04",
        )
        is None
    )


def test_partial_document_opens_only_unaffected_version_after_coverage():
    document = {
        "document_id": "document-partial",
        "artifact_id": "artifact-1",
        "artifact_locator": "$.data",
        "effectivity_status_raw": "Hết hiệu lực một phần",
    }
    interval = {
        "valid_from": "2021-01-01",
        "valid_to": None,
        "end_bound_state": "UNKNOWN",
        "verification_status": "PARTIAL_START_VERIFIED_END_UNKNOWN",
    }
    coverage = {
        "coverage_status": "COMPLETE",
        "snapshot_cutoff": "2026-09-04",
        "affected_version_ids": ["version-affected"],
        "coverage_basis": "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT",
        "coverage_certificate_id": "coverage:document-partial:2026-09-04",
        "source_artifact_ids": ["artifact-1"],
        "verified_action_ids": ["action-amend"],
        "unresolved_action_candidate_ids": [],
    }

    opened = _partial_document_open_ended(
        document,
        {"version_id": "version-unaffected", "artifact_id": "artifact-1"},
        interval,
        coverage,
        "2026-09-04",
    )
    assert opened is not None
    assert opened["end_bound_state"] == "OPEN_ENDED_VERIFIED"
    assert opened["verification_status"] == "OPEN_ENDED_VERIFIED"
    assert opened["closure_basis"] == "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT"
    assert (
        _partial_document_open_ended(
            document,
            {"version_id": "version-affected", "artifact_id": "artifact-1"},
            interval,
            coverage,
            "2026-09-04",
        )
        is None
    )


def test_logical_units_keep_content_when_temporal_end_is_unknown(tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog_sha = _write_json(
        catalog,
        catalog_v2(
            {
                "schema_version": 2,
                "snapshot_cutoff": "2026-08-04",
                "sources": {
                    "vbpl": {
                        "source_url": "https://vbpl.vn/",
                        "access": "public",
                        "license": "not_declared",
                        "allowed_hosts": ["vbpl.vn"],
                        "limitations": [],
                    }
                },
                "artifacts": [
                    {
                        "artifact_key": "vbpl-test-record",
                        "source": "vbpl",
                        "url": "https://vbpl.vn/test",
                    }
                ],
            }
        ),
    )
    manifest = tmp_path / "manifest.json"
    _write_json(
        manifest,
        {
            "schema_version": 3,
            "snapshot_cutoff": "2026-08-04",
            "timezone": "Asia/Ho_Chi_Minh",
            "status": "SUCCEEDED",
            "active_catalog_sha256": catalog_sha,
            "catalog_sha256": catalog_sha,
            "processing_runs": [
                {
                    "processing_run_id": "fixture-run",
                    "catalog_sha256": catalog_sha,
                    "status": "SUCCEEDED",
                    "requested": 1,
                    "succeeded": 1,
                    "failed": 0,
                    "skipped": 0,
                }
            ],
            "fetch_runs": [],
            "artifacts": [
                {
                    "artifact_id": "artifact-1",
                    "artifact_key": "vbpl-test-record",
                    "sha256": "a" * 64,
                    "source_url": "https://vbpl.vn/test",
                    "storage_path": "data/raw/test.json",
                    "source_id": "fixture-0",
                    "document_key": "FIXTURE/0",
                    "validation": {"status": "PASSED"},
                    "byte_size": 1,
                }
            ],
        },
    )
    directories = {
        name: tmp_path / name
        for name in ("identity", "reconstruction", "scope", "boundary", "relations", "out")
    }
    for directory in directories.values():
        directory.mkdir()

    documents = [
        {
            "document_id": "document-source",
            "number_normalized": "01/2025/TT-X",
            "title": "Văn bản nguồn",
            "type_raw": "Thông tư",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.data",
            "effectivity_status_raw": "Còn hiệu lực",
            "effective_to": None,
        },
        {
            "document_id": "document-target",
            "number_normalized": "02/2025/TT-X",
            "title": "Văn bản đích",
        },
    ]
    _stage(directories["identity"], catalog_sha, {"documents.jsonl": documents})
    provisions = [
        {
            "provision_id": "provision-version-source",
            "document_id": "document-source",
            "path_raw": ["ARTICLE:1"],
        },
        {
            "provision_id": "provision-action-source",
            "document_id": "document-source",
            "path_raw": ["ARTICLE:2"],
        },
    ]
    _stage(
        directories["reconstruction"],
        catalog_sha,
        {"provision_identities.jsonl": provisions},
    )
    scope_checksums = _stage(
        directories["scope"],
        catalog_sha,
        {
            "domain_normative_legislative_actions.jsonl": [
                {
                    "action_id": "action-1",
                    "action_type": "AMEND",
                    "asserted_by_provision_id": "provision-action-source",
                    "target_entity_id": "document-target",
                    "affected_span": ["Điều 1 được sửa đổi"],
                    "event_date": None,
                    "effective_date": "2025-01-01",
                    "effective_date_bound_state": "KNOWN",
                    "artifact_id": "artifact-1",
                    "artifact_locator": "$.action",
                    "normative_graph_eligible": True,
                }
            ]
        },
    )
    window_text = "Nội dung có nguồn xác minh, biên cuối chưa biết."
    window_source_hash = "b" * 64
    window_proof = {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": "artifact-1",
        "artifact_sha256": "a" * 64,
        "source_content_sha256": window_source_hash,
        "version_content_sha256": hashlib.sha256(window_text.encode()).hexdigest(),
        "source_locator": "$.window",
        "source_element_indexes": [3],
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }
    versions = [
        {
            "version_id": "version-known",
            "provision_id": "provision-version-source",
            "text_normalized": "Nội dung có khoảng hiệu lực đã biết.",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.known",
            "normative_temporal_query_eligible": True,
        },
        {
            "version_id": "version-unknown",
            "provision_id": "provision-version-source",
            "text_normalized": "Nội dung chưa biết ngày kết thúc.",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.unknown",
            "normative_temporal_query_eligible": False,
        },
        {
            "version_id": "version-window-candidate",
            "provision_id": "provision-version-source",
            "text_raw": window_text,
            "source_content_hash": window_source_hash,
            "source_content_verification": window_proof,
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.window",
        },
    ]
    intervals = [
        {
            "version_id": "version-known",
            "valid_from": "2025-01-01",
            "valid_to": "2026-01-01",
            "start_bound_state": "KNOWN",
            "end_bound_state": "KNOWN",
            "bound_scope": "DOCUMENT",
            "normative_temporal_query_eligible": True,
        },
        {
            "version_id": "version-unknown",
            "document_id": "document-source",
            "valid_from": "2025-01-01",
            "valid_to": None,
            "start_bound_state": "KNOWN",
            "end_bound_state": "UNKNOWN",
            "verification_status": "VERIFIED_START_END_UNKNOWN",
            "source_role": "NORMATIVE_DOCUMENT",
            "official_status_assertion": {
                "status_raw": "Còn hiệu lực",
                "assertion_id": "status-unknown",
                "artifact_id": "artifact-1",
                "artifact_sha256": "a" * 64,
                "artifact_locator": "$.data.effStatus.name",
                "bound_scope": "DOCUMENT",
                "observed_at": None,
                "source_role": "NORMATIVE_DOCUMENT",
            },
            "ordinary_metadata_blocked": True,
            "normative_temporal_query_eligible": False,
        },
        {
            "version_id": "version-window-candidate",
            "document_id": "document-source",
            "valid_from": "2025-01-01",
            "valid_to": None,
            "start_bound_state": "KNOWN",
            "end_bound_state": "UNKNOWN",
            "verification_status": "VERIFIED_START_END_UNKNOWN",
            "source_role": "NORMATIVE_DOCUMENT",
            "official_status_assertion": {
                "status_raw": "Còn hiệu lực",
                "assertion_id": "status-window",
                "artifact_id": "artifact-1",
                "artifact_sha256": "a" * 64,
                "artifact_locator": "$.data.effStatus.name",
                "bound_scope": "DOCUMENT",
                "observed_at": None,
                "source_role": "NORMATIVE_DOCUMENT",
            },
            "ordinary_metadata_blocked": False,
        },
    ]
    boundary_checksums = _stage(
        directories["boundary"],
        catalog_sha,
        {
            "boundary_normative_legislative_actions.jsonl": [],
            "domain_temporal_provision_versions.jsonl": versions,
            "domain_temporal_effectivity_intervals.jsonl": intervals,
        },
        {
            "domain_scope_normative_actions.jsonl": scope_checksums[
                "domain_normative_legislative_actions.jsonl"
            ]
        },
    )
    _stage(
        directories["relations"],
        catalog_sha,
        {
            "normative_domain_relations.jsonl": [
                {
                    "relation_id": "relation-1",
                    "source_entity_id": "provision-version-source",
                    "target_entity_id": "version-known",
                    "relation_type": "REFERENCES",
                    "source_span_text": "Dẫn chiếu văn bản đích.",
                    "source_span_start": 0,
                    "source_span_end": 24,
                    "source_content_hash": "source-content-hash",
                    "artifact_id": "artifact-1",
                    "artifact_locator": "$.relation",
                    "valid_from": "2025-01-01",
                    "valid_to": "2026-01-01",
                    "start_bound_state": "KNOWN",
                    "end_bound_state": "KNOWN",
                    "normative_graph_eligible": True,
                }
            ]
        },
        {
            "domain_temporal_intervals": boundary_checksums[
                "domain_temporal_effectivity_intervals.jsonl"
            ]
        },
    )

    run = build_logical_units(
        catalog,
        manifest,
        directories["identity"],
        directories["reconstruction"],
        directories["scope"],
        directories["boundary"],
        directories["relations"],
        directories["out"],
    )
    decisions = [
        json.loads(line)
        for line in (directories["out"] / "logical_unit_decisions.jsonl").read_text().splitlines()
    ]
    units = [
        json.loads(line)
        for line in (directories["out"] / "logical_retrieval_units.jsonl").read_text().splitlines()
    ]

    assert run["counts"]["logical_unit_decisions"] == 5
    assert run["counts"]["logical_retrieval_units"] == 5
    assert run["schema_version"] == 2
    assert run["counts"]["unit_type:RELATION_SUMMARY"] == 1
    assert run["counts"]["source_content_verification:SOURCE_CONTENT_PROOF_ABSENT"] == 2
    assert run["counts"]["source_content_verification:SOURCE_CONTENT_VERIFIED"] == 1
    assert run["counts"]["reviewed_window_candidates"] == 1
    assert run["counts"]["source_role:NORMATIVE_DOCUMENT"] == 2
    assert run["counts"]["source_role:UNKNOWN"] == 1
    assert run["counts"]["observed_official_status:Còn hiệu lực"] == 2
    assert run["counts"]["observed_official_status:ABSENT"] == 1
    assert "unit_type:RELATION" not in run["counts"]
    kept = next(row for row in decisions if row["source_entity_id"] == "version-unknown")
    assert kept["decision"] == "INCLUDED"
    assert kept["source_content_verification_status"] == "SOURCE_CONTENT_PROOF_ABSENT"
    assert kept["normative_retrieval_eligible"] is False
    unknown_unit = next(row for row in units if row["source_entity_id"] == "version-unknown")
    known_unit = next(row for row in units if row["source_entity_id"] == "version-known")
    action_unit = next(row for row in units if row["source_entity_id"] == "action-1")
    relation_unit = next(row for row in units if row["source_entity_id"] == "relation-1")
    window_unit = next(
        row for row in units if row["source_entity_id"] == "version-window-candidate"
    )

    assert known_unit["unit_type"] == "PROVISION_VERSION"
    assert unknown_unit["unit_type"] == "PROVISION_VERSION"
    assert action_unit["unit_type"] == "LEGISLATIVE_ACTION"
    assert relation_unit["unit_type"] == "RELATION_SUMMARY"
    assert window_unit["normative_retrieval_eligible"] is False
    assert window_unit["temporal"]["reviewed_window_candidate"] is True
    assert window_unit["temporal"]["upstream_temporal_disabled"] is False
    assert window_unit["temporal"]["source_role"] == "NORMATIVE_DOCUMENT"
    assert window_unit["temporal"]["official_status_assertion"]["assertion_id"] == "status-window"
    assert window_unit["temporal"]["ordinary_metadata_blocked"] is False
    assert window_unit["source_content_verification"] == window_proof
    logical_units_sha256 = hashlib.sha256(
        (directories["out"] / "logical_retrieval_units.jsonl").read_bytes()
    ).hexdigest()
    query_plan = {
        "issues": [
            {
                "issue_id": "issue-window",
                "time_basis": "LEGAL_AS_OF:2025-06-01 (fixture)",
                "legal_as_of": "2025-06-01",
                "legal_interval": None,
                "case_fact_ids": [],
                "time_basis_fact_ids": [],
            }
        ],
        "case_facts": [],
    }
    provenance = window_unit["provenance"]
    source_proof = {
        "source_entity_id": window_unit["source_entity_id"],
        "artifact_id": provenance["artifact_id"],
        "artifact_sha256": provenance["artifact_sha256"],
        "source_locator": provenance["source_locator"],
        "source_content_hash": provenance["source_content_hash"],
    }
    reviewed_policy = {
        "policy_id": "policy:version-window-candidate",
        "source_entity_id": window_unit["source_entity_id"],
        "verification_status": "VERIFIED",
        "reviewer": "Trần Phúc Toàn",
        "decided_at": "2026-10-01T12:00:00+07:00",
        "coverage": {
            "start": "2025-01-01",
            "end": "2025-12-31",
            "transition_review": "COMPLETE",
            "effectivity_review": "VERIFIED_QUERY_WINDOW",
        },
        "ordinary_conditions": [],
        "transitions": [],
        "source_spans": [source_proof],
    }
    applicability_rules = {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-08-04",
        "logical_units_sha256": logical_units_sha256,
        "policies": [reviewed_policy],
    }
    applicability = produce_applicability(
        query_plan,
        units,
        applicability_rules,
        snapshot_cutoff="2026-08-04",
        units_sha256=logical_units_sha256,
    )
    eligibility = materialize_eligibility(
        query_plan,
        units,
        applicability["receipt"],
        snapshot_cutoff="2026-08-04",
        units_sha256=logical_units_sha256,
    )
    candidate_result = next(
        row
        for row in eligibility["decisions"]
        if row["source_entity_id"] == "version-window-candidate"
    )
    assert candidate_result["status"] == "TRUE"
    assert candidate_result["reason_code"] == "ELIGIBLE_REVIEWED_WINDOW"
    assert window_unit["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"
    assert window_unit["temporal"]["legal_interval"]["valid_to"] is None
    no_policy = produce_applicability(
        query_plan,
        units,
        None,
        snapshot_cutoff="2026-08-04",
        units_sha256=logical_units_sha256,
    )
    no_policy_eligibility = materialize_eligibility(
        query_plan,
        units,
        no_policy["receipt"],
        snapshot_cutoff="2026-08-04",
        units_sha256=logical_units_sha256,
    )
    no_policy_result = next(
        row
        for row in no_policy_eligibility["decisions"]
        if row["source_entity_id"] == "version-window-candidate"
    )
    assert (no_policy_result["status"], no_policy_result["reason_code"]) == (
        "UNKNOWN",
        "UNKNOWN_METADATA_TIME",
    )
    assert unknown_unit["snapshot_cutoff"] == "2026-08-04"
    assert unknown_unit["verification_status"] == "UNKNOWN"
    assert unknown_unit["normative_retrieval_eligible"] is False
    assert unknown_unit["provenance"]["source_locator"] == "$.unknown"
    assert unknown_unit["provenance"]["content_origin"] == "NORMALIZED"
    assert unknown_unit["chunker_version"] == "logical-structure-v2"
    assert unknown_unit["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"
    assert unknown_unit["temporal"]["source_role"] == "NORMATIVE_DOCUMENT"
    assert unknown_unit["temporal"]["official_status_assertion"]["status_raw"] == "Còn hiệu lực"
    assert unknown_unit["temporal"]["ordinary_metadata_blocked"] is True
    assert unknown_unit["temporal"]["upstream_temporal_disabled"] is True
    assert unknown_unit["temporal"]["reviewed_window_candidate"] is False
    assert known_unit["temporal"]["legal_interval"]["bound_scope"] == "DOCUMENT"
    assert "[UNIT_TYPE] PROVISION_VERSION" in unknown_unit["context_header"]
    assert "[VALID_TO] UNKNOWN" in unknown_unit["context_header"]
    assert action_unit["temporal"]["legal_interval"] is None
    assert "[UNIT_TYPE] LEGISLATIVE_ACTION" in action_unit["context_header"]
    assert "[EFFECTIVE_DATE] 2025-01-01" in action_unit["context_header"]
    assert "[UNIT_TYPE] RELATION_SUMMARY" in relation_unit["context_header"]
    assert "ARTICLE:1" in relation_unit["context_header"]
    assert "[version:version-known]" in relation_unit["context_header"]
    assert relation_unit["provenance"]["source_span"] == {
        "start": 0,
        "end": 24,
        "text": "Dẫn chiếu văn bản đích.",
        "content_hash": "source-content-hash",
    }
    assert (
        unknown_unit["content_hash"]
        == hashlib.sha256(unknown_unit["retrieval_text"].encode("utf-8")).hexdigest()
    )
    assert unknown_unit["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"
    assert all("normative_gold_eligible" not in row for row in decisions + units)
    assert all("token_count_status" not in row for row in units)


def test_logical_units_resolves_promoted_addition_from_boundary_decisions(tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog_sha = _write_json(
        catalog,
        catalog_v2(
            {
                "schema_version": 2,
                "snapshot_cutoff": "2026-08-04",
                "sources": {
                    "vbpl": {
                        "source_url": "https://vbpl.vn/",
                        "access": "public",
                        "license": "not_declared",
                        "allowed_hosts": ["vbpl.vn"],
                        "limitations": [],
                    }
                },
                "artifacts": [
                    {
                        "artifact_key": "vbpl-test-record",
                        "source": "vbpl",
                        "url": "https://vbpl.vn/test",
                    }
                ],
            }
        ),
    )
    manifest = tmp_path / "manifest.json"
    _write_json(
        manifest,
        {
            "schema_version": 3,
            "snapshot_cutoff": "2026-08-04",
            "timezone": "Asia/Ho_Chi_Minh",
            "status": "SUCCEEDED",
            "active_catalog_sha256": catalog_sha,
            "catalog_sha256": catalog_sha,
            "processing_runs": [],
            "fetch_runs": [],
            "artifacts": [
                {
                    "artifact_id": "artifact-1",
                    "artifact_key": "vbpl-test-record",
                    "sha256": "a" * 64,
                    "source_url": "https://vbpl.vn/test",
                    "storage_path": "data/raw/test.json",
                    "source_id": "fixture-0",
                    "document_key": "FIXTURE/0",
                    "validation": {"status": "PASSED"},
                    "byte_size": 1,
                }
            ],
        },
    )
    directories = {
        name: tmp_path / name
        for name in ("identity", "reconstruction", "scope", "boundary", "relations", "out")
    }
    for directory in directories.values():
        directory.mkdir()

    _stage(
        directories["identity"],
        catalog_sha,
        {
            "documents.jsonl": [
                {
                    "document_id": "document-target",
                    "number_normalized": "02/2025/TT-X",
                    "title": "Văn bản đích",
                }
            ]
        },
    )
    _stage(directories["reconstruction"], catalog_sha, {"provision_identities.jsonl": []})
    scope_checksums = _stage(
        directories["scope"],
        catalog_sha,
        {"domain_normative_legislative_actions.jsonl": []},
    )
    boundary_checksums = _stage(
        directories["boundary"],
        catalog_sha,
        {
            "boundary_normative_legislative_actions.jsonl": [],
            "boundary_provision_domain_decisions.jsonl": [
                {
                    "provision_id": "added-provision:xyz",
                    "document_id": "document-target",
                    "path_raw": ["ARTICLE:22a"],
                    "node_type": "ARTICLE",
                    "label_raw": "22a",
                }
            ],
            "domain_temporal_provision_versions.jsonl": [
                {
                    "version_id": "version-added",
                    "provision_id": "added-provision:xyz",
                    "text_normalized": "Nội dung điều 22a bổ sung.",
                    "artifact_id": "artifact-1",
                    "artifact_locator": "$.added",
                    "normative_temporal_query_eligible": True,
                }
            ],
            "domain_temporal_effectivity_intervals.jsonl": [
                {
                    "version_id": "version-added",
                    "valid_from": "2025-01-01",
                    "valid_to": "2026-01-01",
                    "start_bound_state": "KNOWN",
                    "end_bound_state": "KNOWN",
                    "normative_temporal_query_eligible": True,
                }
            ],
        },
        {
            "domain_scope_normative_actions.jsonl": scope_checksums[
                "domain_normative_legislative_actions.jsonl"
            ]
        },
    )
    _stage(
        directories["relations"],
        catalog_sha,
        {"normative_domain_relations.jsonl": []},
        {
            "domain_temporal_intervals": boundary_checksums[
                "domain_temporal_effectivity_intervals.jsonl"
            ]
        },
    )

    run = build_logical_units(
        catalog,
        manifest,
        directories["identity"],
        directories["reconstruction"],
        directories["scope"],
        directories["boundary"],
        directories["relations"],
        directories["out"],
    )
    units = [
        json.loads(line)
        for line in (directories["out"] / "logical_retrieval_units.jsonl").read_text().splitlines()
    ]
    assert run["counts"]["logical_retrieval_units"] == 1
    assert units[0]["source_entity_id"] == "version-added"
    assert "[STRUCTURE] ARTICLE:22a" in units[0]["context_header"]
