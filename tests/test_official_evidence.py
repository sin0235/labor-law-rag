"""Selected evidence chính thức của corpus v2 (`official/evidence.py`)."""

import pytest

from labor_law_rag.official.evidence_selection.context_expand import ArticleIndex
from labor_law_rag.official.evidence_selection.evidence import (
    ANSWERING,
    OFFICIAL,
    SelectorConfig,
    select_evidence,
)
from labor_law_rag.official.evidence_selection.selection import Candidate


def _unit(article, raw="", valid_to=None):
    doc, label = article.split(":")
    return {
        "unit_id": f"{article}#0",
        "provision_id": f"{doc}:article:{label}",
        "doc_id": doc,
        "part": 0,
        "heading": "",
        "text_raw": raw,
        "valid_from": "2000-01-01",
        "valid_to": valid_to,
    }


INDEX = ArticleIndex.from_units(
    [
        _unit("d:1", "xem Điều 3 Nghị định này và Điều 4 Nghị định này"),
        _unit("d:2", "xem Điều 5 Nghị định này"),
        _unit("d:3"),
        _unit("d:4", valid_to="2001-01-01"),
        _unit("d:5"),
    ],
    docs={"d"},
)
RANKED = [Candidate("d:1", "d:1#0", 0.9, 1), Candidate("d:2", "d:2#0", 0.8, 1)]
TOKENS = {f"d:{i}#0": 1 for i in range(1, 6)}


def _select(config, mask=()):
    return select_evidence(RANKED, INDEX, TOKENS, {}, "2020-01-01", mask, config)


def test_official_config_is_locked():
    assert OFFICIAL == SelectorConfig(budget=4096, reference_anchors=15, dedupe=True)


def test_adds_live_references_of_top_anchors_only():
    out = _select(SelectorConfig(budget=10, reference_anchors=1))
    assert [c.article for c in out.items] == ["d:1", "d:3", "d:2"]
    assert [c.source for c in out.items] == ["rerank", "reference", "rerank"]
    assert out.items[1] == Candidate("d:3", "d:3#0", None, 1, "reference")


def test_zero_anchors_and_mask():
    assert [c.article for c in _select(SelectorConfig(10, 0)).items] == ["d:1", "d:2"]
    masked = _select(SelectorConfig(10, 2), mask=["d:3"])
    assert [c.article for c in masked.items] == ["d:1", "d:2", "d:5"]


def test_ranked_reference_keeps_reranked_unit():
    ranked = [*RANKED, Candidate("d:3", "d:3#7", 0.1, 2)]
    out = select_evidence(ranked, INDEX, TOKENS, {}, "2020-01-01", (), SelectorConfig(10, 1))
    assert out.items[1] == Candidate("d:3", "d:3#7", 0.1, 2, "reference")


def test_dedupe_can_be_turned_off():
    equivalents = {"d:2": {"d:1"}, "d:1": {"d:2"}}
    on = select_evidence(RANKED, INDEX, TOKENS, equivalents, None, (), SelectorConfig(10, 0))
    off = select_evidence(
        RANKED, INDEX, TOKENS, equivalents, None, (), SelectorConfig(10, 0, dedupe=False)
    )
    assert [c.article for c in on.items] == ["d:1"]
    assert [c.article for c in off.items] == ["d:1", "d:2"]


def _long_index():
    parts = [{**_unit("d:1"), "unit_id": f"d:1#{i}", "part": i} for i in range(3)]
    return ArticleIndex.from_units([*parts, _unit("d:2")], docs={"d"})


def _full(budget, full_articles):
    ranked = [Candidate("d:1", "d:1#1", 0.9, 2), Candidate("d:2", "d:2#0", 0.8, 1)]
    tokens = {"d:1#0": 3, "d:1#1": 2, "d:1#2": 4, "d:2#0": 1}
    config = SelectorConfig(budget, 0, True, full_articles)
    return select_evidence(ranked, _long_index(), tokens, {}, None, (), config)


def test_official_config_keeps_single_unit():
    assert OFFICIAL.full_articles == 0


def test_full_articles_takes_every_live_part_in_order():
    first, second = _full(10, 1).items
    assert first.units == ("d:1#0", "d:1#1", "d:1#2")
    assert first.tokens == 9 and first.unit_id == "d:1#1"
    assert second.units == ("d:2#0",)


def test_full_article_over_budget_falls_back_to_reranked_unit():
    first, _ = _full(5, 1).items
    assert first.units == ("d:1#1",) and first.tokens == 2


def test_full_article_fallback_counts_remaining_budget():
    ranked = [Candidate("d:2", "d:2#0", 0.9, 1), Candidate("d:1", "d:1#1", 0.8, 2)]
    tokens = {"d:1#0": 3, "d:1#1": 2, "d:1#2": 4, "d:2#0": 1}
    out = select_evidence(
        ranked, _long_index(), tokens, {}, None, (), SelectorConfig(9, 0, True, 2)
    )
    assert [c.units for c in out.items] == [("d:2#0",), ("d:1#1",)]
    assert out.token_count == 3


def test_answering_config_is_locked():
    assert ANSWERING == SelectorConfig(16384, 15, True, 10)


def test_full_article_missing_from_index_raises():
    ranked = [Candidate("z:1", "z:1#0", 0.9, 1)]
    with pytest.raises(ValueError, match="chỉ mục"):
        select_evidence(ranked, INDEX, TOKENS, {}, None, (), SelectorConfig(10, 0, True, 1))
