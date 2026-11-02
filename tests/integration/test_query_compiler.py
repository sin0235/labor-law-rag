import json
from copy import deepcopy
from pathlib import Path

import pytest

from labor_law_rag.retrieval.query_compiler import (
    QueryCompilationError,
    compile_query,
    document_aliases_sha256,
)


def test_full_runtime_alias_binding_is_stable_and_validates_schema():
    assert document_aliases_sha256({"01/TEST": ["Luật A", "Luật B", "Luật A"]}) == (
        document_aliases_sha256({"01/TEST": ["Luật B", "Luật A"]})
    )
    assert document_aliases_sha256({"01/TEST": ["Luật A"]}) != (
        document_aliases_sha256({"01/TEST": ["Luật B"]})
    )
    with pytest.raises(QueryCompilationError):
        document_aliases_sha256({"01/TEST": [""]})


def test_story_context_keeps_generic_followup_without_explicit_reference():
    question = (
        "Tôi làm theo lịch cửa hàng giao, nhận lương hằng tháng từ 10/01/2026 "
        "nhưng chưa được đưa giấy hợp đồng. Hôm nay chủ nhắn mai khỏi đến. "
        "Tôi nên làm gì và cần giữ lại giấy tờ nào?"
    )
    plan = compile_query(question, legal_as_of="2026-09-04")
    assert len(plan["issues"]) == 2
    assert not plan["explicit_provision_refs"]
    assert all(issue["legal_as_of"] == "2026-09-04" for issue in plan["issues"])
    assert plan["question"] == question
    assert len(plan["case_facts"]) == 1
    fact = plan["case_facts"][0]
    assert fact["type"] == "USER_CONTEXT"
    assert fact["value"] == question[: question.index("Tôi nên làm gì")].strip()
    assert fact["source_span"]["text"] == fact["value"]
    assert all(issue["case_fact_ids"] == [fact["case_fact_id"]] for issue in plan["issues"])


def test_termination_and_notice_are_separate_asks_without_locator():
    plan = compile_query(
        "Tôi hay đi muộn. Chủ nói sẽ cho tôi nghỉ ngay. Tính đến 04/09/2026, "
        "trong những trường hợp nào công ty được chấm dứt hợp đồng lao động, "
        "có phải báo trước không?",
        legal_as_of="2026-09-04",
    )
    assert len(plan["issues"]) == 2
    assert "trường hợp nào" in plan["issues"][0]["text"]
    assert "báo trước" in plan["issues"][1]["text"]


def test_generic_question_without_legal_context_remains_unresolved():
    assert not compile_query("Tôi nên làm gì?", legal_as_of="2026-09-04")["issues"]


def test_user_context_does_not_set_event_or_legal_time():
    plan = compile_query(
        "Tôi nghỉ sinh từ 15/05/2026, hợp đồng hết hạn 30/06/2026. Tôi có quyền lợi BHXH nào?"
    )
    assert plan["case_facts"][0]["type"] == "USER_CONTEXT"
    assert plan["issues"][0]["legal_as_of"] is None
    assert plan["issues"][0]["time_basis_fact_ids"] == []
    assert any(x["reason"] == "MISSING_LEGAL_TIME" for x in plan["unresolved_fields"])


def test_user_context_fallback_preserves_explicit_caller_facts():
    facts = [{"case_fact_id": "F1", "type": "WORK_PATTERN", "value": "Đi muộn"}]
    plan = compile_query(
        "Tôi hay đi muộn. Công ty có được chấm dứt hợp đồng không?",
        legal_as_of="2026-09-04",
        case_facts=facts,
    )
    assert [f["case_fact_id"] for f in plan["case_facts"]] == ["F1"]


