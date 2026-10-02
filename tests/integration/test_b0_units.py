import hashlib
import json
from itertools import pairwise
from pathlib import Path

import pytest

from labor_law_rag.chunking.b0_units import (
    B0ArticleError,
    _apply_article_action,
    _apply_article_addition,
    _article_reference,
    _identities,
    _load_actions,
    _make_source_coverage,
    _outside_article_scope_reason,
    _sibling_identities,
    _window_slices,
    build_b0_articles,
)
from labor_law_rag.indexing.metadata import MetadataIndexError, build_metadata_index
from labor_law_rag.indexing.sparse import SparseIndexError, build_sparse_index
from tests.integration.catalog_fixture import catalog_v2


def _write_json(path: Path, value: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_rows(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_stage(
    directory: Path, catalog_sha256: str, outputs: dict[str, list[dict]], inputs=None
) -> dict[str, str]:
    checksums = {name: _write_rows(directory / name, rows) for name, rows in outputs.items()}
    _write_json(
        directory / "run.json",
        {
            "status": "SUCCEEDED",
            "snapshot_cutoff": "2026-09-04",
            "catalog_sha256": catalog_sha256,
            "inputs": inputs or {},
            "output_sha256": checksums,
        },
    )
    return checksums


def _b0_fixture(tmp_path: Path) -> tuple[tuple[Path, ...], Path]:
    catalog_path = tmp_path / "data/interim/expand/catalog/2026-09-04/expanded.json"
    catalog = catalog_v2(
        {
            "snapshot_cutoff": "2026-09-04",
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
                {"artifact_key": "vbpl-base", "source": "vbpl", "url": "https://vbpl.vn/base"}
            ],
        },
        stage="EXPANDED",
    )

    catalog["catalog_lineage"]["parent_catalog_sha256"] = "c" * 64
    catalog["catalog_lineage"]["verified_relation_queue_sha256"] = "d" * 64
    catalog_sha256 = _write_json(catalog_path, catalog)
    source_manifest_path = tmp_path / "data/manifests/expand/official_sources_2026-09-04.json"
    _write_json(
        source_manifest_path,
        {
            "snapshot_cutoff": "2026-09-04",
            "artifacts": [
                {
                    "artifact_id": "artifact-base",
                    "artifact_key": "vbpl-base",
                    "sha256": "a" * 64,
                    "source_url": "https://vbpl.vn/base",
                    "storage_path": "data/raw/vbpl/2026-09-04/base.json",
                },
                {
                    "artifact_id": "artifact-amendment",
                    "artifact_key": "vbpl-base",
                    "sha256": "b" * 64,
                    "source_url": "https://vbpl.vn/base",
                    "storage_path": "data/raw/vbpl/2026-09-04/amendment.json",
                },
            ],
        },
    )
    identity_dir = tmp_path / "data/interim/expand/identity/2026-09-04"
    reconstruction_dir = tmp_path / "data/interim/expand/reconstruction/2026-09-04"
    scope_dir = tmp_path / "data/interim/expand/domain_scope/2026-09-04"
    boundary_dir = tmp_path / "data/interim/expand/domain_boundary/2026-09-04"
    logical_dir = tmp_path / "data/interim/expand/logical_units/2026-09-04"
    output_dir = tmp_path / "data/interim/expand/b0_articles/2026-09-04"

    identity_hashes = _write_stage(
        identity_dir,
        catalog_sha256,
        {
            "documents.jsonl": [
                {
                    "document_id": "document-1",
                    "number_normalized": "01/2025/TT-X",
                    "title": "Văn bản mẫu",
                }
            ]
        },
    )
    provisions = [
        {
            "provision_id": "article-1",
            "document_id": "document-1",
            "parent_id": None,
            "node_type": "ARTICLE",
            "label_raw": "1",
            "path_raw": ["ARTICLE:1"],
            "display_order": 1,
        },
        {
            "provision_id": "clause-1",
            "document_id": "document-1",
            "parent_id": "article-1",
            "node_type": "CLAUSE",
            "label_raw": "1",
            "path_raw": ["ARTICLE:1", "CLAUSE:1"],
            "display_order": 2,
        },
        {
            "provision_id": "clause-2",
            "document_id": "document-1",
            "parent_id": "article-1",
            "node_type": "CLAUSE",
            "label_raw": "2",
            "path_raw": ["ARTICLE:1", "CLAUSE:2"],
            "display_order": 3,
        },
    ]
    article_text = "Điều 1. Nội dung. 1. Cũ. 2. Giữ lại."
    source_versions = [
        {
            "version_id": "article-v1",
            "provision_id": "article-1",
            "text_raw": None,
            "text_normalized": article_text,
            "artifact_id": "artifact-base",
            "artifact_locator": "$.article",
            "version_kind": "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE",
            "composed_from_provision_ids": ["clause-1", "clause-2"],
            "source_element_indexes": [1, 2],
        },
        {
            "version_id": "clause-v1",
            "provision_id": "clause-1",
            "text_raw": None,
            "text_normalized": "Cũ.",
            "artifact_id": "artifact-base",
            "artifact_locator": "$.clause1",
            "source_element_indexes": [1],
        },
        {
            "version_id": "clause-v2",
            "provision_id": "clause-2",
            "text_raw": None,
            "text_normalized": "Giữ lại.",
            "artifact_id": "artifact-base",
            "artifact_locator": "$.clause2",
            "source_element_indexes": [2],
        },
    ]
    reconstruction_hashes = _write_stage(
        reconstruction_dir,
        catalog_sha256,
        {"provision_identities.jsonl": provisions, "provision_versions.jsonl": source_versions},
        {"identity_documents": identity_hashes["documents.jsonl"]},
    )
    action = {
        "action_id": "action-1",
        "action_type": "AMEND",
        "creates_version_id": "clause-v3",
        "ends_version_id": "clause-v1",
        "target_document_id": "document-1",
        "effective_date": "2025-01-01",
        "effective_date_bound_state": "KNOWN",
        "artifact_id": "artifact-amendment",
        "artifact_locator": "$.action",
        "source_span_start": 0,
        "source_span_end": 12,
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "labor_domain_eligible": True,
    }
    scope_hashes = _write_stage(
        scope_dir,
        catalog_sha256,
        {"domain_normative_legislative_actions.jsonl": [action]},
        {
            "identity_documents": identity_hashes["documents.jsonl"],
            "reconstruction_provision_identities.jsonl": reconstruction_hashes[
                "provision_identities.jsonl"
            ],
            "reconstruction_provision_versions.jsonl": reconstruction_hashes[
                "provision_versions.jsonl"
            ],
        },
    )
    boundary_hashes = _write_stage(
        boundary_dir,
        catalog_sha256,
        {
            "boundary_normative_legislative_actions.jsonl": [],
            "domain_temporal_provision_versions.jsonl": [
                {
                    "version_id": "clause-v3",
                    "provision_id": "clause-1",
                    "text_raw": None,
                    "text_normalized": "Mới.",
                    "artifact_id": "artifact-amendment",
                    "artifact_locator": "$.successor",
                    "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT",
                }
            ],
        },
        {
            "identity_documents.jsonl": identity_hashes["documents.jsonl"],
            "reconstruction_provision_identities.jsonl": reconstruction_hashes[
                "provision_identities.jsonl"
            ],
            "reconstruction_provision_versions.jsonl": reconstruction_hashes[
                "provision_versions.jsonl"
            ],
            "domain_scope_normative_actions.jsonl": scope_hashes[
                "domain_normative_legislative_actions.jsonl"
            ],
        },
    )
    logical_units = [
        {
            "unit_id": version_id,
            "snapshot_cutoff": "2026-09-04",
            "source_entity_type": "PROVISION_VERSION",
            "source_entity_id": version_id,
            "unit_type": "PROVISION_VERSION",
            "context_header": "[DOCUMENT] 01/2025/TT-X — Văn bản mẫu\n"
            "[STRUCTURE] ARTICLE:1 > CLAUSE:1",
            "text_raw": text,
            "retrieval_text": text,
            "content_hash": hashlib.sha256(text.encode()).hexdigest(),
            "verification_status": "UNKNOWN",
            "normative_retrieval_eligible": False,
            "provenance": {},
            "temporal": {"legal_interval": {"end_bound_state": "UNKNOWN"}},
        }
        for version_id, text in (
            ("clause-v1", "Cũ."),
            ("clause-v2", "Giữ lại."),
            ("clause-v3", "Mới."),
        )
    ]
    _write_stage(
        logical_dir,
        catalog_sha256,
        {"logical_retrieval_units.jsonl": logical_units},
        {
            "source_manifest.json": hashlib.sha256(source_manifest_path.read_bytes()).hexdigest(),
            "identity_documents.jsonl": identity_hashes["documents.jsonl"],
            "reconstruction_provision_identities.jsonl": reconstruction_hashes[
                "provision_identities.jsonl"
            ],
            "reconstruction_provision_versions.jsonl": reconstruction_hashes[
                "provision_versions.jsonl"
            ],
            "domain_scope_actions.jsonl": scope_hashes[
                "domain_normative_legislative_actions.jsonl"
            ],
            "domain_boundary_actions.jsonl": boundary_hashes[
                "boundary_normative_legislative_actions.jsonl"
            ],
            "domain_temporal_versions.jsonl": boundary_hashes[
                "domain_temporal_provision_versions.jsonl"
            ],
        },
    )
    logical_run_path = logical_dir / "run.json"
    logical_run = json.loads(logical_run_path.read_text())
    logical_run["schema_version"] = 2
    logical_run["logical_units_run_id"] = "fixture-logical-run"
    _write_json(logical_run_path, logical_run)
    return (
        catalog_path,
        source_manifest_path,
        identity_dir,
        reconstruction_dir,
        scope_dir,
        boundary_dir,
        logical_dir,
    ), output_dir


def _refresh_b0_fixture_lineage(inputs: tuple[Path, ...]) -> None:
    reconstruction_dir = inputs[3]
    identity_sha = hashlib.sha256(
        (reconstruction_dir / "provision_identities.jsonl").read_bytes()
    ).hexdigest()
    version_sha = hashlib.sha256(
        (reconstruction_dir / "provision_versions.jsonl").read_bytes()
    ).hexdigest()
    reconstruction_run_path = reconstruction_dir / "run.json"
    reconstruction_run = json.loads(reconstruction_run_path.read_text())
    reconstruction_run["output_sha256"].update(
        {
            "provision_identities.jsonl": identity_sha,
            "provision_versions.jsonl": version_sha,
        }
    )
    _write_json(reconstruction_run_path, reconstruction_run)

    for stage_dir in inputs[4:]:
        run_path = stage_dir / "run.json"
        run = json.loads(run_path.read_text())
        run["inputs"].update(
            {
                "reconstruction_provision_identities.jsonl": identity_sha,
                "reconstruction_provision_versions.jsonl": version_sha,
            }
        )
        logical_units_path = stage_dir / "logical_retrieval_units.jsonl"
        if logical_units_path.exists():
            run["output_sha256"]["logical_retrieval_units.jsonl"] = hashlib.sha256(
                logical_units_path.read_bytes()
            ).hexdigest()
        _write_json(run_path, run)


def _append_logical_unit(
    inputs: tuple[Path, ...], version_id: str, text: str, structure_path: str
) -> None:
    path = inputs[6] / "logical_retrieval_units.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    template = next(row for row in rows if row["source_entity_id"] == "clause-v2")
    rows.append(
        template
        | {
            "unit_id": version_id,
            "source_entity_id": version_id,
            "version_id": version_id,
            "context_header": (
                "[DOCUMENT] 01/2025/TT-X — Văn bản mẫu\n[STRUCTURE] " + structure_path
            ),
            "text_raw": text,
            "retrieval_text": text,
            "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        }
    )
    _write_rows(path, rows)
    _refresh_b0_fixture_lineage(inputs)


def test_build_b0_article_artifact_projects_verified_changes_without_temporal_features(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)

    run = build_b0_articles(*inputs, output_dir)

    article_versions = [
        json.loads(line)
        for line in (output_dir / "b0_article_versions.jsonl").read_text().splitlines()
    ]
    units = [
        json.loads(line)
        for line in (output_dir / "logical_retrieval_units.jsonl").read_text().splitlines()
    ]
    coverage = [
        json.loads(line) for line in (output_dir / "source_coverage.jsonl").read_text().splitlines()
    ]
    report = json.loads((output_dir / "coverage_report.json").read_text())

    assert run["status"] == "SUCCEEDED"
    assert run["logical_units_run_id"] == "fixture-logical-run"
    assert len(article_versions) == 2
    assert len(units) == 2
    assert {row["text_raw"] for row in article_versions} == {
        "Điều 1. Nội dung. 1. Cũ. 2. Giữ lại.",
        "Điều 1. Nội dung. 1. Mới. 2. Giữ lại.",
    }
    assert all("[STRUCTURE] ARTICLE:1" in row["context_header"] for row in units)
    assert all("CLAUSE:" not in row["retrieval_text"] for row in units)
    assert all("VALID_TO" not in row["retrieval_text"] for row in units)
    assert all("ACTION" not in row["retrieval_text"] for row in units)
    assert all("GRAPH" not in row["retrieval_text"] for row in units)
    assert all(row["version_id"] == row["source_entity_id"] for row in units)
    assert len(coverage) == 4
    assert report["source_comparison"]["b0_only_article_roots"] == 1
    assert run["counts"]["source_versions_with_unknown_temporal_status"] == 3

    metadata_dir = output_dir / "metadata_index"
    sparse_dir = output_dir / "sparse_index"
    metadata = build_metadata_index(
        output_dir / "logical_retrieval_units.jsonl", inputs[0], metadata_dir, "expand"
    )
    sparse = build_sparse_index(
        output_dir / "logical_retrieval_units.jsonl", metadata_dir, sparse_dir, "expand"
    )
    assert metadata["counts"]["metadata_rows"] == 2
    assert sparse["counts"]["documents"] == 2


def test_b0_does_not_map_article_inside_appendix():
    identity = {
        "provision_id": "appendix-article",
        "document_id": "document-1",
        "node_type": "ARTICLE",
        "path_raw": ["APPENDIX:MẪU SỐ 13/KT", "ARTICLE:3"],
    }

    article, path, reason = _article_reference(
        {"provision_id": "appendix-article"}, {"appendix-article": identity}, {}
    )

    assert article is None
    assert path == identity["path_raw"]
    assert reason is None


def test_b0_build_keeps_source_provenance_and_rebuild_is_stable(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)

    first_run = build_b0_articles(*inputs, output_dir)
    first_units = (output_dir / "logical_retrieval_units.jsonl").read_bytes()
    article_versions = [
        json.loads(line)
        for line in (output_dir / "b0_article_versions.jsonl").read_text().splitlines()
    ]
    second_run = build_b0_articles(*inputs, output_dir)

    assert first_run["output_sha256"] == second_run["output_sha256"]
    assert first_units == (output_dir / "logical_retrieval_units.jsonl").read_bytes()
    revised = next(row for row in article_versions if "1. Mới." in row["text_raw"])
    assert {row["version_id"] for row in revised["source_version_provenance"]} >= {
        "article-v1",
        "clause-v1",
        "clause-v2",
        "clause-v3",
    }
    assert revised["source_segments"]
    assert revised["source_action_ids"] == ["action-1"]
    article_segments = [
        segment
        for segment in revised["source_segments"]
        if segment["version_id"] == "article-v1" and segment["scope"] == "ARTICLE"
    ]
    assert [
        revised["text_raw"][segment["char_start"] : segment["char_end"]]
        for segment in article_segments
    ] == ["Điều 1. Nội dung. 1.", "2. Giữ lại."]
    assert any(
        segment.get("action_id") == "action-1"
        for segment in revised["source_segments"]
        if segment["version_id"] == "clause-v3"
    )


def test_b0_build_blocks_action_overlay_without_a_unique_output_span(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    reconstruction = inputs[3]
    versions_path = reconstruction / "provision_versions.jsonl"
    rows = [json.loads(line) for line in versions_path.read_text().splitlines()]
    article = next(row for row in rows if row["version_id"] == "article-v1")
    article["text_normalized"] = "Điều 1. Nội dung. 1. Mới. 1. Cũ. 2. Giữ lại."
    checksum = _write_rows(versions_path, rows)
    reconstruction_run_path = reconstruction / "run.json"
    reconstruction_run = json.loads(reconstruction_run_path.read_text())
    reconstruction_run["output_sha256"]["provision_versions.jsonl"] = checksum
    _write_json(reconstruction_run_path, reconstruction_run)
    for input_index in (4, 5, 6):
        run_path = inputs[input_index] / "run.json"
        stage_run = json.loads(run_path.read_text())
        stage_run["inputs"]["reconstruction_provision_versions.jsonl"] = checksum
        _write_json(run_path, stage_run)

    run = build_b0_articles(*inputs, output_dir)
    report = json.loads((output_dir / "coverage_report.json").read_text())

    assert run["status"] == "BLOCKED"
    assert any(
        row["reason"] == "ACTION_SOURCE_SEGMENT_UNRESOLVED"
        and row["action_id"] == "action-1"
        and row["source_version_id"] == "clause-v3"
        for row in report["blockers"]
    )


def test_b0_build_blocks_ambiguous_amendment_and_reports_source_difference(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    reconstruction = inputs[3]
    versions_path = reconstruction / "provision_versions.jsonl"
    rows = [json.loads(line) for line in versions_path.read_text().splitlines()]
    article = next(row for row in rows if row["version_id"] == "article-v1")
    article["text_normalized"] = "Điều 1. 1. Cũ. 2. 1. Cũ."
    _write_rows(versions_path, rows)
    run_path = reconstruction / "run.json"
    reconstruction_run = json.loads(run_path.read_text())
    checksum = hashlib.sha256(versions_path.read_bytes()).hexdigest()
    reconstruction_run["output_sha256"]["provision_versions.jsonl"] = checksum
    _write_json(run_path, reconstruction_run)
    for stage_name in ("domain_scope", "domain_boundary", "logical_units"):
        stage_run_path = (
            inputs[{"domain_scope": 4, "domain_boundary": 5, "logical_units": 6}[stage_name]]
            / "run.json"
        )
        stage_run = json.loads(stage_run_path.read_text())
        stage_run["inputs"]["reconstruction_provision_versions.jsonl"] = checksum
        _write_json(stage_run_path, stage_run)

    run = build_b0_articles(*inputs, output_dir)
    report = json.loads((output_dir / "coverage_report.json").read_text())

    assert run["status"] == "BLOCKED"
    assert any(row["reason"] == "ARTICLE_ACTION_UNRESOLVED" for row in report["blockers"])
    assert report["source_comparison"]["c1_p1_versions_blocked"] > 0


def test_b0_build_reports_stale_source_manifest_lineage_as_blocked(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    logical_run_path = inputs[6] / "run.json"
    logical_run = json.loads(logical_run_path.read_text())
    logical_run["inputs"]["source_manifest.json"] = "e" * 64
    _write_json(logical_run_path, logical_run)

    run = build_b0_articles(*inputs, output_dir)
    report = json.loads((output_dir / "coverage_report.json").read_text())

    assert run["status"] == "BLOCKED"
    assert any(
        row["reason"] == "LINEAGE_INPUT_MISMATCH"
        and row["stage"] == "logical_units"
        and row["input_name"] == "source_manifest.json"
        for row in report["blockers"]
    )


def test_b0_build_blocks_stale_identity_lineage_in_every_downstream_stage(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    stale_inputs = [
        (
            4,
            {
                "identity_documents": "identity_documents",
                "reconstruction_provision_identities.jsonl": "reconstruction_provision_identities.jsonl",
            },
        ),
        (
            5,
            {
                "identity_documents.jsonl": "identity_documents.jsonl",
                "reconstruction_provision_identities.jsonl": "reconstruction_provision_identities.jsonl",
            },
        ),
        (
            6,
            {
                "identity_documents.jsonl": "identity_documents.jsonl",
                "reconstruction_provision_identities.jsonl": "reconstruction_provision_identities.jsonl",
            },
        ),
    ]
    for input_index, input_names in stale_inputs:
        run_path = inputs[input_index] / "run.json"
        stage_run = json.loads(run_path.read_text())
        stage_run["inputs"].update({name: "0" * 64 for name in input_names})
        _write_json(run_path, stage_run)

    run = build_b0_articles(*inputs, output_dir)
    report = json.loads((output_dir / "coverage_report.json").read_text())
    mismatches = {
        (row["stage"], row["input_name"])
        for row in report["blockers"]
        if row["reason"] == "LINEAGE_INPUT_MISMATCH"
    }

    assert run["status"] == "BLOCKED"
    assert mismatches == {
        ("domain_scope", "identity_documents"),
        ("domain_scope", "reconstruction_provision_identities.jsonl"),
        ("domain_boundary", "identity_documents.jsonl"),
        ("domain_boundary", "reconstruction_provision_identities.jsonl"),
        ("logical_units", "identity_documents.jsonl"),
        ("logical_units", "reconstruction_provision_identities.jsonl"),
    }


def test_b0_blocks_clause_and_point_versions_without_article_ancestor_inside_article_document(
    tmp_path,
):
    inputs, output_dir = _b0_fixture(tmp_path)
    reconstruction = inputs[3]
    identity_path = reconstruction / "provision_identities.jsonl"
    version_path = reconstruction / "provision_versions.jsonl"
    identities = [json.loads(line) for line in identity_path.read_text().splitlines()]
    identities.extend(
        [
            {
                "provision_id": "orphan-clause",
                "document_id": "document-1",
                "parent_id": None,
                "node_type": "CLAUSE",
                "label_raw": "99",
                "path_raw": ["SECTION:3", "CLAUSE:99"],
            },
            {
                "provision_id": "orphan-point",
                "document_id": "document-1",
                "parent_id": "orphan-clause",
                "node_type": "POINT",
                "label_raw": "a",
                "path_raw": ["SECTION:3", "CLAUSE:99", "POINT:a"],
            },
        ]
    )
    identity_checksum = _write_rows(identity_path, identities)
    versions = [json.loads(line) for line in version_path.read_text().splitlines()]
    versions.extend(
        [
            {
                "version_id": "orphan-clause-v1",
                "provision_id": "orphan-clause",
                "text_normalized": "Khoản lạc.",
                "artifact_id": "artifact-base",
                "artifact_locator": "$.orphan_clause",
                "source_element_indexes": [100],
            },
            {
                "version_id": "orphan-point-v1",
                "provision_id": "orphan-point",
                "text_normalized": "Điểm lạc.",
                "artifact_id": "artifact-base",
                "artifact_locator": "$.orphan_point",
                "source_element_indexes": [101],
            },
        ]
    )
    version_checksum = _write_rows(version_path, versions)
    reconstruction_run_path = reconstruction / "run.json"
    reconstruction_run = json.loads(reconstruction_run_path.read_text())
    reconstruction_run["output_sha256"].update(
        {
            "provision_identities.jsonl": identity_checksum,
            "provision_versions.jsonl": version_checksum,
        }
    )
    _write_json(reconstruction_run_path, reconstruction_run)

    for input_index, identity_input, version_input in (
        (4, "reconstruction_provision_identities.jsonl", "reconstruction_provision_versions.jsonl"),
        (5, "reconstruction_provision_identities.jsonl", "reconstruction_provision_versions.jsonl"),
        (6, "reconstruction_provision_identities.jsonl", "reconstruction_provision_versions.jsonl"),
    ):
        run_path = inputs[input_index] / "run.json"
        stage_run = json.loads(run_path.read_text())
        stage_run["inputs"].update(
            {
                identity_input: identity_checksum,
                version_input: version_checksum,
            }
        )
        _write_json(run_path, stage_run)

    logical_path = inputs[6] / "logical_retrieval_units.jsonl"
    logical_units = [json.loads(line) for line in logical_path.read_text().splitlines()]
    template = next(unit for unit in logical_units if unit["source_entity_id"] == "clause-v2")
    for version_id, text, path in (
        ("orphan-clause-v1", "Khoản lạc.", "SECTION:3 > CLAUSE:99"),
        ("orphan-point-v1", "Điểm lạc.", "SECTION:3 > CLAUSE:99 > POINT:a"),
    ):
        logical_units.append(
            template
            | {
                "unit_id": version_id,
                "source_entity_id": version_id,
                "version_id": version_id,
                "context_header": f"[DOCUMENT] 01/2025/TT-X — Văn bản mẫu\n[STRUCTURE] {path}",
                "text_raw": text,
                "retrieval_text": text,
                "content_hash": hashlib.sha256(text.encode()).hexdigest(),
            }
        )
    logical_checksum = _write_rows(logical_path, logical_units)
    logical_run_path = inputs[6] / "run.json"
    logical_run = json.loads(logical_run_path.read_text())
    logical_run["output_sha256"]["logical_retrieval_units.jsonl"] = logical_checksum
    _write_json(logical_run_path, logical_run)

    run = build_b0_articles(*inputs, output_dir)
    report = json.loads((output_dir / "coverage_report.json").read_text())
    coverage = {
        row["source_version_id"]: row
        for row in (
            json.loads(line)
            for line in (output_dir / "source_coverage.jsonl").read_text().splitlines()
        )
    }

    assert run["status"] == "BLOCKED"
    assert coverage["orphan-clause-v1"]["status"] == "BLOCKED"
    assert coverage["orphan-point-v1"]["status"] == "BLOCKED"
    assert coverage["orphan-clause-v1"]["reason"] == "ARTICLE_ANCESTOR_UNRESOLVED"
    assert coverage["orphan-point-v1"]["reason"] == "ARTICLE_ANCESTOR_UNRESOLVED"
    assert report["source_comparison"]["c1_p1_versions_blocked"] == 2
    assert len(report["blockers"]) == 2


def test_b0_excludes_clause_when_document_has_no_main_article_structure():
    reason = _outside_article_scope_reason(
        {"artifact_id": "artifact-base", "source_element_indexes": [1]},
        {"document_id": "document-legacy", "node_type": "CLAUSE"},
        ["PART:I", "CLAUSE:1"],
        set(),
        {},
    )

    assert reason == "DOCUMENT_HAS_NO_MAIN_ARTICLE_STRUCTURE"


def test_b0_maps_appendix_descendants_to_outside_scope(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    identity_path = inputs[3] / "provision_identities.jsonl"
    identities = [json.loads(line) for line in identity_path.read_text().splitlines()]
    identities.extend(
        [
            {
                "provision_id": "appendix-1",
                "document_id": "document-1",
                "parent_id": None,
                "node_type": "APPENDIX",
                "label_raw": "I",
                "path_raw": ["APPENDIX:I"],
            },
            {
                "provision_id": "appendix-clause-1",
                "document_id": "document-1",
                "parent_id": "appendix-1",
                "node_type": "CLAUSE",
                "label_raw": "1",
                "path_raw": ["APPENDIX:I", "CLAUSE:1"],
            },
        ]
    )
    _write_rows(identity_path, identities)
    version_path = inputs[3] / "provision_versions.jsonl"
    versions = [json.loads(line) for line in version_path.read_text().splitlines()]
    versions.append(
        {
            "version_id": "appendix-clause-v1",
            "provision_id": "appendix-clause-1",
            "text_normalized": "Biểu mẫu.",
            "artifact_id": "artifact-base",
            "artifact_locator": "$.appendix.clause1",
        }
    )
    _write_rows(version_path, versions)
    _append_logical_unit(inputs, "appendix-clause-v1", "Biểu mẫu.", "APPENDIX:I > CLAUSE:1")

    run = build_b0_articles(*inputs, output_dir)
    report = json.loads((output_dir / "coverage_report.json").read_text())
    coverage = {
        row["source_version_id"]: row
        for row in (
            json.loads(line)
            for line in (output_dir / "source_coverage.jsonl").read_text().splitlines()
        )
    }

    assert run["status"] == "SUCCEEDED"
    assert coverage["appendix-clause-v1"]["status"] == "OUTSIDE_ARTICLE_SCOPE"
    assert coverage["appendix-clause-v1"]["structure_path"] == [
        "APPENDIX:I",
        "CLAUSE:1",
    ]
    assert report["source_comparison"]["c1_p1_versions_outside_article_scope"] == 1


def test_source_with_article_ancestor_is_not_excluded_as_pre_article_material():
    identities = {
        "article-1": {
            "provision_id": "article-1",
            "document_id": "document-1",
            "parent_id": None,
            "node_type": "ARTICLE",
            "path_raw": ["ARTICLE:1"],
        },
        "clause-1": {
            "provision_id": "clause-1",
            "document_id": "document-1",
            "parent_id": "article-1",
            "node_type": "CLAUSE",
            "path_raw": ["ARTICLE:1", "CLAUSE:1"],
        },
    }
    source_versions = {
        "article-source-v1": {
            "version_id": "article-source-v1",
            "provision_id": "article-1",
            "artifact_id": "artifact-1",
            "source_element_indexes": [10],
        },
        "clause-source-v1": {
            "version_id": "clause-source-v1",
            "provision_id": "clause-1",
            "artifact_id": "artifact-1",
            "source_element_indexes": [1],
        },
    }
    coverage = _make_source_coverage(
        ["clause-source-v1"],
        source_versions,
        identities,
        {
            ("document-1", ("ARTICLE:1",)): identities["article-1"],
            ("document-1", ("ARTICLE:1", "CLAUSE:1")): identities["clause-1"],
        },
        [{"article_version_id": "article-version-1", "source_version_ids": ["clause-source-v1"]}],
        [],
    )

    assert coverage[0]["status"] == "MAPPED"
    assert coverage[0]["article_version_ids"] == ["article-version-1"]


def test_b0_excludes_article_versions_under_appendix(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    identity_path = inputs[3] / "provision_identities.jsonl"
    identities = [json.loads(line) for line in identity_path.read_text().splitlines()]
    identities.extend(
        [
            {
                "provision_id": "appendix-1",
                "document_id": "document-1",
                "parent_id": None,
                "node_type": "APPENDIX",
                "label_raw": "I",
                "path_raw": ["APPENDIX:I"],
            },
            {
                "provision_id": "appendix-article-1",
                "document_id": "document-1",
                "parent_id": "appendix-1",
                "node_type": "ARTICLE",
                "label_raw": "1",
                "path_raw": ["APPENDIX:I", "ARTICLE:1"],
            },
            {
                "provision_id": "appendix-clause-1",
                "document_id": "document-1",
                "parent_id": "appendix-article-1",
                "node_type": "CLAUSE",
                "label_raw": "1",
                "path_raw": ["APPENDIX:I", "ARTICLE:1", "CLAUSE:1"],
            },
        ]
    )
    _write_rows(identity_path, identities)
    version_path = inputs[3] / "provision_versions.jsonl"
    versions = [json.loads(line) for line in version_path.read_text().splitlines()]
    versions.extend(
        [
            {
                "version_id": "appendix-article-v1",
                "provision_id": "appendix-article-1",
                "text_normalized": "Điều phụ lục. Khoản phụ lục.",
                "artifact_id": "artifact-base",
                "artifact_locator": "$.appendix.article1",
                "source_element_indexes": [200, 201],
                "composed_from_provision_ids": ["appendix-clause-1"],
            },
            {
                "version_id": "appendix-clause-v1",
                "provision_id": "appendix-clause-1",
                "text_normalized": "Khoản phụ lục.",
                "artifact_id": "artifact-base",
                "artifact_locator": "$.appendix.article1.clause1",
                "source_element_indexes": [201],
            },
        ]
    )
    _write_rows(version_path, versions)
    _append_logical_unit(
        inputs,
        "appendix-article-v1",
        "Điều phụ lục. Khoản phụ lục.",
        "APPENDIX:I > ARTICLE:1",
    )
    _append_logical_unit(
        inputs,
        "appendix-clause-v1",
        "Khoản phụ lục.",
        "APPENDIX:I > ARTICLE:1 > CLAUSE:1",
    )

    run = build_b0_articles(*inputs, output_dir)
    coverage = {
        row["source_version_id"]: row
        for row in (
            json.loads(line)
            for line in (output_dir / "source_coverage.jsonl").read_text().splitlines()
        )
    }
    article_versions = [
        json.loads(line)
        for line in (output_dir / "b0_article_versions.jsonl").read_text().splitlines()
    ]
    report = json.loads((output_dir / "coverage_report.json").read_text())

    assert run["status"] == "SUCCEEDED", report["blockers"]
    for version_id in ("appendix-article-v1", "appendix-clause-v1"):
        assert coverage[version_id]["status"] == "OUTSIDE_ARTICLE_SCOPE"
        assert coverage[version_id]["reason"] == "APPENDIX_DESCENDANT"
        assert coverage[version_id]["article_version_ids"] == []
    assert not any(
        {"appendix-article-v1", "appendix-clause-v1"} & set(row["source_version_ids"])
        for row in article_versions
    )


def test_b0_maps_repeated_content_with_composition_and_source_indexes(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    identity_path = inputs[3] / "provision_identities.jsonl"
    identities = [json.loads(line) for line in identity_path.read_text().splitlines()]
    identities.extend(
        [
            {
                "provision_id": "point-1",
                "document_id": "document-1",
                "parent_id": "clause-1",
                "node_type": "POINT",
                "label_raw": "a",
                "path_raw": ["ARTICLE:1", "CLAUSE:1", "POINT:a"],
            },
            {
                "provision_id": "point-2",
                "document_id": "document-1",
                "parent_id": "clause-2",
                "node_type": "POINT",
                "label_raw": "a",
                "path_raw": ["ARTICLE:1", "CLAUSE:2", "POINT:a"],
            },
        ]
    )
    _write_rows(identity_path, identities)
    version_path = inputs[3] / "provision_versions.jsonl"
    versions = [json.loads(line) for line in version_path.read_text().splitlines()]
    for row in versions:
        if row["version_id"] == "article-v1":
            row.update(
                {
                    "text_normalized": (
                        "Điều 1. Nội dung. 1. a) Phạt cảnh cáo; 2. a) Phạt cảnh cáo;"
                    ),
                    "composed_from_provision_ids": ["point-1", "point-2"],
                    "source_element_indexes": [10, 11, 12, 13],
                }
            )
        elif row["version_id"] == "clause-v1":
            row.update(
                {
                    "text_normalized": "a) Phạt cảnh cáo;",
                    "composed_from_provision_ids": ["point-1"],
                    "source_element_indexes": [9, 10, 11],
                }
            )
        elif row["version_id"] == "clause-v2":
            row.update(
                {
                    "text_normalized": "a) Phạt cảnh cáo;",
                    "composed_from_provision_ids": ["point-2"],
                    "source_element_indexes": [12, 13],
                }
            )
    versions.extend(
        [
            {
                "version_id": "point-v1",
                "provision_id": "point-1",
                "text_normalized": "Phạt cảnh cáo;",
                "artifact_id": "artifact-base",
                "artifact_locator": "$.point1",
                "source_element_indexes": [11],
            },
            {
                "version_id": "point-v2",
                "provision_id": "point-2",
                "text_normalized": "Phạt cảnh cáo;",
                "artifact_id": "artifact-base",
                "artifact_locator": "$.point2",
                "source_element_indexes": [13],
            },
        ]
    )
    _write_rows(version_path, versions)
    _append_logical_unit(inputs, "point-v1", "Phạt cảnh cáo;", "ARTICLE:1 > CLAUSE:1 > POINT:a")
    _append_logical_unit(inputs, "point-v2", "Phạt cảnh cáo;", "ARTICLE:1 > CLAUSE:2 > POINT:a")

    run = build_b0_articles(*inputs, output_dir)
    articles = [
        json.loads(line)
        for line in (output_dir / "b0_article_versions.jsonl").read_text().splitlines()
    ]
    coverage = {
        row["source_version_id"]: row
        for row in (
            json.loads(line)
            for line in (output_dir / "source_coverage.jsonl").read_text().splitlines()
        )
    }
    base_article = next(row for row in articles if row["source_action_ids"] == [])
    point_segments = {
        segment["version_id"]: segment
        for segment in base_article["source_segments"]
        if segment["version_id"] in {"point-v1", "point-v2"}
    }
    source_version_ids = {row["version_id"] for row in base_article["source_version_provenance"]}
    source_provenance = {
        row["version_id"]: row for row in base_article["source_version_provenance"]
    }

    assert run["status"] == "SUCCEEDED"
    assert coverage["point-v1"]["status"] == "MAPPED"
    assert coverage["point-v2"]["status"] == "MAPPED"
    assert {"clause-v1", "clause-v2"}.issubset(source_version_ids)
    assert source_provenance["clause-v1"]["source_element_indexes"] == [9, 10, 11]
    assert source_provenance["clause-v1"]["composed_from_provision_ids"] == ["point-1"]
    assert set(point_segments) == {"point-v1", "point-v2"}
    assert point_segments["point-v1"]["source_element_indexes"] == [11]
    assert point_segments["point-v2"]["source_element_indexes"] == [13]
    assert all("char_start" not in row for row in point_segments.values())


def test_b0_deduplicates_blockers_and_prevents_indexing_when_blocked(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    identity_path = inputs[3] / "provision_identities.jsonl"
    identities = [json.loads(line) for line in identity_path.read_text().splitlines()]
    duplicate = next(row for row in identities if row["provision_id"] == "article-1") | {
        "provision_id": "article-1-duplicate"
    }
    next(row for row in identities if row["provision_id"] == "clause-1")["parent_id"] = (
        "missing-article"
    )
    _write_rows(identity_path, [*identities, duplicate])
    _refresh_b0_fixture_lineage(inputs)

    run = build_b0_articles(*inputs, output_dir)
    report = json.loads((output_dir / "coverage_report.json").read_text())
    blocker_keys = {
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for row in report["blockers"]
    }
    assert run["status"] == "BLOCKED"
    assert len(report["blockers"]) == len(blocker_keys)
    assert report["counts"]["blocker_count"] == len(blocker_keys)

    root = output_dir.parents[4]
    metadata_dir = root / "artifacts/indexes/expand/2026-09-04/b0/metadata"
    sparse_dir = root / "artifacts/indexes/expand/2026-09-04/b0/sparse"
    units_path = output_dir / "logical_retrieval_units.jsonl"
    with pytest.raises(MetadataIndexError, match="SUCCEEDED"):
        build_metadata_index(units_path, inputs[0], metadata_dir, "expand")
    with pytest.raises(SparseIndexError, match="SUCCEEDED"):
        build_sparse_index(units_path, metadata_dir, sparse_dir, "expand")
    assert not metadata_dir.exists()
    assert not sparse_dir.exists()


def test_b0_duplicate_ancestor_identity_is_unresolved_instead_of_guessed(tmp_path):
    identities_path = tmp_path / "provision_identities.jsonl"
    _write_rows(
        identities_path,
        [
            {
                "provision_id": "article-1a",
                "document_id": "document-1",
                "node_type": "ARTICLE",
                "label_raw": "1",
                "path_raw": ["ARTICLE:1"],
            },
            {
                "provision_id": "article-1b",
                "document_id": "document-1",
                "node_type": "ARTICLE",
                "label_raw": "1",
                "path_raw": ["ARTICLE:1"],
            },
            {
                "provision_id": "clause-1",
                "document_id": "document-1",
                "node_type": "CLAUSE",
                "label_raw": "1",
                "path_raw": ["ARTICLE:1", "CLAUSE:1"],
            },
        ],
    )

    identities, paths = _identities(identities_path)
    article, _, reason = _article_reference({"provision_id": "clause-1"}, identities, paths)

    assert article is None
    assert reason == "ARTICLE_ANCESTOR_UNRESOLVED"
    synthetic_article, _, synthetic_reason = _article_reference(
        {"structure_key": ["ARTICLE:1"], "target_document_id": "document-1"},
        identities,
        paths,
    )
    assert synthetic_article is None
    assert synthetic_reason == "ARTICLE_ANCESTOR_UNRESOLVED"


def test_b0_uses_explicit_parent_identity_to_resolve_duplicate_article_paths(tmp_path):
    identities_path = tmp_path / "provision_identities.jsonl"
    _write_rows(
        identities_path,
        [
            {
                "provision_id": "article-1a",
                "document_id": "document-1",
                "node_type": "ARTICLE",
                "label_raw": "1",
                "path_raw": ["ARTICLE:1"],
            },
            {
                "provision_id": "article-1b",
                "document_id": "document-1",
                "node_type": "ARTICLE",
                "label_raw": "1",
                "path_raw": ["ARTICLE:1"],
            },
            {
                "provision_id": "clause-1",
                "document_id": "document-1",
                "parent_id": "article-1b",
                "node_type": "CLAUSE",
                "label_raw": "1",
                "path_raw": ["ARTICLE:1", "CLAUSE:1"],
            },
        ],
    )

    identities, paths = _identities(identities_path)
    article, _, reason = _article_reference({"provision_id": "clause-1"}, identities, paths)

    assert article == identities["article-1b"]
    assert reason is None


def test_b0_resolves_verified_addition_through_source_anchor_identity(tmp_path):
    identities_path = tmp_path / "provision_identities.jsonl"
    _write_rows(
        identities_path,
        [
            {
                "provision_id": "chapter-2",
                "document_id": "document-1",
                "parent_id": None,
                "node_type": "CHAPTER",
                "path_raw": ["CHAPTER:II"],
            },
            {
                "provision_id": "article-4",
                "document_id": "document-1",
                "parent_id": "chapter-2",
                "node_type": "ARTICLE",
                "label_raw": "4",
                "path_raw": ["CHAPTER:II", "ARTICLE:4"],
                "source_node_candidate_id": "candidate-article-4",
            },
            {
                "provision_id": "clause-2",
                "document_id": "document-1",
                "parent_id": "article-4",
                "node_type": "CLAUSE",
                "label_raw": "2",
                "path_raw": ["CHAPTER:II", "ARTICLE:4", "CLAUSE:2"],
            },
        ],
    )
    identities, paths = _identities(identities_path)
    version = {
        "version_id": "added-clause-v1",
        "provision_id": "added-clause-1",
        "target_document_id": "document-1",
        "structure_key": ["ARTICLE:4", "CLAUSE:3"],
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "addition_anchor": {
            "resolution_status": "EXACT_ANCHOR_MATCH",
            "anchor_structure_key": ["ARTICLE:4"],
            "new_structure_key": ["ARTICLE:4", "CLAUSE:3"],
            "source_node_candidate_ids": ["candidate-article-4"],
        },
    }

    article, article_path, reason = _article_reference(version, identities, paths)
    assert article == identities["article-4"]
    assert article_path == ["CHAPTER:II", "ARTICLE:4"]
    assert reason is None
    parent, siblings, following_siblings = _sibling_identities(article, version, identities, paths)

    assert parent == article
    assert [row["provision_id"] for row in siblings] == ["clause-2"]
    assert following_siblings == []


def test_b0_rejects_provision_paths_with_multiple_article_ancestors(tmp_path):
    identities_path = tmp_path / "provision_identities.jsonl"
    _write_rows(
        identities_path,
        [
            {
                "provision_id": "article-1",
                "document_id": "document-1",
                "node_type": "ARTICLE",
                "label_raw": "1",
                "path_raw": ["ARTICLE:1"],
            },
            {
                "provision_id": "article-2",
                "document_id": "document-1",
                "node_type": "ARTICLE",
                "label_raw": "2",
                "path_raw": ["ARTICLE:1", "ARTICLE:2"],
            },
            {
                "provision_id": "clause-1",
                "document_id": "document-1",
                "node_type": "CLAUSE",
                "label_raw": "1",
                "path_raw": ["ARTICLE:1", "ARTICLE:2", "CLAUSE:1"],
            },
        ],
    )

    identities, paths = _identities(identities_path)
    article, _, reason = _article_reference({"provision_id": "clause-1"}, identities, paths)

    assert article is None
    assert reason == "ARTICLE_ANCESTOR_UNRESOLVED"


def test_b0_synthetic_article_identity_is_bound_to_its_verified_add_version(tmp_path):
    article = {
        "provision_id": "synthetic-article-99",
        "document_id": "document-1",
        "node_type": "ARTICLE",
        "label_raw": "99",
        "path_raw": ["ARTICLE:99"],
        "article_add_version_id": "article-add-v1",
    }
    identities = {article["provision_id"]: article}
    paths = {("document-1", ("ARTICLE:99",)): article}
    unverified_version, _, reason = _article_reference(
        {
            "version_id": "unverified-other",
            "target_document_id": "document-1",
            "structure_key": ["ARTICLE:99"],
        },
        identities,
        paths,
    )
    added_version, _, added_reason = _article_reference(
        {
            "version_id": "article-add-v1",
            "target_document_id": "document-1",
            "structure_key": ["ARTICLE:99"],
        },
        identities,
        paths,
    )

    assert unverified_version is None
    assert reason == "ARTICLE_ANCESTOR_UNRESOLVED"
    assert added_version == article
    assert added_reason is None


def test_b0_does_not_synthesize_an_article_without_verified_add(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    version_path = inputs[3] / "provision_versions.jsonl"
    versions = [json.loads(line) for line in version_path.read_text().splitlines()]
    versions.append(
        {
            "version_id": "orphan-article-v1",
            "structure_key": ["ARTICLE:99"],
            "target_document_id": "document-1",
            "text_normalized": "Điều 99. Nội dung không có nguồn xác minh.",
            "artifact_id": "artifact-base",
        }
    )
    _write_rows(version_path, versions)
    _refresh_b0_fixture_lineage(inputs)
    _append_logical_unit(
        inputs,
        "orphan-article-v1",
        "Điều 99. Nội dung không có nguồn xác minh.",
        "ARTICLE:99",
    )

    run = build_b0_articles(*inputs, output_dir)
    report = json.loads((output_dir / "coverage_report.json").read_text())
    coverage = {
        row["source_version_id"]: row
        for row in (
            json.loads(line)
            for line in (output_dir / "source_coverage.jsonl").read_text().splitlines()
        )
    }

    assert run["status"] == "BLOCKED"
    assert coverage["orphan-article-v1"]["status"] == "BLOCKED"
    assert coverage["orphan-article-v1"]["reason"] == "ARTICLE_ANCESTOR_UNRESOLVED"
    assert any(
        row["reason"] == "ARTICLE_ANCESTOR_UNRESOLVED"
        and row["source_version_id"] == "orphan-article-v1"
        for row in report["blockers"]
    )


def test_b0_maps_new_article_from_verified_add_with_source_lineage(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    version_path = inputs[3] / "provision_versions.jsonl"
    versions = [json.loads(line) for line in version_path.read_text().splitlines()]
    versions.append(
        {
            "version_id": "article-add-v1",
            "structure_key": ["ARTICLE:99"],
            "target_document_id": "document-1",
            "text_normalized": "Điều 99. Điều mới có căn cứ.",
            "artifact_id": "artifact-amendment",
            "artifact_locator": "$.article-add",
        }
    )
    _write_rows(version_path, versions)
    _refresh_b0_fixture_lineage(inputs)
    _append_logical_unit(inputs, "article-add-v1", "Điều 99. Điều mới có căn cứ.", "ARTICLE:99")

    action = {
        "action_id": "action-add-article",
        "action_type": "ADD",
        "creates_version_id": "article-add-v1",
        "ends_version_id": None,
        "target_entity_type": "DOCUMENT",
        "target_entity_id": "document-1",
        "artifact_id": "artifact-amendment",
        "artifact_locator": "$.article-add-action",
        "source_span_start": 10,
        "source_span_end": 30,
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
    }
    scope_path = inputs[4] / "domain_normative_legislative_actions.jsonl"
    scope_rows = [json.loads(line) for line in scope_path.read_text().splitlines()]
    scope_rows.append(action)
    scope_checksum = _write_rows(scope_path, scope_rows)
    scope_run_path = inputs[4] / "run.json"
    scope_run = json.loads(scope_run_path.read_text())
    scope_run["output_sha256"][scope_path.name] = scope_checksum
    _write_json(scope_run_path, scope_run)
    for stage_index, input_name in (
        (5, "domain_scope_normative_actions.jsonl"),
        (6, "domain_scope_actions.jsonl"),
    ):
        stage_run_path = inputs[stage_index] / "run.json"
        stage_run = json.loads(stage_run_path.read_text())
        stage_run["inputs"][input_name] = scope_checksum
        _write_json(stage_run_path, stage_run)

    run = build_b0_articles(*inputs, output_dir)
    article = next(
        json.loads(line)
        for line in (output_dir / "b0_article_versions.jsonl").read_text().splitlines()
        if json.loads(line)["source_action_ids"] == ["action-add-article"]
    )
    coverage = {
        row["source_version_id"]: row
        for row in (
            json.loads(line)
            for line in (output_dir / "source_coverage.jsonl").read_text().splitlines()
        )
    }

    assert run["status"] == "SUCCEEDED"
    assert article["text_raw"] == "Điều 99. Điều mới có căn cứ."
    assert "action-add-article" in article["source_action_ids"]
    assert coverage["article-add-v1"]["status"] == "MAPPED"


def test_b0_article_roots_keep_their_own_version_provenance(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    version_path = inputs[3] / "provision_versions.jsonl"
    versions = [json.loads(line) for line in version_path.read_text().splitlines()]
    versions.append(
        {
            "version_id": "article-v2",
            "provision_id": "article-1",
            "text_normalized": "Điều 1. Một version có nguồn khác.",
            "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT",
            "evidence": [
                {
                    "artifact_id": "artifact-amendment",
                    "artifact_locator": "$.data.documentContent.content.html_elements[10]",
                    "source_content_sha256": "f" * 64,
                    "replacement_span_start": 8,
                    "replacement_span_end": 42,
                    "source_action_candidate_id": "action-candidate-article-v2",
                    "source_node_candidate_id": "source-node-article-v2",
                }
            ],
        }
    )
    _write_rows(version_path, versions)
    _refresh_b0_fixture_lineage(inputs)
    _append_logical_unit(inputs, "article-v2", "Điều 1. Một version có nguồn khác.", "ARTICLE:1")

    run = build_b0_articles(*inputs, output_dir)
    articles = {
        row["article_version_id"]: row
        for row in (
            json.loads(line)
            for line in (output_dir / "b0_article_versions.jsonl").read_text().splitlines()
        )
    }

    assert run["status"] == "SUCCEEDED"
    assert "article-v2" not in articles["article-v1"]["source_version_ids"]
    assert "article-v1" not in articles["article-v2"]["source_version_ids"]
    assert all(
        segment["version_id"] != "article-v2"
        for segment in articles["article-v1"]["source_segments"]
    )
    assert all(
        segment["version_id"] != "article-v1"
        for segment in articles["article-v2"]["source_segments"]
    )
    source = next(
        row
        for row in articles["article-v2"]["source_version_provenance"]
        if row["version_id"] == "article-v2"
    )
    assert source["artifact_id"] == "artifact-amendment"
    assert source["artifact_locator"].endswith("html_elements[10]")
    assert source["source_content_sha256"] == "f" * 64
    assert source["source_span_start"] == 8
    assert source["source_span_end"] == 42
    assert source["source_element_indexes"] == [10]


def test_b0_merges_article_provenance_from_domain_boundary_and_reconstruction(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    version_path = inputs[3] / "provision_versions.jsonl"
    versions = [json.loads(line) for line in version_path.read_text().splitlines()]
    versions.append(
        {
            "version_id": "article-v2",
            "provision_id": "article-1",
            "text_normalized": "Điều 1. Một version có nguồn khác.",
            "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT",
        }
    )
    _write_rows(version_path, versions)
    _refresh_b0_fixture_lineage(inputs)
    _append_logical_unit(inputs, "article-v2", "Điều 1. Một version có nguồn khác.", "ARTICLE:1")

    boundary_path = inputs[5] / "domain_temporal_provision_versions.jsonl"
    boundary_versions = [json.loads(line) for line in boundary_path.read_text().splitlines()]
    boundary_versions.append(
        {
            "version_id": "article-v2",
            "provision_id": "article-1",
            "text_normalized": "Điều 1. Một version có nguồn khác.",
            "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT",
            "evidence": [
                {
                    "artifact_id": "artifact-amendment",
                    "artifact_locator": "$.data.documentContent.content.html_elements[10]",
                    "source_content_sha256": "f" * 64,
                    "replacement_span_start": 8,
                    "replacement_span_end": 42,
                }
            ],
        }
    )
    boundary_checksum = _write_rows(boundary_path, boundary_versions)
    boundary_run_path = inputs[5] / "run.json"
    boundary_run = json.loads(boundary_run_path.read_text())
    boundary_run["output_sha256"][boundary_path.name] = boundary_checksum
    _write_json(boundary_run_path, boundary_run)
    logical_run_path = inputs[6] / "run.json"
    logical_run = json.loads(logical_run_path.read_text())
    logical_run["inputs"]["domain_temporal_versions.jsonl"] = boundary_checksum
    _write_json(logical_run_path, logical_run)

    run = build_b0_articles(*inputs, output_dir)
    article = next(
        json.loads(line)
        for line in (output_dir / "b0_article_versions.jsonl").read_text().splitlines()
        if json.loads(line)["article_version_id"] == "article-v2"
    )
    source = next(
        row for row in article["source_version_provenance"] if row["version_id"] == "article-v2"
    )

    assert run["status"] == "SUCCEEDED"
    assert source["artifact_id"] == "artifact-amendment"
    assert source["source_content_sha256"] == "f" * 64
    assert source["source_span_start"] == 8
    assert source["source_span_end"] == 42
    assert source["source_element_indexes"] == [10]


def test_b0_load_actions_accepts_one_verified_action_targeting_multiple_provisions(tmp_path):
    actions_path = tmp_path / "actions.jsonl"
    action = {
        "action_id": "action-1",
        "action_type": "AMEND",
        "artifact_id": "artifact-1",
        "artifact_locator": "$.action",
        "ends_version_id": "clause-v1",
        "creates_version_id": "clause-v2",
    }
    _write_rows(
        actions_path,
        [
            action,
            action | {"ends_version_id": "clause-v3", "creates_version_id": "clause-v4"},
        ],
    )

    actions, conflicts = _load_actions((actions_path,))

    assert len(actions) == 2
    assert conflicts == set()


def test_b0_windows_cover_long_article_with_fixed_overlap():
    words = [f"t{i}" for i in range(1025)]

    windows = _window_slices(" ".join(words))

    assert [(row["word_start"], row["word_end"]) for row in windows] == [
        (0, 512),
        (448, 960),
        (896, 1025),
    ]
    assert {word for row in windows for word in row["text"].split()} == set(words)
    assert all(left["word_end"] - right["word_start"] == 64 for left, right in pairwise(windows))


def test_b0_article_action_replaces_or_removes_one_source_bound_provision():
    article = "Điều 1. Nội dung. 1. Cũ. 2. Giữ lại."
    provision = {"node_type": "CLAUSE", "label_raw": "1"}
    predecessor = {"text_normalized": "Cũ."}
    amendment = {"action_type": "AMEND"}
    successor = {"text_normalized": "Mới."}

    revised = _apply_article_action(article, amendment, predecessor, successor, provision)
    repealed = _apply_article_action(
        article,
        {"action_type": "REPEAL"},
        predecessor,
        None,
        provision,
    )

    assert revised == "Điều 1. Nội dung. 1. Mới. 2. Giữ lại."
    assert repealed == "Điều 1. Nội dung. 2. Giữ lại."


def test_b0_article_action_rejects_ambiguous_predecessor_match():
    with pytest.raises(B0ArticleError, match="duy nhất"):
        _apply_article_action(
            "Điều 1. 1. Cũ. 2. 1. Cũ.",
            {"action_type": "AMEND"},
            {"text_normalized": "Cũ."},
            {"text_normalized": "Mới."},
            {"node_type": "CLAUSE", "label_raw": "1"},
        )


def test_b0_article_addition_uses_ordered_structural_anchor():
    article = "Điều 1. Tiêu đề. 1. Một. 3. Ba."
    addition = {"text_normalized": "Hai."}
    action = {"action_type": "ADD"}
    provision = {"node_type": "CLAUSE", "label_raw": "2"}
    siblings = [
        {"node_type": "CLAUSE", "label_raw": "1", "display_order": 1},
        {"node_type": "CLAUSE", "label_raw": "3", "display_order": 3},
    ]

    revised = _apply_article_addition(article, action, addition, provision, siblings)

    assert revised == "Điều 1. Tiêu đề. 1. Một. 2. Hai. 3. Ba."


def test_b0_point_addition_uses_only_following_clauses_as_fallback():
    article = {
        "provision_id": "article-1",
        "document_id": "document-1",
        "node_type": "ARTICLE",
        "label_raw": "1",
        "path_raw": ["ARTICLE:1"],
    }
    provisions = [article]
    provisions.extend(
        {
            "provision_id": f"clause-{label}",
            "document_id": "document-1",
            "parent_id": "article-1",
            "node_type": "CLAUSE",
            "label_raw": label,
            "path_raw": ["ARTICLE:1", f"CLAUSE:{label}"],
        }
        for label in ("1", "2", "3")
    )
    point = {
        "provision_id": "point-a",
        "document_id": "document-1",
        "parent_id": "clause-2",
        "node_type": "POINT",
        "label_raw": "a",
        "path_raw": ["ARTICLE:1", "CLAUSE:2", "POINT:a"],
    }
    provisions.append(point)
    identities = {row["provision_id"]: row for row in provisions}
    paths = {(row["document_id"], tuple(row["path_raw"])): row for row in provisions}
    successor = {
        "structure_key": ["ARTICLE:1", "CLAUSE:2", "POINT:b"],
        "addition_anchor": {
            "resolution_status": "EXACT_ANCHOR_MATCH",
            "anchor_structure_key": ["ARTICLE:1", "CLAUSE:2"],
        },
    }
    parent, siblings, following_clauses = _sibling_identities(article, successor, identities, paths)
    revised = _apply_article_addition(
        "Điều 1. 1. Một. 2. Nội dung. a) A. 3. Ba.",
        {"action_type": "ADD"},
        {"text_normalized": "B."},
        {"node_type": "POINT", "label_raw": "b"},
        siblings,
        following_clauses,
    )

    assert parent["provision_id"] == "clause-2"
    assert [row["label_raw"] for row in following_clauses] == ["3"]
    assert revised == "Điều 1. 1. Một. 2. Nội dung. a) A. b) B. 3. Ba."


def test_b0_verified_action_with_unknown_effective_date_still_builds_content(tmp_path):
    inputs, output_dir = _b0_fixture(tmp_path)
    scope_dir = inputs[4]
    actions_path = scope_dir / "domain_normative_legislative_actions.jsonl"
    actions = [json.loads(line) for line in actions_path.read_text().splitlines()]
    actions[0]["effective_date"] = None
    actions[0]["effective_date_bound_state"] = "UNKNOWN"
    action_checksum = _write_rows(actions_path, actions)
    scope_run_path = scope_dir / "run.json"
    scope_run = json.loads(scope_run_path.read_text())
    scope_run["output_sha256"][actions_path.name] = action_checksum
    _write_json(scope_run_path, scope_run)
    boundary_run_path = inputs[5] / "run.json"
    boundary_run = json.loads(boundary_run_path.read_text())
    boundary_run["inputs"]["domain_scope_normative_actions.jsonl"] = action_checksum
    _write_json(boundary_run_path, boundary_run)
    logical_run_path = inputs[6] / "run.json"
    logical_run = json.loads(logical_run_path.read_text())
    logical_run["inputs"]["domain_scope_actions.jsonl"] = action_checksum
    _write_json(logical_run_path, logical_run)

    run = build_b0_articles(*inputs, output_dir)

    assert run["status"] == "SUCCEEDED"
    assert run["counts"]["source_versions_with_unknown_temporal_status"] == 3
