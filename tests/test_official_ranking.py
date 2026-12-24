from labor_law_rag.official.retrieval.ranking import live_articles, live_units

ARTICLE = {"a#0": "A", "a#1": "A", "b#0": "B", "c#0": "C", "d#0": "D"}
OPEN = {"valid_from": None, "valid_to": None}
VALIDITY = {
    "a#0": OPEN,
    "a#1": OPEN,
    "b#0": {"valid_from": "2010-01-01", "valid_to": "2020-01-01"},  # hết hiệu lực từ 2020
    "c#0": OPEN,
    "d#0": OPEN,
}
RANKED = ["a#0", "b#0", "a#1", "c#0", "d#0"]


def test_expired_and_masked_units_never_take_a_slot():
    assert live_units(RANKED, ARTICLE, VALIDITY, "2024-05-01", mask=["C"]) == ["a#0", "a#1", "d#0"]
    assert live_articles(RANKED, ARTICLE, VALIDITY, "2024-05-01") == ["A", "C", "D"]


def test_k_counts_distinct_articles_and_keeps_all_their_units():
    assert live_units(RANKED, ARTICLE, VALIDITY, "2024-05-01", k_articles=2) == [
        "a#0",
        "a#1",
        "c#0",
    ]
    assert live_articles(RANKED, ARTICLE, VALIDITY, "2024-05-01", k=2) == ["A", "C"]


def test_no_date_or_explicit_opt_out_keeps_expired():
    assert live_articles(RANKED, ARTICLE, VALIDITY, None) == ["A", "B", "C", "D"]
    assert live_articles(RANKED, ARTICLE, VALIDITY, "2024-05-01", filter_validity=False) == [
        "A",
        "B",
        "C",
        "D",
    ]
