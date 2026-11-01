from copy import deepcopy

import pytest

from labor_law_rag.evaluation.source_history_scoring import score_history_evidence


def _clause(article_key, document_number, text):
    return {
        "article_key": article_key,
        "document_number": document_number,
        "text": text,
        "source_span": {"start": 0, "end": len(text)},
        "source": {"source_url": "https://example.test/law", "sha256": "a" * 64},
    }


def _context(clause, version_id, context_sha256="prompt-a"):
    return {
        "context_sha256": context_sha256,
        "text": clause["text"],
        "article_key": clause["article_key"],
        "citation": {"document_number": clause["document_number"]},
        "version_id": version_id,
    }


def _fixture():
    clauses = {
        "old_rule": _clause("article-old", "Nghị định cũ", "Nghỉ phép hằng năm là mười hai ngày"),
        "new_rule": _clause("article-new", "Nghị định mới", "Nghỉ phép hằng năm là mười bốn ngày"),
        "amendment": _clause(
            None, "Nghị định 10/2020", "Điều 1 sửa đổi thời điểm áp dụng quy định"
        ),
        "effective": _clause(None, "Nghị định 10/2020", "Có hiệu lực kể từ ngày một tháng hai"),
    }
    labels = [
        {
            "query_id": "q1",
            "family_id": "family-1",
            "evaluation_role": "TEST",
            "issue_coverage": "PARTIAL",
            "issues": [
                {
                    "issue_id": "issue-1",
                    "question_span": "nghỉ phép qua các thời kỳ",
                    "intent": "CHANGE_HISTORY",
                    "stages": [
                        {
                            "stage_id": "stage-1",
                            "rule_clause_ids": ["old_rule"],
                            "start_date": "2019-01-01",
                            "start_basis": ["old_rule"],
                            "end_date": "2020-02-01",
                            "end_status": "SOURCE_SUPPORTED",
                            "end_basis": ["amendment"],
                        },
                        {
                            "stage_id": "stage-2",
                            "rule_clause_ids": ["new_rule"],
                            "start_date": "2020-02-01",
                            "start_basis": ["amendment"],
                            "end_date": None,
                            "end_status": "UNKNOWN",
                            "end_basis": [],
                        },
                    ],
                    "actions": [
                        {
                            "action_id": "action-1",
                            "before_stage_id": "stage-1",
                            "after_stage_id": "stage-2",
                            "operation": "AMENDS",
                            "basis": ["amendment"],
                            "effective_date": "2020-02-01",
                            "effective_basis": ["effective"],
                            "target_document": "Nghị định cũ",
                            "target_scope": "ARTICLE",
                            "target_locator": "Điều 4",
                        }
                    ],
                }
            ],
        }
    ]
    contexts = [
        _context(clauses["old_rule"], "version-old"),
        _context(clauses["new_rule"], "version-new"),
        _context(clauses["amendment"], "version-amendment"),
        _context(clauses["effective"], "version-amendment"),
    ]
    predictions = [
        {
            "system": system,
            "query_id": "q1",
            "run_status": "COMPLETED",
            "contexts": deepcopy(contexts),
        }
        for system in ("B0", "C1")
    ]
    return labels, clauses, predictions


def _system(report, name="B0"):
    return report["systems"][name]


def _alignment(clauses):
    versions = {
        "old_rule": "version-old",
        "new_rule": "version-new",
        "amendment": "version-amendment",
        "effective": "version-amendment",
    }
    return {
        "scope": "SOURCE_FRAGMENT_VERSION_CANDIDATES_NOT_ELIGIBILITY",
        "clause_bindings": {
            system: {
                key: {
                    "status": "SINGLE",
                    "candidate_version_ids": [versions[key]],
                    "projected_text": clause["text"],
                }
                for key, clause in clauses.items()
            }
            for system in ("B0", "C1")
        },
    }


def test_bound_history_rejects_same_text_from_wrong_version():
    labels, clauses, predictions = _fixture()
    predictions[1]["contexts"][0]["version_id"] = "wrong-version"
    report = score_history_evidence(
        labels, clauses, predictions, source_alignment=_alignment(clauses)
    )
    assert report["systems"]["C1"]["history_stage_source_completion"]["value"] == 1
    bound = report["source_version_evidence"]["systems"]
    assert bound["B0"]["history_stage_bound_source_completion"] == {"value": 1.0, "denominator": 2}
    assert bound["C1"]["history_stage_bound_source_completion"] == {"value": 0.5, "denominator": 2}
    assert bound["C1"]["history_action_bound_source_completion"]["value"] == 1


def test_ambiguous_gold_binding_is_unmeasured_with_group_counts_preserved():
    labels, clauses, predictions = _fixture()
    alignment = _alignment(clauses)
    alignment["clause_bindings"]["C1"]["amendment"].update(
        status="AMBIGUOUS", candidate_version_ids=["parent", "child"]
    )
    report = score_history_evidence(labels, clauses, predictions, source_alignment=alignment)
    for system, result in report["source_version_evidence"]["systems"].items():
        assert result["history_stage_bound_source_completion"] == {"value": None, "denominator": 0}
        assert result["history_action_bound_source_completion"] == {"value": None, "denominator": 0}
        assert result["stage_group_count"] == 2 and result["action_group_count"] == 1
        assert result["required_clause_count"] == 4
        assert result["unresolved_clause_ids"] == (["amendment"] if system == "C1" else [])
        assert all(row["value"] is None for row in result["per_query"][0]["groups"])


