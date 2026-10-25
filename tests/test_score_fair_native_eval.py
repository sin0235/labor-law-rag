"""Giữ mẫu số và đơn vị Điều nhất quán khi hợp nhất hai hệ thống."""

import pytest

from scripts.score_fair_native_eval import score_rows


def test_scores_deduplicate_articles_and_keep_failures():
    labels = [
        {"query_id": "a", "relevant_articles": ["law::article:1"]},
        {"query_id": "b", "relevant_articles": ["law::article:2"]},
    ]
    families = [{"query_ids": ["a", "b"]}]
    rows = []
    for system in ("B0", "C1"):
        for qid in ("a", "b"):
            failed = system == "C1" and qid == "b"
            checkpoint = ["wrong", "wrong", labels[0 if qid == "a" else 1]["relevant_articles"][0]]
            rows.append(
                {
                    "system": system,
                    "query_id": qid,
                    "run_status": "RUN_FAILURE" if failed else "COMPLETED",
                    "retrieval": {stage: checkpoint for stage in ("pre_rerank", "post_rerank")},
                }
            )
    summary, scored = score_rows(rows, labels, families)
    metric = summary["metrics"]["post_rerank"]
    assert metric["article_recall_at_10"]["B0"]["query_macro"] == 1
    assert metric["article_recall_at_10"]["C1"]["query_macro"] == 0.5
    assert metric["mrr_at_10"]["B0"]["query_macro"] == 0.5
    assert summary["run_failures"] == {"B0": 0, "C1": 1}
    assert len(scored) == 4
    with pytest.raises(ValueError, match="đủ"):
        score_rows(rows[:-1], labels, families)
    with pytest.raises(ValueError, match="Family"):
        score_rows(rows, labels, [{"query_ids": ["a"]}])