def test_user_context_is_preserved_alongside_inferred_date_facts():
    question = (
        "Mẹ tôi đóng BHXH từ tháng 07/2010 đến tháng 5/2012 tại Công ty Inox Hòa Bình. "
        "Tháng 5/2012, công ty cho mẹ tôi thôi việc và dừng hoạt động sản xuất, kinh doanh. "
        "Do công ty nợ tiền BHXH nên mẹ tôi chưa được chốt sổ BHXH.  "
        "Từ tháng 6/2012 đến năm 2024 mẹ tôi làm việc tại một công ty khác và đóng BHXH "
        "được 12 năm.  Do chưa chốt được sổ BHXH tại công ty cũ nên mẹ tôi  không thể "
        "gộp 2 sổ BHXH tại 2 công ty, gây khó khăn trong việc giải quyết chế độ và hưởng "
        "BHXH một lần.  Đề nghị cơ quan có thẩm quyền xem xét, giải quyết trường hợp của mẹ tôi."
    )

    plan = compile_query(question)

    context = next(fact for fact in plan["case_facts"] if fact["type"] == "USER_CONTEXT")
    expected_context = question[: question.index("Đề nghị")].strip()
    assert context["value"] == expected_context
    span = context["source_span"]
    assert question[span["start"] : span["end"]] == span["text"] == expected_context
    date_facts = [fact for fact in plan["case_facts"] if fact["type"] == "INSURANCE_CONTRIBUTION"]
    assert len(date_facts) == 2
    assert all(
        question[fact["source_span"]["start"] : fact["source_span"]["end"]]
        == fact["source_span"]["text"]
        for fact in date_facts
    )
    issue = plan["issues"][0]
    assert context["case_fact_id"] in issue["case_fact_ids"]
    assert context["case_fact_id"] not in issue["time_basis_fact_ids"]


@pytest.mark.parametrize(
    "case",
    json.loads((Path(__file__).parents[1] / "fixtures/qa_practical_questions.json").read_text())[
        "cases"
    ],
    ids=lambda case: case["id"],
)
def test_practical_questions_preserve_time_and_all_final_asks(case):
    plan = compile_query(
        case["question"],
        **{key: case[key] for key in ("legal_as_of", "legal_interval") if key in case},
    )
    assert plan["issues"]
    assert not plan["unresolved_fields"]
    assert not plan["explicit_provision_refs"]
    if "legal_interval" in case:
        assert len(plan["issues"]) == 2
        assert all(
            issue["legal_interval"][key] == case["legal_interval"][key]
            for issue in plan["issues"]
            for key in ("start", "end")
        )
    else:
        assert all(issue["legal_as_of"] == case["legal_as_of"] for issue in plan["issues"])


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


@pytest.mark.parametrize(
    "question",
    [
        "Người lao động nghỉ việc có phải báo trước không?",
        "Thời hạn báo trước khi nghỉ việc là bao lâu?",
        "Thời hạn báo trước khi nghỉ việc là bao lâu",
        "Bị sa thải có được nhận tiền lương không?",
    ],
)
def test_common_labor_questions_do_not_require_article_number_or_contract_keyword(question):
    plan = compile_query(question, legal_as_of="2026-08-12")
    assert len(plan["issues"]) == 1
    assert plan["issues"][0]["legal_as_of"] == "2026-08-12"
    assert "DIRECT_RULE" in plan["issues"][0]["required_evidence_roles"]


def test_compile_query_keeps_insurance_acronym_list_in_one_issue():
    question = (
        "Công ty tôi và người lao động ký kết thư mời nhận việc, trong đó ghi thời gian thử việc "
        "là 2 tháng và mức lương thử việc bằng 100% lương chính thức và không đề cập đến BHXH, "
        "BHYT, BHTN. Sau thời gian thử việc, nếu người lao động đạt yêu cầu thì công ty ký hợp "
        "đồng lao động và bắt đầu đóng BHXH, BHYT, BHTN. Tôi xin hỏi, công ty có phải hoàn trả "
        "BHXH, BHYT, BHTN (theo tỷ lệ công ty phải đóng 21,5%) trong thời gian thử việc vào "
        "lương cho người lao động hay không?"
    )

    plan = compile_query(question)

    assert len(plan["issues"]) == 1
    issue = plan["issues"][0]
    assert "hoàn trả BHXH, BHYT, BHTN" in issue["text"]
    span = issue["source_span"]
    assert question[span["start"] : span["end"]] == span["text"] == issue["text"]


def test_question_form_alone_does_not_create_a_legal_issue():
    assert compile_query("Món ăn nào ngon?", legal_as_of="2026-08-12")["issues"] == []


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


