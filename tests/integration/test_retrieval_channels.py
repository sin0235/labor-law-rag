import hashlib
import json

import numpy as np
import pytest

from labor_law_rag.indexing import dense as dense_index
from labor_law_rag.indexing.metadata import build_metadata_index
from labor_law_rag.indexing.sparse import build_sparse_index
from labor_law_rag.retrieval import collapse_b0_window_hits
from labor_law_rag.retrieval import dense as dense_retrieval
from labor_law_rag.retrieval.bm25 import BM25RetrievalError, BM25Retriever
from labor_law_rag.retrieval.dense import DenseRetriever
from tests.integration.test_metadata_index import _fixture, _unit, _write_json, _write_units


def _prepare_units(tmp_path, docs):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    rows = []
    for unit_id, source_entity_id, text in docs:
        header = f"[DOCUMENT] 1/2026/QH15 — Luật mẫu\n[STRUCTURE] ARTICLE:{unit_id}"
        row = _unit(unit_id, header)
        row["source_entity_id"] = source_entity_id
        row["text_raw"] = text
        row["retrieval_text"] = f"{header}\n[TEXT] {text}"
        row["content_hash"] = hashlib.sha256(row["retrieval_text"].encode()).hexdigest()
        rows.append(row)
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    return units_path, metadata_dir


def test_bm25_retrieval_masks_before_limit_and_collapses_b0_windows(tmp_path):
    units_path, metadata_dir = _prepare_units(
        tmp_path,
        [
            ("unit-a", "article-1", "quartz quartz"),
            ("unit-b", "article-1", "quartz quartz"),
            ("unit-c", "article-2", "quartz"),
            ("unit-d", "article-3", "quartz quartz quartz quartz quartz"),
        ],
    )
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    retriever = BM25Retriever(index_dir, metadata_dir)

    results = retriever.retrieve("quartz", eligible_row_ids={0, 1, 2}, limit=2)

    assert [hit["source_entity_id"] for hit in results] == ["article-1", "article-2"]
    assert all(hit["score"] > 0 for hit in results)
    assert retriever.retrieve("quartz", eligible_row_ids=set()) == []


def test_bm25_retrieval_rejects_tampered_row_mapping(tmp_path):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    mapping_path = index_dir / "row_id_to_unit_id.json"
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    mapping["unit_ids"] = ["tampered"]
    _write_json(mapping_path, mapping)

    with pytest.raises(BM25RetrievalError, match="checksum"):
        BM25Retriever(index_dir, metadata_dir)


@pytest.mark.parametrize("different_file", [False, True])
def test_bm25_input_alias_must_resolve_to_same_file(tmp_path, different_file):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "artifacts/indexes/expand/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    alias = tmp_path / "units-alias.jsonl"
    if different_file:
        alias.write_bytes(units_path.read_bytes())
    else:
        alias.symlink_to(units_path)
    manifest_path = index_dir / "sparse_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["inputs"]["logical_retrieval_units.jsonl"]["path"] = str(alias)
    _write_json(manifest_path, manifest)

    if different_file:
        with pytest.raises(BM25RetrievalError, match="logical units input"):
            BM25Retriever(index_dir, metadata_dir)
    else:
        assert BM25Retriever(index_dir, metadata_dir).retrieve("quartz")[0]["unit_id"] == "unit-a"


def test_bm25_keeps_lettered_legal_point_markers_in_build_and_query(tmp_path):
    units_path, metadata_dir = _prepare_units(
        tmp_path, [("unit-1", "article-1", "a"), ("unit-2", "article-2", "b")]
    )
    index_dir = tmp_path / "artifacts/indexes/expand/sparse"
    manifest = build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    assert manifest["tokenizer"]["implementation_revision"] == 2
    retriever = BM25Retriever(index_dir, metadata_dir)
    assert [hit["source_entity_id"] for hit in retriever.retrieve("a")] == ["article-1"]
    assert [hit["source_entity_id"] for hit in retriever.retrieve("b")] == ["article-2"]


