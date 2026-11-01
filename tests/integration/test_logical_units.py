import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.chunking.logical_units import _temporal_eligible, build_logical_units
from labor_law_rag.temporal.interval_coverage import unresolved_transition_ids


@pytest.mark.parametrize(
    "case", ["matching", "different_artifact", "different_locator", "conflict"]
)
def test_promoted_version_provenance_uses_only_matching_evidence_checksum(case):
    from labor_law_rag.chunking.logical_units import _provenance

    evidence = [
        {
            "artifact_id": "artifact-1",
            "artifact_locator": "$.source",
            "source_content_sha256": "b" * 64,
        }
    ]
    if case == "different_artifact":
        evidence[0]["artifact_id"] = "artifact-2"
    if case == "different_locator":
        evidence[0]["artifact_locator"] = "$.other"
    if case == "conflict":
        evidence.append(evidence[0] | {"source_content_sha256": "c" * 64})
    entity = {"artifact_locator": "$.source", "evidence": evidence}
    artifacts = {
        name: {"artifact_id": name, "sha256": "a" * 64} for name in ("artifact-1", "artifact-2")
    }
    if case == "conflict":
        with pytest.raises(ValueError, match="xung đột"):
            _provenance(artifacts, entity, "artifact-1", content_origin="NORMALIZED")
        return
    result = _provenance(artifacts, entity, "artifact-1", content_origin="NORMALIZED")
    assert result.get("source_content_hash") == ("b" * 64 if case == "matching" else None)


def test_unresolved_transition_blocks_only_the_affected_half_open_interval():
    interval = {"valid_from": "2025-01-01", "valid_to": "2026-01-01"}
    events = [
        {"transition_candidate_id": name, "chain_status": status, "effective_date": value}
        for name, status, value in (
            ("inside", "BLOCKED_UNSUPPORTED_EVENT", "2025-06-01"),
            ("at_end", "BLOCKED_UNSUPPORTED_EVENT", "2026-01-01"),
            ("earlier", "BLOCKED_UNSUPPORTED_EVENT", "2024-12-31"),
            ("no_op", "CHAIN_NO_CONTENT_CHANGE", "2025-06-01"),
            ("unknown_date", "BLOCKED_UNSUPPORTED_EVENT", None),
        )
    ]
    assert unresolved_transition_ids(interval, events) == ["inside", "unknown_date"]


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
            "snapshot_cutoff": "2026-08-04",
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


