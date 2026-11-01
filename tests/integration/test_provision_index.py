import hashlib
import json
from collections import Counter

import numpy as np
import pytest

from labor_law_rag.indexing import dense as dense_index
from labor_law_rag.indexing.provision import (
    ProvisionIndexError,
    _load_prepared_bundle,
    complete_provision_indexes,
    prepare_provision_indexes,
)
from labor_law_rag.retrieval import dense as dense_retrieval
from labor_law_rag.retrieval.bm25 import BM25Retriever
from labor_law_rag.retrieval.dense import DenseRetriever
from labor_law_rag.retrieval.exact_reference import retrieve_exact_reference_seeds
from tests.integration.test_metadata_index import _fixture, _unit, _write_json, _write_units

_MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def test_refresh_sparse_reuses_dense_bytes_and_preserves_previous_bundle(tmp_path, monkeypatch):
    from labor_law_rag.indexing.provision import refresh_sparse_channel

    units_path, catalog_path, previous = _provision_fixture(tmp_path)
    monkeypatch.setattr(
        dense_index, "_load_model", lambda revision, _model_name: _FakeSentenceTransformer()
    )
    monkeypatch.setattr(
        dense_retrieval, "_load_model", lambda revision, _model_name: _FakeSentenceTransformer()
    )
    prepare_provision_indexes(units_path, catalog_path, previous)
    complete_provision_indexes(units_path, catalog_path, previous)
    before = {
        path.relative_to(previous).as_posix(): path.read_bytes()
        for path in previous.rglob("*")
        if path.is_file()
    }

    def forbid_embedding(*args, **kwargs):
        raise AssertionError("Refresh sparse không được chạy embedding")

    monkeypatch.setattr(dense_index, "_load_model", forbid_embedding)
    monkeypatch.setattr(dense_retrieval, "_load_model", forbid_embedding)
    destination = previous.parent / "refreshed"
    refreshed = refresh_sparse_channel(previous, destination)

    assert refreshed["status"] == "SUCCEEDED"
    assert (
        refreshed["sparse_refresh"]["previous_bundle_sha256"]
        == hashlib.sha256(before["provision_manifest.json"]).hexdigest()
    )
    assert {
        path.relative_to(previous).as_posix(): path.read_bytes()
        for path in previous.rglob("*")
        if path.is_file()
    } == before
    assert (destination / "dense" / "embeddings.npy").read_bytes() == before["dense/embeddings.npy"]
    sparse = json.loads((destination / "sparse" / "sparse_manifest.json").read_text())
    assert sparse["tokenizer"]["implementation_revision"] == 2
    assert sparse["inputs"]["metadata_index_manifest.json"]["path"] == str(
        destination.resolve() / "metadata" / "index_manifest.json"
    )
    assert (
        _load_prepared_bundle(units_path, catalog_path, destination, _MODEL_REVISION)[0]["status"]
        == "SUCCEEDED"
    )
    with pytest.raises(ProvisionIndexError):
        refresh_sparse_channel(previous, destination)


def test_refresh_sparse_rejects_changed_dense_before_writing_destination(tmp_path, monkeypatch):
    from labor_law_rag.indexing.provision import refresh_sparse_channel

    units_path, catalog_path, previous = _provision_fixture(tmp_path)
    monkeypatch.setattr(
        dense_index, "_load_model", lambda revision, _model_name: _FakeSentenceTransformer()
    )
    monkeypatch.setattr(
        dense_retrieval, "_load_model", lambda revision, _model_name: _FakeSentenceTransformer()
    )
    prepare_provision_indexes(units_path, catalog_path, previous)
    complete_provision_indexes(units_path, catalog_path, previous)
    (previous / "dense" / "embeddings.npy").write_bytes(b"corrupted")
    destination = previous.parent / "refreshed"

    with pytest.raises(ProvisionIndexError):
        refresh_sparse_channel(previous, destination)
    assert not destination.exists()


class _WhitespaceTokenizer:
    def encode(self, text, add_special_tokens=False):
        tokens = text.split()
        return ["<s>", *tokens, "</s>"] if add_special_tokens else tokens

    def decode(self, tokens, **kwargs):
        return " ".join(tokens)

    def num_special_tokens_to_add(self, pair=False):
        return 2

    def __call__(self, text, add_special_tokens=True, **kwargs):
        return {"input_ids": self.encode(text, add_special_tokens=add_special_tokens)}


class _FakeSentenceTransformer:
    max_seq_length = 600

    def __init__(self):
        self.tokenizer = _WhitespaceTokenizer()

    def encode(self, texts, **kwargs):
        vectors = np.zeros((len(texts), 1024), dtype=np.float32)
        for index, text in enumerate(texts):
            vectors[index, 1 if "cobalt" in text.lower() else 0] = 1.0
        return vectors


