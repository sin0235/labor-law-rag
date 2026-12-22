"""Luật gắn lại văn bản cho lần nhắc Điều bị nhãn gốc bỏ sót."""

from scripts.evaluation.rebind_source_labels import rebind, resolve_by_date

DOCUMENTS = [
    {"title": "Luật Bảo hiểm xã hội số 58/2014/QH13", "number_normalized": "58/2014/QH13"},
    {"title": "Luật Bảo hiểm xã hội số 71/2006/QH11", "number_normalized": "71/2006/QH11"},
]
CATALOG = {
    "luật bảo hiểm xã hội": [("2007-01-01", "71/2006/QH11"), ("2016-01-01", "58/2014/QH13")],
    "luật việc làm": [("2015-01-01", "38/2013/QH13")],
}


def _added(answer, published="2018-05-10"):
    # Nạp sau `scripts.rebind_source_labels`, module đó thêm `src` vào sys.path.
    from labor_law_rag.evaluation.source_evidence import derive_source_label

    case = {
        "reference_answer": answer,
        "question": "Câu hỏi",
        "query_id": "q",
        "case_checksum": "c",
        "family_id": "f",
    }
    label = derive_source_label(case, DOCUMENTS)
    return label["source_article_keys"], {
        a["article_key"]: (a["rule"], a["tier"]) for a in rebind(answer, label, published, CATALOG)
    }


def test_enumeration_inherits_document_of_last_article():
    original, added = _added("Căn cứ Khoản 1, Điều 85; Khoản 1, Điều 86 Luật BHXH năm 2014 thì")
    assert original == ["58/2014/QH13::article:86"]
    assert added == {"58/2014/QH13::article:85": ("ENUMERATION", "TEXTUAL")}


def test_alias_without_year_uses_dated_mention_in_same_answer():
    _, added = _added(
        "Theo Điều 86 Luật BHXH năm 2014 thì đóng. Khoản 2 Điều 31 Luật BHXH quy định điều kiện."
    )
    assert added == {"58/2014/QH13::article:31": ("ANTECEDENT", "TEXTUAL")}


def test_alias_without_year_falls_back_to_publication_date_as_weak_tier():
    _, added = _added("Theo Khoản 2, Điều 49 Luật Việc làm, điều kiện hưởng là")
    assert added == {"38/2013/QH13::article:49": ("PUBLICATION_DATE", "DATE")}


def test_no_guess_near_transition_or_across_sentences_or_other_documents():
    assert resolve_by_date(CATALOG["luật bảo hiểm xã hội"], "2016-03-01") is None
    assert resolve_by_date(CATALOG["luật bảo hiểm xã hội"], "2015-10-01") is None
    assert resolve_by_date(CATALOG["luật bảo hiểm xã hội"], None) is None
    _, added = _added("Theo Điều 5 thì được nghỉ. Căn cứ Điều 86 Luật BHXH năm 2014 thì")
    assert added == {}
    _, added = _added("Điều 5 Luật Bảo hiểm y tế, Điều 86 Luật BHXH năm 2014 quy định")
    assert added == {}
