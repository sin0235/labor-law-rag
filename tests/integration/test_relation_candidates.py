import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.cross_document.relation_candidates import (
    RelationCandidateError,
    build_relation_candidates,
)
from tests.integration.catalog_fixture import catalog_v2


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _bind_lineage(extraction_dir, identity_dir):
    document_path = extraction_dir / "documents.jsonl"
    document_path.write_text("{}\n", encoding="utf-8")
    extraction = json.loads((extraction_dir / "run.json").read_text())
    extraction["extraction_run_id"] = "fixture-extraction"
    extraction["output_sha256"]["documents.jsonl"] = hashlib.sha256(
        document_path.read_bytes()
    ).hexdigest()
    (extraction_dir / "run.json").write_text(json.dumps(extraction), encoding="utf-8")
    identity = json.loads((identity_dir / "run.json").read_text())
    identity["input_extraction_run_id"] = extraction["extraction_run_id"]
    identity["input_documents_sha256"] = extraction["output_sha256"]["documents.jsonl"]
    (identity_dir / "run.json").write_text(json.dumps(identity), encoding="utf-8")


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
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
            {"artifact_key": "vbpl-1", "source": "vbpl", "url": "https://vbpl.example.test/1"}
        ],
    }
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    extraction_dir = tmp_path / "vbpl"
    extraction_dir.mkdir()
    relation_path = extraction_dir / "relation_assertions.jsonl"
    relation_path.write_text(
        "".join(
            json.dumps(item) + "\n"
            for item in [
                {
                    "assertion_id": "relation-1",
                    "source_subject_id": "vbpl:1",
                    "target_subject_id": "vbpl:2",
                    "relation_type_raw": 3,
                    "reference_provisions_raw": "Điều 1",
                    "is_root_document_raw": False,
                    "is_consolidated_document_raw": None,
                    "target_number_raw": "02/2020/QH14",
                    "target_title_raw": "Văn bản đích",
                    "artifact_id": "artifact-1",
                    "artifact_locator": "$.data.references[0]",
                },
                {
                    "assertion_id": "relation-2",
                    "source_subject_id": "vbpl:1",
                    "target_subject_id": "vbpl:404",
                    "relation_type_raw": 10,
                    "reference_provisions_raw": None,
                    "is_root_document_raw": False,
                    "is_consolidated_document_raw": None,
                    "target_number_raw": "Không rõ",
                    "target_title_raw": "Không có artifact",
                    "artifact_id": "artifact-1",
                    "artifact_locator": "$.data.references[1]",
                },
            ]
        ),
        encoding="utf-8",
    )
    (extraction_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": {
                    "relation_assertions.jsonl": hashlib.sha256(
                        relation_path.read_bytes()
                    ).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    identity_dir = tmp_path / "identity"
    identity_dir.mkdir()
    aliases_path = identity_dir / "external_aliases.jsonl"
    aliases_path.write_text(
        "".join(
            json.dumps(item) + "\n"
            for item in [
                {
                    "source": "vbpl",
                    "external_id": "1",
                    "entity_id": "document:one",
                    "artifact_id": "artifact-1",
                },
                {"source": "vbpl", "external_id": "2", "entity_id": "document:two"},
            ]
        ),
        encoding="utf-8",
    )
    (identity_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": {
                    "external_aliases.jsonl": hashlib.sha256(aliases_path.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    _bind_lineage(extraction_dir, identity_dir)
    return catalog_path, extraction_dir, identity_dir


def test_build_relation_candidates_resolves_only_known_vbpl_aliases(tmp_path):
    catalog_path, extraction_dir, identity_dir = _fixture(tmp_path)
    output_dir = tmp_path / "relations"

    result = build_relation_candidates(catalog_path, extraction_dir, identity_dir, output_dir)

    relations = _jsonl(output_dir / "document_relation_candidates.jsonl")
    assert result["counts"] == {
        "relation_assertions": 2,
        "resolved_target": 1,
        "unresolved_target": 1,
    }
    assert relations[0]["source_document_id"] == "document:one"
    assert relations[0]["target_document_id"] == "document:two"
    assert relations[0]["endpoint_resolution_status"] == "RESOLVED_EXTERNAL_ALIAS"
    assert relations[0]["verification_status"] == "CANDIDATE"
    assert relations[1]["target_document_id"] is None
    assert relations[1]["endpoint_resolution_status"] == "UNRESOLVED_EXTERNAL_ALIAS"


def test_build_relation_candidates_rejects_changed_assertions(tmp_path):
    catalog_path, extraction_dir, identity_dir = _fixture(tmp_path)
    with (extraction_dir / "relation_assertions.jsonl").open("a", encoding="utf-8") as file:
        file.write("{}\n")

    with pytest.raises(RelationCandidateError, match="relation assertions"):
        build_relation_candidates(
            catalog_path, extraction_dir, identity_dir, tmp_path / "relations"
        )


@pytest.mark.parametrize(
    "failure", ["missing_id", "missing_locator", "wrong_artifact", "duplicate"]
)
def test_rejects_invalid_assertion_records(tmp_path, failure):
    catalog, extraction, identity = _fixture(tmp_path)
    output = tmp_path / "out"
    build_relation_candidates(catalog, extraction, identity, output)
    before = {path.name: path.read_bytes() for path in output.iterdir()}
    path = extraction / "relation_assertions.jsonl"
    rows = _jsonl(path)
    if failure == "duplicate":
        rows.append(rows[0])
    elif failure == "missing_id":
        rows[0].pop("assertion_id")
    elif failure == "missing_locator":
        rows[0].pop("artifact_locator")
    else:
        rows[0]["artifact_id"] = "different-artifact"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    run_path = extraction / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(RelationCandidateError):
        build_relation_candidates(catalog, extraction, identity, output)
    assert {path.name: path.read_bytes() for path in output.iterdir()} == before


def _alias_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    catalog_path, extraction_dir, identity_dir = _fixture(tmp_path)
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()

    # Thêm assertion có target_external_id là legacy 20
    relation_path = extraction_dir / "relation_assertions.jsonl"
    existing_relations = [
        json.loads(line) for line in relation_path.read_text(encoding="utf-8").splitlines()
    ]
    existing_relations.append(
        {
            "assertion_id": "relation-3",
            "source_subject_id": "vbpl:1",
            "target_subject_id": "vbpl:20",
            "relation_type_raw": 3,
            "reference_provisions_raw": "Điều 5",
            "is_root_document_raw": False,
            "is_consolidated_document_raw": None,
            "target_number_raw": "02/2020/TT-X",
            "target_title_raw": "Thông tư X",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.data.references[2]",
        }
    )
    relation_path.write_text(
        "".join(json.dumps(r) + "\n" for r in existing_relations), encoding="utf-8"
    )
    (extraction_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": {
                    "relation_assertions.jsonl": hashlib.sha256(
                        relation_path.read_bytes()
                    ).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )

    # Thêm canonical entity current-20 vào external_aliases
    aliases_path = identity_dir / "external_aliases.jsonl"
    existing_aliases = [
        json.loads(line) for line in aliases_path.read_text(encoding="utf-8").splitlines()
    ]
    existing_aliases.append(
        {
            "source": "vbpl",
            "external_id": "current-20",
            "entity_id": "document:target",
            "external_label": "02/2020/TT-X",
        }
    )
    aliases_path.write_text(
        "".join(json.dumps(a) + "\n" for a in existing_aliases), encoding="utf-8"
    )
    (identity_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": {
                    "external_aliases.jsonl": hashlib.sha256(aliases_path.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )

    queue_path = tmp_path / "endpoint_queue.jsonl"
    queue_path.write_bytes(relation_path.read_bytes())
    valid_queue_sha256 = hashlib.sha256(queue_path.read_bytes()).hexdigest()
    alias_config_path = tmp_path / "endpoint_aliases.json"
    alias_config = {
        "schema_version": 1,
        "snapshot_cutoff": "2026-08-04",
        "catalog_sha256": catalog_sha256,
        "source_endpoint_queue_sha256": valid_queue_sha256,
        "source_endpoint_queue_path": queue_path.name,
        "aliases": [
            {
                "legacy_external_id": "20",
                "canonical_external_id": "current-20",
                "expected_document_number": "02/2020/TT-X",
                "official_source_url": "https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/current-20",
                "resolution_basis": "DIRECT_OFFICIAL_IDENTITY",
                "reviewer": "Trần Phúc Toàn",
                "reviewed_at": "2026-09-07T14:30:00+07:00",
            }
        ],
    }
    alias_config_path.write_text(json.dumps(alias_config), encoding="utf-8")
    _bind_lineage(extraction_dir, identity_dir)
    return catalog_path, extraction_dir, identity_dir, alias_config_path


@pytest.mark.parametrize(
    "failure", ["lineage", "canonical_number", "queue_hash", "missing_provenance"]
)
def test_rejects_unbound_or_wrong_endpoint_evidence(tmp_path, failure):
    catalog, extraction, identity, config_path = _alias_fixture(tmp_path)
    if failure == "lineage":
        path = identity / "run.json"
        data = json.loads(path.read_text())
        data["input_extraction_run_id"] = "other-run"
    else:
        path = config_path
        data = json.loads(path.read_text())
        if failure == "canonical_number":
            data["aliases"][0]["canonical_external_id"] = "2"
        elif failure == "queue_hash":
            data["source_endpoint_queue_sha256"] = "b" * 64
        else:
            del data["aliases"][0]["reviewer"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(RelationCandidateError):
        build_relation_candidates(catalog, extraction, identity, tmp_path / "out", config_path)


def test_build_relation_candidates_resolves_versioned_official_alias(tmp_path):
    catalog_path, extraction_dir, identity_dir, alias_config_path = _alias_fixture(tmp_path)
    output_dir = tmp_path / "relations"

    build_relation_candidates(
        catalog_path,
        extraction_dir,
        identity_dir,
        output_dir,
        endpoint_aliases_path=alias_config_path,
    )

    relations = _jsonl(output_dir / "document_relation_candidates.jsonl")
    row = next(r for r in relations if r["target_external_id"] == "20")
    assert row["target_external_id"] == "20"
    assert row["resolved_target_external_id"] == "current-20"
    assert row["target_document_id"] == "document:target"
    assert row["endpoint_resolution_status"] == "RESOLVED_EXTERNAL_ALIAS"
    assert row["endpoint_resolution_basis"] == "VERSIONED_OFFICIAL_ALIAS"


@pytest.mark.parametrize(
    ("corrupt_field", "corrupt_val", "error_match"),
    [
        ("catalog_sha256", "b" * 64, "catalog_sha256"),
        ("source_endpoint_queue_sha256", "not-a-sha256", "source_endpoint_queue_sha256"),
        (
            "aliases",
            [
                {
                    "legacy_external_id": "20",
                    "canonical_external_id": "current-20",
                    "expected_document_number": "02/2020/TT-X",
                },
                {
                    "legacy_external_id": "20",
                    "canonical_external_id": "current-21",
                    "expected_document_number": "02/2020/TT-X",
                },
            ],
            "duplicate legacy_external_id",
        ),
        (
            "aliases",
            [
                {
                    "legacy_external_id": "20",
                    "canonical_external_id": "nonexistent-99",
                    "expected_document_number": "02/2020/TT-X",
                }
            ],
            "canonical ID không tồn tại",
        ),
        (
            "aliases",
            [
                {
                    "legacy_external_id": "20",
                    "canonical_external_id": "current-20",
                    "expected_document_number": "99/9999/TT-DIFF",
                }
            ],
            "expected_document_number",
        ),
        (
            "aliases",
            [
                {
                    "legacy_external_id": "20",
                    "canonical_external_id": "",
                    "expected_document_number": "02/2020/TT-X",
                }
            ],
            "alias",
        ),
    ],
)
def test_build_relation_candidates_rejects_invalid_aliases_config(
    tmp_path, corrupt_field, corrupt_val, error_match
):
    catalog_path, extraction_dir, identity_dir, alias_config_path = _alias_fixture(tmp_path)
    config = json.loads(alias_config_path.read_text(encoding="utf-8"))
    config[corrupt_field] = corrupt_val
    alias_config_path.write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(RelationCandidateError, match=error_match):
        build_relation_candidates(
            catalog_path,
            extraction_dir,
            identity_dir,
            tmp_path / "relations",
            endpoint_aliases_path=alias_config_path,
        )
