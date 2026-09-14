import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.parsing.identity import IdentityResolutionError, resolve_identity
from tests.integration.catalog_fixture import catalog_v2


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _fixture(tmp_path: Path) -> tuple[Path, Path]:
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
            },
            "congbao": {
                "source_url": "https://congbao.example.test/",
                "access": "public_ungated",
                "license": "not_declared",
                "revision": None,
                "limitations": ["Test source."],
                "allowed_hosts": ["congbao.example.test"],
            },
        },
        "artifacts": [
            {"artifact_key": "vbpl-1", "source": "vbpl", "url": "https://vbpl.example.test/1"},
            {
                "artifact_key": "static-unique",
                "source": "congbao",
                "url": "https://congbao.example.test/45",
                "document_key": "45/2019/QH14",
                "role": "publication_detail",
            },
            {
                "artifact_key": "static-ambiguous",
                "source": "congbao",
                "url": "https://congbao.example.test/02",
                "document_key": "02/2020/TT-BNV",
                "role": "publication_detail",
            },
            {
                "artifact_key": "static-missing",
                "source": "congbao",
                "url": "https://congbao.example.test/missing",
                "document_key": "99/2026/TT-BNV",
                "role": "publication_detail",
            },
        ],
    }
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    documents = [
        {
            "document_candidate_id": "vbpl:1",
            "external_id": "1",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.data",
            "number_raw": "45/2019/QH14",
            "number_normalized": "45/2019/QH14",
            "issue_date": "2019-11-20",
            "type_raw": "Bộ luật",
            "issuer_name_raw": "Quốc hội",
            "title": "Bộ luật Lao động",
        },
        {
            "document_candidate_id": "vbpl:2",
            "external_id": "2",
            "artifact_id": "artifact-2",
            "artifact_locator": "$.data",
            "number_raw": "01/2020/TT-BNV",
            "number_normalized": "01/2020/TT-BNV",
            "issue_date": "2020-01-01",
            "type_raw": "Thông tư",
            "issuer_name_raw": "Bộ Nội vụ",
            "title": "Văn bản trùng hoàn toàn",
        },
        {
            "document_candidate_id": "vbpl:3",
            "external_id": "3",
            "artifact_id": "artifact-3",
            "artifact_locator": "$.data",
            "number_raw": "01/2020/TT-BNV",
            "number_normalized": "01/2020/TT-BNV",
            "issue_date": "2020-01-01",
            "type_raw": "Thông tư",
            "issuer_name_raw": "Bộ Nội vụ",
            "title": "Văn bản trùng hoàn toàn",
        },
        {
            "document_candidate_id": "vbpl:4",
            "external_id": "4",
            "artifact_id": "artifact-4",
            "artifact_locator": "$.data",
            "number_raw": "02/2020/TT-BNV",
            "number_normalized": "02/2020/TT-BNV",
            "issue_date": "2020-01-02",
            "type_raw": "Thông tư",
            "issuer_name_raw": "Bộ Nội vụ",
            "title": "Phiên bản một",
        },
        {
            "document_candidate_id": "vbpl:5",
            "external_id": "5",
            "artifact_id": "artifact-5",
            "artifact_locator": "$.data",
            "number_raw": "02/2020/TT-BNV",
            "number_normalized": "02/2020/TT-BNV",
            "issue_date": "2020-02-02",
            "type_raw": "Thông tư",
            "issuer_name_raw": "Bộ Nội vụ",
            "title": "Phiên bản hai",
        },
        {
            "document_candidate_id": "vbpl:6",
            "external_id": "6",
            "artifact_id": "artifact-6",
            "artifact_locator": "$.data",
            "number_raw": "03/2020/TT-BNV",
            "number_normalized": "03/2020/TT-BNV",
            "issue_date": "2020-03-03",
            "type_raw": "Thông tư",
            "issuer_name_raw": None,
            "title": "Thiếu cơ quan một",
        },
        {
            "document_candidate_id": "vbpl:7",
            "external_id": "7",
            "artifact_id": "artifact-7",
            "artifact_locator": "$.data",
            "number_raw": "03/2020/TT-BNV",
            "number_normalized": "03/2020/TT-BNV",
            "issue_date": "2020-03-04",
            "type_raw": "Thông tư",
            "issuer_name_raw": None,
            "title": "Thiếu cơ quan hai",
        },
    ]
    extraction_dir = tmp_path / "vbpl"
    extraction_dir.mkdir()
    document_path = extraction_dir / "documents.jsonl"
    document_path.write_text(
        "".join(json.dumps(item) + "\n" for item in documents), encoding="utf-8"
    )
    extraction_run = {
        "status": "SUCCEEDED",
        "catalog_sha256": hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
        "extraction_run_id": "extract-1",
        "output_sha256": {
            "documents.jsonl": hashlib.sha256(document_path.read_bytes()).hexdigest()
        },
    }
    (extraction_dir / "run.json").write_text(json.dumps(extraction_run), encoding="utf-8")
    return catalog_path, extraction_dir