def _logical_unit(
    unit_id,
    unit_type,
    source_entity_type,
    source_entity_id,
    header,
    body,
    *,
    eligible=True,
    verification_status="VERIFIED",
):
    row = _unit(unit_id, header, unit_type=unit_type)
    row.update(
        source_entity_type=source_entity_type,
        source_entity_id=source_entity_id,
        text_raw=body,
        retrieval_text=f"{header}\n[TEXT] {body}",
        normative_retrieval_eligible=eligible,
        verification_status=verification_status,
    )
    row["content_hash"] = hashlib.sha256(row["retrieval_text"].encode("utf-8")).hexdigest()
    return row


def _provision_fixture(tmp_path):
    units_path, catalog_path, _, _ = _fixture(tmp_path)
    document = "[DOCUMENT] 45/2013/NĐ-CP — Nghị định mẫu"
    rows = [
        _logical_unit(
            "provision-z",
            "PROVISION_VERSION",
            "PROVISION_VERSION",
            "provision-version-z",
            f"{document}\n[STRUCTURE] ARTICLE:10 > CLAUSE:1\n[UNIT_TYPE] PROVISION_VERSION",
            "cobalt " * 650,
            eligible=False,
            verification_status="UNKNOWN",
        ),
        _logical_unit(
            "provision-a",
            "PROVISION_VERSION",
            "PROVISION_VERSION",
            "provision-version-a",
            f"{document}\n[STRUCTURE] ARTICLE:10 > CLAUSE:2\n[UNIT_TYPE] PROVISION_VERSION",
            "silver quartz rule",
        ),
        _logical_unit(
            "action-a",
            "LEGISLATIVE_ACTION",
            "LEGISLATIVE_ACTION",
            "legislative-action-a",
            f"{document}\n[STRUCTURE] ARTICLE:10 > CLAUSE:3\n[UNIT_TYPE] LEGISLATIVE_ACTION",
            "cobalt legislative action",
        ),
        _logical_unit(
            "relation-a",
            "RELATION_SUMMARY",
            "RELATION",
            "relation-a",
            "[UNIT_TYPE] RELATION_SUMMARY\n[SOURCE] 45/2013/NĐ-CP — Nghị định mẫu\n"
            "[TARGET] 12/2020/TT-BLĐTBXH — Thông tư mẫu",
            "zinc relation summary",
        ),
    ]
    units_sha256 = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha256
    run["closure_status"] = "CONTENT_CORPUS_WITH_PARTIAL_TEMPORAL_CLOSURE"
    _write_json(run_path, run)
    output_dir = (
        tmp_path / "data" / "processed" / "expand" / "2026-09-04" / "indexes" / "c1" / "run-1"
    )
    return units_path, catalog_path, output_dir


def test_prepare_provision_indexes_accepts_artifact_layout(tmp_path):
    units_path, catalog_path, _ = _provision_fixture(tmp_path)
    output = tmp_path / "artifacts/indexes/expand/step8_retrieval/c1"
    result = prepare_provision_indexes(units_path, catalog_path, output)
    assert result["status"] == "PREPARED"
    assert (output / "provision_manifest.json").is_file()
    assert result["counts"]["units"] == 4


def _prepared_bundle_with_project_alias(tmp_path):
    project_root = tmp_path / "physical-project"
    project_root.mkdir()
    units_path, catalog_path, output_dir = _provision_fixture(project_root)
    prepare_provision_indexes(units_path, catalog_path, output_dir)

    alias_root = tmp_path / "home" / "sin235" / "Projects" / "TLCN"
    alias_root.parent.mkdir(parents=True)
    alias_root.symlink_to(project_root, target_is_directory=True)
    manifest_path = output_dir / "provision_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source_paths = {
        "logical_retrieval_units.jsonl": units_path,
        "catalog.json": catalog_path,
        "run.json": units_path.parent / "run.json",
    }
    for name, source_path in source_paths.items():
        manifest["source"][name]["path"] = (
            alias_root / source_path.relative_to(project_root)
        ).as_posix()
    _write_json(manifest_path, manifest)
    return units_path, catalog_path, output_dir, manifest


def test_load_prepared_bundle_accepts_source_paths_through_project_alias(tmp_path):
    units_path, catalog_path, output_dir, manifest = _prepared_bundle_with_project_alias(tmp_path)

    bundle, units, state, channels = _load_prepared_bundle(
        units_path, catalog_path, output_dir, _MODEL_REVISION
    )

    assert bundle["source"] == manifest["source"]
    assert len(units) == state["counts"]["units"] == 4
    assert state["units_sha256"] == hashlib.sha256(units_path.read_bytes()).hexdigest()
    assert state["catalog_sha256"] == hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    assert set(channels) == {"metadata", "sparse"}


