"""F1 acceptance regressions using deterministic NLI, without models or legal gold."""

from __future__ import annotations

import copy
import hashlib
import json
from typing import ClassVar

import pytest

from labor_law_rag.generation.context import GeneratorContextError, validate_generator_context
from labor_law_rag.generation.qa import QAPipeline
from labor_law_rag.generation.verifier import (
    NLIVerdict,
    VerificationError,
    validate_bound_context,
    validate_claims,
)
from labor_law_rag.temporal.eligibility import query_plan_sha256
from tests.support_v2 import atomic_output, bind_v2


def _fixture(history: bool) -> tuple[dict, dict, list[dict]]:
    roles = ["DIRECT_RULE"] if history else ["DIRECT_RULE", "CONDITION_EXCEPTION"]
    interval = {"start": "2024-01-01", "end": "2024-01-10"} if history else None
    issue = {
        "issue_id": "issue-1",
        "text": "Synthetic required rule and scope",
        "evidence_role": "DIRECT_RULE",
        "required_evidence_roles": roles,
        "time_basis": (
            "LEGAL_INTERVAL:2024-01-01..2024-01-10 (request)"
            if history
            else "LEGAL_AS_OF:2024-01-01"
        ),
        "legal_as_of": None if history else "2024-01-01",
        "legal_interval": interval,
        "case_fact_ids": [],
    }
    context = {
        "schema_version": 1,
        "system": "C1",
        "question": "Synthetic scope coverage?",
        "legal_as_of": issue["legal_as_of"],
        "case_facts": [],
        "issues": [issue],
        "evidence": [],
        "evidence_path": [],
    }
    plan = {
        key: copy.deepcopy(context[key])
        for key in ("question", "legal_as_of", "case_facts", "issues")
    }
    packet = {
        "schema_version": 1,
        "system": "C1",
        "status": "READY",
        "query_plan": plan,
        "generator_context": context,
        "selected_evidence": [],
        "eligibility_receipt": {
            "query_plan_sha256": query_plan_sha256(plan),
            "logical_units_sha256": "a" * 64,
            "decisions": [],
        },
    }
    for index in (1, 2):
        evidence_id, version_id = f"E{index}", f"version-{index}"
        text = f"SOURCE_{index} synthetic assertion"
        row = {
            "evidence_id": evidence_id,
            "text": text,
            "roles": ["DIRECT_RULE" if history or index == 1 else "CONDITION_EXCEPTION"],
            "issue_ids": ["issue-1"],
            "citation": {
                "document_number": "synthetic-document",
                "title": "Synthetic source (not legal gold)",
                "locator": f"Article {index}",
                "version_id": version_id,
                "url": f"https://example.org/source-{index}",
            },
        }
        if history:
            row["applicable_segments"] = [
                {
                    "issue_id": "issue-1",
                    "start_inclusive": "2024-01-01" if index == 1 else "2024-01-06",
                    "end_exclusive": "2024-01-06" if index == 1 else "2024-01-11",
                }
            ]
        context["evidence"].append(row)
        retrieval_text = f"[UNIT] unit-{index}\n[TEXT] {text}"
        bound = {
            "generator_evidence_id": evidence_id,
            "issue_id": "issue-1",
            "roles": row["roles"],
            "unit_id": f"unit-{index}",
            "source_entity_id": version_id,
            "text_raw": text,
            "retrieval_text": retrieval_text,
            "content_hash": hashlib.sha256(retrieval_text.encode()).hexdigest(),
            "citation": row["citation"],
            "provenance": {
                "official_source_url": row["citation"]["url"],
                "artifact_id": f"artifact-{index}",
                "artifact_sha256": hashlib.sha256(f"artifact-{index}".encode()).hexdigest(),
                "source_locator": f"$.articles.{index}",
            },
        }
        if history:
            bound["applicable_segments"] = copy.deepcopy(row["applicable_segments"])
        packet["selected_evidence"].append(bound)
        packet["eligibility_receipt"]["decisions"].append(
            {"issue_id": "issue-1", "source_entity_id": version_id, "status": "TRUE"}
        )
    claims = [
        {
            "claim_id": "c1",
            "claim_type": "RULE",
            "text": "Synthetic rule covers every required role and requested segment.",
            "evidence_ids": ["E1", "E2"],
            "case_fact_ids": [],
            "issue_ids": ["issue-1"],
            "depends_on": [],
        }
    ]
    return context, packet, claims


