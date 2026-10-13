import hashlib
import inspect
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from labor_law_rag.chunking.b0_units import build_b0_articles
from labor_law_rag.indexing import b0_dense
from labor_law_rag.indexing.metadata import build_metadata_index
from labor_law_rag.indexing.sparse import build_sparse_index
from labor_law_rag.retrieval import b0_pipeline
from labor_law_rag.retrieval import dense as dense_retrieval
from labor_law_rag.retrieval.b0_pipeline import B0Pipeline, B0PipelineError, main
from tests.integration.test_b0_units import (
    _b0_fixture,
    _refresh_b0_fixture_lineage,
    _write_json,
    _write_rows,
)


class _WhitespaceTokenizer:
    model_max_length = 8192

    def encode(self, text, add_special_tokens=False, **_kwargs):
        return text.split()

    def decode(self, tokens, **_kwargs):
        return " ".join(tokens)

    def num_special_tokens_to_add(self, pair=False):
        return 2

    def __call__(self, text, add_special_tokens=True, **_kwargs):
        return {"input_ids": text.split()}


class _FakeSentenceTransformer:
    max_seq_length = 8192

    def __init__(self):
        self.tokenizer = _WhitespaceTokenizer()
        self.queries = []

    def encode(self, texts, **_kwargs):
        if len(texts) == 1 and "TAIL_SENTINEL" not in texts[0]:
            self.queries.extend(texts)
        vectors = np.zeros((len(texts), 1024), dtype=np.float32)
        vectors[:, 0] = 1.0
        return vectors


class _FakeTorchCuda:
    class OutOfMemoryError(Exception):
        pass

    @staticmethod
    def empty_cache():
        pass


class _FakeTorch:
    __version__ = "test"
    cuda = _FakeTorchCuda


class _FakeBGEEncoder:
    def encode(self, texts, **_kwargs):
        vectors = np.zeros((len(texts), 1024), dtype=np.float32)
        vectors[:, 0] = 1.0
        return {"dense_vecs": vectors}


class _FakeReranker:
    def __init__(self, *, device=None, max_length=1024, batch_size=4):
        self.seen = []
        self.model_info = {
            "name": "BAAI/bge-reranker-v2-m3",
            "revision": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
            "max_length": max_length,
            "batch_size": batch_size,
            "device": device or "cpu",
        }

    def rerank(self, question, windows):
        self.seen = [dict(row) for row in windows]
        assert all(set(row) == {"unit_id", "source_entity_id", "text"} for row in windows)
        return sorted(
            [
                {**row, "reranker_score": 1.0 if "TAIL_SENTINEL" in row["text"] else 0.0}
                for row in windows
            ],
            key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"]),
        )


@pytest.fixture
def indexed_b0(tmp_path, monkeypatch):
    inputs, output_dir = _b0_fixture(tmp_path)
    versions_path = inputs[3] / "provision_versions.jsonl"
    versions = [json.loads(line) for line in versions_path.read_text(encoding="utf-8").splitlines()]
    for row in versions:
        if row["version_id"] == "article-v1":
            row["text_normalized"] += " " + "filler " * 600 + "TAIL_SENTINEL"
    _write_rows(versions_path, versions)
    _refresh_b0_fixture_lineage(inputs)
    run = build_b0_articles(*inputs, output_dir)
    assert run["status"] == "SUCCEEDED"

    units_path = output_dir / "logical_retrieval_units.jsonl"
    index_dir = tmp_path / "artifacts/indexes/expand/2026-09-04/b0"
    metadata_dir = index_dir / "metadata"
    sparse_dir = index_dir / "sparse"
    build_metadata_index(units_path, inputs[0], metadata_dir, "expand")
    build_sparse_index(units_path, metadata_dir, sparse_dir, "expand")

    dense_model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: dense_model)
    _build_b0_dense_index(index_dir, units_path)
    monkeypatch.setattr(b0_pipeline, "B0Reranker", _FakeReranker)
    return index_dir, units_path, dense_model


