from copy import deepcopy

import pytest

from labor_law_rag.retrieval.query_compiler import (
    QueryCompilationError,
    compile_query,
    document_aliases_sha256,
)


def test_shared_alias_binding_is_order_independent_and_rejects_invalid_input():
    first = {"01/2025/TT-X": ["Tên B", "Tên A", "Tên A"], "02/2025/TT-X": ["Tên C"]}
    second = {"02/2025/TT-X": ["Tên C"], "01/2025/TT-X": ["Tên A", "Tên B"]}
    assert document_aliases_sha256(first) == document_aliases_sha256(second)
    with pytest.raises(QueryCompilationError):
        document_aliases_sha256({"01/2025/TT-X": "Tên A"})


def _span(text, fragment, occurrence=0):
    start = -1
    for _ in range(occurrence + 1):
        start = text.index(fragment, start + 1)
    return {"start": start, "end": start + len(fragment), "text": fragment}


def test_compile_query_scopes_document_numbers_to_local_provisions():
    question = (
        "Theo 45/2019/QH14, điểm a khoản 1 Điều 36. "
        "Nghị định 145/2020/NĐ-CP hướng dẫn Điều 2 khoản 3 điểm đ."
    )

    plan = compile_query(question)

    assert [ref["number"] for ref in plan["explicit_document_refs"]] == [
        "45/2019/QH14",
        "145/2020/NĐ-CP",
    ]
    assert [ref["path"] for ref in plan["explicit_provision_refs"]] == [
        ["ARTICLE:36", "CLAUSE:1", "POINT:a"],
        ["ARTICLE:2", "CLAUSE:3", "POINT:đ"],
    ]
    assert [ref["document_number"] for ref in plan["explicit_provision_refs"]] == [
        "45/2019/QH14",
        "145/2020/NĐ-CP",
    ]
    for ref in plan["explicit_document_refs"]:
        assert (
            question[ref["source_span"]["start"] : ref["source_span"]["end"]]
            == ref["source_span"]["text"]
        )
    for ref in plan["explicit_provision_refs"]:
        span = ref["source_span"]
        assert question[span["start"] : span["end"]] == span["text"]


def test_compile_query_handles_article_first_refs_and_multiple_articles():
    question = "Luật 45/2019/QH14: Điều 36 khoản 1 điểm a và Điều 37."

    plan = compile_query(question)

    assert [ref["path"] for ref in plan["explicit_provision_refs"]] == [
        ["ARTICLE:36", "CLAUSE:1", "POINT:a"],
        ["ARTICLE:37"],
    ]
    assert [ref["document_number"] for ref in plan["explicit_provision_refs"]] == [
        "45/2019/QH14",
        "45/2019/QH14",
    ]


def test_compile_query_reports_dangling_clause_and_preserves_lowercase_locator_span():
    question = "khoản 1 chưa rõ; điểm đ khoản 2 điều 36 theo 145/2020/NĐ-CP."

    plan = compile_query(question)

    assert plan["explicit_provision_refs"][0]["path"] == [
        "ARTICLE:36",
        "CLAUSE:2",
        "POINT:đ",
    ]
    assert plan["explicit_provision_refs"][0]["document_number"] == "145/2020/NĐ-CP"
    assert any(
        item["reason"] == "MISSING_ARTICLE_REFERENCE" and item["source_span"]["text"] == "khoản 1"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_handles_locator_split_across_lines_without_crashing_or_guessing():
    question = "Điều 36\nkhoản 1 áp dụng ra sao?"

    plan = compile_query(question)

    assert plan["explicit_provision_refs"] == [
        {
            "document_number": None,
            "path": ["ARTICLE:36"],
            "source_span": _span(question, "Điều 36"),
        }
    ]
    assert any(
        item["reason"] == "MISSING_ARTICLE_REFERENCE"
        and item["source_span"] == _span(question, "khoản 1")
        for item in plan["unresolved_fields"]
    )


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "Điều 36 của 45/2019/QH14 và Điều 2 của 145/2020/NĐ-CP quy định gì?",
            ["45/2019/QH14", "145/2020/NĐ-CP"],
        ),
        (
            "Theo 45/2019/QH14, Điều 36; theo 145/2020/NĐ-CP, Điều 2?",
            ["45/2019/QH14", "145/2020/NĐ-CP"],
        ),
    ],
)
def test_compile_query_uses_explicit_local_document_bindings(question, expected):
    plan = compile_query(question)

    assert [ref["document_number"] for ref in plan["explicit_provision_refs"]] == expected


