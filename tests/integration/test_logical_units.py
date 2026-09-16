import hashlib
import json
from pathlib import Path

from labor_law_rag.chunking.logical_units import build_logical_units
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
        "verified_action_ids": [],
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
                    "normative_gold_eligible": False,
                }
            ]
        },
    )
    versions = [
        {
            "version_id": "version-known",
            "provision_id": "provision-version-source",
            "text_normalized": "Nội dung có khoảng hiệu lực đã biết.",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.known",
            "normative_temporal_query_eligible": True,
            "normative_gold_eligible": False,
        },
        {
            "version_id": "version-unknown",
            "provision_id": "provision-version-source",
            "text_normalized": "Nội dung chưa biết ngày kết thúc.",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.unknown",
            "normative_temporal_query_eligible": False,
            "normative_gold_eligible": False,
        },
    ]
    intervals = [
        {
            "version_id": "version-known",
            "valid_from": "2025-01-01",
            "valid_to": "2026-01-01",
            "start_bound_state": "KNOWN",
            "end_bound_state": "KNOWN",
            "normative_temporal_query_eligible": True,
        },
        {
            "version_id": "version-unknown",
            "valid_from": "2025-01-01",
            "valid_to": None,
            "start_bound_state": "KNOWN",
            "end_bound_state": "UNKNOWN",
            "normative_temporal_query_eligible": False,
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
                    "normative_gold_eligible": False,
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

    assert run["counts"]["logical_unit_decisions"] == 4
    assert run["counts"]["logical_retrieval_units"] == 4
    assert run["schema_version"] == 2
    assert run["counts"]["unit_type:RELATION_SUMMARY"] == 1
    assert "unit_type:RELATION" not in run["counts"]
    kept = next(row for row in decisions if row["source_entity_id"] == "version-unknown")
    assert kept["decision"] == "INCLUDED"
    assert kept["normative_retrieval_eligible"] is False
    unknown_unit = next(row for row in units if row["source_entity_id"] == "version-unknown")
    known_unit = next(row for row in units if row["source_entity_id"] == "version-known")
    action_unit = next(row for row in units if row["source_entity_id"] == "action-1")
    relation_unit = next(row for row in units if row["source_entity_id"] == "relation-1")

    assert known_unit["unit_type"] == "PROVISION_VERSION"
    assert unknown_unit["unit_type"] == "PROVISION_VERSION"
    assert action_unit["unit_type"] == "LEGISLATIVE_ACTION"
    assert relation_unit["unit_type"] == "RELATION_SUMMARY"
    assert unknown_unit["snapshot_cutoff"] == "2026-08-04"
    assert unknown_unit["verification_status"] == "UNKNOWN"
    assert unknown_unit["normative_retrieval_eligible"] is False
    assert unknown_unit["provenance"]["source_locator"] == "$.unknown"
    assert unknown_unit["provenance"]["content_origin"] == "NORMALIZED"
    assert unknown_unit["chunker_version"] == "logical-structure-v2"
    assert unknown_unit["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"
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
    assert all(row["normative_gold_eligible"] is False for row in decisions + units)
    assert all(row["token_count_status"] == "PENDING_MODEL_TOKENIZER" for row in units)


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
                    "normative_gold_eligible": False,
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