def _pipeline(index_dir):
    return B0Pipeline(
        index_dir,
        context_token_budget=2000,
        context_tokenizer=_WhitespaceTokenizer(),
        reranker_max_length=1024,
        reranker_batch_size=4,
    )


def _build_b0_dense_index(index_dir, units_path):
    run_path = units_path.parent / "run.json"
    coverage_path = units_path.parent / "coverage_report.json"
    bundle_path = units_path.parent / "input_manifest.json"

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    _write_json(
        bundle_path,
        {
            "status": "SUCCEEDED",
            "namespace": "expand",
            "snapshot_cutoff": "2026-09-04",
            "expected_git_sha": "a" * 40,
            "units_filename": units_path.name,
            "run_filename": run_path.name,
            "coverage_filename": coverage_path.name,
            "input_sha256": {
                units_path.name: digest(units_path),
                run_path.name: digest(run_path),
                coverage_path.name: digest(coverage_path),
            },
        },
    )
    b0_dense._build_dense_index(
        units_path,
        run_path,
        coverage_path,
        bundle_path,
        index_dir / "dense",
        namespace="expand",
        encoder=_FakeBGEEncoder(),
        tokenizer=_WhitespaceTokenizer(),
        torch_module=_FakeTorch,
        git_sha="a" * 40,
    )


def _set_identity_number(inputs, number):
    identity_dir = inputs[2]
    documents_path = identity_dir / "documents.jsonl"
    documents = [
        json.loads(line) for line in documents_path.read_text(encoding="utf-8").splitlines()
    ]
    for document in documents:
        if number is None:
            document.pop("number_normalized", None)
            document.pop("number_raw", None)
        else:
            document["number_normalized"] = number
    identity_sha = _write_rows(documents_path, documents)

    identity_run_path = identity_dir / "run.json"
    identity_run = json.loads(identity_run_path.read_text(encoding="utf-8"))
    identity_run["output_sha256"]["documents.jsonl"] = identity_sha
    _write_json(identity_run_path, identity_run)
    for stage_dir in inputs[3:]:
        run_path = stage_dir / "run.json"
        run = json.loads(run_path.read_text(encoding="utf-8"))
        for name in ("identity_documents", "identity_documents.jsonl"):
            if name in run.get("inputs", {}):
                run["inputs"][name] = identity_sha
        _write_json(run_path, run)
    _refresh_b0_fixture_lineage(inputs)