def test_two_version_history_and_action_complete_for_both_systems():
    labels, clauses, predictions = _fixture()

    report = score_history_evidence(labels, clauses, predictions)

    assert report["scope"] == "EXACT_PRIMARY_TEXT_NOT_HISTORY_ENTAILMENT_OR_ELIGIBILITY"
    assert report["joint_query_scope"] == "HISTORY_ISSUES_ONLY"
    assert report["not_measured"] == [
        "full_temporal_applicability",
        "semantic_entailment",
        "version_alignment",
        "full_query_completeness",
    ]
    assert _system(report)["history_stage_source_completion"] == {
        "value": 1.0,
        "denominator": 2,
    }
    assert _system(report)["history_action_source_completion"] == {
        "value": 1.0,
        "denominator": 1,
    }
    assert _system(report)["history_joint_source_completion"] == {
        "value": 1.0,
        "denominator": 1,
    }
    for metric in (
        "history_stage_source_completion",
        "history_action_source_completion",
        "history_joint_source_completion",
    ):
        assert _system(report)[metric] == _system(report, "C1")[metric]
    assert _system(report)["per_query"] == _system(report, "C1")["per_query"]


def test_complete_annotation_does_not_expand_history_scope():
    labels, clauses, predictions = _fixture()
    labels[0]["issue_coverage"] = "COMPLETE"

    report = score_history_evidence(labels, clauses, predictions)

    assert report["joint_query_scope"] == "HISTORY_ISSUES_ONLY"
    assert "full_query_completeness" in report["not_measured"]
    assert set(report["systems"]["B0"]) >= {
        "history_stage_source_completion",
        "history_action_source_completion",
        "history_joint_source_completion",
    }


def test_missing_effectivity_and_zero_action_denominator():
    labels, clauses, predictions = _fixture()
    for prediction in predictions:
        prediction["contexts"] = [
            context
            for context in prediction["contexts"]
            if context["text"] != clauses["effective"]["text"]
        ]

    report = score_history_evidence(labels, clauses, predictions)

    assert _system(report)["history_action_source_completion"] == {
        "value": 0.0,
        "denominator": 1,
    }
    assert _system(report)["history_joint_source_completion"]["value"] == 0.0
    assert _system(report)["per_query"][0]["actions"][0]["reason"] == "MISSING_SOURCE_SPAN"

    labels[0]["issues"][0]["actions"] = []
    empty_action_report = score_history_evidence(labels, clauses, predictions)
    assert _system(empty_action_report)["history_action_source_completion"] == {
        "value": None,
        "denominator": 0,
    }


def test_joint_requires_every_history_group_in_one_prompt_hash():
    labels, clauses, predictions = _fixture()
    contexts = predictions[0]["contexts"]
    for context in contexts:
        context["context_sha256"] = (
            "prompt-stage-1"
            if context["text"] in {clauses["old_rule"]["text"], clauses["amendment"]["text"]}
            else "prompt-stage-2"
        )
    contexts.append(_context(clauses["amendment"], "version-amendment", "prompt-stage-2"))
    predictions[1]["contexts"] = deepcopy(contexts)

    report = score_history_evidence(labels, clauses, predictions)

    assert _system(report)["history_stage_source_completion"] == {
        "value": 1.0,
        "denominator": 2,
    }
    assert _system(report)["history_action_source_completion"]["value"] == 1.0
    assert _system(report)["history_joint_source_completion"]["value"] == 0.0
    assert _system(report)["per_query"][0]["joint_reason"] == (
        "NO_SINGLE_PROMPT_COVERS_ALL_HISTORY_GROUPS"
    )


def test_chunks_from_different_versions_cannot_complete_one_clause():
    labels, clauses, predictions = _fixture()
    text = "Mức lương tối thiểu vùng được xác định theo địa bàn làm việc cụ thể"
    clauses["old_rule"]["text"] = text
    first, second = text.split(" theo ", 1)
    for prediction in predictions:
        prediction["contexts"] = [
            _context({**clauses["old_rule"], "text": first}, "version-old"),
            _context({**clauses["old_rule"], "text": "theo " + second}, "version-new"),
            *prediction["contexts"][1:],
        ]

    report = score_history_evidence(labels, clauses, predictions)

    assert _system(report)["history_stage_source_completion"]["value"] == 0.5
    assert _system(report)["per_query"][0]["stages"][0]["reason"] == "MISSING_SOURCE_SPAN"


def test_missing_and_failed_predictions_remain_in_all_denominators():
    labels, clauses, predictions = _fixture()
    predictions = [{**predictions[0], "run_status": "RUN_FAILURE", "contexts": []}]

    report = score_history_evidence(labels, clauses, predictions)

    for system in ("B0", "C1"):
        result = _system(report, system)
        assert result["history_stage_source_completion"] == {
            "value": 0.0,
            "denominator": 2,
        }
        assert result["history_action_source_completion"] == {
            "value": 0.0,
            "denominator": 1,
        }
        assert result["history_joint_source_completion"] == {
            "value": 0.0,
            "denominator": 1,
        }
        assert result["per_query"][0]["joint_reason"] == (
            "RUN_FAILURE" if system == "B0" else "MISSING_PREDICTION"
        )


@pytest.mark.parametrize(
    "mutation",
    ["duplicate", "unknown_query", "invalid_system"],
)
def test_duplicate_unknown_query_and_invalid_system_are_rejected(mutation):
    labels, clauses, predictions = _fixture()
    if mutation == "duplicate":
        predictions.append(deepcopy(predictions[0]))
    elif mutation == "unknown_query":
        predictions.append({**predictions[0], "system": "C1", "query_id": "q-unknown"})
    else:
        predictions[0]["system"] = "P1"

    with pytest.raises(ValueError):
        score_history_evidence(labels, clauses, predictions)
