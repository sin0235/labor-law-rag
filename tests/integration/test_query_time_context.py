"""Kiểm bối cảnh theo từng ý, không dùng compiler hoặc suy ngày sự kiện."""

from copy import deepcopy
from typing import Any, cast

import pytest

from labor_law_rag.retrieval.query_time_context import apply_query_time_context


@pytest.fixture
def context():
    return {
        "lookup_date": "2026-09-04",
        "basis": "AS_OF_PUBLICATION_SCENARIO",
        "source_url": "https://example.gov.vn/nguon-cau-hoi",
        "source_sha256": "a" * 64,
    }


def _issue(issue_id):
    return {
        "issue_id": issue_id,
        "text": "Điều kiện áp dụng là gì?",
        "time_basis": "UNRESOLVED",
        "time_basis_source": None,
        "legal_as_of": None,
        "legal_interval": None,
        "time_basis_source_spans": [],
        "time_basis_fact_ids": [],
        "case_fact_ids": [],
    }


def _field(issue_id, reason="MISSING_LEGAL_TIME"):
    return {"issue_id": issue_id, "field": "legal_as_of", "reason": reason}


@pytest.mark.parametrize(
    "question",
    [
        "Theo Nghị định số 12/2022/NĐ-CP, tỷ lệ trả bù là bao nhiêu?",
        "Nghị quyết 261/2025/QH15 ngày 11/12/2025 áp dụng cho ai?",
        "Theo Nghị định 173/2025/NĐ-CP và Luật BHXH năm 2024, phải đóng thế nào?",
        "Nghị định 38/2022/NĐ-CP có hiệu lực ngày 1/7/2022 quy định thế nào?",
    ],
)
@pytest.mark.parametrize(
    "basis",
    [
        "USER_REQUEST_DATE",
        "AS_OF_PUBLICATION_SCENARIO",
        "AS_OF_SNAPSHOT_SCENARIO",
    ],
)
def test_missing_time_fills_per_issue_despite_raw_document_dates(context, question, basis):
    context["basis"] = basis
    plan = {
        "question": question,
        "issues": [_issue("missing"), _issue("event")],
        "unresolved_fields": [
            _field("missing"),
            _field("event", "UNRESOLVED_LEGAL_TIME_BASIS"),
        ],
        "legal_as_of": None,
    }
    result = apply_query_time_context(plan, context)
    issue = result["issues"][0]
    assert issue["legal_as_of"] == context["lookup_date"]
    assert issue["legal_interval"] is None
    assert issue["time_basis"] == f"LEGAL_AS_OF:{context['lookup_date']} ({basis})"
    assert issue["time_basis_source"] == basis
    assert issue["time_basis_fact_ids"] == issue["time_basis_source_spans"] == []
    assert result["issues"][1] == plan["issues"][1]
    assert result["unresolved_fields"] == [plan["unresolved_fields"][1]]
    assert result["legal_as_of"] is None
    assert result["question"] == question


@pytest.mark.parametrize(
    "reason",
    [
        "UNRESOLVED_LEGAL_TIME_BASIS",
        "MISSING_EVENT_TIME_FACT",
        "INVALID_EVENT_TIME_FACT",
        "AMBIGUOUS_EVENT_TIME_FACT",
    ],
)
@pytest.mark.parametrize("also_missing", [False, True])
def test_context_never_overrides_unresolved_event_basis(context, reason, also_missing):
    fields = [_field("event", reason)]
    if also_missing:
        fields.append(_field("event"))
    plan = {"issues": [_issue("event")], "unresolved_fields": fields}
    result = apply_query_time_context(plan, context)
    assert result["issues"] == plan["issues"]
    assert result["unresolved_fields"] == fields


