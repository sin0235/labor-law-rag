"""Đối chiếu hai view nhỏ thật, không thay locator thành gold version."""

import json
import shutil

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical, digest
from labor_law_rag.evaluation.source_binding import _lookup, audit_source_binding
from labor_law_rag.evaluation.source_runtime import _retrieval_keys
from labor_law_rag.indexing.metadata import build_metadata_index
from tests.integration.test_metadata_index import _fixture, _write_json


def test_appendix_article_does_not_match_main_article_or_receive_recall_credit():
    rows = [
        {
            "unit_id": "main",
            "source_entity_id": "main-v",
            "unit_type": "PROVISION_VERSION",
            "document": {"number": "47/2015/TT-BLĐTBXH"},
            "structure": {"path": ["ARTICLE:4", "CLAUSE:1"]},
        },
        {
            "unit_id": "form",
            "source_entity_id": "form-v",
            "unit_type": "PROVISION_VERSION",
            "document": {"number": "47/2015/TT-BLĐTBXH"},
            "structure": {"path": ["APPENDIX:5", "ARTICLE:4", "FORM_FIELD:1"]},
        },
    ]
    matches = list(_lookup(rows).values())
    assert len(matches) == 1 and [r["unit_id"] for r in matches[0]] == ["main"]
    projected = _retrieval_keys(
        [
            {
                "stage": "RERANKER",
                "candidates": [
                    {"unit_id": "form", "source_entity_id": "form-v"},
                    {"unit_id": "main", "source_entity_id": "main-v"},
                ],
            }
        ],
        rows,
    )
    assert projected["post_rerank"] == [None, "47/2015/TT-BLĐTBXH::article:4"]


def _binding_fixture(tmp_path):
    units, catalog, c1_metadata, _ = _fixture(tmp_path)
    corpus = units.parent.parent
    b0_units = corpus / "b0_articles/logical_retrieval_units.jsonl"
    b0_units.parent.mkdir()
    shutil.copyfile(units, b0_units)
    shutil.copyfile(units.parent / "run.json", b0_units.parent / "run.json")
    build_metadata_index(units, catalog, c1_metadata, "expand")
    b0_metadata = tmp_path / "artifacts/indexes/expand/b0/metadata"
    build_metadata_index(b0_units, catalog, b0_metadata, "expand")
    files = [
        "catalog/expanded.json",
        "logical_units/logical_retrieval_units.jsonl",
        "logical_units/run.json",
        "b0_articles/logical_retrieval_units.jsonl",
        "b0_articles/run.json",
    ]
    _write_json(
        corpus / "manifest.json",
        {
            "namespace": "expand",
            "snapshot_cutoff": "2026-09-04",
            "files": {name: {"sha256": digest((corpus / name).read_bytes())} for name in files},
        },
    )
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    rows = [
        {
            "query_id": "q",
            "source_article_keys": ["45/2013/NĐ-CP::article:10", "45/2013/NĐ-CP::article:999"],
        }
    ]
    (dataset / "labels.jsonl").write_bytes(b"".join(canonical(row) for row in rows))
    (dataset / "queries.jsonl").write_bytes(
        canonical({"query_id": "q", "question": "Câu hỏi nguồn", "task_mode": "NORMATIVE_QA"})
    )
    _write_json(
        dataset / "manifest.json",
        {
            "namespace": "expand",
            "artifact_kind": "AUTO_SOURCE_EVIDENCE_COHORT",
            "files_sha256": {
                name: digest((dataset / name).read_bytes())
                for name in ("labels.jsonl", "queries.jsonl")
            },
        },
    )
    return dataset, corpus, {"B0": b0_metadata, "C1": c1_metadata}


def test_binding_keeps_missing_references_in_both_denominators(tmp_path):
    dataset, corpus, views = _binding_fixture(tmp_path)
    result = audit_source_binding(
        dataset, corpus / "manifest.json", views, tmp_path / "binding.json"
    )
    for system in ("B0", "C1"):
        assert result["inventory_coverage"][system] == {
            "present_pairs": 1,
            "total_pairs": 2,
            "present_unique_keys": 1,
            "total_unique_keys": 2,
        }
    assert result["not_a_retrieval_score"] is True
    assert result["normative_gold_certified"] is False
    references = result["per_query"][0]["references"]
    assert references[0]["version_equivalence"] == "NOT_ESTABLISHED"
    assert references[1]["candidate_units"] == {"B0": [], "C1": []}
    with pytest.raises(FileExistsError):
        audit_source_binding(dataset, corpus / "manifest.json", views, tmp_path / "binding.json")


def test_binding_rejects_index_from_another_corpus_even_with_valid_lookup(tmp_path):
    dataset, corpus, views = _binding_fixture(tmp_path)
    path = views["B0"] / "index_manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["inputs"]["logical_retrieval_units.jsonl"]["sha256"] = "0" * 64
    _write_json(path, manifest)
    with pytest.raises(ValueError, match="corpus chung"):
        audit_source_binding(dataset, corpus / "manifest.json", views, tmp_path / "binding.json")
    assert not (tmp_path / "binding.json").exists()


@pytest.mark.parametrize("filename", ["labels.jsonl", "queries.jsonl"])
def test_binding_rejects_modified_source_payload(tmp_path, filename):
    dataset, corpus, views = _binding_fixture(tmp_path)
    (dataset / filename).write_bytes(b"{}\n")
    with pytest.raises(ValueError, match="checksum"):
        audit_source_binding(dataset, corpus / "manifest.json", views, tmp_path / "binding.json")
