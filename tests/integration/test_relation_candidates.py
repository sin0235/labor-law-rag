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
                {"source": "vbpl", "external_id": "1", "entity_id": "document:one"},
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