def test_business_background_date_cannot_be_replaced_by_lookup_date(context):
    from labor_law_rag.retrieval.query_compiler import compile_query

    plan = compile_query(
        "Công ty tôi có một chi nhánh được thành lập từ tháng 5/2021. "
        "Sau dịch, công ty muốn cắt giảm lao động. "
        "Tôi xin hỏi trợ cấp mất việc được tính như thế nào?"
    )
    assert plan["issues"][0]["legal_time_scope"] == "UNRESOLVED_EVENT"
    result = apply_query_time_context(plan, context)
    assert result["issues"][0]["legal_as_of"] is None
    assert result["issues"][0]["legal_interval"] is None
    assert result["issues"][0]["time_basis"] == "UNRESOLVED"


def test_resolved_as_of_and_interval_remain_when_another_issue_is_filled(context):
    as_of = _issue("as_of")
    as_of.update(
        legal_as_of="2022-03-01",
        time_basis="LEGAL_AS_OF:2022-03-01 (question_event)",
        time_basis_source="question_event",
        time_basis_fact_ids=["termination"],
        time_basis_source_spans=[{"start": 0, "end": 8, "text": "1/3/2022"}],
    )
    interval = _issue("interval")
    interval.update(
        legal_interval={"start": "2025-05", "end": "2025-06", "precision": "MONTH"},
        time_basis="LEGAL_INTERVAL",
        time_basis_source="question",
    )
    plan = {
        "legal_as_of": "2022-03-01",
        "legal_as_of_source": "question_event",
        "issues": [as_of, interval, _issue("missing")],
        "unresolved_fields": [_field("missing")],
    }
    result = apply_query_time_context(plan, context)
    assert result["issues"][:2] == [as_of, interval]
    assert result["issues"][2]["legal_as_of"] == context["lookup_date"]
    assert result["legal_as_of"] == plan["legal_as_of"]
    assert result["legal_as_of_source"] == plan["legal_as_of_source"]
    assert result["unresolved_fields"] == []


def test_all_missing_issues_set_shared_lookup_date(context):
    plan = {"issues": [_issue("a"), _issue("b")], "unresolved_fields": [_field("a"), _field("b")]}
    result = apply_query_time_context(plan, context)
    assert result["legal_as_of"] == context["lookup_date"]
    assert result["legal_as_of_source"] == context["basis"]
    assert result["unresolved_fields"] == []


def test_issue_without_missing_field_is_not_filled(context):
    plan = {"issues": [_issue("a")], "unresolved_fields": []}
    result = apply_query_time_context(plan, context)
    assert result["issues"] == plan["issues"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("lookup_date", "2026-02-30"),
        ("lookup_date", "20260904"),
        ("lookup_date", 20260904),
        ("basis", "IMPLICIT_CURRENT_DATE"),
        ("source_url", "http://example.gov.vn/question"),
        ("source_url", ""),
        ("source_url", None),
        ("source_sha256", "a" * 63),
        ("source_sha256", "A" * 64),
        ("source_sha256", "g" * 64),
        ("source_sha256", None),
    ],
)
def test_invalid_context_provenance_is_rejected_without_mutation(context, key, value):
    context[key] = value
    plan = {"issues": [_issue("a")], "unresolved_fields": [_field("a")]}
    original = deepcopy(plan)
    with pytest.raises(ValueError):
        apply_query_time_context(plan, context)
    assert plan == original


@pytest.mark.parametrize("key", ["lookup_date", "basis", "source_url", "source_sha256"])
def test_missing_provenance_field_is_rejected(context, key):
    del context[key]
    with pytest.raises(ValueError):
        apply_query_time_context({}, context)


def test_extra_provenance_field_is_rejected(context):
    context["event_date"] = "2025-03-12"
    with pytest.raises(ValueError):
        apply_query_time_context({}, context)


@pytest.mark.parametrize("period", ["đầu năm 2026", "đầu tháng 2/2026"])
def test_asserted_beginning_period_ends_at_publication_without_inventing_event_date(
    context, period
):
    from labor_law_rag.retrieval.query_compiler import compile_query

    context["lookup_date"] = "2026-02-13"
    question = f"Công ty đổi tên pháp nhân vào {period} thì tôi có được trả bảo hiểm cho hai tháng thử việc không?"
    plan = compile_query(question)
    original = deepcopy(plan)
    result = apply_query_time_context(plan, context)
    issue = result["issues"][0]
    assert issue["legal_as_of"] is None
    assert issue["legal_interval"]["end"] == context["lookup_date"]
    assert issue["original_legal_interval"] == original["issues"][0]["legal_interval"]
    assert issue["interval_end_context"] == context
    assert issue["legal_period_qualifier"] == "đầu"
    assert result["legal_interval"] == issue["legal_interval"]
    assert plan == original


