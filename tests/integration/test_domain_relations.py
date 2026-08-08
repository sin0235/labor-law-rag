from labor_law_rag.cross_document.domain_relations import (
    _decision,
    _relation_context_kind,
    _slice_name,
)


def test_domain_relation_review_requires_exact_endpoint_span_and_type():
    text = "Căn cứ Luật số 12/2020/QH14. Thực hiện theo Nghị định số 34/2021/NĐ-CP."
    law_start = text.index("12/2020/QH14")
    decree_start = text.index("34/2021/NĐ-CP")
    assert _relation_context_kind(text, law_start, law_start + 13)[0] == "LEGAL_BASIS"
    assert _relation_context_kind(text, decree_start, decree_start + 15)[0] == "REFERENCES"
    incidental = "Mức lương làm căn cứ tính hưởng theo Nghị định số 34/2021/NĐ-CP."
    start = incidental.index("34/2021/NĐ-CP")
    assert _relation_context_kind(incidental, start, start + 15)[0] == "REFERENCES"
    details = "Thông tư này hướng dẫn thực hiện Nghị định số 34/2021/NĐ-CP."
    start = details.index("34/2021/NĐ-CP")
    assert _relation_context_kind(details, start, start + 15)[0] == "DETAILS_OR_GUIDES"
    quoted_title = (
        "Sửa tên Thông tư số 01/2020/TT-BNV hướng dẫn thực hiện theo Nghị định số 34/2021/NĐ-CP."
    )
    start = quoted_title.index("34/2021/NĐ-CP")
    assert _relation_context_kind(quoted_title, start, start + 15)[0] == "REFERENCES"
    wrong_endpoint = (
        "Thông tư này hướng dẫn thực hiện Nghị định số 12/2020/NĐ-CP và viện dẫn "
        "Nghị định số 34/2021/NĐ-CP."
    )
    start = wrong_endpoint.index("34/2021/NĐ-CP")
    assert _relation_context_kind(wrong_endpoint, start, start + 15)[0] == "REFERENCES"
    incidental_consolidation = "Công ty đã bị hợp nhất theo Nghị định số 34/2021/NĐ-CP."
    start = incidental_consolidation.index("34/2021/NĐ-CP")
    assert _relation_context_kind(incidental_consolidation, start, start + 15)[0] == "REFERENCES"
    incidental_explanation = "Giải thích thuật ngữ theo Nghị định số 34/2021/NĐ-CP."
    start = incidental_explanation.index("34/2021/NĐ-CP")
    assert _relation_context_kind(incidental_explanation, start, start + 15)[0] == "REFERENCES"
    assert _slice_name("domain", "boundary", {"domain"}, {"boundary"}) == (
        "DOMAIN_PRIORITY_BOUNDARY"
    )

    candidate = {
        "endpoint_resolution_status": "RESOLVED_EXTERNAL_ALIAS",
        "relation_type_raw": 3,
    }
    evidence = [{"context_relation_type": "LEGAL_BASIS"}]
    assert _decision(candidate, evidence, []) == (
        "VERIFIED_SOURCE_SPAN",
        True,
        evidence[0],
    )
    assert _decision(candidate | {"relation_type_raw": 9}, evidence, ["action-1"]) == (
        "VERIFIED_ACTION_BACKED",
        True,
        None,
    )
    assert _decision(candidate | {"endpoint_resolution_status": "UNRESOLVED"}, evidence, []) == (
        "NEEDS_ENDPOINT",
        False,
        None,
    )