def test_longer_alias_resolves_year_without_inheriting_short_title_ambiguity():
    plan = compile_query(
        "Khoản 1 Điều 36 Bộ luật Lao động 2019 quy định gì?",
        document_aliases={
            "45/2019/QH14": ["Bộ luật Lao động", "Bộ luật Lao động 2019"],
            "10/2012/QH13": ["Bộ luật Lao động", "Bộ luật Lao động 2012"],
        },
    )
    assert [row["number"] for row in plan["explicit_document_refs"]] == ["45/2019/QH14"]
    assert plan["explicit_provision_refs"][0]["document_number"] == "45/2019/QH14"
    assert not any(row["reason"] == "AMBIGUOUS_DOCUMENT_ALIAS" for row in plan["unresolved_fields"])


@pytest.mark.parametrize("prefix", ["", "số "])
def test_explicit_number_disambiguates_adjacent_shared_title(prefix):
    plan = compile_query(
        f"Điều 36 Bộ luật Lao động {prefix}45/2019/QH14 quy định gì?",
        document_aliases={
            "45/2019/QH14": ["Bộ luật Lao động"],
            "10/2012/QH13": ["Bộ luật Lao động"],
        },
    )
    assert plan["explicit_provision_refs"][0]["document_number"] == "45/2019/QH14"
    assert not any(row["reason"] == "AMBIGUOUS_DOCUMENT_ALIAS" for row in plan["unresolved_fields"])


def test_number_for_another_document_does_not_resolve_shared_title():
    plan = compile_query(
        "Điều 36 Bộ luật Lao động số 999/2020/NĐ-CP quy định gì?",
        document_aliases={
            "45/2019/QH14": ["Bộ luật Lao động"],
            "10/2012/QH13": ["Bộ luật Lao động"],
        },
    )
    assert any(row["reason"] == "AMBIGUOUS_DOCUMENT_ALIAS" for row in plan["unresolved_fields"])


def test_alias_resolution_binds_shared_title_to_the_chosen_document():
    aliases = {
        "45/2019/QH14": ["Bộ luật Lao động"],
        "10/2012/QH13": ["Bộ luật Lao động"],
    }
    question = "Khoản 1 Điều 24 Bộ luật Lao động quy định gì?"
    resolution = {("10/2012/QH13", "45/2019/QH14"): "45/2019/QH14"}
    plan = compile_query(
        question,
        legal_as_of="2026-09-04",
        document_aliases=aliases,
        alias_resolution=resolution,
    )
    assert [row["number"] for row in plan["explicit_document_refs"]] == ["45/2019/QH14"]
    assert plan["explicit_provision_refs"][0]["document_number"] == "45/2019/QH14"
    assert not plan["unresolved_fields"]
    # không có bảng giải quyết thì vẫn không đoán số hiệu
    plain = compile_query(question, document_aliases=aliases)
    assert any(row["reason"] == "AMBIGUOUS_DOCUMENT_ALIAS" for row in plain["unresolved_fields"])


def test_alias_resolution_ignores_other_candidate_sets_and_foreign_numbers():
    aliases = {
        "45/2019/QH14": ["Bộ luật Lao động"],
        "10/2012/QH13": ["Bộ luật Lao động"],
    }
    question = "Điều 24 Bộ luật Lao động quy định gì?"
    for resolution in (
        {("10/2012/QH13", "46/2019/QH14"): "10/2012/QH13"},
        {("10/2012/QH13", "45/2019/QH14"): "999/2020/NĐ-CP"},
    ):
        plan = compile_query(question, document_aliases=aliases, alias_resolution=resolution)
        assert any(row["reason"] == "AMBIGUOUS_DOCUMENT_ALIAS" for row in plan["unresolved_fields"])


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