@pytest.mark.parametrize("period", ["năm 2026", "cuối năm 2026", "giữa năm 2026", "đầu năm 2027"])
def test_publication_context_does_not_shorten_explicit_or_future_period(context, period):
    from labor_law_rag.retrieval.query_compiler import compile_query

    context["lookup_date"] = "2026-02-13"
    plan = compile_query(f"Công ty đổi tên vào {period} thì tôi có được trả bảo hiểm không?")
    assert apply_query_time_context(plan, context)["issues"] == plan["issues"]


def test_hypothetical_beginning_period_is_not_capped_at_publication(context):
    from labor_law_rag.retrieval.query_compiler import compile_query

    context["lookup_date"] = "2026-02-13"
    plan = compile_query(
        "Nếu công ty sẽ đổi tên vào đầu năm 2026 thì tôi có được trả bảo hiểm không?"
    )
    assert apply_query_time_context(plan, context)["issues"] == plan["issues"]


@pytest.mark.parametrize("context", [[], "2026-09-04", 42])
def test_non_object_context_is_rejected(context):
    with pytest.raises(ValueError):
        apply_query_time_context({}, context)


def test_result_and_attached_context_do_not_alias_original_inputs(context):
    plan = {
        "issues": [_issue("missing"), _issue("event")],
        "unresolved_fields": [_field("missing"), _field("event", "UNRESOLVED_LEGAL_TIME_BASIS")],
        "case_facts": [{"case_fact_id": "fact", "value": {"precision": "MONTH"}}],
    }
    original_plan, original_context = deepcopy(plan), deepcopy(context)
    result = apply_query_time_context(plan, context)
    assert plan == original_plan
    assert context == original_context
    assert result is not plan
    result["issues"][1]["case_fact_ids"].append("fact")
    result["unresolved_fields"][0]["reason"] = "changed"
    result["case_facts"][0]["value"]["precision"] = "DAY"
    result["query_time_context"]["lookup_date"] = "2000-01-01"
    assert plan == original_plan
    assert context == original_context


def test_absent_context_returns_original_plan():
    plan = {"issues": [_issue("missing")], "unresolved_fields": [_field("missing")]}
    assert apply_query_time_context(plan, None) is plan


def _open_period_plan():
    question = "Từ ngày 15/5/2025 đến nay, điều kiện áp dụng là gì?"
    start = question.index("15/5/2025")
    issue = _issue("period")
    issue.update(
        legal_time_scope="OPEN_PERIOD",
        legal_period_start="2025-05-15",
        pending_legal_period={
            "source_spans": [
                {"start": start, "end": start + 9, "text": "15/5/2025"},
            ]
        },
    )
    return {
        "question": question,
        "issues": [issue],
        "case_facts": [],
        "unresolved_fields": [_field("period", "OPEN_LEGAL_PERIOD_END")],
    }


def test_open_period_closes_at_lookup_context_without_inventing_event_day(context):
    plan = _open_period_plan()
    original = deepcopy(plan)
    result = apply_query_time_context(plan, context)
    issue = result["issues"][0]
    expected = {"start": "2025-05-15", "end": context["lookup_date"]}
    assert issue["legal_interval"] == result["legal_interval"] == expected
    assert issue["legal_as_of"] is result["legal_as_of"] is None
    assert issue["time_basis_source"] == f"question_period+{context['basis']}"
    assert issue["time_basis"] == (
        f"LEGAL_INTERVAL:2025-05-15..{context['lookup_date']} (question_period+{context['basis']})"
    )
    assert issue["interval_end_context"] == context
    assert issue["interval_end_context"] is not context
    assert (
        issue["time_basis_source_spans"]
        == plan["issues"][0]["pending_legal_period"]["source_spans"]
    )
    assert issue["time_basis_fact_ids"] == result["case_facts"] == []
    assert result["unresolved_fields"] == []
    assert plan == original


