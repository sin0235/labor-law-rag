"""Bootstrap ghép cặp theo câu, dùng khi family quá ít để resample."""

import json

import pytest

from scripts.evaluation.score_paired_by_query import main, paired_bootstrap


def test_constant_difference_has_degenerate_interval_and_is_reproducible():
    a = {f"q{i}": 1.0 for i in range(10)}
    b = {f"q{i}": 0.0 for i in range(10)}
    result = paired_bootstrap(a, b)
    assert result == {"n": 10, "mean_diff": 1.0, "ci95": [1.0, 1.0]}
    mixed = {f"q{i}": float(i % 2) for i in range(10)}
    assert paired_bootstrap(mixed, b, seed=7) == paired_bootstrap(mixed, b, seed=7)


def test_identical_scores_give_zero_difference_with_interval_containing_zero():
    scores = {f"q{i}": i / 10 for i in range(10)}
    result = paired_bootstrap(scores, dict(scores))
    assert result["mean_diff"] == 0 and result["ci95"] == [0, 0]


def test_interval_brackets_mean_for_noisy_differences():
    a = {f"q{i}": float(i % 3 == 0) for i in range(60)}
    b = {f"q{i}": float(i % 5 == 0) for i in range(60)}
    result = paired_bootstrap(a, b)
    low, high = result["ci95"]
    assert low <= result["mean_diff"] <= high and low < high


def test_rejects_different_query_sets_empty_input_and_few_draws():
    with pytest.raises(ValueError, match="cùng tập"):
        paired_bootstrap({"a": 1.0}, {"b": 1.0})
    with pytest.raises(ValueError, match="rỗng"):
        paired_bootstrap({}, {})
    with pytest.raises(ValueError, match="draws"):
        paired_bootstrap({"a": 1.0}, {"a": 0.0}, draws=10)


def test_main_reports_every_pair_stage_and_metric(tmp_path):
    rows = [
        {
            "system": system,
            "query_id": f"q{i}",
            "run_status": "COMPLETED",
            **{
                stage: {"article_recall_at_10": float(system == "C1" or i % 2), "mrr_at_10": 0.5}
                for stage in ("pre_rerank", "post_rerank")
            },
        }
        for system in ("B0", "C1")
        for i in range(10)
    ]
    scored = tmp_path / "scored.jsonl"
    scored.write_text("".join(json.dumps(row) + "\n" for row in rows))
    out = tmp_path / "out"

    summary = main(["--scored", str(scored), "--pairs", "C1:B0", "--output", str(out)])

    entry = summary["pairs"]["c1_minus_b0"]["post_rerank"]["article_recall_at_10"]
    assert entry["n"] == 10 and entry["mean_diff"] == 0.5
    assert summary["unit"] == "query" and (out / "summary.json").exists()
    with pytest.raises(ValueError, match="trùng"):
        scored.write_text(scored.read_text() + json.dumps(rows[0]) + "\n")
        main(["--scored", str(scored), "--pairs", "C1:B0", "--output", str(tmp_path / "o2")])


def test_group_filter_keeps_only_matching_queries_and_hyphenated_systems(tmp_path):
    def row(system, qid, epoch, recall):
        metrics = {"article_recall_at_10": recall, "mrr_at_10": recall}
        return {
            "system": system,
            "query_id": qid,
            "gold_epoch": epoch,
            "current_detail": None,
            "pre_rerank": metrics,
            "post_rerank": metrics,
        }

    queries = [(f"c{i}", "CURRENT") for i in range(45)] + [(f"s{i}", "STALE") for i in range(5)]
    rows = [
        row(system, qid, epoch, recall)
        for qid, epoch in queries
        for system, recall in (("C1", 1.0), ("C1-BM25", 0.0 if epoch == "CURRENT" else 1.0))
    ]
    scored = tmp_path / "scored.jsonl"
    scored.write_text("".join(json.dumps(r) + "\n" for r in rows))
    summary = main(
        [
            "--scored",
            str(scored),
            "--pairs",
            "C1:C1-BM25",
            "--group",
            "CURRENT",
            "--output",
            str(tmp_path / "out"),
        ]
    )
    result = summary["pairs"]["c1_minus_c1-bm25"]["post_rerank"]["article_recall_at_10"]
    assert summary["group"] == "CURRENT" and result["n"] == 45 and result["mean_diff"] == 1.0
