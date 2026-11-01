from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from labor_law_rag.evaluation.runtime import (
    SnapshotPipeline,
    SnapshotRuntimeError,
    build_snapshot_indexes,
)


def test_runtime_accepts_dataset_builder_contract_without_reading_gold(tmp_path, monkeypatch):
    from labor_law_rag.evaluation.dataset import build_dataset
    from labor_law_rag.evaluation.runtime import _load_runtime_dataset
    from tests.integration.test_evaluation_dataset import _fixture

    source = tmp_path / "source"
    _fixture(source)
    output = tmp_path / "dataset"
    build_dataset(source, output)
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert path.name not in {
            "labels.jsonl",
            "question.json",
            "training_candidates.jsonl",
            "dev_queries.jsonl",
        }
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    manifest, articles, units, edges = _load_runtime_dataset(output)
    assert manifest["task_mode"] == "SNAPSHOT_QA"
    assert len(articles) > 14
    assert len(units) >= len(articles)
    assert edges


def test_dense_windows_keep_original_source_text():
    from labor_law_rag.evaluation.runtime import _dense_text_windows

    text = "Đoạn gốc\n\n" + "  ".join(f"từ-{index}" for index in range(8300))
    windows = _dense_text_windows(text, FakeTokenizer(), 8192)
    assert len(windows) > 1
    assert all(window in text for window in windows)
    assert windows[0].startswith("Đoạn gốc")
    assert windows[-1].endswith("từ-8299")
    assert all(len(window.split()) <= 8192 for window in windows)


def test_dense_batches_reuse_attention_budget():
    from labor_law_rag.evaluation.runtime import _encode_documents

    encoder = FakeEncoder()
    documents = [{"text": "long " * 8192} for _ in range(7)]
    vectors = _encode_documents(documents, encoder)
    assert vectors.shape == (7, 1024)
    assert max(len(batch) for batch in encoder.calls) <= 4


def test_reference_expansion_replaces_tail_when_pool_is_full(tmp_path):
    dataset = _write_dataset(tmp_path / "dataset", article_count=110)
    encoder = FakeEncoder()
    index_dir = tmp_path / "index"
    build_snapshot_indexes(dataset, index_dir, encoder=encoder)
    pipeline = _pipeline(index_dir, "C1", encoder, FakeReranker(), FakeGenerator())
    source, target = "unit-1-article", "unit-110-article"
    pipeline.references_by_source[source] = [
        {
            "edge_id": "fixture-reference",
            "target_unit_id": target,
        }
    ]
    seeds = [f"unit-{number}-article" for number in range(1, 101)]

    pool, trace = pipeline._expand_reference_pool(seeds, [{"source_entity_id": source}])

    assert len(pool) == 100
    assert source in pool and target in pool
    assert trace["replaced_seed_ids"] == ["unit-100-article"]
    assert trace["edges_examined"] == 1


def test_b0_bm25_scores_do_not_depend_on_c1_structure(tmp_path):
    dataset = _write_dataset(tmp_path / "dataset")
    encoder = FakeEncoder()
    first = tmp_path / "first"
    build_snapshot_indexes(dataset, first, encoder=encoder)
    pipeline = _pipeline(first, "B0", encoder, FakeReranker(), FakeGenerator())
    pipeline.retrieve("Quỹ xanh")
    before = pipeline._last_retrieval_details["channels"]["bm25"]
    units = [json.loads(line) for line in (dataset / "units.jsonl").read_text().splitlines()]
    edges = [json.loads(line) for line in (dataset / "edges.jsonl").read_text().splitlines()]
    point = dict(next(unit for unit in units if unit["kind"] == "POINT"))
    point["unit_id"] = "alternate-segmentation"
    units.append(point)
    edges.append(
        {
            "edge_id": "alternate-structural",
            "edge_type": "STRUCTURAL_PARENT",
            "source_unit_id": point["parent_unit_id"],
            "target_unit_id": point["unit_id"],
            "article_key": point["article_key"],
            "source_span": {key: point[key] for key in ("start", "end", "text")},
        }
    )
    manifest = json.loads((dataset / "manifest.json").read_text())
    for name, rows in (("units.jsonl", units), ("edges.jsonl", edges)):
        digest = _jsonl(dataset / name, rows)
        manifest["runtime_inputs"][name]["sha256"] = digest
    (dataset / "manifest.json").write_text(json.dumps(manifest))
    second = tmp_path / "second"
    build_snapshot_indexes(dataset, second, encoder=encoder)
    pipeline = _pipeline(second, "B0", encoder, FakeReranker(), FakeGenerator())
    pipeline.retrieve("Quỹ xanh")
    assert before == pipeline._last_retrieval_details["channels"]["bm25"]