def test_compile_query_keeps_shared_provision_across_documents_unresolved():
    question = "So sánh Điều 36 của 45/2019/QH14 và 145/2020/NĐ-CP?"

    plan = compile_query(question)

    assert [ref["document_number"] for ref in plan["explicit_provision_refs"]] == [None]
    assert any(
        item["reason"] == "AMBIGUOUS_SHARED_PROVISION_REFERENCE"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_extracts_each_article_from_a_list():
    question = "Các Điều 36, 37 và 38 của 45/2019/QH14 được áp dụng thế nào?"

    plan = compile_query(question)

    assert [ref["path"] for ref in plan["explicit_provision_refs"]] == [
        ["ARTICLE:36"],
        ["ARTICLE:37"],
        ["ARTICLE:38"],
    ]
    assert [ref["document_number"] for ref in plan["explicit_provision_refs"]] == [
        "45/2019/QH14",
        "45/2019/QH14",
        "45/2019/QH14",
    ]


def test_compile_query_matches_only_exact_normalized_alias_titles():
    question = "Tóm tắt LUẬT   LAO ĐỘNG 2019, giúp tôi."

    plan = compile_query(
        question,
        document_aliases={"45/2019/QH14": ["Luật Lao động 2019"]},
    )

    ref = plan["explicit_document_refs"][0]
    assert ref["number"] == "45/2019/QH14"
    assert (
        question[ref["source_span"]["start"] : ref["source_span"]["end"]] == "LUẬT   LAO ĐỘNG 2019"
    )

    partial = compile_query(
        "Luật mới về Lao động 2019 sửa đổi gì?",
        document_aliases={"45/2019/QH14": ["Luật Lao động 2019"]},
    )
    assert partial["explicit_document_refs"] == []


def test_compile_query_reports_ambiguous_alias_without_guessing_number():
    question = "Luật Lao động 2019 áp dụng thế nào?"

    plan = compile_query(
        question,
        document_aliases={
            "45/2019/QH14": ["Luật Lao động 2019"],
            "46/2019/QH14": ["Luật Lao động 2019"],
        },
    )

    assert plan["explicit_document_refs"] == []
    assert any(item["field"] == "document_number" for item in plan["unresolved_fields"])
    unresolved = next(
        item for item in plan["unresolved_fields"] if item["field"] == "document_number"
    )
    span = unresolved["source_span"]
    assert question[span["start"] : span["end"]] == "Luật Lao động 2019"


def test_compile_query_extracts_explicit_legal_date_and_event_fact_separately():
    question = "Tại ngày 2024-02-29, người lao động ký hợp đồng ngày 30/01/2024."

    plan = compile_query(question)

    assert plan["intent"] == "APPLICABILITY_WITH_FACTS"
    assert plan["legal_as_of"] == "2024-02-29"
    assert plan["legal_as_of_source_spans"] == [_span(question, "2024-02-29")]
    assert plan["case_facts"] == [
        {
            "case_fact_id": "question_fact_1",
            "type": "CONTRACT_SIGNED",
            "value": "2024-01-30",
            "source": "question",
            "source_span": _span(question, "ký hợp đồng ngày 30/01/2024"),
            "date_source_span": _span(question, "30/01/2024"),
        }
    ]


def test_compile_query_does_not_turn_event_dates_into_legal_as_of():
    question = "Hợp đồng chấm dứt ngày 31-01-2024, cần làm gì?"

    plan = compile_query(question)

    assert plan["legal_as_of"] is None
    assert plan["case_facts"][0]["type"] == "EMPLOYMENT_TERMINATED"
    assert plan["case_facts"][0]["date_source_span"] == _span(question, "31-01-2024")
    assert plan["issues"][0]["time_basis"] == "UNRESOLVED"


def test_compile_query_treats_tai_ngay_after_event_as_event_date():
    question = "Tôi ký hợp đồng tại ngày 01/01/2024."

    plan = compile_query(question)

    assert plan["legal_as_of"] is None
    assert plan["case_facts"][0]["value"] == "2024-01-01"


def test_compile_query_does_not_guess_application_domain_from_event_phrase():
    plan = compile_query("Người lao động nộp hồ sơ BHXH ngày 01/02/2024.")

    assert plan["case_facts"][0]["type"] == "APPLICATION_SUBMITTED"
    assert plan["case_facts"][0]["value"] == "2024-02-01"


def test_compile_query_does_not_treat_generic_signature_as_contract_fact():
    plan = compile_query("Tôi ký văn bản ngày 01/02/2024.")

    assert plan["case_facts"] == []
    assert plan["legal_as_of"] is None


def test_compile_query_extracts_history_interval_and_intent():
    question = "Lịch sử thay đổi từ ngày 01/01/2020 đến ngày 2024-02-29 của Điều 36?"

    plan = compile_query(question)

    assert plan["intent"] == "CHANGE_HISTORY"
    assert plan["legal_as_of"] is None
    assert plan["legal_interval"]["start"] == "2020-01-01"
    assert plan["legal_interval"]["end"] == "2024-02-29"
    assert plan["legal_interval"]["start_source_span"] == _span(question, "01/01/2020")
    assert plan["legal_interval"]["end_source_span"] == _span(question, "2024-02-29")


def test_compile_query_keeps_history_intent_when_time_is_missing():
    plan = compile_query("Lịch sử thay đổi Điều 36?")

    assert plan["intent"] == "CHANGE_HISTORY"
    assert plan["legal_interval"] is None
    assert plan["issues"][0]["time_basis"] == "UNRESOLVED"


def test_compile_query_keeps_reversed_history_interval_unresolved():
    question = "Lịch sử sửa đổi từ ngày 01/01/2024 đến ngày 01/01/2020?"

    plan = compile_query(question)

    assert plan["legal_interval"] is None
    assert any(
        item["field"] == "legal_interval" and item["reason"] == "START_AFTER_END"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_rejects_question_with_both_legal_time_forms():
    question = "Tại ngày 2024-01-01, lịch sử sửa đổi từ ngày 2020-01-01 đến ngày 2023-01-01?"

    plan = compile_query(question)

    assert plan["legal_as_of"] is None
    assert plan["legal_interval"] is None
    assert plan["issues"][0]["time_basis"] == "UNRESOLVED"
    assert any(
        item["reason"] == "QUESTION_CONTAINS_AS_OF_AND_INTERVAL"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_keeps_invalid_question_date_unresolved_with_span():
    question = "Pháp luật ngày 29/02/2023 áp dụng thế nào?"

    plan = compile_query(question)

    assert plan["legal_as_of"] is None
    unresolved = next(item for item in plan["unresolved_fields"] if item["field"] == "legal_as_of")
    assert unresolved["reason"] == "INVALID_DATE"
    assert unresolved["source_span"] == _span(question, "29/02/2023")


def test_compile_query_caller_values_are_validated_copied_and_linked_to_issue():
    facts = [{"case_fact_id": "fact-1", "type": "EMPLOYMENT_TERMINATED", "value": True}]
    original = deepcopy(facts)

    plan = compile_query(
        "Có được hưởng chế độ không?",
        legal_as_of="2024-02-29",
        case_facts=facts,
    )

    assert facts == original
    assert plan["legal_as_of"] == "2024-02-29"
    assert plan["legal_as_of_source"] == "request"
    assert plan["legal_as_of_source_spans"] == []
    assert plan["case_facts"][0]["source"] == "request"
    assert plan["issues"][0]["case_fact_ids"] == ["fact-1"]
    assert plan["issues"][0]["time_basis"] == "LEGAL_AS_OF:2024-02-29 (request)"


@pytest.mark.parametrize("value", ["2023-02-29", "2024-2-09", "2024-02-30"])
def test_compile_query_rejects_invalid_caller_dates(value):
    with pytest.raises(QueryCompilationError):
        compile_query("Quy định nào?", legal_as_of=value)


def test_compile_query_rejects_bad_interval_and_duplicate_or_invalid_facts():
    with pytest.raises(QueryCompilationError, match="legal_interval"):
        compile_query("Quy định nào?", legal_interval={"start": "2024-02-02", "end": "2024-02-01"})
    with pytest.raises(QueryCompilationError, match="case_fact_id"):
        compile_query(
            "Quy định nào?",
            case_facts=[
                {"case_fact_id": "f1", "type": "EVENT", "value": True},
                {"case_fact_id": "f1", "type": "EVENT", "value": False},
            ],
        )
    with pytest.raises(QueryCompilationError, match="type"):
        compile_query(
            "Quy định nào?", case_facts=[{"case_fact_id": "f1", "type": "", "value": True}]
        )
    with pytest.raises(QueryCompilationError, match="value"):
        compile_query(
            "Quy định nào?", case_facts=[{"case_fact_id": "f1", "type": "EVENT", "value": None}]
        )


def test_compile_query_validates_named_date_facts_but_allows_opaque_fact_type_omission():
    plan = compile_query("Quy định nào?", case_facts=[{"case_fact_id": "f1", "value": True}])
    assert plan["case_facts"][0] == {
        "case_fact_id": "f1",
        "value": True,
        "source": "request",
    }
    with pytest.raises(QueryCompilationError, match="case_fact.value"):
        compile_query(
            "Quy định nào?",
            case_facts=[{"case_fact_id": "f1", "type": "DATE", "value": "2023-02-29"}],
        )


def test_compile_query_rejects_conflicting_structured_and_question_time():
    with pytest.raises(QueryCompilationError, match="conflict"):
        compile_query("Tại ngày 2024-01-01, quy định nào?", legal_as_of="2024-01-02")


def test_compile_query_sets_intent_by_explicit_cues_and_keeps_general_issue():
    plan = compile_query(
        "Nghị định nào hướng dẫn quy định chi tiết của Luật?", legal_as_of="2024-01-01"
    )

    assert plan["intent"] == "INTERDOCUMENT_APPLICATION"
    issue = plan["issues"][0]
    assert issue["issue_id"] == "issue-1"
    assert issue["evidence_role"] == "DETAIL_GUIDANCE"
    assert issue["required_evidence_roles"] == ["DIRECT_RULE", "DETAIL_GUIDANCE"]
    assert issue["time_basis"] == "LEGAL_AS_OF:2024-01-01 (request)"
    assert issue["case_fact_ids"] == []
    assert plan["required_evidence_roles"] == ["DIRECT_RULE", "DETAIL_GUIDANCE"]
    assert plan["legal_concepts"] == []


def test_compile_query_splits_legal_asks_and_scopes_dates_and_references():
    question = (
        "Tại ngày 2020-01-01, điều kiện giao kết theo Điều 10 của 45/2019/QH14 là gì? "
        "Tại ngày 2025-07-01, thủ tục chấm dứt theo Điều 2 của 145/2020/NĐ-CP ra sao?"
    )

    plan = compile_query(question)

    assert plan["question"] == question
    assert plan["legal_as_of"] is None
    assert [issue["issue_id"] for issue in plan["issues"]] == ["issue-1", "issue-2"]
    assert [issue["legal_as_of"] for issue in plan["issues"]] == [
        "2020-01-01",
        "2025-07-01",
    ]
    assert [issue["evidence_role"] for issue in plan["issues"]] == [
        "CONDITION_EXCEPTION",
        "PROCEDURE_BENEFIT",
    ]
    assert [issue["explicit_document_refs"][0]["number"] for issue in plan["issues"]] == [
        "45/2019/QH14",
        "145/2020/NĐ-CP",
    ]
    assert [issue["explicit_provision_refs"][0]["path"] for issue in plan["issues"]] == [
        ["ARTICLE:10"],
        ["ARTICLE:2"],
    ]
    assert all(issue["required_evidence_roles"][0] == "DIRECT_RULE" for issue in plan["issues"])
    assert all(issue["source_span"]["text"] == issue["text"] for issue in plan["issues"])
    assert all(
        question[issue["source_span"]["start"] : issue["source_span"]["end"]]
        == issue["source_span"]["text"]
        for issue in plan["issues"]
    )
    assert [ref["document_number"] for ref in plan["explicit_provision_refs"]] == [
        "45/2019/QH14",
        "145/2020/NĐ-CP",
    ]
    assert not any(
        item["reason"] == "CONFLICTING_QUESTION_DATES" for item in plan["unresolved_fields"]
    )


def test_compile_query_shares_leading_references_with_each_issue():
    plan = compile_query(
        "Theo 45/2019/QH14, Điều 36. Điều kiện giao kết là gì? Thủ tục chấm dứt ra sao?"
    )

    assert len(plan["issues"]) == 2
    assert all(
        issue["explicit_provision_refs"] == plan["explicit_provision_refs"]
        for issue in plan["issues"]
    )
    assert all(
        issue["explicit_document_refs"] == plan["explicit_document_refs"]
        for issue in plan["issues"]
    )


def test_compile_query_does_not_leak_issue_local_time_to_later_ask():
    plan = compile_query(
        "Điều kiện hưởng BHTN tại ngày 2025-07-01 là gì? Thủ tục nộp hồ sơ thế nào?"
    )

    assert len(plan["issues"]) == 2
    assert plan["issues"][0]["legal_as_of"] == "2025-07-01"
    assert plan["issues"][1]["legal_as_of"] is None
    assert plan["issues"][1]["time_basis"] == "UNRESOLVED"
    assert any(
        item.get("issue_id") == "issue-2" and item["reason"] == "MISSING_LEGAL_TIME"
        for item in plan["unresolved_fields"]
    )


@pytest.mark.parametrize(
    "question",
    [
        "Tại ngày 2025-07-01. Điều kiện hưởng BHTN là gì? Thủ tục nộp hồ sơ ra sao?",
        "Tại ngày 2025-07-01, điều kiện hưởng BHTN và thủ tục nộp hồ sơ là gì?",
    ],
)
def test_compile_query_shares_only_leading_or_group_time_context(question):
    plan = compile_query(question)

    assert len(plan["issues"]) == 2
    assert [issue["legal_as_of"] for issue in plan["issues"]] == [
        "2025-07-01",
        "2025-07-01",
    ]
    assert plan["legal_as_of"] == "2025-07-01"


def test_compile_query_keeps_one_issue_for_subject_and_provision_lists():
    question = (
        "Người lao động và người sử dụng lao động có nghĩa vụ gì tại ngày 2025-07-01 "
        "đối với các Điều 36, 37 và 38 của 45/2019/QH14?"
    )

    plan = compile_query(question)

    assert len(plan["issues"]) == 1
    assert plan["issues"][0]["legal_as_of"] == "2025-07-01"
    assert [ref["path"] for ref in plan["explicit_provision_refs"]] == [
        ["ARTICLE:36"],
        ["ARTICLE:37"],
        ["ARTICLE:38"],
    ]
    assert plan["issues"][0]["case_fact_ids"] == []


def test_compile_query_keeps_multiple_roles_on_one_mixed_ask():
    plan = compile_query("Điều kiện và ngoại lệ chuyển tiếp được quy định thế nào?")

    assert len(plan["issues"]) == 1
    assert plan["issues"][0]["required_evidence_roles"] == [
        "DIRECT_RULE",
        "CONDITION_EXCEPTION",
        "TRANSITION",
    ]
    assert plan["required_evidence_roles"] == plan["issues"][0]["required_evidence_roles"]


def test_compile_query_event_time_needs_explicit_selector_and_scoped_fact():
    question = (
        "Tôi ký hợp đồng ngày 01/02/2020. Pháp luật áp dụng tại thời điểm ký hợp đồng ra sao?"
    )

    plan = compile_query(question)

    issue = plan["issues"][0]
    fact = plan["case_facts"][0]
    assert issue["legal_as_of"] == "2020-02-01"
    assert issue["time_basis_fact_ids"] == [fact["case_fact_id"]]
    assert fact["case_fact_id"] in issue["case_fact_ids"]
    assert issue["time_basis_source_spans"] == [
        _span(question, "Pháp luật áp dụng tại thời điểm ký hợp đồng"),
        _span(question, "01/02/2020"),
    ]
    assert plan["legal_as_of"] == "2020-02-01"


def test_compile_query_does_not_use_shared_event_fact_without_event_time_selector():
    plan = compile_query("Tôi ký hợp đồng ngày 01/02/2020. Điều kiện giao kết ra sao?")

    issue = plan["issues"][0]
    assert issue["case_fact_ids"] == [plan["case_facts"][0]["case_fact_id"]]
    assert issue["legal_as_of"] is None
    assert issue["time_basis"] == "UNRESOLVED"
    assert issue["time_basis_fact_ids"] == []


def test_compile_query_keeps_invalid_local_time_unresolved_instead_of_using_shared_time():
    question = (
        "Tại ngày 2024-01-01. Điều kiện giao kết là gì? "
        "Tại ngày 32/01/2024, thủ tục chấm dứt ra sao?"
    )

    plan = compile_query(question)

    assert [issue["legal_as_of"] for issue in plan["issues"]] == ["2024-01-01", None]
    assert plan["issues"][1]["time_basis"] == "UNRESOLVED"
    assert any(
        item.get("issue_id") == "issue-2" and item["reason"] == "INVALID_DATE"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_facts_only_has_no_synthetic_legal_issue():
    plan = compile_query("Người lao động ký hợp đồng ngày 01/02/2020.")

    assert plan["case_facts"][0]["type"] == "CONTRACT_SIGNED"
    assert plan["issues"] == []
    assert plan["required_evidence_roles"] == []


def test_compile_query_recognizes_bare_explicit_provision_lookup():
    plan = compile_query("Điều 36 của 45/2019/QH14")

    assert len(plan["issues"]) == 1
    assert plan["issues"][0]["evidence_role"] == "DIRECT_RULE"
    assert plan["issues"][0]["explicit_provision_refs"] == plan["explicit_provision_refs"]


def test_compile_query_accepts_explicit_command_requests_and_event_times():
    question = (
        "Áp dụng pháp luật tại thời điểm ký hợp đồng để xác định điều kiện giao kết; "
        "áp dụng pháp luật tại thời điểm chấm dứt hợp đồng để xác định thủ tục chấm dứt."
    )
    facts = [
        {"case_fact_id": "signed", "type": "CONTRACT_SIGNED", "value": "2020-01-02"},
        {
            "case_fact_id": "ended",
            "type": "EMPLOYMENT_TERMINATED",
            "value": "2025-07-01",
        },
    ]

    plan = compile_query(question, case_facts=facts)

    assert [issue["legal_as_of"] for issue in plan["issues"]] == [
        "2020-01-02",
        "2025-07-01",
    ]
    assert [issue["time_basis_source"] for issue in plan["issues"]] == [
        "request_event",
        "request_event",
    ]
    assert [issue["time_basis_fact_ids"] for issue in plan["issues"]] == [["signed"], ["ended"]]
    assert all(issue["case_fact_ids"] == ["signed", "ended"] for issue in plan["issues"])
    assert plan["legal_as_of"] is None


def test_compile_query_does_not_use_valid_event_date_when_matching_invalid_date_exists():
    question = (
        "Tôi ký hợp đồng ngày 32/01/2020. Tôi ký hợp đồng ngày 01/02/2020. "
        "Áp dụng pháp luật tại thời điểm ký hợp đồng ra sao?"
    )

    plan = compile_query(question)

    issue = plan["issues"][0]
    assert issue["legal_as_of"] is None
    assert issue["time_basis"] == "UNRESOLVED"
    assert issue["time_basis_fact_ids"] == []
    assert any(
        item.get("issue_id") == "issue-1" and item["reason"] == "INVALID_EVENT_TIME_FACT"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_marks_multiple_matching_event_facts_ambiguous():
    facts = [
        {"case_fact_id": "signed-1", "type": "CONTRACT_SIGNED", "value": "2020-01-02"},
        {"case_fact_id": "signed-2", "type": "CONTRACT_SIGNED", "value": "2020-01-03"},
    ]

    plan = compile_query("Áp dụng pháp luật tại thời điểm ký hợp đồng ra sao?", case_facts=facts)

    issue = plan["issues"][0]
    assert issue["legal_as_of"] is None
    assert issue["time_basis_fact_ids"] == []
    assert any(
        item.get("issue_id") == "issue-1" and item["reason"] == "AMBIGUOUS_EVENT_TIME_FACT"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_applies_caller_time_to_each_issue_without_local_time():
    plan = compile_query(
        "Điều kiện giao kết là gì? Thủ tục chấm dứt ra sao?",
        legal_as_of="2025-07-01",
    )

    assert [issue["legal_as_of"] for issue in plan["issues"]] == [
        "2025-07-01",
        "2025-07-01",
    ]
    assert [issue["time_basis_source"] for issue in plan["issues"]] == ["request", "request"]
    assert plan["legal_as_of"] == "2025-07-01"


def test_compile_query_keeps_issue_local_facts_separate_and_preamble_facts_shared():
    question = (
        "Người lao động ký hợp đồng ngày 01/02/2020. Điều kiện giao kết là gì? "
        "Người lao động nộp hồ sơ ngày 01/03/2020, thủ tục nộp hồ sơ thế nào?"
    )

    plan = compile_query(question)

    contract_id, application_id = [fact["case_fact_id"] for fact in plan["case_facts"]]
    assert len(plan["issues"]) == 2
    assert plan["issues"][0]["case_fact_ids"] == [contract_id]
    assert plan["issues"][1]["case_fact_ids"] == [contract_id, application_id]
    assert plan["issues"][0]["evidence_role"] == "CONDITION_EXCEPTION"
    assert plan["issues"][1]["evidence_role"] == "PROCEDURE_BENEFIT"


def test_compile_query_allows_local_time_to_override_preamble_default_per_issue():
    question = (
        "Tại ngày 2024-01-01. Điều kiện giao kết tại ngày 2020-01-01 là gì? "
        "Thủ tục chấm dứt ra sao?"
    )

    plan = compile_query(question)

    assert [issue["legal_as_of"] for issue in plan["issues"]] == [
        "2020-01-01",
        "2024-01-01",
    ]
    assert plan["legal_as_of"] is None


@pytest.mark.parametrize(
    ("later_context", "expected"),
    [
        ("Tại ngày 2025-07-01.", "2025-07-01"),
        ("Tại ngày 32/01/2025.", None),
    ],
)
def test_compile_query_binds_later_time_context_only_to_following_issue(later_context, expected):
    plan = compile_query(
        f"Tại ngày 2020-01-01. Điều kiện giao kết là gì? {later_context} Thủ tục chấm dứt ra sao?"
    )

    assert [issue["legal_as_of"] for issue in plan["issues"]] == ["2020-01-01", expected]
    if expected is None:
        assert plan["issues"][1]["time_basis"] == "UNRESOLVED"
        assert any(
            item.get("issue_id") == "issue-2" and item["reason"] == "INVALID_DATE"
            for item in plan["unresolved_fields"]
        )
    else:
        assert plan["issues"][1]["time_basis_source"] == "question"


def test_compile_query_keeps_historical_and_as_of_issues_separate():
    question = (
        "Điều kiện giao kết tại ngày 2024-01-01 là gì? "
        "Lịch sử sửa đổi từ ngày 2020-01-01 đến ngày 2023-01-01 của Điều 36?"
    )

    plan = compile_query(question)

    assert [issue["legal_as_of"] for issue in plan["issues"]] == ["2024-01-01", None]
    assert plan["issues"][1]["legal_interval"]["start"] == "2020-01-01"
    assert plan["issues"][1]["legal_interval"]["end"] == "2023-01-01"
    assert plan["legal_as_of"] is None
    assert plan["legal_interval"] is None
    assert not any(
        item["reason"] == "QUESTION_CONTAINS_AS_OF_AND_INTERVAL"
        for item in plan["unresolved_fields"]
    )


@pytest.mark.parametrize(
    "procedure",
    ["thủ tục nộp hồ sơ", "thủ tục chấm dứt"],
)
def test_compile_query_keeps_procedure_as_of_date_out_of_event_facts(procedure):
    question = (
        "Lịch sử thay đổi Điều 36 từ ngày 2020-01-01 đến ngày 2024-01-01? "
        f"{procedure} tại ngày 2025-07-01 ra sao?"
    )

    plan = compile_query(question)

    assert len(plan["issues"]) == 2
    assert plan["issues"][0]["legal_interval"]["start"] == "2020-01-01"
    assert plan["issues"][0]["legal_interval"]["end"] == "2024-01-01"
    assert plan["issues"][1]["legal_as_of"] == "2025-07-01"
    assert not any(
        fact["type"] in {"APPLICATION_SUBMITTED", "EMPLOYMENT_TERMINATED"}
        for fact in plan["case_facts"]
    )


def test_compile_query_does_not_extend_event_date_match_across_procedure_text():
    question = (
        "Tôi ký hợp đồng ngày 01/02/2020. Điều kiện giao kết ra sao? "
        "Tôi chấm dứt hợp đồng ngày 01/07/2025, thủ tục chấm dứt tại ngày 2025-07-01 ra sao?"
    )

    plan = compile_query(question)

    termination_facts = [
        fact for fact in plan["case_facts"] if fact["type"] == "EMPLOYMENT_TERMINATED"
    ]
    assert len(termination_facts) == 1
    assert termination_facts[0]["value"] == "2025-07-01"
    assert plan["issues"][1]["legal_as_of"] == "2025-07-01"
    assert termination_facts[0]["case_fact_id"] in plan["issues"][1]["case_fact_ids"]


def test_compile_query_keeps_actual_event_fact_after_procedure_context():
    question = (
        "Thủ tục nộp hồ sơ: Tôi nộp hồ sơ tại ngày 01/01/2020. "
        "Pháp luật áp dụng tại thời điểm nộp hồ sơ ra sao?"
    )

    plan = compile_query(question)

    assert [fact["type"] for fact in plan["case_facts"]] == ["APPLICATION_SUBMITTED"]
    assert plan["issues"][0]["legal_as_of"] == "2020-01-01"
    assert plan["issues"][0]["time_basis_fact_ids"] == [plan["case_facts"][0]["case_fact_id"]]


def test_compile_query_marks_definition_question_with_definition_role():
    plan = compile_query("Thế nào là hợp đồng lao động?")

    assert len(plan["issues"]) == 1
    assert plan["issues"][0]["evidence_role"] == "DEFINITION_SCOPE"
    assert plan["issues"][0]["required_evidence_roles"] == ["DIRECT_RULE", "DEFINITION_SCOPE"]


def test_compile_query_keeps_uncertain_mixed_request_as_one_scoped_issue():
    question = "Định nghĩa của HĐLĐ và điều kiện giao kết có ý nghĩa gì?"

    plan = compile_query(question)

    assert len(plan["issues"]) == 1
    assert any(
        item.get("issue_id") == "issue-1" and item["reason"] == "ISSUE_DECOMPOSITION_UNRESOLVED"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_does_not_resolve_hypothetical_event_date_as_legal_time():
    plan = compile_query("Điều kiện hưởng BHTN nếu tôi chấm dứt tại ngày 01/01/2020 là gì?")

    assert plan["issues"][0]["legal_as_of"] is None
    assert plan["issues"][0]["time_basis"] == "UNRESOLVED"
    assert not any(fact["type"] == "EMPLOYMENT_TERMINATED" for fact in plan["case_facts"])
    assert any(item["reason"] == "CONDITIONAL_EVENT_DATE" for item in plan["unresolved_fields"])


def test_compile_query_does_not_resolve_selector_from_negated_event():
    plan = compile_query(
        "Tôi chưa ký hợp đồng ngày 01/01/2020. Pháp luật áp dụng tại thời điểm ký hợp đồng ra sao?"
    )

    assert plan["issues"][0]["legal_as_of"] is None
    assert plan["issues"][0]["time_basis"] == "UNRESOLVED"
    assert not any(fact["type"] == "CONTRACT_SIGNED" for fact in plan["case_facts"])
    assert any(item["reason"] == "NEGATED_EVENT_DATE" for item in plan["unresolved_fields"])


def test_compile_query_attaches_between_issue_event_context_only_to_next_issue():
    question = (
        "Tôi ký hợp đồng ngày 01/01/2020. Điều kiện tại ngày 2020-01-01 là gì? "
        "Tôi chấm dứt ngày 01/07/2025. Pháp luật áp dụng tại thời điểm chấm dứt "
        "để xác định thủ tục là gì?"
    )

    plan = compile_query(question)

    contract_id, termination_id = [fact["case_fact_id"] for fact in plan["case_facts"]]
    assert plan["issues"][0]["case_fact_ids"] == [contract_id]
    assert plan["issues"][1]["case_fact_ids"] == [contract_id, termination_id]
    assert plan["issues"][1]["time_basis_fact_ids"] == [termination_id]
    assert plan["issues"][1]["legal_as_of"] == "2025-07-01"