def test_resolve_identity_keeps_collisions_separate_and_marks_static_matches_as_candidates(
    tmp_path,
):
    catalog_path, extraction_dir = _fixture(tmp_path)
    output_dir = tmp_path / "identity"

    result = resolve_identity(catalog_path, extraction_dir, output_dir)

    documents = {
        item["document_candidate_id"]: item for item in _jsonl(output_dir / "documents.jsonl")
    }
    aliases = _jsonl(output_dir / "external_aliases.jsonl")
    conflicts = _jsonl(output_dir / "identity_conflicts.jsonl")
    static = {
        item["artifact_key"]: item for item in _jsonl(output_dir / "static_alias_candidates.jsonl")
    }
    assert result["counts"] == {
        "documents": 7,
        "external_aliases": 7,
        "identity_conflicts": 1,
        "static_alias_candidates": 3,
    }
    assert result["scope_config_sha256"] == "a" * 64
    assert documents["vbpl:2"]["document_id"] == documents["vbpl:3"]["document_id"]
    assert documents["vbpl:2"]["identity_status"] == "EXACT_DUPLICATE"
    assert documents["vbpl:4"]["document_id"] != documents["vbpl:5"]["document_id"]
    assert documents["vbpl:4"]["identity_status"] == "UNIQUE_COMPOSITE_KEY"
    assert documents["vbpl:5"]["identity_status"] == "UNIQUE_COMPOSITE_KEY"
    assert documents["vbpl:4"]["canonical_key"] != documents["vbpl:5"]["canonical_key"]
    assert documents["vbpl:6"]["identity_status"] == "CONFLICT_UNRESOLVED"
    assert conflicts[0]["reason"] == "INCOMPLETE_LEGAL_KEY"
    assert len(aliases) == 7
    assert static["static-unique"]["match_status"] == "CANDIDATE_UNIQUE_NUMBER"
    assert static["static-ambiguous"]["match_status"] == "AMBIGUOUS_NUMBER"
    assert static["static-missing"]["match_status"] == "NO_VBPL_NUMBER_MATCH"


def test_resolve_identity_rejects_changed_extraction_documents(tmp_path):
    catalog_path, extraction_dir = _fixture(tmp_path)
    with (extraction_dir / "documents.jsonl").open("a", encoding="utf-8") as file:
        file.write("{}\n")

    with pytest.raises(IdentityResolutionError, match="verified catalog-matching"):
        resolve_identity(catalog_path, extraction_dir, tmp_path / "identity")


def test_resolve_identity_reconciles_spacing_typo_duplicates_and_marks_canonical(tmp_path):
    """Kiểm tra hai bản ghi cùng văn bản nhưng một bản ghi có lỗi gõ thừa khoảng trắng quanh dấu gạch chéo."""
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
                "artifact_key": "vbpl-142644",
                "source": "vbpl",
                "url": "https://vbpl.example.test/142644",
            },
            {
                "artifact_key": "vbpl-180536",
                "source": "vbpl",
                "url": "https://vbpl.example.test/180536",
            },
        ],
    }
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    documents = [
        {
            "document_candidate_id": "vbpl:142644",
            "external_id": "142644",
            "artifact_id": "artifact-142644",
            "artifact_locator": "$.data",
            "number_raw": "41 /2019/TT-BLĐTBXH",
            "number_normalized": "41 /2019/TT-BLĐTBXH",
            "issue_date": "2019-12-30",
            "type_raw": "Thông tư",
            "issuer_name_raw": "Bộ Lao động - Thương binh và Xã hội",
            "title": "Thông tư số 41 /2019/TT-BLĐTBXH Sửa đổi Thông tư 38/2015",
        },
        {
            "document_candidate_id": "vbpl:180536",
            "external_id": "180536",
            "artifact_id": "artifact-180536",
            "artifact_locator": "$.data",
            "number_raw": "41/2019/TT-BLĐTBXH",
            "number_normalized": "41/2019/TT-BLĐTBXH",
            "issue_date": "2019-12-30",
            "type_raw": "Thông tư",
            "issuer_name_raw": "Bộ Lao động - Thương binh và Xã hội",
            "title": "Thông tư số 41/2019/TT-BLĐTBXH Sửa đổi Thông tư 38/2015",
        },
    ]
    extraction_dir = tmp_path / "vbpl"
    extraction_dir.mkdir()
    doc_path = extraction_dir / "documents.jsonl"
    doc_path.write_text("".join(json.dumps(item) + "\n" for item in documents), encoding="utf-8")
    (extraction_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
                "extraction_run_id": "extract-dup",
                "output_sha256": {
                    "documents.jsonl": hashlib.sha256(doc_path.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    output_dir = tmp_path / "identity"
    resolve_identity(catalog_path, extraction_dir, output_dir)

    rows = {item["document_candidate_id"]: item for item in _jsonl(output_dir / "documents.jsonl")}
    # Cả hai bản ghi đều trỏ về cùng document_id
    assert rows["vbpl:142644"]["document_id"] == rows["vbpl:180536"]["document_id"]
    assert rows["vbpl:142644"]["identity_status"] == "EXACT_DUPLICATE"
    assert rows["vbpl:180536"]["identity_status"] == "EXACT_DUPLICATE"
    # Bản ghi chuẩn 180536 được gắn cờ canonical, bản ghi lỗi 142644 không phải canonical
    assert rows["vbpl:180536"]["is_canonical"] is True
    assert rows["vbpl:142644"]["is_canonical"] is False
