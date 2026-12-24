import random

from labor_law_rag.official.evaluation.evaluate import bootstrap_ci, metrics, rrf


def test_rrf_prefers_items_ranked_high_in_both_lists():
    assert rrf([["a", "b", "c"], ["b", "a", "d"]])[:2] == ["a", "b"]
    assert rrf([["x"], ["y"]]) == ["x", "y"]


def test_metrics_recall_and_mrr_per_question():
    m = metrics([["a", "b", "c"], ["z"]], [{"b"}, {"q"}])
    assert m["R@1"] == [0.0, 0.0] and m["R@10"] == [1.0, 0.0] and m["MRR@10"] == [0.5, 0.0]


def test_bootstrap_ci_brackets_the_mean():
    mean, lo, hi = bootstrap_ci([0.0, 1.0, 1.0, 1.0], random.Random(1))
    assert lo <= mean <= hi
