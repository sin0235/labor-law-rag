import copy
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

    def rerank(self, question, windows, *, source_budget=100):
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
    run = build_b0_articles(
        inputs[0], inputs[1], inputs[2], inputs[3], inputs[4], inputs[5], inputs[6], output_dir
    )
    assert run["status"] == "SUCCEEDED"

    units_path = output_dir / "logical_retrieval_units.jsonl"
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/b0"
    metadata_dir = index_dir / "metadata"
    sparse_dir = index_dir / "sparse"
    build_metadata_index(units_path, inputs[0], metadata_dir, "expand")
    build_sparse_index(units_path, metadata_dir, sparse_dir, "expand")

    dense_model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision, _model_name: dense_model)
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


@pytest.mark.parametrize("tampered", [False, True])
def test_dense_bundle_relocation_keeps_checksum_validation(indexed_b0, tampered):
    index_dir, _units, _model = indexed_b0
    manifest_path = index_dir / "dense/dense_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    bundle = manifest["inputs"].pop("input_manifest.json")
    old_path = Path(bundle["path"])
    relocated = index_dir / "dense_input_manifest.json"
    old_path.rename(relocated)
    bundle["path"] = str(relocated)
    manifest["inputs"]["b0_dense_input_manifest.json"] = bundle
    manifest_path.write_text(json.dumps(manifest))
    if tampered:
        relocated.write_text(relocated.read_text() + " ")
        with pytest.raises(B0PipelineError, match="checksum B0 input bundle"):
            _pipeline(index_dir)
    else:
        assert _pipeline(index_dir).dense is not None


def _set_identity_number(inputs, number):
    identity_dir = inputs[2]
    documents_path = identity_dir / "documents.jsonl"
    documents = [json.loads(line) for line in documents_path.read_text().splitlines()]
    for document in documents:
        if number is None:
            document.pop("number_normalized", None)
            document.pop("number_raw", None)
        else:
            document["number_normalized"] = number
    identity_sha = _write_rows(documents_path, documents)

    identity_run_path = identity_dir / "run.json"
    identity_run = json.loads(identity_run_path.read_text())
    identity_run["output_sha256"]["documents.jsonl"] = identity_sha
    _write_json(identity_run_path, identity_run)
    for stage_dir in inputs[3:]:
        run_path = stage_dir / "run.json"
        run = json.loads(run_path.read_text())
        for name in ("identity_documents", "identity_documents.jsonl"):
            if name in run.get("inputs", {}):
                run["inputs"][name] = identity_sha
        _write_json(run_path, run)
    _refresh_b0_fixture_lineage(inputs)


@pytest.mark.parametrize("missing", ["embeddings.npy", "row_id_to_unit_id.jsonl"])
def test_b0_dense_rejects_missing_payload_checksum(indexed_b0, missing):
    index_dir, _units, _model = indexed_b0
    manifest_path = index_dir / "dense/dense_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    del manifest["output_sha256"][missing]
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(B0PipelineError, match="checksum"):
        _pipeline(index_dir)


def test_b0_pipeline_rejects_different_dense_model_revision(indexed_b0):
    index_dir, _units, _model = indexed_b0
    manifest_path = index_dir / "dense/dense_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["model"]["revision"] = "b" * 40
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(B0PipelineError, match="model revision"):
        _pipeline(index_dir)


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
    assert isinstance(pipeline.reranker, _FakeReranker)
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
    assert any(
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
    assert result["context"]["priority_source_ids"] == list(
        dict.fromkeys(
            row["source_entity_id"]
            for row in [*result["channels"]["exact_reference"], *result["channels"]["dense"][:1]]
        )
    )


@pytest.mark.parametrize(
    ("document_number", "expected_metadata_number"),
    [("14/2017/NĐ- CP", "14/2017/NĐ"), (None, None)],
)
def test_b0_pipeline_preserves_hashlocked_header_when_metadata_number_is_lossy(
    tmp_path, monkeypatch, document_number, expected_metadata_number
):
    inputs, output_dir = _b0_fixture(tmp_path)
    _set_identity_number(inputs, document_number)
    run = build_b0_articles(
        inputs[0], inputs[1], inputs[2], inputs[3], inputs[4], inputs[5], inputs[6], output_dir
    )
    assert run["status"] == "SUCCEEDED"

    units_path = output_dir / "logical_retrieval_units.jsonl"
    rows = [json.loads(line) for line in units_path.read_text().splitlines()]
    if document_number is None:
        assert rows[0]["context_header"].startswith("[DOCUMENT] KHÔNG SỐ —")
    else:
        assert rows[0]["context_header"].startswith("[DOCUMENT] 14/2017/NĐ- CP —")

    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/b0"
    metadata_dir = index_dir / "metadata"
    build_metadata_index(units_path, inputs[0], metadata_dir, "expand")
    metadata_rows = [
        json.loads(line) for line in (metadata_dir / "metadata.jsonl").read_text().splitlines()
    ]
    assert {row["document"]["number"] for row in metadata_rows} == {expected_metadata_number}
    build_sparse_index(units_path, metadata_dir, index_dir / "sparse", "expand")
    dense_model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_retrieval, "_load_model", lambda _revision, _model_name: dense_model)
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


