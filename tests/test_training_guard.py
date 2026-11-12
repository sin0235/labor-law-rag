from labor_law_rag.training.dense import guard_ok

BASE = {"OFFICIAL_QA": {"article_recall@10": 0.418, "recall@10": 0.114}}


def _metrics(value):
    return {"OFFICIAL_QA": {"article_recall@10": value, "recall@10": 0.2}}


def test_guard_off_always_ok():
    assert guard_ok(_metrics(0.0), BASE, "OFFICIAL_QA", "article", None, 0.02)


def test_guard_rejects_below_baseline_minus_margin():
    assert not guard_ok(_metrics(0.382), BASE, "OFFICIAL_QA", "article", 10, 0.02)
    assert guard_ok(_metrics(0.40), BASE, "OFFICIAL_QA", "article", 10, 0.02)
    assert guard_ok(_metrics(0.418), BASE, "OFFICIAL_QA", "article", 10, 0.0)


def test_guard_uses_unit_level_when_requested():
    assert guard_ok(_metrics(0.0), BASE, "OFFICIAL_QA", "unit", 10, 0.0)