def test_b0_pipeline_runs_exact_bm25_dense_rrf_and_scores_every_window(indexed_b0, monkeypatch):
    index_dir, units_path, dense_model = indexed_b0
    pipeline = _pipeline(index_dir)
    question = "01/2025/TT-X Điều 1 nội dung"
    channel_calls = {}
    exact_retrieve = b0_pipeline.retrieve_exact_reference_seeds

    def exact_with_audit(query_plan, metadata_dir, **kwargs):
        channel_calls["exact_reference"] = (query_plan, kwargs)
        return exact_retrieve(query_plan, metadata_dir, **kwargs)

    monkeypatch.setattr(b0_pipeline, "retrieve_exact_reference_seeds", exact_with_audit)
    for channel in ("dense", "bm25"):
        retriever = getattr(pipeline, channel)
        original = retriever.retrieve

        def retrieve_with_audit(query, *, _channel=channel, _original=original, **kwargs):
            channel_calls[_channel] = (query, kwargs)
            return _original(query, **kwargs)

        retriever.retrieve = retrieve_with_audit
    result = pipeline.retrieve(
        question,
        legal_as_of="2099-01-01",
        case_facts=[{"case_fact_id": "fact-1", "type": "salary", "value": 100}],
    )

    units = [json.loads(line) for line in units_path.read_text(encoding="utf-8").splitlines()]
    assert len(units) >= 4
    assert len(pipeline.reranker.seen) == len(units)
    assert {row["unit_id"] for row in pipeline.reranker.seen} == {row["unit_id"] for row in units}
    assert len(result["channels"]["exact_reference"]) == 2
    assert result["channels"]["dense"] and result["channels"]["bm25"]
    assert channel_calls["exact_reference"][1] == {"namespace": "expand", "limit": 100}
    assert channel_calls["dense"] == (question, {"limit": 100})
    assert channel_calls["bm25"] == (question, {"limit": 100})
    assert len(result["fused_candidates"]) <= 100
    assert all(row["fusion_rank"] <= 100 for row in result["reranked_candidates"])
    assert result["query_plan"]["legal_as_of"] == "2099-01-01"
    assert result["reranked_candidates"]
    assert all(
        row["best_window_unit_id"] in {unit["unit_id"] for unit in units}
        for row in result["reranked_candidates"]
    )
    assert all(
        "TAIL_SENTINEL" in row["text"] for row in result["context"]["generator_context"]["evidence"]
    )
    assert dense_model.queries[-1] == question
    context_text = result["context"]["generator_context"]["text"]
    assert "UNKNOWN" not in context_text
    assert "VALID_TO" not in context_text
    assert "GRAPH" not in context_text
    assert "source_entity_id" not in context_text
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert "answer" not in result
    assert result["models"]["dense"]["revision"] == b0_dense._MODEL_REVISION
    assert result["models"]["reranker"]["revision"] == ("953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e")
    assert result["models"]["reranker"]["max_length"] == 1024
    assert result["models"]["reranker"]["batch_size"] == 4
    assert result["models"]["context_token_budget"] == 2000


