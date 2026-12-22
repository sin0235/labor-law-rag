"""Kiểm phép chấm top 10 Điều và checkpoint của mẫu không sinh câu trả lời."""

import gzip
import json

import pytest

from scripts.evaluation.evaluate_retrieval_only import run_queries, score_checkpoints


def test_recall_deduplicates_articles_and_keeps_failure():
    labels = {"q": {"source_article_keys": ["DOC::article:12"]}}
    rows = [
        {
            "system": "B0",
            "query_id": "q",
            "run_status": "COMPLETED",
            "retrieval": {
                "pre_rerank": ["DOC::article:1"] * 20 + [f"DOC::article:{i}" for i in range(2, 13)],
                "post_rerank": ["DOC::article:12"] * 20,
            },
        },
        {
            "system": "C1",
            "query_id": "q",
            "run_status": "RUN_FAILURE",
            "retrieval": {
                "pre_rerank": ["DOC::article:12"],
                "post_rerank": ["DOC::article:12"],
            },
        },
    ]
    result = score_checkpoints(rows, labels, ["q"])
    assert result["systems"]["B0"]["article_recall_pre_rerank@10"] == {"value": 0, "denominator": 1}
    assert result["systems"]["B0"]["article_recall_post_rerank@10"]["value"] == 1
    assert result["systems"]["C1"]["article_recall_post_rerank@10"] == {
        "value": 0,
        "denominator": 1,
    }
    with pytest.raises(ValueError, match="thiếu, trùng"):
        score_checkpoints([rows[0], rows[0]], labels, ["q"])


def test_checkpoint_preserves_compressed_trace_and_failure(tmp_path):
    unit = {
        "unit_id": "u",
        "source_entity_id": "v",
        "unit_type": "PROVISION_VERSION",
        "document": {"number": "DOC"},
        "structure": {"path": ["ARTICLE:12"]},
    }

    class Pipeline:
        def __init__(self, fail):
            self.fail = fail

        def retrieve(self, question, **options):
            if self.fail:
                raise RuntimeError("Lỗi mẫu")
            return {
                "status": "RETRIEVAL_COMPLETE",
                "eligibility": {"proof": "giữ nguyên"},
                "fused_candidates": [{"unit_id": "u", "source_entity_id": "v"}],
                "reranked_candidates": [{"unit_id": "u", "source_entity_id": "v"}],
            }

    receipt = run_queries(
        {"B0": Pipeline(False), "C1": Pipeline(True)},
        [("main", {"query_id": "q", "question": "Câu thật"})],
        tmp_path,
        {},
        None,
        {"B0": [unit], "C1": [unit]},
    )
    assert receipt["completed"] == receipt["failed"] == 1
    rows = [json.loads(line) for line in (tmp_path / "retrieval_results.jsonl").open()]
    with gzip.open(tmp_path / "retrieval_traces.jsonl.gz", "rt") as stream:
        raw = [json.loads(line) for line in stream]
    assert raw[0]["result"]["eligibility"] == {"proof": "giữ nguyên"}
    assert "eligibility" not in rows[0]["result"]
    assert rows[0]["retrieval"]["post_rerank"] == ["DOC::article:12"]
    assert rows[1]["run_status"] == "RUN_FAILURE"
    assert all(row["generation_evaluated"] is False for row in rows)


def test_query_without_source_article_stays_in_coverage_not_recall_denominator():
    labels = {
        "q": {"source_article_keys": ["DOC::article:1"]},
        "no-article": {"source_article_keys": []},
    }
    rows = [
        {
            "query_id": qid,
            "system": system,
            "run_status": "COMPLETED",
            "retrieval": {"pre_rerank": [], "post_rerank": ["DOC::article:1"]},
        }
        for system in ("B0", "C1")
        for qid in labels
    ]
    scores = score_checkpoints(rows, labels, list(labels))
    assert scores["query_count"] == 2
    assert len(scores["per_query"]) == 4
    assert scores["systems"]["C1"]["article_recall_post_rerank@10"] == {
        "value": 1,
        "denominator": 1,
    }
    assert all(
        row["article_recall_post_rerank@10"] is None
        for row in scores["per_query"]
        if row["query_id"] == "no-article"
    )