def test_derived_partial_version_requires_verified_creating_action_in_complete_coverage():
    document = {
        "document_id": "document",
        "artifact_id": "original",
        "artifact_locator": "$.data",
        "effectivity_status_raw": "Hết hiệu lực một phần",
    }
    version = {
        "version_id": "successor",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "evidence": [
            {
                "artifact_id": "amendment",
                "source_action_candidate_id": "candidate",
                "artifact_locator": "$.data.documentContent.content.html_elements[2]",
                "source_content_sha256": "source-checksum",
            }
        ],
    }
    interval = {"valid_from": "2021-01-01", "valid_to": None, "end_bound_state": "UNKNOWN"}
    coverage = {
        "coverage_status": "COMPLETE",
        "snapshot_cutoff": "2026-09-04",
        "coverage_basis": "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT",
        "coverage_certificate_id": "certificate",
        "source_artifact_ids": ["original", "amendment"],
        "verified_action_ids": ["candidate"],
        "unresolved_action_candidate_ids": [],
        "affected_version_ids": ["predecessor"],
    }
    action = {
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_graph_eligible": True,
        "creates_version_id": "successor",
        "target_entity_id": "document",
        "artifact_id": "amendment",
        "source_action_candidate_id": "candidate",
        "effective_date_bound_state": "KNOWN",
        "effective_date": "2021-01-01",
    }
    assert _partial_document_open_ended(document, version, interval, coverage, "2026-09-04") is None
    opened = _partial_document_open_ended(
        document, version, interval, coverage, "2026-09-04", creating_action=action
    )
    assert opened is not None and opened["end_bound_state"] == "OPEN_ENDED_VERIFIED"
    assert (
        _partial_document_open_ended(
            document,
            version | {"evidence": []},
            interval,
            coverage,
            "2026-09-04",
            creating_action=action,
        )
        is None
    )
    for changed in (
        {"normative_graph_eligible": False},
        {"creates_version_id": "other"},
        {"target_entity_id": "other"},
        {"source_action_candidate_id": "other"},
        {"effective_date": "2021-01-02"},
    ):
        assert (
            _partial_document_open_ended(
                document,
                version,
                interval,
                coverage,
                "2026-09-04",
                creating_action=action | changed,
            )
            is None
        )
    assert (
        _partial_document_open_ended(
            document,
            version,
            interval,
            coverage | {"coverage_status": "INCOMPLETE"},
            "2026-09-04",
            creating_action=action,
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


@pytest.mark.parametrize("stale_stage", [None, "scope", "boundary", "relations", "blocked"])
def test_logical_units_keep_content_when_temporal_end_is_unknown(tmp_path, stale_stage):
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
        {
            "provision_identities.jsonl": provisions,
            "provision_versions.jsonl": [],
            "effectivity_intervals.jsonl": [],
        },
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
                    "target_entity_type": "DOCUMENT",
                    "target_entity_id": "document-target",
                    "creates_version_id": "version:new",
                    "ends_version_id": "version:old",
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
                }
            ]
        },
        {
            "domain_temporal_intervals": boundary_checksums[
                "domain_temporal_effectivity_intervals.jsonl"
            ]
        },
    )

    _bind_upstream(directories)
    transitions = None
    if stale_stage == "blocked":
        transitions = tmp_path / "transitions"
        transitions.mkdir()
        hashes = _stage(
            transitions,
            catalog_sha,
            {
                "provision_transition_candidates.jsonl": [
                    {
                        "transition_candidate_id": "blocked-1",
                        "provision_id": "provision-version-source",
                        "chain_status": "BLOCKED_UNSUPPORTED_EVENT",
                        "effective_date": "2025-06-01",
                    }
                ]
            },
        )
        path = directories["boundary"] / "run.json"
        receipt = json.loads(path.read_text())
        receipt["inputs"]["transition_provision_transition_candidates.jsonl"] = hashes[
            "provision_transition_candidates.jsonl"
        ]
        path.write_text(json.dumps(receipt))
    if stale_stage is not None and stale_stage != "blocked":
        path = directories[stale_stage] / "run.json"
        receipt = json.loads(path.read_text())
        receipt["inputs"][
            "reconstruction_versions"
            if stale_stage == "relations"
            else "reconstruction_provision_identities.jsonl"
        ] = "0" * 64
        path.write_text(json.dumps(receipt))
        with pytest.raises(ValueError, match="input.*match|lineage|checksum"):
            build_logical_units(
                catalog,
                manifest,
                directories["identity"],
                directories["reconstruction"],
                directories["scope"],
                directories["boundary"],
                directories["relations"],
                directories["out"],
            )
        assert not (directories["out"] / "logical_retrieval_units.jsonl").exists()
        return
    run = build_logical_units(
        catalog,
        manifest,
        directories["identity"],
        directories["reconstruction"],
        directories["scope"],
        directories["boundary"],
        directories["relations"],
        directories["out"],
        transitions_dir=transitions,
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
    assert known_unit["normative_retrieval_eligible"] is (stale_stage != "blocked")
    if stale_stage == "blocked":
        assert known_unit["temporal"]["blocking_transition_candidate_ids"] == ["blocked-1"]
        assert known_unit["text_raw"] == "Nội dung có khoảng hiệu lực đã biết."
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
    assert action_unit["action_type"] == "AMEND"
    assert action_unit["target_entity_type"] == "DOCUMENT"
    assert action_unit["target_entity_id"] == "document-target"
    assert action_unit["asserted_by_provision_id"] == "provision-action-source"
    assert action_unit["version_transitions"] == [
        {"creates_version_id": "version:new", "ends_version_id": "version:old"}
    ]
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

    _bind_upstream(directories)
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


def _bind_upstream(directories):
    """Fixture nạp cùng lineage identity/reconstruction như producer thật."""
    identity_hash = hashlib.sha256(
        (directories["identity"] / "documents.jsonl").read_bytes()
    ).hexdigest()
    reconstruction = json.loads((directories["reconstruction"] / "run.json").read_text())
    reconstruction["inputs"]["identity_documents"] = identity_hash
    (directories["reconstruction"] / "run.json").write_text(json.dumps(reconstruction))
    for stage in ("scope", "boundary", "relations"):
        path = directories[stage] / "run.json"
        receipt = json.loads(path.read_text())
        if stage == "relations":
            for key, name in (
                ("reconstruction_versions", "provision_versions.jsonl"),
                ("reconstruction_intervals", "effectivity_intervals.jsonl"),
            ):
                if name in reconstruction["output_sha256"]:
                    receipt["inputs"][key] = reconstruction["output_sha256"][name]
        else:
            receipt["inputs"][
                "identity_documents" if stage == "scope" else "identity_documents.jsonl"
            ] = identity_hash
            receipt["inputs"].update(
                {
                    "reconstruction_" + key: value
                    for key, value in reconstruction["output_sha256"].items()
                }
            )
        path.write_text(json.dumps(receipt))


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "snapshot_scope",
        "addition_without_checksum",
        "tampered_content",
        "tampered_identity",
        "wrong_structure",
        "missing_structure",
    ],
)
def test_source_snapshot_proof_replays_structure_before_c1_accepts_content(tmp_path, case):
    from labor_law_rag.temporal.eligibility import _verified_provenance, _verified_version_content
    from tests.integration.test_reconstruct import _node, _walk

    written, _ = _walk(
        tmp_path,
        [
            _node("article", "ARTICLE", label="5", heading="Điều 5. Hợp đồng", element_index=10),
            _node(
                "clause",
                "CLAUSE",
                parent="article",
                label="1",
                order=2,
                direct_content="Khoản một.",
                element_index=11,
            ),
        ],
    )
    if case == "tampered_identity":
        written["provision_identities.jsonl"][0]["document_id"] = "document-wrong"
    catalog = tmp_path / "catalog.json"
    catalog_sha = _write_json(
        catalog,
        catalog_v2(
            {
                "snapshot_cutoff": "2026-08-04",
                "timezone": "Asia/Ho_Chi_Minh",
                "sources": {
                    "vbpl": {
                        "access": "public_ungated",
                        "source_url": "https://vbpl.vn/",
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
            "snapshot_cutoff": "2026-08-04",
            "active_catalog_sha256": catalog_sha,
            "artifacts": [
                {
                    "artifact_id": "artifact-1",
                    "sha256": "a" * 64,
                    "source_url": "https://vbpl.vn/test",
                }
            ],
        },
    )
    directories = {
        name: tmp_path / name
        for name in (
            "identity",
            "reconstruction",
            "scope",
            "boundary",
            "relations",
            "structure",
            "out",
        )
    }
    for directory in directories.values():
        directory.mkdir()
    nodes = [
        json.loads(line)
        for line in (tmp_path / "structure_candidates.jsonl").read_text().splitlines()
    ]
    structure = _stage(directories["structure"], catalog_sha, {"structure_candidates.jsonl": nodes})
    _stage(
        directories["identity"],
        catalog_sha,
        {"documents.jsonl": [{"document_id": "vbpl:139089", "number_normalized": "01/2020/TT-X"}]},
    )
    versions = written["provision_versions.jsonl"]
    if case == "tampered_content":
        versions[0]["text_normalized"] = "Nội dung tự thay đổi."
        versions[0]["content_hash"] = hashlib.sha256(
            versions[0]["text_normalized"].encode()
        ).hexdigest()
    intervals = [
        row
        | {
            "valid_from": "2020-01-01",
            "valid_to": "2025-01-01",
            "start_bound_state": "KNOWN",
            "end_bound_state": "KNOWN",
            "verification_status": "VERIFIED_BOUNDED",
        }
        for row in written["effectivity_intervals.jsonl"]
    ]
    _stage(
        directories["reconstruction"],
        catalog_sha,
        {
            "provision_identities.jsonl": written["provision_identities.jsonl"],
            "provision_versions.jsonl": versions,
            "effectivity_intervals.jsonl": intervals,
        },
        {
            "structure_candidates": "0" * 64
            if case == "wrong_structure"
            else structure["structure_candidates.jsonl"]
        },
    )
    scope = _stage(
        directories["scope"],
        catalog_sha,
        {
            "domain_normative_legislative_actions.jsonl": [],
            "provision_domain_decisions.jsonl": [
                {
                    "provision_id": row["provision_id"],
                    "labor_domain_eligible": case != "snapshot_scope",
                }
                for row in written["provision_identities.jsonl"]
            ],
        },
    )
    added_versions = []
    added_intervals = []
    if case == "addition_without_checksum":
        added = versions[0] | {
            "version_id": "added-version",
            "version_kind": "ADDING_SOURCE_NEW_PROVISION",
            "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        }
        added.pop("source_content_sha256")
        added_versions.append(added)
        added_intervals.append(intervals[0] | {"version_id": "added-version"})
    _stage(
        directories["boundary"],
        catalog_sha,
        {
            "boundary_normative_legislative_actions.jsonl": [],
            "domain_temporal_provision_versions.jsonl": added_versions,
            "domain_temporal_effectivity_intervals.jsonl": added_intervals,
        },
        {
            "domain_scope_normative_actions.jsonl": scope[
                "domain_normative_legislative_actions.jsonl"
            ],
            "domain_scope_provision_decisions.jsonl": scope["provision_domain_decisions.jsonl"],
        },
    )
    _stage(
        directories["relations"],
        catalog_sha,
        {"normative_domain_relations.jsonl": []},
        {
            "domain_temporal_intervals": hashlib.sha256(
                (
                    directories["boundary"] / "domain_temporal_effectivity_intervals.jsonl"
                ).read_bytes()
            ).hexdigest()
        },
    )
    _bind_upstream(directories)
    args = (
        catalog,
        manifest,
        directories["identity"],
        directories["reconstruction"],
        directories["scope"],
        directories["boundary"],
        directories["relations"],
        directories["out"],
    )
    kwargs = {"structure_dir": None if case == "missing_structure" else directories["structure"]}
    if case == "snapshot_scope":
        build_logical_units(*args, **kwargs)
        assert (directories["out"] / "logical_retrieval_units.jsonl").read_bytes() == b""
        article_dir = tmp_path / "articles"
        article_dir.mkdir()
        article = next(
            row
            for row in versions
            if row["version_kind"] == "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"
        )
        _stage(
            article_dir,
            catalog_sha,
            {
                "logical_retrieval_units.jsonl": [
                    {
                        "source_entity_id": article["version_id"],
                        "verification_status": "B0_SOURCE_BOUND_CONTENT",
                        "provenance": {
                            "artifact_id": article["artifact_id"],
                            "source_version_ids": [article["version_id"]],
                        },
                    }
                ]
            },
        )
        kwargs["snapshot_article_units_path"] = article_dir / "logical_retrieval_units.jsonl"
    if case not in {"valid", "addition_without_checksum", "snapshot_scope"}:
        with pytest.raises(ValueError, match="snapshot|identity|structure|input|base"):
            build_logical_units(*args, **kwargs)
        assert not (directories["out"] / "logical_retrieval_units.jsonl").exists()
        return
    run = build_logical_units(*args, **kwargs)
    units = [
        json.loads(line)
        for line in (directories["out"] / "logical_retrieval_units.jsonl").read_text().splitlines()
    ]
    assert len(units) == (3 if case == "addition_without_checksum" else 2)
    assert {unit["text_raw"] for unit in units} == {"Khoản một.", "Điều 5. Hợp đồng 1. Khoản một."}
    assert all(_verified_version_content(unit) for unit in units)
    assert all(_verified_provenance(unit) for unit in units)
    assert all(
        unit["verification_status"] == "CANDIDATE_TRANSITION_UNRESOLVED"
        for unit in units
        if unit["source_entity_id"] != "added-version"
    )
    assert run["inputs"]["structure_candidates.jsonl"] == structure["structure_candidates.jsonl"]
    if case == "snapshot_scope":
        assert run["snapshot_content_scope"]["added_content_only_versions"] == 2
        assert run["snapshot_content_scope"]["normative_scope_preserved"] is True
        assert all(unit["normative_retrieval_eligible"] is False for unit in units)
        assert all(unit["temporal"]["normative_temporal_query_eligible"] is False for unit in units)
        assert all(
            unit["temporal"]["legal_interval"]["end_bound_state"] == "KNOWN" for unit in units
        )
