import hashlib
import json
from pathlib import Path

from labor_law_rag.chunking.logical_units import build_logical_units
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


def test_logical_units_exclude_unknown_versions_and_lock_provenance(tmp_path):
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
                    "source_entity_id": "document-source",
                    "target_entity_id": "document-target",
                    "relation_type": "REFERENCES",
                    "source_span_text": "Dẫn chiếu văn bản đích.",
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
    assert run["counts"]["logical_retrieval_units"] == 3
    excluded = next(row for row in decisions if row["source_entity_id"] == "version-unknown")
    assert excluded["decision"] == "EXCLUDED_TEMPORAL_UNKNOWN"
    assert excluded["unit_id"] is None
    assert all(row["normative_gold_eligible"] is False for row in decisions + units)
    assert all(row["token_count_status"] == "PENDING_MODEL_TOKENIZER" for row in units)