def test_bm25_legacy_manifest_keeps_actual_english_stopwords(tmp_path):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-1", "article-1", "quartz")])
    index_dir = tmp_path / "artifacts/indexes/expand/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    manifest_path = index_dir / "sparse_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    del manifest["tokenizer"]["implementation_revision"]
    tokenizer_path = index_dir / "tokenizer.json"
    _write_json(tokenizer_path, {"schema_version": 1, **manifest["tokenizer"]})
    manifest["output_sha256"]["tokenizer.json"] = hashlib.sha256(
        tokenizer_path.read_bytes()
    ).hexdigest()
    _write_json(manifest_path, manifest)
    retriever = BM25Retriever(index_dir, metadata_dir)
    assert retriever.stopwords == "english"
    assert retriever.retrieve("a") == []
    assert retriever.retrieve("quartz")


@pytest.mark.parametrize(
    "output_name",
    [
        "row_id_to_unit_id.json",
        "tokenizer.json",
        "bm25/params.index.json",
        "bm25/vocab.index.json",
        "bm25/data.csc.index.npy",
        "bm25/indices.csc.index.npy",
        "bm25/indptr.csc.index.npy",
    ],
)
def test_bm25_retriever_requires_checksum_for_every_consumed_file(tmp_path, output_name):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    manifest_path = index_dir / "sparse_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["output_sha256"].pop(output_name)
    _write_json(manifest_path, manifest)

    with pytest.raises(BM25RetrievalError, match="output listing"):
        BM25Retriever(index_dir, metadata_dir)


def test_bm25_retriever_requires_method_specific_native_checksum(tmp_path):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    params_path = index_dir / "bm25/params.index.json"
    params = json.loads(params_path.read_text(encoding="utf-8"))
    params["method"] = "bm25+"
    _write_json(params_path, params)
    manifest_path = index_dir / "sparse_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["output_sha256"]["bm25/params.index.json"] = hashlib.sha256(
        params_path.read_bytes()
    ).hexdigest()
    _write_json(manifest_path, manifest)

    with pytest.raises(BM25RetrievalError, match="nonoccurrence_array.index.npy"):
        BM25Retriever(index_dir, metadata_dir)


@pytest.mark.parametrize("output_name", ["../escape", "/tmp/escape", "bm25\\..\\escape"])
def test_bm25_retriever_rejects_unsafe_output_pathnames(tmp_path, output_name):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    manifest_path = index_dir / "sparse_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["output_sha256"][output_name] = "0" * 64
    _write_json(manifest_path, manifest)

    with pytest.raises(BM25RetrievalError, match="đường dẫn output không hợp lệ"):
        BM25Retriever(index_dir, metadata_dir)


def test_bm25_retriever_rejects_unlisted_files_and_symlink_outputs(tmp_path):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    (index_dir / "bm25/unlisted.bin").write_bytes(b"extra")

    with pytest.raises(BM25RetrievalError, match="output listing"):
        BM25Retriever(index_dir, metadata_dir)

    extra_path = index_dir / "bm25/unlisted.bin"
    extra_path.unlink()
    tokenizer_path = index_dir / "tokenizer.json"
    outside_path = tmp_path / "tokenizer.json"
    outside_path.write_bytes(tokenizer_path.read_bytes())
    tokenizer_path.unlink()
    tokenizer_path.symlink_to(outside_path)

    with pytest.raises(BM25RetrievalError, match="symlink"):
        BM25Retriever(index_dir, metadata_dir)


def test_bm25_retriever_rejects_non_expand_namespace(tmp_path):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")

    with pytest.raises(BM25RetrievalError, match="manifest chưa hợp lệ"):
        BM25Retriever(index_dir, metadata_dir, namespace="baseline")


def test_bm25_retriever_rejects_non_object_manifest(tmp_path):
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/sparse"
    build_sparse_index(units_path, metadata_dir, index_dir, "expand")
    (index_dir / "sparse_manifest.json").write_text("[]", encoding="utf-8")

    with pytest.raises(BM25RetrievalError, match="manifest"):
        BM25Retriever(index_dir, metadata_dir)


