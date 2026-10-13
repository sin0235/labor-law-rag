import hashlib
import json
import shutil
from collections import Counter

import numpy as np
import pytest

from labor_law_rag.indexing import dense as dense_index
from labor_law_rag.indexing.provision import (
    ProvisionIndexError,
    complete_provision_indexes,
    prepare_provision_indexes,
    refresh_provision_indexes,
    reuse_provision_indexes,
)
from labor_law_rag.retrieval import dense as dense_retrieval
from labor_law_rag.retrieval.bm25 import BM25Retriever
from labor_law_rag.retrieval.dense import DenseRetrievalError, DenseRetriever
from labor_law_rag.retrieval.exact_reference import retrieve_exact_reference_seeds
from tests.integration.test_metadata_index import _fixture, _unit, _write_json, _write_units

_MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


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


class _RecordingSentenceTransformer(_FakeSentenceTransformer):
    def __init__(self):
        super().__init__()
        self.window_batches = []

    def encode(self, texts, **kwargs):
        if "batch_size" in kwargs:
            self.window_batches.extend(texts)
        return super().encode(texts, **kwargs)


def _text_hash_vector(text):
    vector = np.zeros(1024, dtype=np.float32)
    vector[:32] = (
        np.frombuffer(hashlib.sha256(text.encode()).digest(), dtype=np.uint8).astype(np.float32) + 1
    )
    return vector / np.linalg.norm(vector)


class _HashRecordingSentenceTransformer(_RecordingSentenceTransformer):
    def encode(self, texts, **kwargs):
        if "batch_size" in kwargs:
            self.window_batches.extend(texts)
        return np.stack([_text_hash_vector(text) for text in texts])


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
    output_dir = tmp_path / "artifacts" / "indexes" / "expand" / "2026-09-04" / "c1" / "run-1"
    return units_path, catalog_path, output_dir


def _target_fixture(tmp_path, source_units_path, catalog_path, rows):
    root = tmp_path / "target"
    units_path = (
        root
        / "data"
        / "interim"
        / "expand"
        / "logical_units"
        / "2026-09-04"
        / "logical_retrieval_units.jsonl"
    )
    target_catalog = (
        root / "data" / "interim" / "expand" / "catalog" / "2026-09-04" / "expanded.json"
    )
    target_catalog.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(catalog_path, target_catalog)
    units_sha256 = _write_units(units_path, rows)
    run = json.loads((source_units_path.parent / "run.json").read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha256
    _write_json(units_path.parent / "run.json", run)
    output_dir = root / "artifacts" / "indexes" / "expand" / "2026-09-04" / "c1" / "run-reused"
    return units_path, target_catalog, output_dir


def _build_reuse_source(tmp_path, monkeypatch):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path / "source")
    model = _FakeSentenceTransformer()
    loaded_revisions = []

    def load_encoder(revision):
        loaded_revisions.append(revision)
        return model

    monkeypatch.setattr(dense_index, "_load_model", load_encoder)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(units_path, catalog_path, output_dir)
    complete_provision_indexes(units_path, catalog_path, output_dir)
    return units_path, catalog_path, output_dir, loaded_revisions


def test_provision_bundle_keeps_logical_rows_and_verifies_all_three_channels(tmp_path, monkeypatch):
    units_path, catalog_path, output_dir = _provision_fixture(tmp_path)
    model = _FakeSentenceTransformer()
    loaded_revisions = []

    def load_model(revision):
        loaded_revisions.append(revision)
        return model

    monkeypatch.setattr(dense_index, "_load_model", load_model)
    monkeypatch.setattr(dense_retrieval, "_load_model", load_model)

    prepared = prepare_provision_indexes(units_path, catalog_path, output_dir)

    assert prepared["status"] == "PREPARED"
    assert prepared["scope"] == "CONTENT_INDEX"
    assert prepared["normative_snapshot_status"] == "NOT_CERTIFIED"
    assert not (output_dir / "dense").exists()
    assert loaded_revisions == []

    bundle = complete_provision_indexes(units_path, catalog_path, output_dir)

    assert bundle["status"] == "SUCCEEDED"
    assert bundle["normative_snapshot_status"] == "NOT_CERTIFIED"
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

    b0_dir = tmp_path / "artifacts" / "indexes" / "expand" / "2026-09-04" / "b0" / "run-1"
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