@pytest.mark.parametrize(
    ("document_number", "expected_metadata_number"),
    [("14/2017/NĐ- CP", "14/2017/NĐ"), (None, None)],
)
def test_b0_pipeline_preserves_hashlocked_header_when_metadata_number_is_lossy(
    tmp_path, monkeypatch, document_number, expected_metadata_number
):
    inputs, output_dir = _b0_fixture(tmp_path)
    _set_identity_number(inputs, document_number)
    run = build_b0_articles(*inputs, output_dir)
    assert run["status"] == "SUCCEEDED"

    units_path = output_dir / "logical_retrieval_units.jsonl"
    rows = [json.loads(line) for line in units_path.read_text(encoding="utf-8").splitlines()]
    if document_number is None:
        assert rows[0]["context_header"].startswith("[DOCUMENT] KHÔNG SỐ —")
    else:
        assert rows[0]["context_header"].startswith("[DOCUMENT] 14/2017/NĐ- CP —")

    index_dir = tmp_path / "artifacts/indexes/expand/2026-09-04/b0"
    metadata_dir = index_dir / "metadata"
    build_metadata_index(units_path, inputs[0], metadata_dir, "expand")
    metadata_rows = [
        json.loads(line)
        for line in (metadata_dir / "metadata.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert {row["document"]["number"] for row in metadata_rows} == {expected_metadata_number}
    build_sparse_index(units_path, metadata_dir, index_dir / "sparse", "expand")
    dense_model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision: dense_model)
    _build_b0_dense_index(index_dir, units_path)
    monkeypatch.setattr(b0_pipeline, "B0Reranker", _FakeReranker)

    pipeline = _pipeline(index_dir)
    if expected_metadata_number is None:
        assert pipeline.document_aliases == {}
    else:
        assert pipeline.document_aliases == {expected_metadata_number: ["CP — Văn bản mẫu"]}
    result = pipeline.retrieve("nội dung")
    assert result["channels"]["exact_reference"] == []
    assert result["channels"]["dense"]
    assert result["channels"]["bm25"]


def test_b0_pipeline_semantic_query_without_explicit_references(indexed_b0):
    index_dir, _, _ = indexed_b0
    result = _pipeline(index_dir).retrieve("nội dung")

    assert result["query_plan"]["explicit_document_refs"] == []
    assert result["query_plan"]["explicit_provision_refs"] == []
    assert result["channels"]["exact_reference"] == []
    assert result["channels"]["dense"]
    assert result["channels"]["bm25"]
    assert result["fused_candidates"]


def test_b0_pipeline_rejects_tampered_unit_hash(indexed_b0):
    index_dir, units_path, _ = indexed_b0
    units_path.write_text(units_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(B0PipelineError, match="checksum|hash"):
        _pipeline(index_dir)


def test_b0_pipeline_accepts_arbitrary_b0_bundle_manifest_name(indexed_b0):
    index_dir, units_path, _ = indexed_b0
    dense_manifest_path = index_dir / "dense/dense_manifest.json"
    dense_manifest = json.loads(dense_manifest_path.read_text(encoding="utf-8"))
    old_bundle_path = units_path.parent / "input_manifest.json"
    new_bundle_path = units_path.parent / "b0_dense_owner_input_manifest.json"
    old_bundle_path.rename(new_bundle_path)
    bundle = dense_manifest["inputs"].pop(old_bundle_path.name)
    bundle["path"] = new_bundle_path.resolve().as_posix()
    bundle["sha256"] = hashlib.sha256(new_bundle_path.read_bytes()).hexdigest()
    dense_manifest["inputs"][new_bundle_path.name] = bundle
    _write_json(dense_manifest_path, dense_manifest)

    result = _pipeline(index_dir).retrieve("nội dung")

    assert result["channels"]["dense"]


@pytest.mark.parametrize("input_name", ["run.json", "coverage_report.json"])
def test_b0_pipeline_rejects_tampered_b0_input_binding(indexed_b0, input_name):
    index_dir, _, _ = indexed_b0
    dense_manifest_path = index_dir / "dense/dense_manifest.json"
    dense_manifest = json.loads(dense_manifest_path.read_text(encoding="utf-8"))
    dense_manifest["inputs"][input_name]["sha256"] = "0" * 64
    _write_json(dense_manifest_path, dense_manifest)

    with pytest.raises(B0PipelineError, match="dense index"):
        _pipeline(index_dir)


def test_b0_pipeline_rejects_sparse_row_mapping(indexed_b0):
    index_dir, _, _ = indexed_b0
    mapping_path = index_dir / "sparse/row_id_to_unit_id.json"
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    mapping["unit_ids"][0] = "tampered"
    _write_json(mapping_path, mapping)

    with pytest.raises(B0PipelineError, match="checksum|mapping"):
        _pipeline(index_dir)


def test_b0_pipeline_rejects_units_without_window_coordinates(indexed_b0):
    index_dir, units_path, _ = indexed_b0
    rows = [json.loads(line) for line in units_path.read_text(encoding="utf-8").splitlines()]
    for row in rows:
        for field in ("window_index", "word_start", "word_end", "total_words"):
            row.pop(field)
    units_sha = _write_rows(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)

    metadata_dir = index_dir / "metadata"
    catalog_path = index_dir.parents[4] / "data/interim/expand/catalog/2026-09-04/expanded.json"
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    build_sparse_index(units_path, metadata_dir, index_dir / "sparse", "expand")
    shutil.rmtree(index_dir / "dense")
    _build_b0_dense_index(index_dir, units_path)

    with pytest.raises(B0PipelineError, match="window|ARTICLE"):
        _pipeline(index_dir)


def test_b0_pipeline_resolves_only_hash_identical_canonical_corpus(tmp_path, monkeypatch):
    inputs, canonical_dir = _b0_fixture(tmp_path)
    staging_dir = canonical_dir / "remediation_2026-09-26_full"
    run = build_b0_articles(*inputs, staging_dir)
    assert run["status"] == "SUCCEEDED"
    canonical_dir.mkdir(parents=True, exist_ok=True)
    for name in (
        "b0_article_versions.jsonl",
        "logical_retrieval_units.jsonl",
        "source_coverage.jsonl",
        "coverage_report.json",
        "run.json",
    ):
        shutil.copy2(staging_dir / name, canonical_dir / name)

    units_path = staging_dir / "logical_retrieval_units.jsonl"
    index_dir = tmp_path / "artifacts/indexes/expand/2026-09-04/b0"
    metadata_dir = index_dir / "metadata"
    build_metadata_index(units_path, inputs[0], metadata_dir, "expand")
    build_sparse_index(units_path, metadata_dir, index_dir / "sparse", "expand")
    dense_model = _FakeSentenceTransformer()
    dense_model_loads = []

    def load_dense_model(_revision):
        dense_model_loads.append(True)
        return dense_model

    monkeypatch.setattr(dense_retrieval, "_load_model", load_dense_model)
    _build_b0_dense_index(index_dir, units_path)
    monkeypatch.setattr(b0_pipeline, "B0Reranker", _FakeReranker)
    manifest_paths = [
        metadata_dir / "index_manifest.json",
        index_dir / "sparse/sparse_manifest.json",
        index_dir / "dense/dense_manifest.json",
    ]
    manifest_bytes = [path.read_bytes() for path in manifest_paths]

    shutil.rmtree(staging_dir)
    pipeline = _pipeline(index_dir)
    result = pipeline.retrieve("01/2025/TT-X Điều 1")
    assert result["fused_candidates"]
    assert result["index_input_hashes"]["declared_corpus_path"] == units_path.as_posix()
    assert (
        result["index_input_hashes"]["resolved_corpus_path"]
        == (canonical_dir / "logical_retrieval_units.jsonl").as_posix()
    )
    assert [path.read_bytes() for path in manifest_paths] == manifest_bytes
    loaded_models = len(dense_model_loads)

    canonical_units = canonical_dir / "logical_retrieval_units.jsonl"
    canonical_units.write_text(canonical_units.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(B0PipelineError, match="hash|checksum"):
        _pipeline(index_dir)
    assert len(dense_model_loads) == loaded_models


def test_b0_pipeline_signature_cli_budget_and_entrypoint():
    assert b0_pipeline._DEFAULT_INDEX_DIR == Path(
        "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01"
    )
    signature = inspect.signature(B0Pipeline)
    assert "context_token_budget" in signature.parameters
    assert signature.parameters["index_dir"].default == b0_pipeline._DEFAULT_INDEX_DIR
    with pytest.raises(B0PipelineError, match="context_token_budget"):
        B0Pipeline("unused", context_token_budget=0, context_tokenizer=_WhitespaceTokenizer())

    with pytest.raises(SystemExit) as error:
        main(["câu hỏi"])
    assert error.value.code == 2
    with pytest.raises(SystemExit) as help_result:
        main(["--help"])
    assert help_result.value.code == 0

    import tomllib

    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert (
        project["project"]["scripts"]["labor-law-retrieve-b0"]
        == "labor_law_rag.retrieval.b0_pipeline:main"
    )


def test_b0_uses_shared_query_aliases_without_changing_its_index(indexed_b0):
    from labor_law_rag.retrieval.query_compiler import document_aliases_sha256

    index_dir, _, _ = indexed_b0
    pipeline = _pipeline(index_dir)
    original_aliases = dict(pipeline.document_aliases)
    aliases = {"01/1998/TTLT-X": ["Thông tư liên tịch về chương trình việc làm"]}
    result = pipeline.retrieve(
        "Thông tư liên tịch về chương trình việc làm quy định những gì?",
        document_aliases=aliases,
    )

    assert result["query_plan"]["explicit_document_refs"][0]["number"] == "01/1998/TTLT-X"
    assert result["query_compiler"]["document_aliases_sha256"] == document_aliases_sha256(aliases)
    assert pipeline.document_aliases == original_aliases
    assert result["channels"]["exact_reference"] == []
