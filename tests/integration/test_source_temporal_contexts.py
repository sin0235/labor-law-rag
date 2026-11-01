from copy import deepcopy

import pytest

from labor_law_rag.evaluation import source_temporal_scoring


def _fixture():
    words = " ".join(f"word{i}" for i in range(20))
    clauses = {
        name: {
            "text": words if name == "true" else f"quy định {name}",
            "article_key": f"1/2020/QH14::article:{index}",
        }
        for index, name in enumerate(("true", "false", "unknown"), start=1)
    }
    labels = [
        {
            "query_id": "q1",
            "family_id": "family1",
            "issues": [
                {
                    "issue_id": "gold-issue",
                    "question_span": {"start": 0, "end": 7, "text": "Quy tắc"},
                    "temporal_applicability_gold": [
                        {
                            "candidate_clause_id": name,
                            "decision_scope": "TEMPORAL_VALIDITY",
                            "expected": name.upper(),
                            "legal_date": "2020-01-01",
                        }
                        for name in clauses
                    ],
                }
            ],
        }
    ]
    bindings = {
        name: {
            "status": "SINGLE",
            "candidate_version_ids": [f"version-{name}"],
            "projected_text": clause["text"],
        }
        for name, clause in clauses.items()
    }
    alignment = {
        "namespace": "expand",
        "artifact_kind": "SOURCE_TEMPORAL_VERSION_ALIGNMENT",
        "clause_bindings": {system: deepcopy(bindings) for system in ("B0", "C1")},
    }
    contexts = [
        {
            "context_sha256": "prompt1",
            "version_id": f"version-{name}",
            "article_key": clause["article_key"],
            "text": clause["text"],
        }
        for name, clause in clauses.items()
    ]
    predictions = [
        {"system": "B0", "query_id": "q1", "run_status": "COMPLETED", "contexts": contexts},
        {"system": "C1", "query_id": "q1", "run_status": "COMPLETED", "contexts": []},
    ]
    return labels, clauses, predictions, alignment


def _score(args):
    return source_temporal_scoring.score_temporal_contexts(*args)


def test_temporal_context_exposure_is_paired_without_credit_for_no_prompt():
    result = _score(_fixture())
    b0, c1 = (result["systems"][system] for system in ("B0", "C1"))
    assert result["gold_decision_count"] == 3
    assert result["not_measured"] == [
        "normative_use",
        "temporal_decision_accuracy",
        "semantic_entailment",
    ]
    assert b0["true_candidate_context_coverage"] == {"value": 1.0, "denominator": 1}
    assert b0["false_candidate_context_exposure"] == {"value": 1.0, "denominator": 1}
    assert b0["unknown_candidate_context_exposure"] == {"value": 1.0, "denominator": 1}
    assert c1["true_candidate_context_coverage"] == {"value": 0.0, "denominator": 1}
    assert c1["false_candidate_context_exposure"] == {"value": None, "denominator": 0}
    assert c1["unknown_candidate_context_exposure"] == {"value": None, "denominator": 0}
    assert c1["no_prompt_decisions"] == 3


@pytest.mark.parametrize("mutation", ["version", "article", "text", "split_prompts"])
def test_matching_requires_source_version_and_text_in_one_prompt(mutation):
    args = _fixture()
    context = args[2][0]["contexts"][0]
    if mutation == "version":
        context["version_id"] = "wrong-version"
    elif mutation == "article":
        context["article_key"] = "wrong-article"
    elif mutation == "text":
        context["text"] = "citation only"
    else:
        words = context["text"].split()
        context["text"] = " ".join(words[:10])
        args[2][0]["contexts"].append(
            {**context, "context_sha256": "prompt2", "text": " ".join(words[10:])}
        )
    assert _score(args)["systems"]["B0"]["true_candidate_context_coverage"]["value"] == 0.0


def test_same_prompt_can_cover_one_bound_source_span_across_windows():
    args = _fixture()
    context = args[2][0]["contexts"][0]
    words = context["text"].split()
    context["text"] = " ".join(words[:10])
    args[2][0]["contexts"].append({**context, "text": " ".join(words[10:])})
    assert _score(args)["systems"]["B0"]["true_candidate_context_coverage"]["value"] == 1.0


@pytest.mark.parametrize("failure", ["missing", "failed"])
def test_failures_keep_positive_denominator_and_cannot_look_like_safe_avoidance(failure):
    args = _fixture()
    if failure == "missing":
        args[2].pop(0)
    else:
        args[2][0]["run_status"] = "RUN_FAILURE"
    result = _score(args)["systems"]["B0"]
    assert result["true_candidate_context_coverage"] == {"value": 0.0, "denominator": 1}
    assert result["false_candidate_context_exposure"] == {"value": None, "denominator": 0}
    assert result["failed_or_missing_decisions"] == 3


@pytest.mark.parametrize("status", ["AMBIGUOUS", "UNRESOLVED"])
def test_both_systems_share_scorable_bindings_and_keep_unmapped_rows(status):
    args = _fixture()
    binding = args[3]["clause_bindings"]["C1"]["true"]
    binding.update(
        status=status, candidate_version_ids=["one", "two"] if status == "AMBIGUOUS" else []
    )
    result = _score(args)
    for system in ("B0", "C1"):
        report = result["systems"][system]
        assert report["true_candidate_context_coverage"] == {"value": None, "denominator": 0}
        assert report["unmeasured_alignment_decisions"] == 1
        assert report["per_decision"][0]["present"] is None
        assert len(report["per_decision"]) == 3


def test_case_applicability_is_not_misreported_as_temporal_invalidity():
    args = _fixture()
    args[0][0]["issues"][0]["temporal_applicability_gold"][1]["decision_scope"] = (
        "CASE_APPLICABILITY"
    )
    result = _score(args)
    assert result["gold_decision_count"] == 2
    assert result["case_applicability_assertions_not_scored"] == 1
    assert result["systems"]["B0"]["false_candidate_context_exposure"] == {
        "value": None,
        "denominator": 0,
    }


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate",
        "no_clause",
        "no_projection",
        "no_prompt_hash",
        "contexts_type",
        "text_type",
        "empty_text",
    ],
)
def test_malformed_context_inputs_are_rejected(mutation):
    args = _fixture()
    if mutation == "duplicate":
        args[2].append(deepcopy(args[2][0]))
    elif mutation == "no_clause":
        del args[1]["true"]
    elif mutation == "no_projection":
        args[3]["clause_bindings"]["B0"]["true"]["projected_text"] = ""
    elif mutation == "no_prompt_hash":
        del args[2][0]["contexts"][0]["context_sha256"]
    elif mutation == "contexts_type":
        args[2][0]["contexts"] = None
    elif mutation == "empty_text":
        args[2][0]["contexts"][0]["text"] = "   "
    else:
        args[2][0]["contexts"][0]["text"] = None
    with pytest.raises((ValueError, TypeError)):
        _score(args)
