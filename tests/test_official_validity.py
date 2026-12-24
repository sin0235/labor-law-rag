from labor_law_rag.official.corpus.validity import document_validity, in_force


def _doc(code, eff_from="2003-01-01T00:00:00", eff_to=None):
    return {"effStatus": {"code": code}, "effFrom": eff_from, "effTo": eff_to}


def test_ended_document_uses_official_end_date_exclusive():
    v = document_validity(_doc("HHL", eff_to="2007-01-15T00:00:00"))
    assert in_force(v, "2006-12-31") is True
    assert in_force(v, "2007-01-15") is False
    assert in_force(v, "2002-12-31") is False


def test_open_ended_statuses_are_in_force_without_end_bound():
    for code in ("CHL", "HHL1P", None):
        v = document_validity(_doc(code))
        assert v["end_known"] and in_force(v, "2026-11-18") is True


def test_ended_without_date_is_open_but_flagged():
    v = document_validity(_doc("HHL"))
    assert v["end_known"] is False
    assert in_force(v, "2020-01-01") is True
    assert in_force(v, "2002-01-01") is False