@pytest.mark.parametrize(
    ("source_name", "field"),
    [
        ("logical_retrieval_units.jsonl", "path"),
        ("logical_retrieval_units.jsonl", "sha256"),
        ("catalog.json", "path"),
        ("run.json", "path"),
    ],
)
def test_load_prepared_bundle_rejects_source_path_or_hash_mismatch(tmp_path, source_name, field):
    units_path, catalog_path, output_dir, manifest = _prepared_bundle_with_project_alias(tmp_path)
    if field == "path":
        manifest["source"][source_name][field] = (
            tmp_path / "unexpected-root" / "data" / "different.jsonl"
        ).as_posix()
    else:
        manifest["source"][source_name][field] = "0" * 64
    _write_json(output_dir / "provision_manifest.json", manifest)

    with pytest.raises(ProvisionIndexError, match="bundle khác"):
        _load_prepared_bundle(units_path, catalog_path, output_dir, _MODEL_REVISION)


@pytest.mark.parametrize("legacy_status", [None, "READY", "NOT_CERTIFIED"])
def test_provision_bundle_keeps_logical_rows_and_verifies_all_three_channels(
    tmp_path, monkeypatch, legacy_status
):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path)
    model = _FakeSentenceTransformer()
    loaded_revisions = []

    def load_model(revision, _model_name):
        loaded_revisions.append(revision)
        return model

    monkeypatch.setattr(dense_index, "_load_model", load_model)
    monkeypatch.setattr(dense_retrieval, "_load_model", load_model)

    prepared = prepare_provision_indexes(units_path, catalog_path, output_dir)

    assert prepared["status"] == "PREPARED"
    assert prepared["scope"] == "CONTENT_INDEX"
    assert "normative_snapshot_status" not in prepared
    assert not (output_dir / "dense").exists()
    assert loaded_revisions == []
    if legacy_status is not None:
        _write_json(
            output_dir / "provision_manifest.json",
            {**prepared, "normative_snapshot_status": legacy_status},
        )

    bundle = complete_provision_indexes(units_path, catalog_path, output_dir)

    assert bundle["status"] == "SUCCEEDED"
    assert "normative_snapshot_status" not in bundle
    assert bundle["model"]["revision"] == _MODEL_REVISION
    dense_manifest = json.loads(
        (output_dir / "dense" / "dense_manifest.json").read_text(encoding="utf-8")
    )
    assert dense_manifest["encoding"]["embedding_dtype"] == "float32"
    assert bundle["counts"]["unit_types"] == {
        "LEGISLATIVE_ACTION": 1,
        "PROVISION_VERSION": 2,
        "RELATION_SUMMARY": 1,
    }
    assert bundle["counts"]["normative_retrieval_eligible"]["false"] == 1
    assert bundle["counts"]["dense_vectors"] > bundle["counts"]["units"]
    assert loaded_revisions == [_MODEL_REVISION, _MODEL_REVISION]

    metadata = [
        json.loads(line)
        for line in (output_dir / "metadata" / "metadata.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    row_by_unit = {row["unit_id"]: row for row in metadata}
    assert set(row_by_unit) == {"action-a", "provision-a", "provision-z", "relation-a"}
    assert row_by_unit["provision-z"]["normative_retrieval_eligible"] is False
    assert row_by_unit["provision-z"]["verification_status"] == "UNKNOWN"
    assert row_by_unit["provision-a"]["structure"]["path"] == ["ARTICLE:10", "CLAUSE:2"]

    query_plan = {
        "explicit_document_refs": [],
        "explicit_provision_refs": [
            {
                "document_number": "45/2013/NĐ-CP",
                "path": ["ARTICLE:10", "CLAUSE:2"],
            }
        ],
    }
    exact = retrieve_exact_reference_seeds(query_plan, output_dir / "metadata", namespace="expand")
    assert [hit["unit_id"] for hit in exact] == ["provision-a"]

    provision_z_row = row_by_unit["provision-z"]["row_id"]
    allowed = {provision_z_row}
    bm25 = BM25Retriever(output_dir / "sparse", output_dir / "metadata")
    dense = DenseRetriever(output_dir / "dense", output_dir / "metadata")
    assert [hit["unit_id"] for hit in bm25.retrieve("cobalt", eligible_row_ids=allowed)] == [
        "provision-z"
    ]
    assert [hit["unit_id"] for hit in dense.retrieve("cobalt", eligible_row_ids=allowed)] == [
        "provision-z"
    ]
    mapping = json.loads((output_dir / "dense" / "row_id_to_unit_id.json").read_text())
    assert Counter(mapping["vector_row_ids"])[provision_z_row] > 1
    mapping["unit_ids"][provision_z_row] = "tampered"
    _write_json(output_dir / "dense" / "row_id_to_unit_id.json", mapping)
    with pytest.raises(ProvisionIndexError, match="checksum"):
        complete_provision_indexes(units_path, catalog_path, output_dir)


@pytest.mark.parametrize("marker", ("window", "fingerprint", "unit_id"))
def test_prepare_rejects_b0_window_fingerprint_without_touching_output(tmp_path, marker):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path)
    rows = [json.loads(line) for line in units_path.read_text(encoding="utf-8").splitlines()]
    if marker == "window":
        rows[0]["window_index"] = 0
    elif marker == "fingerprint":
        rows[0]["verification_status"] = "B0_SOURCE_BOUND_CONTENT"
    else:
        rows[0]["unit_id"] = "b0-window:copied"
    units_sha256 = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha256
    _write_json(run_path, run)

    with pytest.raises(ProvisionIndexError, match="B0 window"):
        prepare_provision_indexes(units_path, catalog_path, output_dir)
    assert not output_dir.exists()


def test_prepare_accepts_provision_only_corpus(tmp_path):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path)
    rows = [json.loads(line) for line in units_path.read_text(encoding="utf-8").splitlines()]
    provision_rows = [row for row in rows if row["unit_type"] == "PROVISION_VERSION"][:1]
    units_sha256 = _write_units(units_path, provision_rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha256
    _write_json(run_path, run)

    bundle = prepare_provision_indexes(units_path, catalog_path, output_dir)

    assert bundle["status"] == "PREPARED"
    assert bundle["counts"]["unit_types"] == {"PROVISION_VERSION": 1}


def test_prepare_rejects_catalog_changed_since_source_run(tmp_path):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path)
    _write_json(catalog_path, {"schema_version": 2, "snapshot_cutoff": "2026-09-04", "edit": True})

    with pytest.raises(ProvisionIndexError, match="catalog_sha256"):
        prepare_provision_indexes(units_path, catalog_path, output_dir)
    assert not output_dir.exists()