def test_business_start_period_is_not_inherited_as_redundancy_event_time():
    question = (
        "Công ty tôi có một chi nhánh được thành lập và hoạt động trong lĩnh vực bán buôn "
        "thiết bị và linh kiện điện tử từ cuối tháng 5/2021. Sau thời gian bị ảnh hưởng "
        "dịch COVID-19, chi nhánh này hoạt động không hiệu quả nên công ty muốn cắt giảm "
        "lao động và thực hiện thông báo đến người lao động trước 45 ngày. Tôi xin hỏi, "
        "vậy công ty có phải chi trả trợ cấp mất việc cho người lao động không? "
        "Nếu có, thì mức chi trả được tính như thế nào?"
    )
    plan = compile_query(question)
    assert len(plan["issues"]) == 2
    assert all(
        issue["legal_interval"] is None and issue["legal_as_of"] is None for issue in plan["issues"]
    )
    assert all(issue["time_basis"] == "UNRESOLVED" for issue in plan["issues"])
    assert plan["date_mentions"][0]["source_span"]["text"] == "tháng 5/2021"
    assert any(fact["type"] == "USER_CONTEXT" for fact in plan["case_facts"])


@pytest.mark.parametrize("period", ["năm 2020", "tháng 5/2021"])
def test_explicit_question_period_still_binds_rule_lookup(period):
    plan = compile_query(f"Trong {period}, mức đóng bảo hiểm thất nghiệp là bao nhiêu?")
    assert plan["issues"][0]["legal_interval"] is not None
    assert plan["issues"][0]["time_basis_source"] == "question_period"


@pytest.mark.parametrize("actor", ["Bà Trang", "Tôi"])
def test_contract_term_end_is_not_inherited_as_dismissal_time(actor):
    question = (
        f"{actor} ký hợp đồng lao động với công ty từ tháng 7/2018 đến hết tháng 4/2020. "
        f"Hiện {actor} đang mang thai tháng thứ 4, công ty thông báo phải nghỉ việc. "
        "Công ty làm như vậy có đúng quy định không?"
    )
    plan = compile_query(question)
    assert any(f["type"] == "CONTRACT_SIGNED" for f in plan["case_facts"])
    assert all(i["legal_as_of"] is None and i["legal_interval"] is None for i in plan["issues"])
    assert all(i["legal_time_scope"] == "UNRESOLVED_EVENT" for i in plan["issues"])
    assert {m["source_span"]["text"] for m in plan["date_mentions"]} == {
        "tháng 7/2018",
        "tháng 4/2020",
    }


def test_explicit_termination_date_is_used_instead_of_contract_term_end():
    plan = compile_query(
        "Bà Trang ký hợp đồng từ tháng 7/2018 đến hết tháng 4/2020. "
        "Công ty chấm dứt hợp đồng lao động ngày 15/06/2019. "
        "Bà Trang hỏi trợ cấp thôi việc được tính như thế nào?"
    )
    assert plan["issues"][0]["legal_as_of"] == "2019-06-15"
    assert plan["issues"][0]["time_basis_source"] == "question_event"


def test_explicit_termination_date_is_used_instead_of_business_start_month():
    plan = compile_query(
        "Công ty tôi có một chi nhánh được thành lập từ tháng 5/2021. "
        "Công ty chấm dứt hợp đồng lao động ngày 15/06/2024. "
        "Tôi xin hỏi trợ cấp mất việc được tính như thế nào?"
    )
    assert plan["issues"][0]["legal_as_of"] == "2024-06-15"
    assert plan["issues"][0]["time_basis_source"] == "question_event"


@pytest.mark.parametrize("explicit", [False, True])
def test_ambiguous_alias_does_not_bind_article_list_to_other_document(explicit):
    title = "Bộ luật Lao động số 45/2019/QH14" if explicit else "Bộ luật Lao động"
    question = (
        "Điều 66 Nghị định số 145/2020/NĐ-CP về cách tính ngày nghỉ hằng năm có nêu "
        "ngày nghỉ theo Điều 112, Điều 113, Điều 114 và Điều 115 của " + title + ". "
        "Xin hỏi, cách tính ngày nghỉ như vậy có đúng không?"
    )
    plan = compile_query(
        question,
        document_aliases={
            "10/2012/QH13": ["Bộ luật Lao động"],
            "45/2019/QH14": ["Bộ luật Lao động"],
        },
    )
    refs = {row["path"][0]: row for row in plan["explicit_provision_refs"]}
    assert refs["ARTICLE:66"]["document_number"] == "145/2020/NĐ-CP"
    assert all(
        refs[f"ARTICLE:{number}"]["document_number"] == ("45/2019/QH14" if explicit else None)
        for number in range(112, 116)
    )
    from labor_law_rag.retrieval.exact_reference import _validated_query_references

    _, exact_refs = _validated_query_references(plan)
    exact = {tuple(path): number for number, path in exact_refs}
    assert exact["article:66",] == "145/2020/nđ-cp"
    for number in range(112, 116):
        if explicit:
            assert exact[f"article:{number}",] == "45/2019/qh14"
        else:
            assert (f"article:{number}",) not in exact
    if not explicit:
        assert any(
            field["reason"] == "AMBIGUOUS_DOCUMENT_ALIAS" for field in plan["unresolved_fields"]
        )