def test_b0_does_not_reserve_context_for_weak_dense_seed(indexed_b0):
    index_dir, _units, _model = indexed_b0
    pipeline = _pipeline(index_dir)
    original = pipeline.reranker.rerank

    def weak_scores(question, windows, *, source_budget=100):
        return [
            {**row, "reranker_score": -2.0}
            for row in original(question, windows, source_budget=source_budget)
        ]

    pipeline.reranker.rerank = weak_scores
    result = pipeline.retrieve("nội dung câu hỏi chung")
    assert result["channels"]["dense"]
    assert result["context"]["priority_source_ids"] == []
    assert result["context"]["selected_windows"]
    assert all(row["reranker_score"] == -2.0 for row in result["reranked_candidates"])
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
    catalog_path = (
        index_dir.parents[5] / "data/processed/expand/2026-09-04/offline/catalog/expanded.json"
    )
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    build_sparse_index(units_path, metadata_dir, index_dir / "sparse", "expand")
    shutil.rmtree(index_dir / "dense")
    _build_b0_dense_index(index_dir, units_path)

    with pytest.raises(B0PipelineError, match="window|ARTICLE"):
        _pipeline(index_dir)


def test_b0_pipeline_rejects_missing_declared_corpus_before_loading_models(tmp_path, monkeypatch):
    inputs, canonical_dir = _b0_fixture(tmp_path)
    staging_dir = canonical_dir / "remediation_2026-09-26_full"
    run = build_b0_articles(
        inputs[0], inputs[1], inputs[2], inputs[3], inputs[4], inputs[5], inputs[6], staging_dir
    )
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
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/b0"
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
    with pytest.raises(B0PipelineError, match="hash|checksum"):
        _pipeline(index_dir)
    assert [path.read_bytes() for path in manifest_paths] == manifest_bytes
    assert dense_model_loads == []


def test_b0_pipeline_signature_cli_budget_and_entrypoint():
    signature = inspect.signature(B0Pipeline)
    assert "context_token_budget" in signature.parameters
    assert signature.parameters["index_dir"].default is inspect.Parameter.empty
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


@pytest.mark.parametrize(
    "time",
    [
        {"legal_as_of": "2020-01-01"},
        {"legal_interval": {"start": "2020-01-01", "end": "2020-12-31"}},
    ],
)
def test_b0_context_preserves_user_time_without_eligibility(indexed_b0, time):
    from labor_law_rag.generation.citations import build_b0_context
    from labor_law_rag.generation.context import prompt_messages
    from labor_law_rag.generation.verifier import validate_bound_context

    pipeline = _pipeline(indexed_b0[0])
    result = pipeline.retrieve("Điều 1 quy định gì?", **time)
    context, packet = build_b0_context(result, pipeline)
    validate_bound_context(context, packet)
    payload = json.loads(prompt_messages(context)[1]["content"])
    for evidence, node, window in zip(
        payload["evidence"],
        packet["evidence_nodes"],
        result["context"]["selected_windows"],
        strict=True,
    ):
        unit = pipeline.units_by_id[window["unit_id"]]
        assert (
            evidence["source_window"]
            == node["source_window"]
            == {field: unit[field] for field in ("word_start", "word_end", "total_words")}
        )
    for field, value in time.items():
        assert payload[field] == value
    assert "issues" not in payload and "evidence_path" not in payload
    assert "normative_retrieval_eligible" not in json.dumps(payload)


@pytest.mark.parametrize("tamper", ["coordinates", "unit_length", "node"])
def test_b0_source_window_must_match_source_unit_and_packet(indexed_b0, tamper):
    from labor_law_rag.generation.citations import CitationError, build_b0_context
    from labor_law_rag.generation.verifier import VerificationError, validate_bound_context

    pipeline = _pipeline(indexed_b0[0])
    result = pipeline.retrieve("Điều 1 quy định gì?")
    if tamper == "node":
        context, packet = build_b0_context(result, pipeline)
        packet = copy.deepcopy(packet)
        packet["evidence_nodes"][0]["source_window"]["total_words"] += 1
        with pytest.raises(VerificationError, match="source binding"):
            validate_bound_context(context, packet)
    else:
        if tamper == "coordinates":
            result["context"]["generator_context"]["evidence"][0]["source_window"][
                "total_words"
            ] += 1
        else:
            unit_id = result["context"]["selected_windows"][0]["unit_id"]
            pipeline.units_by_id[unit_id]["text_raw"] += " thêm"
        with pytest.raises(CitationError, match="source_window"):
            build_b0_context(result, pipeline)