def test_prepare_rejects_existing_output_and_b0_destination(tmp_path):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path)
    output_dir.mkdir(parents=True)
    marker = output_dir / "keep.txt"
    marker.write_text("existing", encoding="utf-8")

    with pytest.raises(ProvisionIndexError, match="đã tồn tại"):
        prepare_provision_indexes(units_path, catalog_path, output_dir)
    assert marker.read_text(encoding="utf-8") == "existing"

    b0_dir = tmp_path / "data" / "processed" / "expand" / "2026-09-04" / "indexes" / "b0" / "run-1"
    with pytest.raises(ProvisionIndexError, match="c1/<run-id>"):
        prepare_provision_indexes(units_path, catalog_path, b0_dir)


def test_complete_rechecks_source_checksum_before_dense_build(tmp_path, monkeypatch):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path)
    prepare_provision_indexes(units_path, catalog_path, output_dir)

    with units_path.open("a", encoding="utf-8") as units_file:
        units_file.write("\n")

    def unexpected_model_load(_revision):
        raise AssertionError("dense build must not start with changed source units")

    monkeypatch.setattr(dense_index, "_load_model", unexpected_model_load)
    with pytest.raises(ProvisionIndexError, match="checksum"):
        complete_provision_indexes(units_path, catalog_path, output_dir)
    assert not (output_dir / "dense").exists()


@pytest.mark.parametrize("field", ("model", "source_content_verification"))
def test_complete_rejects_tampered_model_or_source_counts(tmp_path, monkeypatch, field):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path)
    bundle = prepare_provision_indexes(units_path, catalog_path, output_dir)
    if field == "model":
        bundle["model"]["name"] = "different-model"
    else:
        bundle["counts"][field] = {"SOURCE_CONTENT_VERIFIED": 2}
    _write_json(output_dir / "provision_manifest.json", bundle)

    def unexpected_model_load(_revision):
        raise AssertionError("Không được nạp model khi manifest không khớp")

    monkeypatch.setattr(dense_index, "_load_model", unexpected_model_load)
    with pytest.raises(ProvisionIndexError, match="lineage|counts"):
        complete_provision_indexes(units_path, catalog_path, output_dir)
    assert not (output_dir / "dense").exists()