def test_open_period_with_lookup_before_start_remains_unresolved(context):
    plan = _open_period_plan()
    context["lookup_date"] = "2025-05-14"
    original = deepcopy(plan)
    result = apply_query_time_context(plan, context)
    assert result["issues"] == plan["issues"]
    assert result["unresolved_fields"] == plan["unresolved_fields"]
    assert result["case_facts"] == []
    assert "interval_end_context" not in result["issues"][0]
    assert plan == original


def test_open_period_does_not_erase_another_blocker_on_same_issue(context):
    plan = _open_period_plan()
    plan["issues"].append(_issue("missing"))
    plan["unresolved_fields"].extend(
        [
            _field("period", "UNRESOLVED_LEGAL_TIME_BASIS"),
            _field("missing"),
        ]
    )
    original = deepcopy(plan)
    result = apply_query_time_context(plan, context)
    assert result["issues"][0] == plan["issues"][0]
    assert result["unresolved_fields"] == plan["unresolved_fields"][:2]
    assert result["issues"][1]["legal_as_of"] == context["lookup_date"]
    assert "interval_end_context" not in result["issues"][0]
    assert result["case_facts"] == []
    assert plan == original


def test_lookup_date_does_not_replace_missing_legislative_history_interval(context):
    from labor_law_rag.retrieval.query_compiler import compile_query

    plan = compile_query("Lịch sử sửa đổi Điều 36?")
    result = apply_query_time_context(plan, context)
    assert result["intent"] == "CHANGE_HISTORY"
    assert result["issues"][0]["time_basis"] == "UNRESOLVED"
    assert result["unresolved_fields"] == plan["unresolved_fields"]


def test_real_pension_question_crosses_graph_time_contract(context):
    from types import SimpleNamespace

    from labor_law_rag.retrieval.graph import (
        QueryEligibilityContext,
        _content_query_scope,
        query_plan_sha256,
    )
    from labor_law_rag.retrieval.query_compiler import compile_query

    question = (
        "Xin đề nghị BHXH giải đáp thắc mắc sau: Trường hợp đối tượng đang đóng BHXH "
        "với mức lương nhỏ hơn mức trần hiện nay (26 triệu đồng) thì đối tượng này có "
        "cách nào để được đóng BHXH với mức trần được không? Đối tượng đang hưởng lương "
        "hưu mà có quá trình đóng BHXH không theo hệ số lương nhà nước mà do người sử "
        "dụng lao động quyết định thì mỗi năm lương hưu của đối tượng này thay đổi như "
        "thế nào và cách tính ra sao?"
    )
    context = {**context, "lookup_date": "2017-12-26"}
    plan = apply_query_time_context(compile_query(question), context)
    assert plan["intent"] != "CHANGE_HISTORY"
    assert len(plan["issues"]) == 3
    graph = SimpleNamespace(
        manifest={
            "graph_role": "CONTENT_QUERY_SCOPED",
            "logical_units_sha256": "b" * 64,
            "snapshot_cutoff": "2026-09-04",
            "graph_snapshot_id": "snapshot:test",
        }
    )
    receipt = QueryEligibilityContext(
        query_plan_sha256(plan),
        "b" * 64,
        "2026-09-04",
        "c" * 64,
        {},
        {},
        {},
        {},
        {},
    )
    for issue in plan["issues"]:
        # Fixture nhẹ thay GraphStore chỉ cung cấp manifest cho kiểm thử scope.
        scope = _content_query_scope(plan, cast(Any, graph), receipt, issue["issue_id"])
        assert scope is not None
        scoped, selected = scope
        assert scoped["legal_as_of"] == "2017-12-26"
        assert selected["legal_interval"] is None