def test_reuse_rebinds_proof_only_units_without_loading_encoder(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir, loaded_revisions = _build_reuse_source(
        tmp_path, monkeypatch
    )
    rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    rows[0]["source_content_verification"] = {
        "status": "SOURCE_CONTENT_VERIFIED",
        "source_element_indexes": [0],
    }
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, rows
    )

    source_bundle_path = source_dir / "provision_manifest.json"
    source_bundle = json.loads(source_bundle_path.read_text(encoding="utf-8"))
    source_bundle["counts"].pop("source_content_verification", None)
    _write_json(source_bundle_path, source_bundle)
    source_embeddings = (source_dir / "dense" / "embeddings.npy").read_bytes()
    source_mapping = (source_dir / "dense" / "row_id_to_unit_id.json").read_bytes()
    source_dense_manifest = json.loads(
        (source_dir / "dense" / "dense_manifest.json").read_text(encoding="utf-8")
    )

    bundle = reuse_provision_indexes(source_dir, target_units, target_catalog, target_dir)

    assert bundle["status"] == "SUCCEEDED"
    assert bundle["counts"]["source_content_verification"] == {
        "SOURCE_CONTENT_PROOF_ABSENT": 1,
        "SOURCE_CONTENT_VERIFIED": 1,
    }
    assert loaded_revisions == [_MODEL_REVISION]
    assert (target_dir / "dense" / "embeddings.npy").read_bytes() == source_embeddings
    assert (target_dir / "dense" / "row_id_to_unit_id.json").read_bytes() == source_mapping
    dense_manifest = json.loads(
        (target_dir / "dense" / "dense_manifest.json").read_text(encoding="utf-8")
    )
    assert dense_manifest["inputs"]["logical_retrieval_units.jsonl"] == {
        "path": target_units.resolve().as_posix(),
        "sha256": hashlib.sha256(target_units.read_bytes()).hexdigest(),
    }
    assert (
        dense_manifest["inputs"]["metadata_index_manifest.json"]["sha256"]
        == hashlib.sha256(
            (target_dir / "metadata" / "index_manifest.json").read_bytes()
        ).hexdigest()
    )
    assert dense_manifest["output_sha256"] == source_dense_manifest["output_sha256"]
    proof = dense_manifest["reuse_proof"]
    assert (
        proof["source_bundle"]["manifest_sha256"]
        == hashlib.sha256(source_bundle_path.read_bytes()).hexdigest()
    )
    assert (
        proof["source_dense_manifest"]["manifest_sha256"]
        == hashlib.sha256((source_dir / "dense" / "dense_manifest.json").read_bytes()).hexdigest()
    )
    assert proof["ordered_unit_projection"]["rows"] == len(rows)
    assert (
        proof["ordered_unit_projection"]["source_units_sha256"]
        != proof["ordered_unit_projection"]["target_units_sha256"]
    )


@pytest.mark.parametrize("change", ("content", "missing_unit"))
def test_reuse_rejects_changed_unit_projection_without_creating_output(
    tmp_path, monkeypatch, change
):
    source_units, source_catalog, source_dir, _ = _build_reuse_source(tmp_path, monkeypatch)
    rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    if change == "content":
        rows[0]["retrieval_text"] += " changed"
        rows[0]["content_hash"] = hashlib.sha256(
            rows[0]["retrieval_text"].encode("utf-8")
        ).hexdigest()
    else:
        rows = [row for row in rows if row["unit_type"] != "RELATION_SUMMARY"]
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, rows
    )

    with pytest.raises(ProvisionIndexError, match="khác nội dung hoặc thứ tự"):
        reuse_provision_indexes(source_dir, target_units, target_catalog, target_dir)
    assert not target_dir.exists()