class ControlledNLI:
    model_info: ClassVar[dict] = {"name": "step1-deterministic-nli"}

    def __init__(self, second_label: str):
        self.second_label = second_label
        self.calls = []

    def score(self, premise, hypothesis, *, context=""):
        self.calls.append({"premise": premise, "hypothesis": hypothesis, "context": context})
        label = self.second_label if premise.startswith("SOURCE_2") else "entailment"
        scores = {
            name: 0.99 if name == label else 0.005
            for name in ("entailment", "neutral", "contradiction")
        }
        return NLIVerdict(
            label=label,
            scores=scores,
            windows=[{"token_start": 0, "token_end": 1, "scores": scores}],
            coverage={"token_count": 1, "window_count": 1, "all_tokens_covered": True},
        )


def _run(context, packet, claims, nli):
    context = bind_v2(context, packet)
    output = atomic_output(context)
    # Prove the failure is semantic, rather than a malformed or unbound fixture.
    validate_generator_context(context)
    validate_bound_context(context, packet)
    validate_claims(output["claims"], context, output["support_groups"])

    class Retriever:
        def retrieve(self, question, **options):
            assert options == {"mode": "full"}
            return {
                "system": "C1",
                "status": "RETRIEVAL_COMPLETE",
                "query_plan": packet["query_plan"],
                "generator_context": context,
                "evidence_packet": packet,
            }

    class Generator:
        model_info: ClassVar[dict] = {"name": "step1-deterministic-generator"}

        def count_evidence_tokens(self, actual):
            assert actual == context
            return 10

        def generate(self, actual):
            assert actual == context
            return json.dumps(output)

    return QAPipeline(Retriever(), system="C1", generator=Generator(), semantic_verifier=nli).run(
        context["question"]
    )


class SemanticCoverageRegression(AssertionError):
    """Only the known final-status bug may be expected to fail in step 1."""


@pytest.mark.parametrize("history", [False, True], ids=["required-exception", "history-segment"])
def test_neutral_required_coverage_cannot_answer(history):
    context, packet, claims = _fixture(history)
    nli = ControlledNLI("neutral")
    result = _run(context, packet, claims, nli)
    assert len(nli.calls) == 2
    if result["response"]["status"] != "INSUFFICIENT_EVIDENCE":
        raise SemanticCoverageRegression("F1: neutral mandatory coverage still produces ANSWERED")
    assert result["trace"]["verification"]["verdict"] == "FAIL"


@pytest.mark.parametrize("history", [False, True], ids=["required-exception", "history-segment"])
@pytest.mark.parametrize("second_label", ["entailment", "contradiction"])
def test_complete_support_answers_and_contradiction_abstains(history, second_label):
    context, packet, claims = _fixture(history)
    nli = ControlledNLI(second_label)
    result = _run(context, packet, claims, nli)
    assert len(nli.calls) == 2
    supported = second_label == "entailment"
    assert result["response"]["status"] == ("ANSWERED" if supported else "INSUFFICIENT_EVIDENCE")
    assert result["trace"]["verification"]["verdict"] == ("PASS" if supported else "FAIL")
    if history:
        assert "[2024-01-06, 2024-01-11)" in nli.calls[1]["context"]


@pytest.mark.parametrize("history", [False, True], ids=["required-exception", "history-segment"])
def test_omitting_required_source_fails_structure_before_nli(history):
    context, _, claims = _fixture(history)
    claims[0]["evidence_ids"] = ["E1"]
    with pytest.raises(VerificationError):
        validate_claims(claims, context)


def _path_context():
    context, _, _ = _fixture(False)
    context["evidence_path"] = [
        {
            "path_id": "p",
            "issue_ids": ["issue-1"],
            "evidence_ids": ["E1", "E2"],
            "edge_ids": ["edge-1", "edge-2"],
            "relation_types": ["REFERENCES", "REFERENCES"],
        }
    ]
    return context


def test_relation_types_are_ordered_labels_and_may_repeat():
    context = _path_context()
    assert validate_generator_context(context)["evidence_path"] == context["evidence_path"]


@pytest.mark.parametrize(
    "field,values",
    [
        ("relation_types", "REFERENCES"),
        ("relation_types", ["REFERENCES", ""]),
        ("relation_types", ["REFERENCES", 42]),
        ("relation_types", ["REFERENCES"]),
        ("edge_ids", ["edge-1", "edge-1"]),
    ],
)
def test_repeated_relation_labels_keep_list_count_and_unique_edge_id_checks(field, values):
    context = _path_context()
    context["evidence_path"][0][field] = values
    with pytest.raises(GeneratorContextError):
        validate_generator_context(context)