def test_raw_catalog_titles_and_expanded_aliases_have_the_same_reference_scope():
    raw = {
        "10/2012/QH13": ["Bộ luật Lao động số 10/2012/QH13"],
        "45/2019/QH14": ["Bộ Luật lao động số 45/2019/QH14"],
    }
    expanded = {
        number: [*titles, "Bộ luật Lao động", f"Bộ luật Lao động {number[3:7]}"]
        for number, titles in raw.items()
    }
    question = (
        "Điều 66 Nghị định số 145/2020/NĐ-CP dẫn chiếu Điều 112, Điều 113, "
        "Điều 114 và Điều 115 của Bộ luật Lao động. Quy định đó được áp dụng thế nào?"
    )
    for aliases in (raw, expanded):
        plan = compile_query(question, document_aliases=aliases)
        refs = {row["path"][0]: row["document_number"] for row in plan["explicit_provision_refs"]}
        assert refs["ARTICLE:66"] == "145/2020/NĐ-CP"
        assert all(refs[f"ARTICLE:{number}"] is None for number in range(112, 116))
    assert document_aliases_sha256(raw) == document_aliases_sha256(expanded)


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


@pytest.mark.parametrize(
    "event",
    ["ký hợp đồng", "chấm dứt hợp đồng", "nộp hồ sơ"],
)
def test_compile_query_distinguishes_unresolved_date_role_from_missing_date(event):
    question = f"Tôi {event} ngày 01/02/2024. Tôi có được hưởng trợ cấp không?"

    plan = compile_query(question)

    issue = plan["issues"][0]
    assert issue["time_basis"] == "UNRESOLVED"
    assert issue["legal_as_of"] is None
    limit = next(
        item for item in plan["unresolved_fields"] if item.get("issue_id") == issue["issue_id"]
    )
    assert limit["reason"] == "UNRESOLVED_LEGAL_TIME_BASIS"
    assert limit["case_fact_ids"] == issue["case_fact_ids"]
    assert limit["source_spans"] == [plan["case_facts"][0]["date_source_span"]]


def test_compile_query_does_not_attribute_another_issue_date_to_missing_time():
    plan = compile_query(
        "Điều kiện giao kết tại ngày 2020-01-01 là gì? "
        "Tôi chấm dứt hợp đồng ngày 01/02/2024. Tôi có được hưởng trợ cấp không?"
    )

    assert plan["issues"][0]["legal_as_of"] == "2020-01-01"
    assert plan["issues"][1]["time_basis"] == "UNRESOLVED"
    assert [item["issue_id"] for item in plan["unresolved_fields"]] == ["issue-2"]
    assert plan["unresolved_fields"][0]["reason"] == "UNRESOLVED_LEGAL_TIME_BASIS"


@pytest.mark.parametrize("value", [True, "2024-02-31", "chưa rõ"])
def test_compile_query_does_not_use_nondate_fact_as_evidence_of_available_time(value):
    plan = compile_query(
        "Tôi có được hưởng trợ cấp không?",
        case_facts=[{"case_fact_id": "ended", "type": "EMPLOYMENT_TERMINATED", "value": value}],
    )

    assert plan["unresolved_fields"][0]["reason"] == "MISSING_LEGAL_TIME"


def test_compile_query_keeps_missing_history_interval_separate_from_event_date():
    plan = compile_query("Tôi ký hợp đồng ngày 01/02/2024. Lịch sử thay đổi Điều 36 ra sao?")

    assert plan["intent"] == "CHANGE_HISTORY"
    assert plan["issues"][0]["time_basis"] == "UNRESOLVED"
    assert plan["unresolved_fields"][0]["reason"] == "MISSING_LEGAL_TIME"