def test_reuse_rejects_tampered_source_dense_checksum(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir, _ = _build_reuse_source(tmp_path, monkeypatch)
    rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    rows[0]["source_content_verification"] = {"status": "SOURCE_CONTENT_VERIFIED"}
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, rows
    )
    mapping_path = source_dir / "dense" / "row_id_to_unit_id.json"
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    mapping["unit_ids"][0] = "tampered"
    _write_json(mapping_path, mapping)

    with pytest.raises(ProvisionIndexError, match="checksum"):
        reuse_provision_indexes(source_dir, target_units, target_catalog, target_dir)
    assert not target_dir.exists()


def test_refresh_rejects_changed_identity_for_shared_unit_id_before_target(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir = _provision_fixture(tmp_path / "source")
    model = _RecordingSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(source_units, source_catalog, source_dir)
    complete_provision_indexes(source_units, source_catalog, source_dir)
    model.window_batches.clear()
    rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    rows[1]["source_entity_id"] = "tampered-source-entity"
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, rows
    )

    with pytest.raises(ProvisionIndexError, match="stable unit identity"):
        refresh_provision_indexes(source_dir, target_units, target_catalog, target_dir)
    assert not target_dir.exists()
    assert not model.window_batches


def test_refresh_rejects_tampered_source_outputs_before_target(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir = _provision_fixture(tmp_path / "source")
    model = _RecordingSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(source_units, source_catalog, source_dir)
    complete_provision_indexes(source_units, source_catalog, source_dir)
    rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, rows
    )
    mapping_path = source_dir / "dense" / "row_id_to_unit_id.json"
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    mapping["unit_ids"][0] = "tampered"
    _write_json(mapping_path, mapping)

    with pytest.raises(ProvisionIndexError, match="checksum"):
        refresh_provision_indexes(source_dir, target_units, target_catalog, target_dir)
    assert not target_dir.exists()


def test_refresh_rejects_malformed_source_vector_mapping_before_target(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir = _provision_fixture(tmp_path / "source")
    model = _RecordingSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(source_units, source_catalog, source_dir)
    complete_provision_indexes(source_units, source_catalog, source_dir)
    model.window_batches.clear()
    mapping_path = source_dir / "dense" / "row_id_to_unit_id.json"
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    mapping["vector_row_ids"][0] = len(mapping["unit_ids"])
    _write_json(mapping_path, mapping)

    dense_manifest_path = source_dir / "dense" / "dense_manifest.json"
    dense_manifest = json.loads(dense_manifest_path.read_text(encoding="utf-8"))
    dense_manifest["output_sha256"]["row_id_to_unit_id.json"] = hashlib.sha256(
        mapping_path.read_bytes()
    ).hexdigest()
    _write_json(dense_manifest_path, dense_manifest)
    bundle_path = source_dir / "provision_manifest.json"
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    dense_record = bundle["channels"]["dense"]
    dense_record["manifest_sha256"] = hashlib.sha256(dense_manifest_path.read_bytes()).hexdigest()
    dense_record["output_sha256"] = dense_manifest["output_sha256"]
    _write_json(bundle_path, bundle)

    rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, rows
    )

    with pytest.raises(ProvisionIndexError, match="dense row/vector mapping"):
        refresh_provision_indexes(source_dir, target_units, target_catalog, target_dir)
    assert not target_dir.exists()
    assert not model.window_batches


def test_refresh_requires_source_checksums_for_embeddings_and_mapping(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir = _provision_fixture(tmp_path / "source")
    model = _RecordingSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(source_units, source_catalog, source_dir)
    complete_provision_indexes(source_units, source_catalog, source_dir)
    dense_manifest_path = source_dir / "dense" / "dense_manifest.json"
    dense_manifest = json.loads(dense_manifest_path.read_text(encoding="utf-8"))
    dense_manifest["output_sha256"].pop("row_id_to_unit_id.json")
    _write_json(dense_manifest_path, dense_manifest)
    source_bundle_path = source_dir / "provision_manifest.json"
    source_bundle = json.loads(source_bundle_path.read_text(encoding="utf-8"))
    source_bundle["channels"]["dense"]["manifest_sha256"] = hashlib.sha256(
        dense_manifest_path.read_bytes()
    ).hexdigest()
    source_bundle["channels"]["dense"]["output_sha256"] = dense_manifest["output_sha256"]
    _write_json(source_bundle_path, source_bundle)
    rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, rows
    )

    with pytest.raises(dense_index.DenseIndexError, match="checksum embeddings hoặc mapping"):
        refresh_provision_indexes(source_dir, target_units, target_catalog, target_dir)
    assert not target_dir.exists()


