"""Ca nhỏ kiểm phép chiếu mốc thời gian, không bổ sung câu hỏi benchmark."""

import copy

import pytest

from labor_law_rag.evaluation.source_scoring import score_query_time_bindings


def _fixture(*, month=False):
    check = (
        {"legal_interval": {"start": "2026-07-01", "end": "2026-08-01"}}
        if month
        else {"legal_date": "2022-03-01"}
    )
    labels = [
        {
            "query_id": "q",
            "family_id": "f",
            "evaluation_role": "DEVELOPMENT_EXPOSED",
            "issues": [
                {
                    "issue_id": "gold_a",
                    "question_span": {"start": 20, "end": 40},
                    "temporal_applicability_gold": [check, {**check, "expected": "FALSE"}],
                }
            ],
        }
    ]
    issue = {
        "issue_id": "pred_a",
        "source_span": {"start": 18, "end": 42},
        "legal_as_of": None if month else "2022-03-01",
        "legal_interval": {"start": "2026-07-01", "end": "2026-07-31", "source": "question"}
        if month
        else None,
    }
    plans = {
        ("C1", "q"): [
            {
                "stage": "QUERY_PLAN",
                "query_plan": {"intent": "APPLICABILITY_WITH_FACTS", "issues": [issue]},
            }
        ]
    }
    predictions = [{"system": "C1", "query_id": "q", "run_status": "COMPLETED"}]
    return labels, predictions, plans


@pytest.mark.parametrize("month", [False, True])
def test_time_binding_is_counted_per_issue_anchor_not_per_candidate(month):
    result = score_query_time_bindings(*_fixture(month=month))
    c1 = result["systems"]["C1"]
    assert c1["anchor_count"] == 1
    assert c1["time_anchor_accuracy"]["value"] == 1
    assert result["systems"]["B0"]["status"] == "NOT_EVALUATED_BY_B0"
    assert result["scope"] == "QUERY_PLAN_ANCHOR_PROJECTION_NOT_ELIGIBILITY"


def test_question_mark_trim_does_not_break_binding_to_the_actual_compiler_span():
    labels, predictions, plans = _fixture()
    labels[0]["issues"][0]["question_span"] = {"start": 20, "end": 32, "text": "Câu hỏi này?"}
    plans[("C1", "q")][0]["query_plan"]["issues"][0]["source_span"] = {
        "start": 10,
        "end": 31,
        "text": "Tôi hỏi:  Câu hỏi này",
    }
    result = score_query_time_bindings(labels, predictions, plans)["systems"]["C1"]
    assert result["time_anchor_accuracy"]["value"] == 1


@pytest.mark.parametrize(
    "mutation",
    [
        "missing",
        "wrong_date",
        "ambiguous",
        "failure",
        "duplicate_plan",
        "partial_overlap",
        "invalid_span",
    ],
)
def test_missing_or_unbound_projection_stays_in_the_fixed_denominator(mutation):
    labels, predictions, plans = _fixture()
    events = plans[("C1", "q")]
    plan = events[0]["query_plan"]
    if mutation == "missing":
        events.clear()
    elif mutation == "wrong_date":
        plan["issues"][0]["legal_as_of"] = "2022-03-02"
    elif mutation == "ambiguous":
        plan["issues"].append(copy.deepcopy(plan["issues"][0]))
    elif mutation == "failure":
        predictions[0]["run_status"] = "RUN_FAILURE"
    elif mutation == "duplicate_plan":
        events.append(copy.deepcopy(events[0]))
    elif mutation == "partial_overlap":
        plan["issues"][0]["source_span"] = {"start": 30, "end": 60}
    elif mutation == "invalid_span":
        plan["issues"][0]["source_span"] = {"start": 31, "end": 29}
    result = score_query_time_bindings(labels, predictions, plans)["systems"]["C1"]
    assert result["anchor_count"] == 1
    assert result["time_anchor_accuracy"]["value"] == 0


@pytest.mark.parametrize(
    "mutation", ["invent_day", "history_intent", "shorten_month", "exclusive_native_end"]
)
def test_month_precision_is_not_a_day_or_a_request_for_change_history(mutation):
    labels, predictions, plans = _fixture(month=True)
    plan = plans[("C1", "q")][0]["query_plan"]
    if mutation == "invent_day":
        plan["issues"][0].update(legal_as_of="2026-07-01", legal_interval=None)
    elif mutation == "history_intent":
        plan["intent"] = "CHANGE_HISTORY"
    elif mutation == "shorten_month":
        plan["issues"][0]["legal_interval"]["end"] = "2026-07-30"
    elif mutation == "exclusive_native_end":
        plan["issues"][0]["legal_interval"]["end"] = "2026-08-01"
    result = score_query_time_bindings(labels, predictions, plans)["systems"]["C1"]
    assert result["time_anchor_accuracy"]["value"] == 0


@pytest.mark.parametrize("warning_issue,expected", [("pred_a", 1.0), ("other", 0.0)])
def test_false_missing_time_warning_is_bound_to_the_gold_issue(warning_issue, expected):
    labels, predictions, plans = _fixture()
    plan = plans[("C1", "q")][0]["query_plan"]
    plan["issues"][0]["legal_as_of"] = None
    plan["unresolved_fields"] = [
        {
            "field": "legal_as_of",
            "issue_id": warning_issue,
            "reason": "MISSING_LEGAL_TIME",
        }
    ]
    # Cảnh báo toàn câu có thể thuộc issue khác, không được gán sang issue có gold.
    predictions[0]["reason_code"] = "MISSING_LEGAL_TIME"
    result = score_query_time_bindings(labels, predictions, plans)["systems"]["C1"]
    metric = result["missing_legal_time"]
    assert metric["assessed_negative_anchors"] == 1
    assert metric["unassessed_anchors"] == 0
    assert metric["false_positive_rate"] == {"value": expected, "denominator": 1}
    assert metric["positive_case_recall_status"] == "NOT_MEASURED_NO_POSITIVE_CONTROLS"


@pytest.mark.parametrize("mutation", ["unbound", "failure", "history", "duplicate_issue_id"])
def test_unassessable_time_warning_is_not_counted_as_a_correct_silence(mutation):
    labels, predictions, plans = _fixture()
    plan = plans[("C1", "q")][0]["query_plan"]
    if mutation == "unbound":
        plan["issues"].clear()
    elif mutation == "failure":
        predictions[0]["run_status"] = "RUN_FAILURE"
    elif mutation == "history":
        plan["intent"] = "CHANGE_HISTORY"
    else:
        other = copy.deepcopy(plan["issues"][0])
        other["source_span"] = {"start": 60, "end": 80}
        plan["issues"].append(other)
    result = score_query_time_bindings(labels, predictions, plans)["systems"]["C1"]
    metric = result["missing_legal_time"]
    assert metric["assessed_negative_anchors"] == 0
    assert metric["unassessed_anchors"] == 1
    assert metric["false_positive_count"] == 0
    assert metric["false_positive_rate"]["denominator"] == 0
