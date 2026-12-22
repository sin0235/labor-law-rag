"""Giữ mẫu số và đơn vị Điều nhất quán khi hợp nhất hai hệ thống."""

import pytest

from scripts.evaluation.score_fair_native_eval import score_rows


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


def _variant_rows(variants, labels):
    return [
        {
            "system": variant.split("_")[0],
            "variant": variant,
            "query_id": item["query_id"],
            "run_status": "COMPLETED",
            "retrieval": {
                stage: item["relevant_articles"] for stage in ("pre_rerank", "post_rerank")
            },
        }
        for variant in variants
        for item in labels
    ]


def test_scores_arbitrary_variant_pairs_without_changing_default_key():
    labels = [
        {"query_id": "a", "relevant_articles": ["law::article:1"]},
        {"query_id": "b", "relevant_articles": ["law::article:2"]},
    ]
    families = [{"query_ids": ["a"]}, {"query_ids": ["b"]}]
    variants = ("B0", "B0_NOPRIORITY", "C1", "C1_NOGRAPH")
    rows = _variant_rows(variants, labels)
    summary, scored = score_rows(
        rows, labels, families, variants=variants, pairs=(("C1", "B0"), ("C1", "C1_NOGRAPH"))
    )
    deltas = summary["paired_deltas"]["post_rerank"]["mrr_at_10"]
    assert set(deltas) == {"c1_minus_b0", "c1_minus_c1_nograph"}
    assert set(deltas["c1_minus_b0"]) == {"delta", "paired_family_bootstrap_ci95"}
    assert summary["run_failures"] == dict.fromkeys(variants, 0)
    assert len(scored) == 8


def test_variant_scoring_rejects_missing_duplicate_or_unknown_pair():
    labels = [{"query_id": "a", "relevant_articles": ["law::article:1"]}]
    families = [{"query_ids": ["a"]}]
    variants = ("B0", "C1_NOGRAPH")
    rows = _variant_rows(variants, labels)
    with pytest.raises(ValueError, match="đủ"):
        score_rows(rows[:-1], labels, families, variants=variants, pairs=(("C1_NOGRAPH", "B0"),))
    with pytest.raises(ValueError, match="đủ"):
        score_rows(
            [*rows, rows[0]], labels, families, variants=variants, pairs=(("C1_NOGRAPH", "B0"),)
        )
    with pytest.raises(ValueError, match="cặp"):
        score_rows(rows, labels, families, variants=variants, pairs=(("C1", "B0"),))


def test_default_call_keeps_legacy_delta_shape():
    labels = [{"query_id": "a", "relevant_articles": ["law::article:1"]}]
    summary, _ = score_rows(_variant_rows(("B0", "C1"), labels), labels, [{"query_ids": ["a"]}])
    assert set(summary["paired_deltas"]["post_rerank"]["mrr_at_10"]) == {
        "c1_minus_b0",
        "paired_family_bootstrap_ci95",
    }