@pytest.mark.parametrize(
    ("event", "kind"),
    [
        ("ký hợp đồng", "CONTRACT_SIGNED"),
        ("chấm dứt hợp đồng", "EMPLOYMENT_TERMINATED"),
        ("thôi việc", "EMPLOYMENT_TERMINATED"),
        ("nghỉ việc", "EMPLOYMENT_TERMINATED"),
        ("nộp hồ sơ BHTN", "APPLICATION_SUBMITTED"),
    ],
)
def test_compile_query_preserves_date_before_event_without_selecting_legal_time(event, kind):
    question = f"Ngày 01/02/2024, người lao động {event}. Tôi có được hưởng trợ cấp không?"

    plan = compile_query(question)

    assert plan["case_facts"][0]["type"] == kind
    assert plan["case_facts"][0]["value"] == "2024-02-01"
    assert plan["case_facts"][0]["date_source_span"] == _span(question, "01/02/2024")
    assert plan["issues"][0]["legal_as_of"] is None
    assert plan["unresolved_fields"][0]["reason"] == "UNRESOLVED_LEGAL_TIME_BASIS"


@pytest.mark.parametrize(
    "event",
    [
        "Nếu ngày 01/02/2024 tôi thôi việc",
        "Ngày 01/02/2024 tôi chưa thôi việc",
        "Ngày 01/02/2024 tôi không nộp hồ sơ",
        "Ngày 32/02/2024 tôi chấm dứt hợp đồng",
    ],
)
def test_compile_query_does_not_accept_invalid_or_unasserted_prefix_event_date(event):
    plan = compile_query(f"{event}. Tôi có được hưởng trợ cấp không?")

    assert not any(
        fact["type"] in {"EMPLOYMENT_TERMINATED", "APPLICATION_SUBMITTED"}
        for fact in plan["case_facts"]
    )
    assert not any(
        item.get("reason") == "UNRESOLVED_LEGAL_TIME_BASIS" for item in plan["unresolved_fields"]
    )
    assert plan["issues"][0]["legal_as_of"] is None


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


def test_compile_query_does_not_bind_sick_leave_period_to_contribution_rate_issue():
    question = (
        "Tháng 9/2015, tôi nghỉ ốm 14 ngày, cơ quan tôi đã\u00a0trừ lương của tôi để đóng toàn bộ "
        "tiền BHXH của tôi trong tháng 9. Tôi xin hỏi, cơ quan tôi làm như vậy có đúng không? "
        "Tỷ lệ\u00a0đóng BHXH giữa người lao động và người sử dụng lao động được quy định như thế nào?"
    )

    plan = compile_query(question)

    assert len(plan["issues"]) == 2
    sick_leave, contribution_rate = plan["issues"]
    fact = next(fact for fact in plan["case_facts"] if fact["type"] == "SICK_LEAVE")
    assert fact.get("assertion_status", "ASSERTED") == "ASSERTED"
    assert fact["date_source_span"] == _span(question, "Tháng 9/2015")
    assert sick_leave["legal_interval"]["start"] == "2015-09-01"
    assert sick_leave["legal_interval"]["end"] == "2015-09-30"
    assert sick_leave["time_basis_fact_ids"] == [fact["case_fact_id"]]
    assert contribution_rate["legal_interval"] is None
    assert contribution_rate["time_basis"] == "UNRESOLVED"
    assert contribution_rate["time_basis_fact_ids"] == []
    assert any(
        item.get("issue_id") == "issue-2" and item["reason"] == "MISSING_LEGAL_TIME"
        for item in plan["unresolved_fields"]
    )