def test_refresh_reuses_all_windows_when_only_optional_proof_changes(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir = _provision_fixture(tmp_path / "source")
    model = _RecordingSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(source_units, source_catalog, source_dir)
    complete_provision_indexes(source_units, source_catalog, source_dir)
    model.window_batches.clear()
    rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    rows[0]["source_content_verification"] = {"status": "SOURCE_CONTENT_VERIFIED"}
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, rows
    )

    bundle = refresh_provision_indexes(source_dir, target_units, target_catalog, target_dir)

    dense_manifest = json.loads(
        (target_dir / "dense" / "dense_manifest.json").read_text(encoding="utf-8")
    )
    proof = dense_manifest["reuse_proof"]
    assert bundle["status"] == "SUCCEEDED"
    assert proof["reused_windows"] == bundle["counts"]["dense_vectors"]
    assert proof["reencoded_windows"] == 0
    assert not model.window_batches


def test_refresh_matches_windows_by_unit_id_across_add_remove_and_reorder(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir = _provision_fixture(tmp_path / "source")
    model = _HashRecordingSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(source_units, source_catalog, source_dir)
    complete_provision_indexes(source_units, source_catalog, source_dir)
    source_rows = [
        json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()
    ]
    source_windows_by_id = {
        row["unit_id"]: Counter(
            dense_index._unit_windows(row, model.tokenizer, model.max_seq_length)
        )
        for row in source_rows
    }
    model.window_batches.clear()

    target_rows = []
    for source_row in source_rows:
        row = dict(source_row)
        if row["unit_id"] == "relation-a":
            continue
        if row["unit_id"] == "provision-z":
            row["text_raw"] = row["text_raw"].rsplit(" ", 1)[0] + " silver"
            row["retrieval_text"] = f"{row['context_header']}\n[TEXT] {row['text_raw']}"
            row["content_hash"] = hashlib.sha256(row["retrieval_text"].encode()).hexdigest()
        target_rows.append(row)
    target_rows.append(
        _logical_unit(
            "0-added",
            "PROVISION_VERSION",
            "PROVISION_VERSION",
            "provision-version-added",
            "[STRUCTURE] ARTICLE:11 > CLAUSE:1\n[UNIT_TYPE] PROVISION_VERSION",
            "amber added provision",
        )
    )
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, list(reversed(target_rows))
    )

    bundle = refresh_provision_indexes(source_dir, target_units, target_catalog, target_dir)

    target_mapping = json.loads(
        (target_dir / "dense" / "row_id_to_unit_id.json").read_text(encoding="utf-8")
    )
    target_vectors = np.load(target_dir / "dense" / "embeddings.npy", allow_pickle=False)
    dense_manifest = json.loads(
        (target_dir / "dense" / "dense_manifest.json").read_text(encoding="utf-8")
    )
    target_units_by_id = {row["unit_id"]: row for row in target_rows}
    target_windows_by_id = {
        unit_id: dense_index._unit_windows(row, model.tokenizer, model.max_seq_length)
        for unit_id, row in target_units_by_id.items()
    }
    expected_reencoded = []
    for unit_id, windows in target_windows_by_id.items():
        reusable = source_windows_by_id.get(unit_id, Counter()).copy()
        for window in windows:
            if reusable[window]:
                reusable[window] -= 1
            else:
                expected_reencoded.append(window)
    target_ids = target_mapping["unit_ids"]
    expected_row_ids = [
        row_id for row_id, unit_id in enumerate(target_ids) for _ in target_windows_by_id[unit_id]
    ]
    expected_vectors = np.stack(
        [
            _text_hash_vector(window)
            for unit_id in target_ids
            for window in target_windows_by_id[unit_id]
        ]
    )

    assert bundle["status"] == "SUCCEEDED"
    assert target_ids == sorted(target_units_by_id)
    assert target_mapping["vector_row_ids"] == expected_row_ids
    np.testing.assert_allclose(target_vectors, expected_vectors, rtol=1e-5, atol=1e-6)
    assert dense_manifest["reuse_proof"]["reused_windows"] == len(expected_row_ids) - len(
        expected_reencoded
    )
    assert dense_manifest["reuse_proof"]["reencoded_windows"] == len(expected_reencoded)
    assert Counter(model.window_batches) == Counter(expected_reencoded)
    assert "relation-a" not in target_ids
    assert "0-added" in target_ids
    assert dense_manifest["reuse_proof"]["reused_windows"] == 3
    assert len(expected_reencoded) == 2