class FakeTokenizer:
    def encode(self, text, add_special_tokens=False):
        return list(range(len(text.split())))

    def decode(self, token_ids, **kwargs):
        return " ".join(f"token-{token_id}" for token_id in token_ids)

    def num_special_tokens_to_add(self, pair=False):
        return 0


class FakeEncoder:
    max_seq_length = 8192
    tokenizer = FakeTokenizer()

    def __init__(self):
        self.calls = []

    def encode(self, texts, **kwargs):
        if isinstance(texts, str):
            texts = [texts]
        self.calls.append(list(texts))
        vectors = np.zeros((len(texts), 1024), dtype=np.float32)
        for row_id, text in enumerate(texts):
            for token in text.casefold().split():
                bucket = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big") % 1024
                vectors[row_id, bucket] += 1
        return vectors


class FakeReranker:
    def __init__(self):
        self.calls = []

    def rerank(self, question, windows):
        self.calls.append((question, windows))
        return [{**row, "reranker_score": 1.0 - index / 1000} for index, row in enumerate(windows)]


class FakeGenerator:
    def __init__(self, *, answer="Mức trợ cấp theo quy định.", invalid_first=False, timeout=False):
        self.answer = answer
        self.invalid_first = invalid_first
        self.timeout = timeout
        self.contexts = []
        self.repairs = 0

    def count_evidence_tokens(self, context):
        return len(
            "\n\n".join(
                f"[{row['evidence_id']}]\n{row['text']}" for row in context["evidence"]
            ).split()
        )

    def generate(self, context, *, repair_feedback=None):
        if self.timeout:
            raise TimeoutError("fixture timeout")
        self.contexts.append(context)
        if repair_feedback is not None:
            self.repairs += 1
        evidence_ids = [row["evidence_id"] for row in context["evidence"]]
        if self.invalid_first and self.repairs == 0:
            evidence_ids = ["not-in-corpus"]
        return json.dumps(
            {
                "answer": self.answer,
                "explanation": "Nguồn được chọn hỗ trợ câu trả lời.",
                "evidence_ids": evidence_ids,
                "abstained": not evidence_ids,
            },
            ensure_ascii=False,
        )


def _sha256(value: str | bytes) -> str:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(raw).hexdigest()


def _jsonl(path: Path, rows: list[dict]) -> str:
    raw = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(raw, encoding="utf-8")
    return _sha256(raw)