class _WhitespaceTokenizer:
    def encode(self, text, add_special_tokens=False):
        return text.split()

    def decode(self, tokens, **kwargs):
        return " ".join(tokens)

    def num_special_tokens_to_add(self, pair=False):
        return 2

    def __call__(self, text, add_special_tokens=True, **kwargs):
        tokens = text.split()
        return {"input_ids": ["<s>", *tokens, "</s>"] if add_special_tokens else tokens}


class _FakeSentenceTransformer:
    max_seq_length = 8200

    def __init__(self):
        self.tokenizer = _WhitespaceTokenizer()
        self.encoded_texts = []

    def encode(self, texts, **kwargs):
        import numpy as np

        self.encoded_texts.extend(texts)
        vectors = [[1.0, 0.0] if "quartz" in text else [0.0, 1.0] for text in texts]
        vectors = np.asarray(vectors, dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def test_dense_index_windows_long_units_and_filters_before_ranking(tmp_path, monkeypatch):
    model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_index, "_resolve_model_revision", lambda _model_name: "a" * 40)
    monkeypatch.setattr(dense_index, "_load_model", lambda revision, _model_name: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda revision, _model_name: model)
    units_path, metadata_dir = _prepare_units(
        tmp_path,
        [
            ("unit-a", "article-1", "quartz"),
            ("unit-b", "article-2", "quartz quartz quartz"),
            ("unit-c", "article-1", "cobalt " * 8300),
        ],
    )
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/dense"

    manifest = dense_index.build_dense_index(units_path, metadata_dir, index_dir, "expand")
    retriever = DenseRetriever(index_dir, metadata_dir)
    allowed = retriever.retrieve("quartz", eligible_row_ids={0, 2}, limit=100)
    long_unit = retriever.retrieve("cobalt", eligible_row_ids={2})

    assert manifest["counts"]["documents"] == 3
    assert manifest["counts"]["vectors"] > manifest["counts"]["documents"]
    assert [hit["unit_id"] for hit in allowed] == ["unit-a"]
    assert "unit-b" not in {hit["unit_id"] for hit in allowed}
    assert [hit["unit_id"] for hit in long_unit] == ["unit-c"]
    assert long_unit[0]["score"] == pytest.approx(1.0)
    long_windows = [
        text.split("[TEXT] ", 1)[1].split() for text in model.encoded_texts if "cobalt " in text
    ]
    assert len(long_windows) == 2
    assert long_windows[0][-256:] == long_windows[1][:256]
    assert len(long_windows[0]) + len(long_windows[1]) - 256 == 8300