def test_b0_cli_requires_explicit_index_before_loading_models(monkeypatch, capsys):
    monkeypatch.setattr(
        b0_pipeline, "B0Pipeline", lambda *_args, **_kwargs: pytest.fail("không được nạp model")
    )
    with pytest.raises(SystemExit) as error:
        main(["Câu hỏi", "--context-token-budget", "100"])
    assert error.value.code == 2
    assert "--index-dir" in capsys.readouterr().err


def test_b0_filter_masks_all_three_channels_and_reranker_input(indexed_b0, monkeypatch):
    index_dir, _units_path, _model = indexed_b0
    pipeline = _pipeline(index_dir)
    versions = sorted({row["source_entity_id"] for row in pipeline.metadata_rows})
    allowed = {versions[0]}
    calls = {}
    for channel in ("dense", "bm25"):
        retriever = getattr(pipeline, channel)
        original = retriever.retrieve

        def spy(query, *, _channel=channel, _original=original, **kwargs):
            calls[_channel] = kwargs
            return _original(query, **kwargs)

        retriever.retrieve = spy
    exact_retrieve = b0_pipeline.retrieve_exact_reference_seeds

    def exact_spy(query_plan, metadata_dir, **kwargs):
        calls["exact_reference"] = kwargs
        return exact_retrieve(query_plan, metadata_dir, **kwargs)

    monkeypatch.setattr(b0_pipeline, "retrieve_exact_reference_seeds", exact_spy)

    result = pipeline.retrieve("01/2025/TT-X Điều 1 nội dung", eligible_source_entity_ids=allowed)

    rows = {row["row_id"] for row in pipeline.metadata_rows if row["source_entity_id"] in allowed}
    assert all(
        calls[name]["eligible_row_ids"] == rows for name in ("dense", "bm25", "exact_reference")
    )
    for channel in result["channels"].values():
        assert {hit["source_entity_id"] for hit in channel} <= allowed
    assert isinstance(pipeline.reranker, _FakeReranker)
    assert {row["source_entity_id"] for row in pipeline.reranker.seen} <= allowed
    assert result["status"] == "RETRIEVAL_COMPLETE"


def test_b0_filter_with_no_eligible_version_returns_insufficient_evidence(indexed_b0):
    index_dir, _units_path, _model = indexed_b0
    pipeline = _pipeline(index_dir)

    result = pipeline.retrieve("01/2025/TT-X Điều 1 nội dung", eligible_source_entity_ids=set())

    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "NO_ELIGIBLE_CANDIDATES"
    assert result["reranked_candidates"] == [] and result["fused_candidates"] == []
    assert result["context"]["generator_context"]["evidence"] == []
    assert isinstance(pipeline.reranker, _FakeReranker)
    assert pipeline.reranker.seen == []


def test_b0_filter_rejects_unknown_version_ids(indexed_b0):
    index_dir, _units_path, _model = indexed_b0
    with pytest.raises(b0_pipeline.B0PipelineError, match="không có trong index"):
        _pipeline(index_dir).retrieve(
            "Điều 1", eligible_source_entity_ids={"b0-article-version:khong-co"}
        )


def test_b0_candidate_budget_200_keeps_the_default_fusion_prefix(indexed_b0):
    index_dir, _units, _model = indexed_b0
    default = _pipeline(index_dir)
    expanded = B0Pipeline(
        index_dir,
        context_token_budget=2000,
        context_tokenizer=_WhitespaceTokenizer(),
        candidate_budget=200,
    )
    assert default.candidate_budget == 100
    first = default.retrieve("Điều 10 quy định gì?", legal_as_of="2025-01-01")
    second = expanded.retrieve("Điều 10 quy định gì?", legal_as_of="2025-01-01")
    assert second["fused_candidates"][:100] == first["fused_candidates"]
    assert second["candidate_budget"] == 200


@pytest.mark.parametrize("budget", [0, True, 301])
def test_b0_rejects_invalid_candidate_budget(budget, tmp_path):
    with pytest.raises(B0PipelineError, match="candidate_budget"):
        B0Pipeline(tmp_path, context_token_budget=4096, candidate_budget=budget)