def _write_dataset(root: Path, *, article_count=2, bad_reference_span=False):
    root.mkdir(parents=True, exist_ok=True)
    articles = []
    units = []
    edges = []
    for number in range(1, article_count + 1):
        article_key = f"law::article:{number}"
        if number == 1 and article_count == 2:
            text = (
                "Điều 1. Khoản 1. Quỹ xanh xử lý yêu cầu đơn giản; xem Điều 2 để biết mức trợ cấp."
            )
        elif number == 2 and article_count == 2:
            text = "Điều 2. Mức trợ cấp là tám tháng tiền lương."
        else:
            text = f"Điều {number}. Nội dung pháp luật mã {number}."
        source = {
            "path": f"raw/law-{number}.html",
            "sha256": "a" * 64,
            "locator": f"Điều {number}",
        }
        articles.append(
            {
                "article_key": article_key,
                "law_id": "law",
                "article_id": str(number),
                "text": text,
                "text_sha256": _sha256(text),
                "source": source,
            }
        )
        article_unit_id = f"unit-{number}-article"
        units.append(
            {
                "unit_id": article_unit_id,
                "article_key": article_key,
                "kind": "ARTICLE",
                "parent_unit_id": None,
                "text": text,
                "start": 0,
                "end": len(text),
                "heading": f"Điều {number}",
            }
        )
        if number == 1 and article_count == 2:
            clause_start = text.index("Khoản 1.")
            reference_start = text.index("Điều 2")
            clause_text = text[clause_start:]
            clause_id = "unit-1-clause"
            units.extend(
                [
                    {
                        "unit_id": clause_id,
                        "article_key": article_key,
                        "kind": "CLAUSE",
                        "parent_unit_id": article_unit_id,
                        "text": clause_text,
                        "start": clause_start,
                        "end": len(text),
                        "heading": "Khoản 1",
                    },
                    {
                        "unit_id": "unit-1-point",
                        "article_key": article_key,
                        "kind": "POINT",
                        "parent_unit_id": clause_id,
                        "text": "Quỹ xanh xử lý yêu cầu đơn giản",
                        "start": text.index("Quỹ xanh"),
                        "end": text.index("; xem"),
                        "heading": "",
                    },
                ]
            )
            edges.extend(
                [
                    {
                        "edge_id": "parent-clause",
                        "edge_type": "STRUCTURAL_PARENT",
                        "source_unit_id": article_unit_id,
                        "target_unit_id": clause_id,
                        "source_span": {
                            "start": clause_start,
                            "end": len(text),
                            "text": clause_text,
                        },
                        "article_key": article_key,
                    },
                    {
                        "edge_id": "parent-point",
                        "edge_type": "STRUCTURAL_PARENT",
                        "source_unit_id": clause_id,
                        "target_unit_id": "unit-1-point",
                        "source_span": {
                            "start": text.index("Quỹ xanh"),
                            "end": text.index("; xem"),
                            "text": "Quỹ xanh xử lý yêu cầu đơn giản",
                        },
                        "article_key": article_key,
                    },
                    {
                        "edge_id": "reference-2",
                        "edge_type": "REFERENCES",
                        "source_unit_id": clause_id,
                        "target_unit_id": "unit-2-article",
                        "source_span": {
                            "start": reference_start,
                            "end": reference_start + len("Điều 2"),
                            "text": "Điều 2" if not bad_reference_span else "Điều X",
                        },
                        "article_key": article_key,
                    },
                ]
            )

    hashes = {
        "articles.jsonl": _jsonl(root / "articles.jsonl", articles),
        "units.jsonl": _jsonl(root / "units.jsonl", units),
        "edges.jsonl": _jsonl(root / "edges.jsonl", edges),
    }
    for name, content in {
        "queries.jsonl": "not opened by the runtime\n",
        "labels.jsonl": "not opened by the runtime\n",
        "train.jsonl": "not opened by the runtime\n",
        "dev.jsonl": "not opened by the runtime\n",
        "question_source.jsonl": "not opened by the runtime\n",
    }.items():
        (root / name).write_text(content, encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "status": "FROZEN_DATASET_VERIFIED",
        "task_mode": "SNAPSHOT_QA",
        "corpus_snapshot_id": "snapshot-test-1",
        "runtime_inputs": {name: {"path": name, "sha256": value} for name, value in hashes.items()},
        "files": {
            name: {"path": name, "sha256": value}
            for name, value in {
                **hashes,
                "queries.jsonl": _sha256((root / "queries.jsonl").read_bytes()),
                "labels.jsonl": _sha256((root / "labels.jsonl").read_bytes()),
                "train.jsonl": _sha256((root / "train.jsonl").read_bytes()),
                "dev.jsonl": _sha256((root / "dev.jsonl").read_bytes()),
                "question_source.jsonl": _sha256((root / "question_source.jsonl").read_bytes()),
            }.items()
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


@pytest.fixture
def snapshot_fixture(tmp_path):
    dataset = _write_dataset(tmp_path / "dataset")
    encoder = FakeEncoder()
    generator = FakeGenerator()
    reranker = FakeReranker()
    index_dir = tmp_path / "indexes" / "snapshot-1"
    manifest = build_snapshot_indexes(dataset, index_dir, encoder=encoder)
    return dataset, index_dir, manifest, encoder, reranker, generator


def _pipeline(index_dir, system, encoder, reranker, generator, *, budget=4096):
    return SnapshotPipeline(
        index_dir,
        system,
        context_token_budget=budget,
        dense_encoder=encoder,
        reranker=reranker,
        generator=generator,
    )


def _query(question="Quỹ xanh xử lý yêu cầu đơn giản"):
    return {"query_id": "q-1", "question": question, "task_mode": "SNAPSHOT_QA"}


def test_runtime_failure_receipt_keeps_exception_chain_and_clears_on_success(snapshot_fixture):
    from labor_law_rag.generation.qa import GenerationError

    _, index_dir, _, encoder, reranker, generator = snapshot_fixture

    class FailingGenerator(FakeGenerator):
        def generate(self, context, **kwargs):
            try:
                raise RuntimeError("fixture backend failure")
            except RuntimeError as error:
                raise GenerationError("fixture generation failure") from error

    pipeline = _pipeline(index_dir, "B0", encoder, reranker, FailingGenerator())
    result = pipeline.run(_query())

    assert result["run_status"] == "RUN_FAILURE"
    assert result["reason_code"] == "RUNTIME_FAILURE"
    failure = pipeline.last_receipt["failure"]
    assert failure["exception_type"] == "GenerationError"
    assert "fixture backend failure" in failure["traceback"]
    assert "fixture generation failure" in failure["traceback"]
    assert result["retrieval"]["context"]

    pipeline.generator = generator
    assert pipeline.run(_query())["run_status"] == "COMPLETED"
    assert "failure" not in pipeline.last_receipt


def test_b0_and_c1_run_the_same_query_under_the_same_context_budget_without_gold_reads(
    tmp_path, monkeypatch
):
    dataset = _write_dataset(tmp_path / "dataset")
    original_open = Path.open

    def reject_evaluation_inputs(path, *args, **kwargs):
        if path.name in {"labels.jsonl", "train.jsonl", "dev.jsonl", "question_source.jsonl"}:
            raise AssertionError(f"không được đọc {path.name}")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", reject_evaluation_inputs)
    encoder = FakeEncoder()
    index_dir = tmp_path / "indexes" / "snapshot-1"
    build_snapshot_indexes(dataset, index_dir, encoder=encoder)
    reranker = FakeReranker()
    generator = FakeGenerator()
    b0 = _pipeline(index_dir, "B0", encoder, reranker, generator, budget=12)
    c1 = _pipeline(index_dir, "C1", encoder, reranker, generator, budget=12)

    b0_result = b0.run(_query())
    c1_result = c1.run(_query())

    assert b0_result["run_status"] == c1_result["run_status"] == "COMPLETED"
    assert (
        set(b0_result)
        == set(c1_result)
        == {
            "query_id",
            "system",
            "task_mode",
            "run_status",
            "abstained",
            "answer",
            "explanation",
            "citations",
            "retrieval",
            "latency_seconds",
            "reason_code",
        }
    )
    assert b0_result["system"] == "B0" and c1_result["system"] == "C1"
    assert b0_result["task_mode"] == c1_result["task_mode"] == "SNAPSHOT_QA"
    assert b0_result["retrieval"]["context"]
    assert c1_result["retrieval"]["context"]
    assert len(generator.contexts) == 2
    assert [context["question"] for context in generator.contexts] == [
        _query()["question"],
        _query()["question"],
    ]
    assert all(generator.count_evidence_tokens(context) <= 12 for context in generator.contexts)
    assert b0_result["citations"]
    assert all("source_sha256" in citation for citation in b0_result["citations"])


def test_c1_context_keeps_structural_ancestors_and_reference_target(snapshot_fixture):
    _, index_dir, _, encoder, reranker, generator = snapshot_fixture
    result = _pipeline(index_dir, "C1", encoder, reranker, generator).run(_query())

    cited_articles = {citation["article_key"] for citation in result["citations"]}
    cited_units = {citation["unit_id"] for citation in result["citations"]}
    context_articles = set(result["retrieval"]["context"])

    assert "law::article:1" in context_articles
    assert "law::article:2" in context_articles
    assert {"law::article:1", "law::article:2"} <= cited_articles
    assert {"unit-1-article", "unit-2-article"} <= cited_units


def test_c1_leaf_needs_only_ancestor_chapeau_not_all_siblings(snapshot_fixture):
    _, index_dir, _, encoder, reranker, generator = snapshot_fixture
    pipeline = _pipeline(index_dir, "C1", encoder, reranker, generator, budget=20)
    point = next(row for row in pipeline.documents if row["unit_id"] == "unit-1-point")
    evidence, receipt = pipeline._select_c1_context("Quỹ xanh", [point])
    assert evidence
    text = "\n".join(row["text"] for row in evidence)
    assert "Điều 1." in text and "Khoản 1." in text and "Quỹ xanh" in text
    assert "xem Điều 2" not in text
    assert receipt["token_count"] <= 20


def test_b0_does_not_expand_references_or_add_structural_units(snapshot_fixture):
    _, index_dir, _, encoder, reranker, generator = snapshot_fixture
    pipeline = _pipeline(index_dir, "B0", encoder, reranker, generator)
    result = pipeline.run(_query())

    assert result["run_status"] == "COMPLETED"
    assert pipeline.last_receipt["trace"]["graph"]["expanded_unit_ids"] == []
    assert all(citation["unit_id"] is None for citation in result["citations"])
    assert all("::window:" in row["evidence_id"] for row in generator.contexts[0]["evidence"])


def test_index_builder_rejects_malformed_reference_spans_before_encoding(tmp_path):
    dataset = _write_dataset(tmp_path / "dataset", bad_reference_span=True)
    encoder = FakeEncoder()

    with pytest.raises(SnapshotRuntimeError, match="source_span"):
        build_snapshot_indexes(dataset, tmp_path / "index", encoder=encoder)

    assert encoder.calls == []
    assert not (tmp_path / "index").exists()


def test_index_builder_rejects_overlength_input_instead_of_truncating(tmp_path):
    dataset = _write_dataset(tmp_path / "dataset", article_count=1)
    article_path = dataset / "articles.jsonl"
    article = json.loads(article_path.read_text(encoding="utf-8"))
    article["text"] = " ".join(["long"] * 8300)
    article["text_sha256"] = _sha256(article["text"])
    _jsonl(article_path, [article])
    units_path = dataset / "units.jsonl"
    unit = json.loads(units_path.read_text(encoding="utf-8"))
    unit.update(text=article["text"], end=len(article["text"]))
    _jsonl(units_path, [unit])
    manifest_path = dataset / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for name in ("articles.jsonl", "units.jsonl"):
        digest = _sha256((dataset / name).read_bytes())
        manifest["runtime_inputs"][name]["sha256"] = digest
        manifest["files"][name]["sha256"] = digest
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    index_dir = tmp_path / "index"

    result = build_snapshot_indexes(dataset, index_dir, encoder=FakeEncoder())

    assert result["counts"]["documents"] >= 2
    assert result["dense"]["max_seq_length"] == 8192


def test_index_builder_requires_a_new_output_directory(snapshot_fixture):
    dataset, index_dir, _, encoder, _, _ = snapshot_fixture

    with pytest.raises(SnapshotRuntimeError, match="output"):
        build_snapshot_indexes(dataset, index_dir, encoder=encoder)


def test_pool_limit_and_tie_order_are_stable(tmp_path):
    dataset = _write_dataset(tmp_path / "dataset", article_count=101)
    encoder = FakeEncoder()
    index_dir = tmp_path / "index"
    build_snapshot_indexes(dataset, index_dir, encoder=encoder)
    pipeline = _pipeline(index_dir, "B0", encoder, FakeReranker(), FakeGenerator())

    first = pipeline.retrieve("không có từ nào trong corpus")
    second = pipeline.retrieve("không có từ nào trong corpus")

    assert len(first["pre_rerank"]) <= 100
    assert first["pre_rerank"] == second["pre_rerank"]


def test_c1_repairs_bad_evidence_ids_once_but_b0_does_not(snapshot_fixture):
    _, index_dir, _, encoder, reranker, _ = snapshot_fixture
    c1_generator = FakeGenerator(invalid_first=True)
    c1 = _pipeline(index_dir, "C1", encoder, reranker, c1_generator)
    c1_result = c1.run(_query())
    b0_generator = FakeGenerator(invalid_first=True)
    b0 = _pipeline(index_dir, "B0", encoder, reranker, b0_generator)
    b0_result = b0.run(_query())

    assert c1_result["run_status"] == "COMPLETED"
    assert c1_generator.repairs == 1
    assert c1_result["retrieval"]["context"]
    assert c1.last_receipt["mechanical_verification"]["repair_attempts"] == 1
    assert b0_result["run_status"] == "RUN_FAILURE"
    assert b0_generator.repairs == 0
    assert b0.last_receipt["mechanical_verification"]["repair_attempts"] == 0


def test_generator_timeout_is_recorded_as_run_failure(snapshot_fixture):
    _, index_dir, _, encoder, reranker, _ = snapshot_fixture
    result = _pipeline(index_dir, "C1", encoder, reranker, FakeGenerator(timeout=True)).run(
        _query()
    )

    assert result["run_status"] == "RUN_FAILURE"
    assert result["reason_code"] == "GENERATOR_TIMEOUT"
    assert result["retrieval"]["pre_rerank"]


def test_reranker_failure_preserves_completed_retrieval_checkpoint(snapshot_fixture):
    _, index_dir, _, encoder, _, generator = snapshot_fixture

    class BrokenReranker:
        def rerank(self, *args):
            raise RuntimeError("fixture failure")

    result = _pipeline(index_dir, "C1", encoder, BrokenReranker(), generator).run(_query())
    assert result["run_status"] == "RUN_FAILURE"
    assert result["retrieval"]["pre_rerank"]
    assert result["retrieval"]["post_rerank"] == []


def test_date_in_question_is_not_treated_as_invented_legal_fact(snapshot_fixture):
    _, index_dir, _, encoder, reranker, _ = snapshot_fixture
    generator = FakeGenerator(answer="Câu hỏi nêu ngày 2026-10-16; nguồn có quy tắc trợ cấp.")
    pipeline = _pipeline(index_dir, "B0", encoder, reranker, generator)
    result = pipeline.run(_query("Câu hỏi ngày 2026-10-16: mức trợ cấp là gì?"))

    assert result["run_status"] == "COMPLETED"
    assert "legal_as_of" not in generator.contexts[0]
    assert pipeline.last_receipt["mechanical_verification"]["normative_answer_verified"] is False
    assert pipeline.last_receipt["mechanical_verification"]["scope"] == (
        "JSON_SCHEMA_EVIDENCE_IDS_CORPUS_CITATIONS"
    )


def test_c1_without_graph_does_not_expand_references(snapshot_fixture):
    _, index_dir, _, encoder, reranker, generator = snapshot_fixture
    with_graph = _pipeline(index_dir, "C1", encoder, reranker, generator)
    with_graph.run(_query())
    assert with_graph._reference_targets

    no_graph = SnapshotPipeline(
        index_dir,
        "C1",
        dense_encoder=encoder,
        reranker=reranker,
        generator=generator,
        graph_expansion=False,
    )
    no_graph.retrieve(_query()["question"])

    assert no_graph._last_retrieval_details["graph"]["expanded_unit_ids"] == []
    assert not no_graph._reference_targets
    assert no_graph._last_retrieval_details["variant"] == {
        "graph_expansion": False,
        "b0_priority": True,
    }


def test_b0_without_priority_orders_by_reranker_score_only(snapshot_fixture):
    _, index_dir, _, encoder, reranker, generator = snapshot_fixture
    pipeline = SnapshotPipeline(
        index_dir,
        "B0",
        dense_encoder=encoder,
        reranker=reranker,
        generator=generator,
        b0_priority=False,
    )
    pipeline.retrieve(_query()["question"])

    selection = pipeline._last_retrieval_details["context_selection"]
    assert selection["priority_source_ids"] == []
    assert selection["policy"] == "RERANKED_WINDOW_PACKING_V1"


def test_default_flags_keep_current_variant_trace(snapshot_fixture):
    _, index_dir, _, encoder, reranker, generator = snapshot_fixture
    pipeline = _pipeline(index_dir, "C1", encoder, reranker, generator)
    pipeline.retrieve(_query()["question"])

    assert pipeline._last_retrieval_details["variant"] == {
        "graph_expansion": True,
        "b0_priority": True,
    }


def test_variant_switches_reject_the_wrong_system(snapshot_fixture):
    _, index_dir, _, encoder, reranker, generator = snapshot_fixture
    with pytest.raises(SnapshotRuntimeError):
        SnapshotPipeline(
            index_dir,
            "B0",
            dense_encoder=encoder,
            reranker=reranker,
            generator=generator,
            graph_expansion=False,
        )
    with pytest.raises(SnapshotRuntimeError):
        SnapshotPipeline(
            index_dir,
            "C1",
            dense_encoder=encoder,
            reranker=reranker,
            generator=generator,
            b0_priority=False,
        )