def test_dense_retriever_loads_kaggle_v9_jsonl_mapping_and_collapses_windows(tmp_path, monkeypatch):
    model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda revision, _model_name: model)
    units_path, metadata_dir = _prepare_units(
        tmp_path,
        [
            ("unit-a", "article-1", "quartz"),
            ("unit-b", "article-1", "quartz quartz"),
            ("unit-c", "article-2", "cobalt"),
        ],
    )
    index_dir = tmp_path / "kaggle" / "dense_b0_index"
    index_dir.mkdir(parents=True)
    rows = [
        json.loads(line)
        for line in (metadata_dir / "metadata.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    embeddings_path = index_dir / "embeddings.npy"
    np.save(embeddings_path, np.asarray([[1, 0], [0.8, 0.6], [0, 1]], dtype=np.float32))
    mapping_path = index_dir / "row_id_to_unit_id.jsonl"
    mapping_path.write_text(
        "".join(
            json.dumps(
                {
                    "row_id": row["row_id"],
                    "unit_id": row["unit_id"],
                    "source_entity_id": row["source_entity_id"],
                }
            )
            + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )
    coverage_path = units_path.parent / "coverage_report.json"
    _write_json(coverage_path, {"status": "SUCCEEDED", "counts": {"blocker_count": 0}})
    bundle_path = tmp_path / "kaggle" / "input_manifest.json"
    _write_json(bundle_path, {"status": "SUCCEEDED", "expected_git_sha": "a" * 40})

    def sha256(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    index_manifest = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "index_type": "DENSE_BGE_M3",
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "model": {
            "name": "BAAI/bge-m3",
            "revision": "a" * 40,
            "embedding_dimension": 2,
            "max_length": model.max_seq_length,
            "use_fp16": True,
            "normalization": "L2",
        },
        "runtime": {"git_sha": "a" * 40},
        "inputs": {
            "logical_retrieval_units.jsonl": {
                "path": "/kaggle/input/dense/logical_retrieval_units.jsonl",
                "sha256": sha256(units_path),
            },
            "run.json": {
                "path": "/kaggle/input/dense/run.json",
                "sha256": sha256(units_path.parent / "run.json"),
            },
            "coverage_report.json": {
                "path": "/kaggle/input/dense/coverage_report.json",
                "sha256": sha256(coverage_path),
            },
            "input_manifest.json": {
                "path": "/kaggle/input/dense/input_manifest.json",
                "sha256": sha256(bundle_path),
            },
        },
        "coverage": {"status": "SUCCEEDED", "blocker_count": 0},
        "counts": {"windows": len(rows), "article_versions": 2},
        "output_sha256": {
            "embeddings.npy": sha256(embeddings_path),
            "row_id_to_unit_id.jsonl": sha256(mapping_path),
        },
    }
    (index_dir / "dense_manifest.json").write_text(json.dumps(index_manifest), encoding="utf-8")

    retriever = DenseRetriever(index_dir, metadata_dir)
    hits = retriever.retrieve("quartz")

    assert [hit["source_entity_id"] for hit in hits] == ["article-1", "article-2"]
    assert hits[0]["score"] == pytest.approx(1.0)


def test_dense_retrieval_rejects_tampered_embeddings(tmp_path, monkeypatch):
    model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_index, "_resolve_model_revision", lambda _model_name: "a" * 40)
    monkeypatch.setattr(dense_index, "_load_model", lambda revision, _model_name: model)
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/dense"
    dense_index.build_dense_index(units_path, metadata_dir, index_dir, "expand")
    with (index_dir / "embeddings.npy").open("ab") as handle:
        handle.write(b"tampered")

    with pytest.raises(ValueError, match="checksum"):
        DenseRetriever(index_dir, metadata_dir)


def test_b0_window_collapse_is_stable_before_limit():
    hits = collapse_b0_window_hits(
        [
            {"unit_id": "window-b", "source_entity_id": "article-1", "score": 0.7},
            {"unit_id": "window-a", "source_entity_id": "article-1", "score": 0.7},
            {"unit_id": "window-c", "source_entity_id": "article-2", "score": 0.6},
        ]
    )

    assert hits[:2] == [
        {
            "source_entity_id": "article-1",
            "score": 0.7,
            "best_window_unit_id": "window-a",
        },
        {
            "source_entity_id": "article-2",
            "score": 0.6,
            "best_window_unit_id": "window-c",
        },
    ]


def test_dense_batches_group_similar_lengths_and_preserve_input_rows():
    batches = dense_index._length_sorted_batches([8192, 100, 105, 600, 1000])

    assert batches == [[1, 2, 3, 4], [0]]
    assert [len(batch) for batch in dense_index._length_sorted_batches([1024] * 129)] == [128, 1]
    assert [len(batch) for batch in dense_index._length_sorted_batches([8192] * 5)] == [4, 1]


def test_dense_index_halves_batch_after_cuda_oom(tmp_path, monkeypatch):
    model = _FakeSentenceTransformer()
    encode = model.encode

    def encode_with_oom(texts, **kwargs):
        if len(texts) > 1:
            raise RuntimeError("CUDA out of memory")
        return encode(texts, **kwargs)

    model.encode = encode_with_oom
    monkeypatch.setattr(dense_index, "_resolve_model_revision", lambda _model_name: "a" * 40)
    monkeypatch.setattr(dense_index, "_load_model", lambda revision, _model_name: model)
    units_path, metadata_dir = _prepare_units(
        tmp_path,
        [("unit-a", "article-1", "quartz"), ("unit-b", "article-2", "cobalt")],
    )

    manifest = dense_index.build_dense_index(
        units_path,
        metadata_dir,
        tmp_path / "data/processed/expand/2026-09-04/indexes/dense",
        "expand",
    )

    assert manifest["counts"]["vectors"] == 2
    assert manifest["encoding"]["batch_sizes_used"] == [1]


@pytest.mark.parametrize("target", ["corpus", "metadata", "metadata_child", "symlink"])
def test_dense_publisher_preserves_input_on_invalid_output(tmp_path, monkeypatch, target):
    model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda revision, _model_name: model)
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    protected = [units_path, units_path.parent / "run.json", metadata_dir / "index_manifest.json"]
    before = {path: path.read_bytes() for path in protected}
    output = {
        "corpus": units_path.parent,
        "metadata": metadata_dir,
        "metadata_child": metadata_dir / "dense",
    }.get(target)
    if target == "symlink":
        output = metadata_dir.parent / "linked"
        output.symlink_to(metadata_dir, target_is_directory=True)
    assert output is not None
    with pytest.raises(dense_index.DenseIndexError, match="input|symlink"):
        dense_index.build_dense_index(
            units_path, metadata_dir, output, "expand", model_revision="a" * 40
        )
    assert all(path.read_bytes() == value for path, value in before.items())


def test_dense_windows_reject_overlap_without_forward_progress():
    class ExpandingTokenizer(_WhitespaceTokenizer):
        calls = 0

        def decode(self, tokens, **kwargs):
            self.calls += 1
            if self.calls > 10:
                raise RuntimeError("window không tiến lên")
            return " ".join(tokens * 2)

    unit = {"unit_id": "unit-a", "context_header": "header"}
    unit["retrieval_text"] = "header\n[TEXT] " + "body " * 400
    with pytest.raises(dense_index.DenseIndexError, match="overlap"):
        dense_index._unit_windows(unit, ExpandingTokenizer(), 300)


def test_dense_retriever_accepts_same_units_through_resolved_alias(tmp_path, monkeypatch):
    model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda revision, _model_name: model)
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda revision, _model_name: model)
    units_path, metadata_dir = _prepare_units(tmp_path, [("unit-a", "article-1", "quartz")])
    alias = units_path.parent.parent / "alias"
    alias.symlink_to(units_path.parent, target_is_directory=True)
    metadata_manifest_path = metadata_dir / "index_manifest.json"
    metadata_manifest = json.loads(metadata_manifest_path.read_text())
    metadata_manifest["inputs"]["logical_retrieval_units.jsonl"]["path"] = str(
        alias / units_path.name
    )
    _write_json(metadata_manifest_path, metadata_manifest)
    index_dir = tmp_path / "artifacts/indexes/expand/dense"
    dense_index.build_dense_index(
        units_path, metadata_dir, index_dir, "expand", model_revision="a" * 40
    )
    retriever = DenseRetriever(index_dir, metadata_dir)
    assert retriever.retrieve("quartz")[0]["unit_id"] == "unit-a"


def test_dense_indexes_reuse_only_the_same_encoder_revision(monkeypatch):
    from labor_law_rag.retrieval import dense

    calls = []

    def load(revision, model_name):
        calls.append((model_name, revision))
        return {"revision": revision, "name": model_name}

    dense._load_model.cache_clear()
    monkeypatch.setattr(dense, "_load_encoder", load)
    try:
        first = dense._load_model("a" * 40, "BAAI/bge-m3")
        assert dense._load_model("a" * 40, "BAAI/bge-m3") is first
        second = dense._load_model("b" * 40, "BAAI/bge-m3")
        assert second is not first and second["revision"] == "b" * 40
        assert first["revision"] == "a" * 40
        other = dense._load_model("a" * 40, "vinai/phobert-base-v2")
        assert other is not first and other["name"] == "vinai/phobert-base-v2"
        assert calls == [
            ("BAAI/bge-m3", "a" * 40),
            ("BAAI/bge-m3", "b" * 40),
            ("vinai/phobert-base-v2", "a" * 40),
        ]
    finally:
        dense._load_model.cache_clear()