def test_refresh_reencodes_only_changed_windows_and_publishes_new_bundle(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir = _provision_fixture(tmp_path / "source")
    model = _RecordingSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(source_units, source_catalog, source_dir)
    complete_provision_indexes(source_units, source_catalog, source_dir)
    old_rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    model.window_batches.clear()

    new_rows = []
    for row in old_rows:
        if row["unit_id"] == "provision-a":
            row["context_header"] += "\n[TEMPORAL] DOCUMENT scope"
            row["retrieval_text"] = f"{row['context_header']}\n[TEXT] {row['text_raw']}"
            row["content_hash"] = hashlib.sha256(row["retrieval_text"].encode("utf-8")).hexdigest()
        new_rows.append(row)
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, new_rows
    )

    bundle = refresh_provision_indexes(source_dir, target_units, target_catalog, target_dir)

    assert bundle["status"] == "SUCCEEDED"
    assert len(model.window_batches) == bundle["counts"]["dense_vectors"] - 4
    dense_manifest = json.loads(
        (target_dir / "dense" / "dense_manifest.json").read_text(encoding="utf-8")
    )
    proof = dense_manifest["reuse_proof"]
    assert proof["reused_windows"] == 4
    assert proof["reencoded_windows"] == len(model.window_batches)
    assert proof["source_units_sha256"] != proof["target_units_sha256"]
    assert (source_dir / "provision_manifest.json").is_file()


def test_refresh_rejects_source_encoding_config_before_creating_target(tmp_path, monkeypatch):
    source_units, source_catalog, source_dir = _provision_fixture(tmp_path / "source")
    model = _RecordingSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda _revision: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: model)
    prepare_provision_indexes(source_units, source_catalog, source_dir)
    complete_provision_indexes(source_units, source_catalog, source_dir)
    model.window_batches.clear()
    dense_manifest_path = source_dir / "dense" / "dense_manifest.json"
    dense_manifest = json.loads(dense_manifest_path.read_text(encoding="utf-8"))
    dense_manifest["encoding"]["max_seq_length"] += 1
    _write_json(dense_manifest_path, dense_manifest)
    source_bundle_path = source_dir / "provision_manifest.json"
    source_bundle = json.loads(source_bundle_path.read_text(encoding="utf-8"))
    source_bundle["channels"]["dense"]["manifest_sha256"] = hashlib.sha256(
        dense_manifest_path.read_bytes()
    ).hexdigest()
    _write_json(source_bundle_path, source_bundle)
    new_rows = [json.loads(line) for line in source_units.read_text(encoding="utf-8").splitlines()]
    new_rows[0]["context_header"] += "\n[TEMPORAL] DOCUMENT scope"
    new_rows[0]["retrieval_text"] = (
        f"{new_rows[0]['context_header']}\n[TEXT] {new_rows[0]['text_raw']}"
    )
    new_rows[0]["content_hash"] = hashlib.sha256(
        new_rows[0]["retrieval_text"].encode("utf-8")
    ).hexdigest()
    target_units, target_catalog, target_dir = _target_fixture(
        tmp_path, source_units, source_catalog, new_rows
    )

    with pytest.raises(DenseRetrievalError, match="max_seq_length"):
        refresh_provision_indexes(source_dir, target_units, target_catalog, target_dir)
    assert not target_dir.exists()
    assert not model.window_batches
