"""Kiểm tra nối history gold với version nguồn trong fixture nhỏ."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical, digest
from labor_law_rag.evaluation.source_history import build_history_gold
from labor_law_rag.evaluation.source_history_binding import (
    _align_rows,
    build_history_alignment,
    covered_history_clause,
)


def _source():
    return {
        "artifact_id": "artifact-1",
        "sha256": "a" * 64,
        "source_content_sha256": "b" * 64,
        "locator": "$.content[0]",
        "path": "data/raw/expand/source.json",
        "source_url": "https://example.test/source",
    }


def _c1_unit(version="version-1", text="1. Người sử dụng lao động trả đủ tiền."):
    source = _source()
    provenance = {
        "artifact_id": source["artifact_id"],
        "artifact_sha256": source["sha256"],
        "source_content_hash": source["source_content_sha256"],
        "source_locator": source["locator"],
        "storage_path": source["path"],
        "official_source_url": source["source_url"],
    }
    return {
        "unit_id": f"unit-{version}",
        "source_entity_id": version,
        "unit_type": "PROVISION_VERSION",
        "text_raw": text,
        "content_hash": f"hash-{version}",
        "provenance": provenance,
        "source_content_verification": {
            "status": "SOURCE_CONTENT_VERIFIED",
            "artifact_id": source["artifact_id"],
            "artifact_sha256": source["sha256"],
            "source_content_sha256": source["source_content_sha256"],
            "source_locator": source["locator"],
        },
    }


def _b0_unit(version="version-1", text="1. Người sử dụng lao động trả đủ tiền."):
    source = _source()
    return {
        "unit_id": f"unit-{version}",
        "source_entity_id": version,
        "unit_type": "PROVISION_VERSION",
        "text_raw": text,
        "content_hash": f"hash-{version}",
        "provenance": {
            "artifact_bindings": [
                {
                    "artifact_id": source["artifact_id"],
                    "sha256": source["sha256"],
                    "storage_path": source["path"],
                    "source_url": source["source_url"],
                    "version_bindings": [
                        {
                            "version_id": version,
                            "artifact_locator": "$.content[0]",
                            "source_content_sha256": source["source_content_sha256"],
                            "source_element_indexes": [0],
                        }
                    ],
                }
            ],
        },
    }


def _alignment(rows, system="C1", text="1- Người sử dụng lao động trả đủ tiền."):
    return _align_rows(
        {"c": {"text": text}},
        {"B0": rows, "C1": rows},
        {"c": text},
        {"c": _source()},
    )[system]["c"]


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(value))


def _build_fixture(root):
    from tests.integration.test_source_history import _fixture

    pack_path = root / "pack.json"
    pack = _fixture(root)
    for source in pack["sources"].values():
        path = root / source["path"]
        payload = json.loads(path.read_bytes())
        payload["data"]["id"] = "10427"
        path.write_bytes(canonical(payload))
        source.update(sha256=digest(path.read_bytes()), revision=digest(path.read_bytes()))
    pack_path.write_bytes(canonical(pack))
    gold_dir = root / "artifacts/runs/expand/gold"
    build_history_gold(pack_path, root, gold_dir)
    clauses = json.loads((gold_dir / "clauses.json").read_bytes())

    cutoff = "2026-09-04"
    corpus_dir = root / "data/processed/expand/corpus-fixture"
    corpus_manifest = {"namespace": "expand", "snapshot_cutoff": cutoff}
    corpus_bytes = canonical(corpus_manifest)
    _write_json(corpus_dir / "manifest.json", corpus_manifest)

    index_inputs = {}
    for system, unit_builder in (("B0", _b0_unit), ("C1", _c1_unit)):
        units = []
        for key, clause in clauses.items():
            source = clause["source"]
            html = json.loads((root / source["path"]).read_bytes())["data"]["documentContent"][
                "content"
            ]
            unit = unit_builder("version-" + key, clause["text"])
            artifact_id = "artifact-" + source["sha256"][:12]
            if system == "B0":
                artifact = unit["provenance"]["artifact_bindings"][0]
                artifact.update(
                    artifact_id=artifact_id,
                    sha256=source["sha256"],
                    storage_path=source["path"],
                    source_url=source["source_url"],
                )
                artifact["version_bindings"][0]["source_content_sha256"] = digest(html.encode())
            else:
                unit["provenance"].update(
                    artifact_id=artifact_id,
                    artifact_sha256=source["sha256"],
                    source_content_hash=digest(html.encode()),
                    storage_path=source["path"],
                    official_source_url=source["source_url"],
                )
                unit["source_content_verification"].update(
                    artifact_id=artifact_id,
                    artifact_sha256=source["sha256"],
                    source_content_sha256=digest(html.encode()),
                )
            units.append(unit)
        units_path = root / f"data/processed/expand/{system}/logical_retrieval_units.jsonl"
        units_path.parent.mkdir(parents=True, exist_ok=True)
        units_bytes = b"".join(canonical(unit) for unit in units)
        units_path.write_bytes(units_bytes)
        # Metadata sắp xếp khác units và row_id không có trong unit.
        metadata_rows = [
            {
                "row_id": index,
                "unit_id": unit["unit_id"],
                "content_hash": unit["content_hash"],
                "source_entity_id": unit["source_entity_id"],
                "provenance": unit["provenance"],
            }
            for index, unit in enumerate(reversed(units))
        ]
        metadata_dir = root / f"artifacts/indexes/expand/{system}/metadata"
        metadata_bytes = b"".join(canonical(row) for row in metadata_rows)
        (metadata_dir / "metadata.jsonl").parent.mkdir(parents=True, exist_ok=True)
        (metadata_dir / "metadata.jsonl").write_bytes(metadata_bytes)
        index_manifest = {
            "namespace": "expand",
            "snapshot_cutoff": cutoff,
            "inputs": {
                "logical_retrieval_units.jsonl": {
                    "path": str(units_path),
                    "sha256": digest(units_bytes),
                }
            },
            "output_sha256": {"metadata.jsonl": digest(metadata_bytes)},
        }
        index_bytes = canonical(index_manifest)
        (metadata_dir / "index_manifest.json").write_bytes(index_bytes)
        index_inputs[system] = {
            "metadata_dir": str(metadata_dir.relative_to(root)),
            "index_manifest_sha256": digest(index_bytes),
            "metadata_sha256": digest(metadata_bytes),
        }

    binding_path = root / "artifacts/runs/expand/source_locator_binding.json"
    _write_json(
        binding_path,
        {
            "namespace": "expand",
            "status": "LOCATOR_BINDING_AUDITED",
            "code_sha256": digest(
                (
                    Path(__file__).parents[2] / "src/labor_law_rag/evaluation/source_binding.py"
                ).read_bytes()
            ),
            "corpus_manifest_sha256": digest(corpus_bytes),
            "snapshot_cutoff": cutoff,
            "corpus_manifest_path": str(corpus_dir / "manifest.json"),
            "source_manifest_sha256": digest((gold_dir / "cohort/manifest.json").read_bytes()),
            "index_inputs": index_inputs,
        },
    )
    return gold_dir, binding_path, units_path


def test_projection_ambiguity_b0_witness_and_duplicate_windows():
    assert _alignment([_c1_unit()])["projected_text"] == "1. Người sử dụng lao động trả đủ tiền."
    assert (
        _alignment([_c1_unit(text="1. Người sử dụng lao động trả tiền.")])["status"] == "UNRESOLVED"
    )
    bad_hash = _c1_unit()
    bad_hash["source_content_verification"]["source_content_sha256"] = "c" * 64
    assert _alignment([bad_hash])["status"] == "UNRESOLVED"
    assert _alignment([_c1_unit("parent"), _c1_unit("child")])["status"] == "AMBIGUOUS"
    assert _alignment([_c1_unit(), _c1_unit()])["candidate_version_ids"] == ["version-1"]
    assert _alignment([_b0_unit()], system="B0")["status"] == "SINGLE"
    missing_locator = _c1_unit()
    missing_locator["provenance"]["source_locator"] = None
    missing_locator["source_content_verification"]["source_locator"] = None
    assert _alignment([missing_locator])["status"] == "UNRESOLVED"
    assert (
        _alignment(
            [
                {
                    "unit_id": "unit-version-1",
                    "unit_type": "PROVISION_VERSION",
                    "source_entity_id": "version-1",
                    "text_raw": "1. Người sử dụng lao động trả đủ tiền.",
                    "content_hash": "hash-version-1",
                    "provenance": {},
                }
            ],
            system="B0",
        )["status"]
        == "UNRESOLVED"
    )


def test_b0_witness_keeps_the_artifact_that_matched_the_pinned_source():
    unit = _b0_unit()
    other = deepcopy(unit["provenance"]["artifact_bindings"][0])
    other.update(artifact_id="unrelated-artifact", sha256="f" * 64)
    unit["provenance"]["artifact_bindings"].insert(0, other)
    result = _alignment([unit], system="B0")
    assert result["status"] == "SINGLE"
    assert result["unit_provenance_witness"]["artifact_id"] == "artifact-1"


def test_no_number_uses_context_metadata_and_requires_exact_version():
    clause = {
        "text": "Văn bản không số giữ nguyên nội dung.",
        "document_number": "KHÔNG SỐ",
        "article_key": None,
    }
    alignment = {
        "status": "SINGLE",
        "candidate_version_ids": ["v1"],
        "projected_text": clause["text"],
    }
    correct = {"version_id": "v1", "text": clause["text"], "citation": {"document_number": None}}
    wrong_text = {**correct, "text": "Nội dung đã thay đổi."}
    wrong_version = {**correct, "version_id": "v2"}
    no_version = {"text": clause["text"], "citation": {"document_number": None}}
    assert covered_history_clause(clause, [correct], alignment)
    assert not covered_history_clause(clause, [wrong_text], alignment)
    assert not covered_history_clause(clause, [wrong_version], alignment)
    assert not covered_history_clause(clause, [no_version], alignment)


def test_bound_source_preserves_multi_chunk_coverage_in_one_version():
    words = [f"mục{i:02}" for i in range(24)]
    clause = {"text": " ".join(words), "article_key": "LAW::article:1", "document_number": "LAW"}
    alignment = {
        "status": "SINGLE",
        "candidate_version_ids": ["v1"],
        "projected_text": clause["text"],
    }
    contexts = [
        {
            "version_id": "v1",
            "article_key": clause["article_key"],
            "citation": {"document_number": "LAW"},
            "text": " ".join(chunk),
        }
        for chunk in (words[:12], words[12:])
    ]
    assert covered_history_clause(clause, contexts, alignment)
    contexts[1]["version_id"] = "other"
    assert not covered_history_clause(clause, contexts, alignment)


def test_build_validates_pinned_inputs_and_fails_when_units_change(tmp_path):
    gold_dir, binding_path, units_path = _build_fixture(tmp_path)
    result = build_history_alignment(gold_dir, binding_path, tmp_path)
    assert result["namespace"] == "expand"
    assert result["schema_version"] == 1
    assert result["artifact_kind"] == "HISTORY_SOURCE_VERSION_ALIGNMENT"
    assert result["responsible_person"] == "Trần Phúc Toàn"
    assert result["scope"] == "SOURCE_FRAGMENT_VERSION_CANDIDATES_NOT_ELIGIBILITY"
    assert result["clause_bindings"]["B0"]["old0"]["status"] == "SINGLE"
    assert result["clause_bindings"]["C1"]["old0"]["status"] == "SINGLE"
    units_path.write_bytes(units_path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="logical units sai checksum"):
        build_history_alignment(gold_dir, binding_path, tmp_path)


def test_build_rejects_metadata_provenance_mismatch(tmp_path):
    gold_dir, binding_path, _units_path = _build_fixture(tmp_path)
    binding = json.loads(binding_path.read_bytes())
    pinned = binding["index_inputs"]["B0"]
    metadata_dir = tmp_path / pinned["metadata_dir"]
    metadata_path = metadata_dir / "metadata.jsonl"
    rows = [json.loads(line) for line in metadata_path.read_bytes().splitlines()]
    rows[0]["provenance"] = {"artifact_id": "different-artifact"}
    metadata_raw = b"".join(canonical(row) for row in rows)
    metadata_path.write_bytes(metadata_raw)
    index_path = metadata_dir / "index_manifest.json"
    index_manifest = json.loads(index_path.read_bytes())
    index_manifest["output_sha256"]["metadata.jsonl"] = digest(metadata_raw)
    index_raw = canonical(index_manifest)
    index_path.write_bytes(index_raw)
    pinned["metadata_sha256"] = digest(metadata_raw)
    pinned["index_manifest_sha256"] = digest(index_raw)
    binding_path.write_bytes(canonical(binding))
    with pytest.raises(ValueError, match="metadata/unit lineage"):
        build_history_alignment(gold_dir, binding_path, tmp_path)