def test_compile_query_keeps_projected_termination_hypothetical_and_unbound_from_retirement():
    question = (
        "Tôi sinh tháng 10/1966, đóng BHXH bắt buộc được 26 năm 4 tháng, đóng bảo hiểm thất "
        "nghiệp được 10 năm. Tôi dự kiến tiếp tục làm việc, đóng BHXH, bảo hiểm thất nghiệp đến "
        "tháng 4/2026 rồi sẽ xin nghỉ việc. Tôi xin hỏi, khi nghỉ việc tôi muốn hưởng chế độ "
        "bảo hiểm thất nghiệp có được không? Sau khi hưởng xong bảo hiểm thất nghiệp tôi muốn "
        "giám định sức khỏe để xin nghỉ hưu trước tuổi có được không (Nếu sức khỏe suy giảm > "
        "61%)? Nếu đủ điều kiện nghỉ hưu trước tuổi thì mức lương hưu thấp nhất có được bằng "
        "mức lương cơ sở không?"
    )

    plan = compile_query(question)

    assert len(plan["issues"]) == 3
    scenario = next(
        fact for fact in plan["case_facts"] if fact["type"] == "SCENARIO_EMPLOYMENT_TERMINATED"
    )
    assert scenario["assertion_status"] == "HYPOTHETICAL"
    assert scenario["date_interval"] == {"start": "2026-04-01", "end": "2026-04-30"}
    assert scenario["date_source_span"] == _span(question, "tháng 4/2026")
    assert plan["issues"][0]["time_basis_fact_ids"] == [scenario["case_fact_id"]]
    assert plan["issues"][0]["time_basis_source"] == "question_event_scenario"
    for issue in plan["issues"][1:]:
        assert issue["legal_interval"] is None
        assert issue["time_basis"] == "UNRESOLVED"
        assert issue["time_basis_fact_ids"] == []
        assert any(
            item.get("issue_id") == issue["issue_id"] and item["reason"] == "MISSING_LEGAL_TIME"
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


def test_compile_query_resolves_scenario_time_without_asserting_event_occurred():
    plan = compile_query("Điều kiện hưởng BHTN nếu tôi chấm dứt tại ngày 01/01/2020 là gì?")

    assert plan["issues"][0]["legal_as_of"] == "2020-01-01"
    assert not any(fact["type"] == "EMPLOYMENT_TERMINATED" for fact in plan["case_facts"])
    scenario = next(
        fact for fact in plan["case_facts"] if fact["type"] == "SCENARIO_EMPLOYMENT_TERMINATED"
    )
    assert scenario["assertion_status"] == "HYPOTHETICAL"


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


@pytest.mark.parametrize(
    "question",
    [
        "Tôi có được hưởng trợ cấp thôi việc không?",
        "Công ty tôi phải trả trợ cấp thôi việc như thế nào?",
        "Trường hợp của tôi có được hưởng trợ cấp thất nghiệp không?",
    ],
)
def test_compile_query_marks_personal_application_without_inventing_case_facts(question):
    plan = compile_query(question, legal_as_of="2025-01-01")
    assert plan["issues"]
    assert plan["requires_case_application"] is True
    assert plan["case_facts"] == []


def test_compile_query_keeps_first_person_rule_lookup_as_source_question():
    plan = compile_query(
        "Tôi muốn biết Điều 46 Bộ luật 45/2019/QH14 quy định gì?",
        legal_as_of="2025-01-01",
    )
    assert plan["issues"]
    assert plan["requires_case_application"] is False


@pytest.mark.parametrize(
    "question",
    [
        "Thử việc là gì? Nội dung thử việc bao gồm những gì?",
        "Kết thúc thời gian thử việc thì xử lý thế nào?",
        "Điều kiện hưởng trợ cấp thất nghiệp",
        "Tiền lương tháng đóng bảo hiểm xã hội theo quy định pháp luật",
        "Quyền đơn phương chấm dứt hợp đồng lao động của người sử dụng lao động",
        "Phụ lục hợp đồng lao động khi thay đổi thời giờ làm việc",
        "Nghị định 38/2022/NĐ-CP quy định mức lương tối thiểu. Tôi xin hỏi, thông tin này có đúng không?",
        "Công ty tôi có hợp đồng lao động. Đề nghị cơ quan chức năng hướng dẫn hồ sơ hưởng trợ cấp thất nghiệp.",
    ],
)
def test_legal_topics_and_contextual_requests_keep_issues_without_inventing_time(question):
    plan = compile_query(question)
    assert plan["issues"]
    assert plan["question"] == question
    assert all(issue["legal_as_of"] is None for issue in plan["issues"])
    for issue in plan["issues"]:
        span = issue["source_span"]
        assert question[span["start"] : span["end"]] == span["text"]


@pytest.mark.parametrize(
    "question",
    [
        "Tôi đã đóng bảo hiểm xã hội.",
        "Tôi ký hợp đồng lao động và nhận lương hàng tháng.",
        "Quyền truy cập thư mục trên máy tính",
        "Thời gian nấu cơm",
        "Tôi xin hỏi, thông tin này có đúng không?",
    ],
)
def test_topic_support_does_not_turn_narration_or_unrelated_text_into_legal_asks(question):
    assert not compile_query(question, legal_as_of="2026-09-04")["issues"]


def test_legal_validity_question_uses_asked_end_date():
    plan = compile_query(
        "Phụ lục ký trước ngày 1/1/2021. Phụ lục còn hiệu lực đến ngày 31/12/2021 không?"
    )
    assert plan["issues"][0]["legal_as_of"] == "2021-12-31"
    assert plan["issues"][0]["time_basis_source"] == "question_legal_validity_date"


def test_back_contribution_question_keeps_prior_month_window():
    plan = compile_query(
        "Tôi thực tập từ tháng 9/2017, chính thức từ tháng 11/2017, công ty mới đóng BHXH từ tháng 5/2018. Tôi có được đóng bù BHXH những tháng trước đó không?"
    )
    assert plan["issues"][0]["legal_interval"] == {"start": "2017-09-01", "end": "2018-04-30"}


@pytest.mark.parametrize(
    "narrative",
    [
        "quá trình đóng BHXH",
        "lịch sử đóng BHXH",
        "diễn biến bệnh",
    ],
)
def test_personal_history_is_not_legislative_change_history(narrative):
    plan = compile_query(
        f"Tôi có {narrative} từ năm 2010. Tôi có được hưởng lương hưu không?",
        legal_as_of="2017-12-26",
    )
    assert plan["intent"] != "CHANGE_HISTORY"
    assert plan["issues"]


@pytest.mark.parametrize("prefix", ["Lịch sử sửa đổi", "Quá trình sửa đổi", "Diễn biến thay đổi"])
def test_legislative_history_remains_interval_scoped(prefix):
    plan = compile_query(f"{prefix} Điều 36 từ ngày 01/01/2020 đến ngày 01/01/2024?")
    assert plan["intent"] == "CHANGE_HISTORY"
    assert plan["legal_interval"]["start"] == "2020-01-01"
    assert plan["legal_interval"]["end"] == "2024-01-01"


@pytest.mark.parametrize(
    "question",
    [
        "Thay đổi điều kiện đóng BHXH thì tôi có được hưởng trợ cấp không?",
        "Tôi có quá trình thay đổi mức lương. Tôi có được hưởng lương hưu không?",
        "Sau các lần thay đổi mức lương, tôi có được hưởng lương hưu không?",
    ],
)
def test_changes_to_personal_conditions_are_not_legislative_history(question):
    assert compile_query(question, legal_as_of="2026-09-04")["intent"] != "CHANGE_HISTORY"


def test_insurance_list_and_decimal_comma_stay_in_one_issue():
    plan = compile_query(
        "Công ty có phải hoàn trả BHXH, BHYT, BHTN "
        "(theo tỷ lệ công ty phải đóng 21,5%) trong thời gian thử việc hay không?"
    )
    assert len(plan["issues"]) == 1
    assert "21,5%" in plan["issues"][0]["text"]


def test_antecedent_context_is_kept_alongside_inferred_dates():
    question = (
        "Mẹ tôi đóng BHXH từ tháng 07/2010 đến tháng 5/2012. "
        "Công ty nợ BHXH nên mẹ tôi chưa được chốt sổ. "
        "Đề nghị cơ quan có thẩm quyền xem xét, giải quyết trường hợp của mẹ tôi."
    )
    plan = compile_query(question)
    assert any(f["type"] == "INSURANCE_CONTRIBUTION" for f in plan["case_facts"])
    context = next(f for f in plan["case_facts"] if f["type"] == "USER_CONTEXT")
    assert "chưa được chốt sổ" in context["value"]
    span = context["source_span"]
    assert question[span["start"] : span["end"]] == context["value"]
    assert context["case_fact_id"] in plan["issues"][0]["case_fact_ids"]
