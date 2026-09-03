import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.parsing.structure import StructureParsingError, _parse_html, parse_structure
from tests.integration.catalog_fixture import catalog_v2


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    catalog_path = tmp_path / "catalog.json"
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": "2026-08-04",
        "catalog_lineage": {
            "scope_config_sha256": "a" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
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
                "source_id": "1",
                "document_key": "01/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": "https://vbpl.example.test/1",
            },
            {
                "artifact_key": "vbpl-2",
                "source": "vbpl",
                "source_id": "2",
                "document_key": "02/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": "https://vbpl.example.test/2",
            },
        ],
    }
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    content = """
        <p class="prov-chapter">Chương I</p>
        <p class="prov-chapter">QUY ĐỊNH CHUNG</p>
        <p class="prov-article">Điều 1. Phạm vi điều chỉnh</p>
        <p class="prov-content">Nội dung điều.</p>
        <p class="prov-clause">1. Nội dung khoản.</p>
        <p class="prov-point">a) Nội dung điểm.</p>
    """
    raw_path = tmp_path / "raw.json"
    raw_path.write_text(
        json.dumps({"data": {"documentContent": {"content": content}}}), encoding="utf-8"
    )
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 3,
        "snapshot_cutoff": "2026-08-04",
        "timezone": "Asia/Ho_Chi_Minh",
        "status": "SUCCEEDED",
        "active_catalog_sha256": catalog_sha256,
        "catalog_sha256": catalog_sha256,
        "processing_runs": [
            {
                "processing_run_id": "verified-run",
                "catalog_sha256": catalog_sha256,
                "status": "SUCCEEDED",
                "requested": 2,
                "succeeded": 2,
                "failed": 0,
                "skipped": 0,
            }
        ],
        "artifacts": [
            {
                "artifact_id": "artifact-1",
                "artifact_key": "vbpl-1",
                "source_url": "https://vbpl.example.test/1",
                "quality_status": "PASSED",
                "storage_path": raw_path.as_posix(),
            },
            {
                "artifact_id": "artifact-2",
                "artifact_key": "vbpl-2",
                "source_url": "https://vbpl.example.test/2",
                "quality_status": "PASSED",
                "storage_path": raw_path.as_posix(),
            },
        ],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    documents = [
        {
            "document_id": "document:one",
            "document_candidate_id": "vbpl:1",
            "artifact_id": "artifact-1",
            "identity_status": "UNIQUE_NUMBER",
            "has_embedded_fulltext": True,
            "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
            "content_locator": "$.data.documentContent.content",
        },
        {
            "document_id": "document:two",
            "document_candidate_id": "vbpl:2",
            "artifact_id": "artifact-2",
            "identity_status": "UNIQUE_NUMBER",
            "has_embedded_fulltext": False,
            "content_sha256": None,
            "content_locator": None,
        },
    ]
    identity_dir = tmp_path / "identity"
    identity_dir.mkdir()
    document_path = identity_dir / "documents.jsonl"
    document_path.write_text(
        "".join(json.dumps(document) + "\n" for document in documents), encoding="utf-8"
    )
    (identity_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": {
                    "documents.jsonl": hashlib.sha256(document_path.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    return catalog_path, manifest_path, identity_dir


def test_parse_structure_keeps_parentage_content_and_missing_fulltext_status(tmp_path):
    catalog_path, manifest_path, identity_dir = _fixture(tmp_path)
    output_dir = tmp_path / "structure"

    result = parse_structure(catalog_path, manifest_path, identity_dir, output_dir)

    nodes = _jsonl(output_dir / "structure_candidates.jsonl")
    statuses = _jsonl(output_dir / "document_parse_status.jsonl")
    assert result["counts"] == {
        "documents": 2,
        "documents_with_embedded_fulltext": 1,
        "documents_parsed": 1,
        "documents_without_structure": 0,
        "documents_without_embedded_fulltext": 1,
        "structure_candidates": 4,
    }
    assert [node["node_type"] for node in nodes] == ["CHAPTER", "ARTICLE", "CLAUSE", "POINT"]
    assert nodes[1]["parent_node_candidate_id"] == nodes[0]["node_candidate_id"]
    assert nodes[2]["parent_node_candidate_id"] == nodes[1]["node_candidate_id"]
    assert nodes[3]["parent_node_candidate_id"] == nodes[2]["node_candidate_id"]
    assert nodes[1]["direct_content"] == "Nội dung điều."
    assert nodes[2]["direct_content"] == "Nội dung khoản."
    assert nodes[3]["direct_content"] == "Nội dung điểm."
    assert statuses[0]["parse_status"] == "PARSED_CLASSIFIED"
    assert statuses[1]["parse_status"] == "NO_EMBEDDED_FULLTEXT"


def test_parse_structure_rejects_changed_embedded_fulltext(tmp_path):
    catalog_path, manifest_path, identity_dir = _fixture(tmp_path)
    raw_path = tmp_path / "raw.json"
    raw_path.write_text(
        json.dumps({"data": {"documentContent": {"content": "changed"}}}), encoding="utf-8"
    )

    with pytest.raises(StructureParsingError, match="hash differs"):
        parse_structure(catalog_path, manifest_path, identity_dir, tmp_path / "structure")


def test_parse_html_discards_tail_after_mojibake_markup_boundary():
    content = """
        <p><strong>Điều 4. Hiệu lực thi hành</strong></p>
        <p>1. Thông tư này có hiệu lực thi hành kể từ ngày 15 tháng 9 năm 2013.</p>
        <p>"pt;�A-a�v � l'>b) Nội dung của văn bản khác.</p>
        <p><strong>Điều 13. Hiệu lực thi hành</strong></p>
        <p>Thông tư này có hiệu lực thi hành kể từ ngày 10 tháng 8 năm 2013.</p>
    """

    nodes, detail = _parse_html(
        {
            "document_id": "document:test",
            "document_candidate_id": "vbpl:test",
            "artifact_id": "artifact:test",
            "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
            "content_locator": "$.data.documentContent.content",
        },
        content,
    )

    assert [node["structure_path"] for node in nodes] == [
        ["ARTICLE:4"],
        ["ARTICLE:4", "CLAUSE:1"],
    ]
    assert nodes[1]["direct_content"].endswith("ngày 15 tháng 9 năm 2013.")
    assert detail["corrupt_tail_start_element"] == 2
    assert detail["discarded_corrupt_tail_elements"] == 3
