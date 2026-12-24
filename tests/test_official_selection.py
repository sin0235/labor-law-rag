"""Hàm chọn bằng chứng trong ngân sách token (`official/selection.py`)."""

import pytest

from labor_law_rag.official.evidence_selection.selection import (
    Candidate,
    equivalence_map,
    pack_greedy,
    pack_prefix,
    rank_candidates,
)


def _cands(*tokens):
    return [Candidate(chr(97 + i), f"u{i}", 10.0 - i, t) for i, t in enumerate(tokens)]


def _articles(selection):
    return [c.article for c in selection.items]


def _rank(pool, scores, mask=()):
    return rank_candidates(
        pool, scores, {a: f"u-{a}" for a in pool}, {f"u-{a}": 1 for a in pool}, mask
    )


def test_rank_ties_keep_pool_order():
    ranked = _rank(["a", "b", "c"], {"a": 1.0, "b": 2.0, "c": 2.0})
    assert [c.article for c in ranked] == ["b", "c", "a"]
    assert ranked[0] == Candidate("b", "u-b", 2.0, 1)


def test_rank_drops_masked_without_score():
    ranked = _rank(["a", "b"], {"b": 1.0}, mask=["a"])
    assert [c.article for c in ranked] == ["b"]


@pytest.mark.parametrize(
    ("scores", "unit_of", "tokens_of", "key"),
    [
        ({}, {"a": "u"}, {"u": 1}, "a"),
        ({"a": 1.0}, {}, {"u": 1}, "a"),
        ({"a": 1.0}, {"a": "u"}, {}, "u"),
    ],
)
def test_rank_missing_score_unit_or_tokens_raises(scores, unit_of, tokens_of, key):
    with pytest.raises(ValueError, match=key):
        rank_candidates(["a"], scores, unit_of, tokens_of)


def test_rank_duplicate_article_raises():
    with pytest.raises(ValueError, match="lặp"):
        _rank(["a", "a"], {"a": 1.0})


def test_equivalence_map_symmetric_not_transitive():
    rows = [{"a": "x", "b": "y"}, {"a": "y", "b": "z"}, {"a": "w", "b": "w"}]
    assert equivalence_map(rows) == {"x": {"y"}, "y": {"x", "z"}, "z": {"y"}}


def test_prefix_stops_at_first_overflow():
    selection = pack_prefix(_cands(3, 5, 1), budget=4)
    assert _articles(selection) == ["a"]
    assert selection.skipped == (("b", "OVER_BUDGET"),)
    assert selection.token_count == 3


def test_greedy_skips_overflow_and_continues():
    selection = pack_greedy(_cands(3, 5, 1), budget=4)
    assert _articles(selection) == ["a", "c"]
    assert selection.skipped == (("b", "OVER_BUDGET"),)
    assert selection.token_count == 4


def test_greedy_skips_equivalent():
    # "b" tương đương "a" và cũng quá ngân sách: lý do tương đương được kiểm trước
    selection = pack_greedy(_cands(3, 50, 1), budget=4, equivalents={"b": {"a"}, "a": {"b"}})
    assert _articles(selection) == ["a", "c"]
    assert selection.skipped == (("b", "EQUIVALENT"),)


def test_oversized_first_item():
    assert pack_prefix(_cands(9, 1), budget=4).items == ()
    assert _articles(pack_greedy(_cands(9, 1), budget=4)) == ["b"]


def test_exact_budget_is_accepted():
    assert _articles(pack_prefix(_cands(3, 1), budget=4)) == ["a", "b"]
    assert _articles(pack_greedy(_cands(3, 1), budget=4)) == ["a", "b"]


@pytest.mark.parametrize("pack", [pack_prefix, pack_greedy])
def test_max_articles_and_unlimited_budget(pack):
    selection = pack(_cands(1000, 1000, 1000), budget=None, max_articles=2)
    assert _articles(selection) == ["a", "b"]
    assert selection.skipped == ()
    assert len(pack(_cands(1, 1, 1), budget=None).items) == 3


@pytest.mark.parametrize("pack", [pack_prefix, pack_greedy])
@pytest.mark.parametrize(("budget", "max_articles"), [(0, None), (-1, None), (4, 0)])
def test_non_positive_limits_raise(pack, budget, max_articles):
    with pytest.raises(ValueError, match="lớn hơn 0"):
        pack(_cands(1), budget=budget, max_articles=max_articles)


def _ref(article, tokens):
    return Candidate(article, f"u-{article}", None, tokens, "reference")


def test_greedy_adds_references_right_after_anchor():
    selection = pack_greedy(_cands(1, 1, 1), budget=3, expansions={"a": [_ref("r", 1)]})
    assert _articles(selection) == ["a", "r", "b"]
    assert [c.source for c in selection.items] == ["rerank", "reference", "rerank"]
    assert selection.token_count == 3
    assert selection.skipped == (("c", "OVER_BUDGET"),)


def test_reference_already_ranked_is_not_duplicated():
    selection = pack_greedy(_cands(1, 1, 1), budget=None, expansions={"a": [_ref("c", 1)]})
    assert _articles(selection) == ["a", "c", "b"]
    assert selection.skipped == ()


def test_references_of_unselected_anchor_are_ignored():
    selection = pack_greedy(_cands(9, 1), budget=4, expansions={"a": [_ref("r", 1)]})
    assert _articles(selection) == ["b"]


def test_references_respect_limits_and_equivalence():
    refs = {"a": [_ref("big", 9), _ref("same", 1), _ref("r", 1), _ref("s", 1)]}
    selection = pack_greedy(
        _cands(1), budget=5, max_articles=2, equivalents={"same": {"a"}}, expansions=refs
    )
    assert _articles(selection) == ["a", "r"]
    assert selection.skipped == (("big", "OVER_BUDGET"), ("same", "EQUIVALENT"))


def test_anchor_pulled_in_early_still_expands():
    expansions = {"a": [_ref("b", 1)], "b": [_ref("r", 1)]}
    selection = pack_greedy(_cands(1, 1, 1), budget=None, expansions=expansions)
    assert _articles(selection) == ["a", "b", "r", "c"]


def test_rejected_article_is_recorded_once():
    selection = pack_greedy(_cands(3, 3), budget=4, expansions={"a": [_ref("b", 3)]})
    assert selection.skipped == (("b", "OVER_BUDGET"),)


def test_candidate_units_default_to_scored_unit():
    assert Candidate("a", "u", 1.0, 1).units == ("u",)


def test_greedy_uses_fallback_when_candidate_too_large():
    small = Candidate("a", "u1", 1.0, 2)
    big = Candidate("a", "u1", 1.0, 9, parts=("u0", "u1"), fallback=small)
    selection = pack_greedy([big], budget=4)
    assert selection.items == (small,) and selection.token_count == 2
    assert selection.skipped == ()
