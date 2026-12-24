"""Chấm tập Điều đã chọn (`official/context_eval.py`)."""

import pytest

from labor_law_rag.official.evaluation.context_eval import evaluate_contexts, score_context


def test_score_exact_partial():
    out = score_context(["a", "x", "a"], ["a", "b"])
    assert out == {"recall": 0.5, "complete": 0.0, "n_articles": 2.0}


def test_score_credited_through_neighbor():
    out = score_context(["a", "b2"], ["a", "b"], {"b": {"b2"}})
    assert (out["recall"], out["complete"]) == (0.5, 0.0)
    assert (out["recall credited"], out["complete credited"]) == (1.0, 1.0)
    assert score_context(["a"], ["a"], {})["complete credited"] == 1.0


def test_score_empty_gold_raises():
    with pytest.raises(ValueError, match="gold"):
        score_context(["a"], [])


def _row(qid, stratum, base, new):
    return {
        "query_id": qid,
        "stratum": stratum,
        "policies": {"base": {"complete": base}, "new": {"complete": new}},
    }


def test_evaluate_overall_strata_pairs():
    rows = [
        _row("1", "single", 1.0, 1.0),
        _row("2", "multi", 0.0, 1.0),
        _row("3", "multi", 0.0, 0.0),
    ]
    out = evaluate_contexts(rows, "base")
    assert out["n"] == 3
    assert out["overall"]["base"]["complete"]["mean"] == pytest.approx(1 / 3)
    assert out["overall"]["new"]["complete"]["mean"] == pytest.approx(2 / 3)
    assert out["strata"]["multi"] == {"n": 2, "base": {"complete": 0.0}, "new": {"complete": 0.5}}
    assert list(out["pairs"]) == ["new:base"]
    pair = out["pairs"]["new:base"]["complete"]
    assert pair["diff"] == pytest.approx(1 / 3)
    assert 0.0 <= pair["lo"] <= pair["diff"] <= pair["hi"] <= 1.0


@pytest.mark.parametrize(
    ("rows", "baseline"),
    [
        ([], "base"),
        ([_row("1", "s", 0, 0), _row("1", "s", 0, 0)], "base"),
        (
            [
                _row("1", "s", 0, 0),
                {"query_id": "2", "stratum": "s", "policies": {"base": {"complete": 0}}},
            ],
            "base",
        ),
        ([_row("1", "s", 0, 0)], "missing"),
    ],
)
def test_evaluate_rejects_bad_input(rows, baseline):
    with pytest.raises(ValueError):
        evaluate_contexts(rows, baseline)


@pytest.mark.parametrize(
    "new_metrics", [{"complete": 1.0}, {"complete": 1.0, "recall": 1.0, "x": 0.0}]
)
def test_evaluate_rejects_policies_with_different_metrics(new_metrics):
    row = {
        "query_id": "q",
        "stratum": "s",
        "policies": {"base": {"complete": 1.0, "recall": 1.0}, "new": new_metrics},
    }
    with pytest.raises(ValueError, match="metric"):
        evaluate_contexts([row], "base")
