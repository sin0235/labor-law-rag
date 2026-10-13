"""Adversarial support-contract acceptance; synthetic assertions, not legal gold."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import ClassVar

import pytest

from labor_law_rag.generation.context import (
    GeneratorContextError,
    prompt_messages,
    validate_generator_context,
)
from labor_law_rag.generation.qa import QAPipeline, _parse_output
from labor_law_rag.generation.support import (
    digest,
    requirement_specs,
    validate_output,
)
from labor_law_rag.generation.verifier import (
    NLIVerdict,
    VerificationError,
    validate_bound_context,
    verify_claim_support,
)
from labor_law_rag.retrieval.query_compiler import compile_query
from labor_law_rag.temporal.eligibility import query_plan_sha256
from tests.support_v2 import atomic_output, bind_v2
from tests.unit.test_evidence_qa_regressions import ControlledNLI, _fixture


def fixture(history=False):
    context, packet, _ = _fixture(history)
    context = bind_v2(context, packet)
    return context, packet, atomic_output(context)


def run(context, packet, output, nli=None):
    class Retriever:
        def retrieve(self, question, **options):
            return {
                "system": "C1",
                "status": "RETRIEVAL_COMPLETE",
                "query_plan": packet["query_plan"],
                "generator_context": context,
                "evidence_packet": packet,
            }

    class Generator:
        model_info: ClassVar[dict] = {"name": "synthetic-v2-generator"}

        def count_evidence_tokens(self, value):
            return 10

        def generate(self, value):
            return output if isinstance(output, str) else json.dumps(output)

    return QAPipeline(
        Retriever(),
        system="C1",
        generator=Generator(),
        semantic_verifier=nli or ControlledNLI("entailment"),
    ).run(context["question"])


def verification(context, output, nli=None):
    claims, groups = validate_output(output, context)
    return verify_claim_support(claims, context, nli or ControlledNLI("entailment"), groups)


@pytest.mark.parametrize("history", [False, True])
def test_runtime_roundtrip_and_neutral_obligation_ledger(history):
    context, packet, output = fixture(history)
    validate_generator_context(context)
    validate_bound_context(context, packet)
    passed = run(context, packet, output)
    assert passed["response"]["status"] == "ANSWERED"
    assert passed["trace"]["verification"]["missing_obligation_ids"] == []
    failed = run(context, packet, output, ControlledNLI("neutral"))
    assert failed["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    ledger = failed["trace"]["verification"]
    assert ledger["verdict"] == "FAIL"
    assert ledger["missing_obligation_ids"] == [context["support_obligations"][1]["obligation_id"]]
    assert ledger["missing_requirement_ids"] == [
        context["answer_requirements"][1]["requirement_id"]
    ]
    if history:
        assert context["support_obligations"][1]["temporal_scope"]["end_exclusive"] == "2024-01-11"


def test_omitted_exception_cannot_pass_even_when_every_generated_claim_entails():
    context, packet, output = fixture()
    output["claims"].pop()
    output["support_groups"].pop()
    value = run(context, packet, output)
    assert value["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert value["trace"]["verification"]["claims"][0]["verdict"] == "SUPPORTED"
    assert value["trace"]["verification"]["missing_obligation_ids"]


@pytest.mark.parametrize(
    "mutation",
    [
        "relabel",
        "mixed-role",
        "unknown",
        "missing",
        "group-id",
        "foreign-group",
        "scope",
        "cycle",
        "duplicate-id",
    ],
)
def test_output_mutations_rejected_before_nli(mutation):
    context, packet, output = fixture()
    claim, group = output["claims"][1], output["support_groups"][1]
    if mutation == "relabel":
        claim["evidence_ids"] = group["evidence_ids"] = ["E1"]
    elif mutation == "mixed-role":
        claim["evidence_ids"] = group["evidence_ids"] = ["E1", "E2"]
        group["mode"] = "JOINT"
    elif mutation == "unknown":
        claim["extra"] = "injected"
    elif mutation == "missing":
        del claim["temporal_scope"]
    elif mutation == "group-id":
        claim["support_group_ids"] = ["fake"]
    elif mutation == "foreign-group":
        claim["support_group_ids"] = [output["support_groups"][0]["group_id"]]
    elif mutation == "scope":
        claim["temporal_scope"]["legal_as_of"] = "2025-01-01"
    elif mutation == "cycle":
        for i in range(2):
            output["claims"][i]["depends_on"] = [output["claims"][1 - i]["claim_id"]]
            output["support_groups"][i]["dependency_claim_ids"] = output["claims"][i]["depends_on"]
            output["support_groups"][i]["mode"] = "JOINT"
    else:
        claim["claim_id"] = output["claims"][0]["claim_id"]
    nli = ControlledNLI("entailment")
    result = run(context, packet, output, nli)
    assert result["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    assert nli.calls == []


@pytest.mark.parametrize("field", ["support_obligations", "answer_requirements"])
def test_coedited_packet_and_context_cannot_remove_server_requirements(field):
    context, packet, output = fixture()
    context[field].pop()
    packet[field] = copy.deepcopy(context[field])
    packet["generator_context"] = copy.deepcopy(context)
    nli = ControlledNLI("entailment")
    assert run(context, packet, output, nli)["response"]["reason_code"] == "INVALID_EVIDENCE_PACKET"
    assert nli.calls == []


def test_legacy_c1_is_diagnostic_only_and_never_answers():
    context, packet, claims = _fixture(False)
    value = run(context, packet, {"claims": claims})
    assert value["response"]["reason_code"] == "INVALID_EVIDENCE_PACKET"
    assert value["trace"]["verification_scope"] == "LEGACY_DIAGNOSTIC"
    assert value["trace"]["replay_status"] == "NOT_REPLAYABLE"


def test_prompt_contains_only_contract_projection_and_v2_output_instructions():
    context, _, _ = fixture()
    messages = prompt_messages(context)
    text = messages[1]["content"]
    payload = json.loads(text[text.index("{") :])
    assert payload["support_obligations"] == context["support_obligations"]
    assert payload["answer_requirements"] == context["answer_requirements"]
    assert "support_groups" in messages[0]["content"]
    assert "temporal_assertion" in messages[0]["content"]
    assert "eligibility_receipt" not in text and "content_hash" not in text
    assert "citation" not in payload["evidence"][0]


@pytest.mark.parametrize("history", [False, True])
def test_unknown_fields_missing_fields_and_bool_schema_fail_closed(history):
    context, _, _ = fixture(history)
    for changed in (
        dict(context, schema_version=True),
        dict(context, extra=1),
        {k: v for k, v in context.items() if k != "support_obligations"},
    ):
        with pytest.raises(GeneratorContextError):
            validate_generator_context(changed)


def test_json_duplicate_keys_are_not_silently_overwritten():
    with pytest.raises(VerificationError, match="duplicate"):
        _parse_output('{"schema_version":1,"schema_version":2}')


def joint_fixture():
    context, packet, output = fixture()
    # Two sources carrying the same role, both bound to one point scope.
    context["issues"][0]["required_evidence_roles"] = ["DIRECT_RULE"]
    packet["query_plan"]["issues"][0]["required_evidence_roles"] = ["DIRECT_RULE"]
    context["evidence"][1]["roles"] = ["DIRECT_RULE"]
    packet["selected_evidence"][1]["roles"] = ["DIRECT_RULE"]
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    output = atomic_output(context)
    output["claims"][0]["evidence_ids"] = ["E1", "E2"]
    output["support_groups"][0].update(evidence_ids=["E1", "E2"], mode="JOINT")
    return context, packet, output


class WindowNLI:
    model_info: ClassVar[dict] = {"name": "synthetic-window-nli"}

    def __init__(self, mode="full"):
        self.mode = mode

    def score(self, premise, hypothesis, *, context=""):
        entail = {"entailment": 0.99, "neutral": 0.01, "contradiction": 0.0}
        contradict = {"entailment": 0.0, "neutral": 0.01, "contradiction": 0.99}
        windows = [
            {
                "token_start": 0,
                "token_end": 2,
                "char_start": 0,
                "char_end": len(premise),
                "scores": entail,
            }
        ]
        if self.mode in {"split", "contradiction-last", "nan", "gap"}:
            windows = [
                {
                    "token_start": 0,
                    "token_end": 1,
                    "char_start": 0,
                    "char_end": len(premise) // 2,
                    "scores": entail,
                },
                {
                    "token_start": 1,
                    "token_end": 2,
                    "char_start": len(premise) // 2,
                    "char_end": len(premise),
                    "scores": contradict if self.mode == "contradiction-last" else dict(entail),
                },
            ]
        if self.mode == "nan":
            windows[-1]["scores"]["entailment"] = float("nan")
        if self.mode == "gap":
            windows.pop()
        if self.mode == "mapping":
            del windows[0]["char_end"]
        return NLIVerdict(
            "entailment",
            entail,
            windows,
            {"token_count": 2, "window_count": len(windows), "all_tokens_covered": True},
        )


def test_joint_requires_one_window_containing_entire_premise():
    context, packet, output = joint_fixture()
    assert run(context, packet, output, WindowNLI())["response"]["status"] == "ANSWERED"
    failed = run(context, packet, output, WindowNLI("split"))
    assert failed["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    group = failed["trace"]["verification"]["support_groups"][0]
    assert group["diagnostic"] == "JOINT_SUPPORT_UNVERIFIED"
    assert [m["evidence_id"] for m in group["source_ranges"]] == ["E1", "E2"]


@pytest.mark.parametrize("mode", ["nan", "gap", "mapping"])
def test_invalid_nli_windows_cannot_certify_support(mode):
    context, packet, output = joint_fixture()
    assert (
        run(context, packet, output, WindowNLI(mode))["response"]["reason_code"]
        == "SEMANTIC_VERIFICATION_UNAVAILABLE"
    )


def test_contradiction_in_last_window_is_veto():
    context, packet, output = fixture()
    value = run(context, packet, output, WindowNLI("contradiction-last"))
    assert value["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    assert (
        value["trace"]["verification"]["support_groups"][0]["diagnostic"] == "CONTRADICTED_SUPPORT"
    )


def test_dependency_topological_support_and_failed_predecessor():
    context, packet, output = joint_fixture()
    first = output["claims"][0]
    output["support_groups"][0].update(mode="ATOMIC", evidence_ids=["E1"])
    first["evidence_ids"] = ["E1"]
    conclusion = copy.deepcopy(first)
    conclusion.update(
        claim_id="conclusion",
        claim_type="CONCLUSION",
        depends_on=[first["claim_id"]],
        support_group_ids=["g-conclusion"],
        answer_requirement_ids=[],
        evidence_ids=["E2"],
    )
    group = copy.deepcopy(output["support_groups"][0])
    group.update(
        group_id="g-conclusion",
        claim_id="conclusion",
        evidence_ids=["E2"],
        dependency_claim_ids=[first["claim_id"]],
        mode="JOINT",
    )
    output["claims"] = [conclusion, first]  # Deliberately reverse topological order.
    output["support_groups"].append(group)
    assert run(context, packet, output, WindowNLI())["response"]["status"] == "ANSWERED"
    nli = ControlledNLI("entailment")
    # Make the predecessor neutral; dependent must never be sent to NLI as supported fact.
    nli.second_label = "neutral"
    first["evidence_ids"] = output["support_groups"][0]["evidence_ids"] = ["E2"]
    failed = run(context, packet, output, nli)
    assert failed["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert len(nli.calls) == 1
    assert (
        failed["trace"]["verification"]["support_groups"][-1]["diagnostic"]
        == "DEPENDENCY_UNSUPPORTED"
    )


def test_issue_facts_are_isolated_in_both_premise_and_nli_context():
    context, packet, _ = fixture()
    issue2 = copy.deepcopy(context["issues"][0])
    issue2.update(issue_id="issue-2", case_fact_ids=["fact-B"])
    context["issues"][0]["case_fact_ids"] = ["fact-A"]
    context["issues"].append(issue2)
    context["case_facts"] = [
        {"fact_id": "fact-A", "text": "EVENT: secret-A"},
        {"fact_id": "fact-B", "text": "EVENT: secret-B"},
    ]
    packet["query_plan"]["issues"] = copy.deepcopy(context["issues"])
    packet["query_plan"]["case_facts"] = [
        {"case_fact_id": "fact-A", "type": "EVENT", "value": "secret-A"},
        {"case_fact_id": "fact-B", "type": "EVENT", "value": "secret-B"},
    ]
    for row, node in zip(list(context["evidence"]), list(packet["selected_evidence"]), strict=True):
        other, bound = copy.deepcopy(row), copy.deepcopy(node)
        other.update(evidence_id=row["evidence_id"] + "B", issue_ids=["issue-2"])
        bound.update(generator_evidence_id=other["evidence_id"], issue_id="issue-2")
        context["evidence"].append(other)
        packet["selected_evidence"].append(bound)
        packet["eligibility_receipt"]["decisions"].append(
            {"issue_id": "issue-2", "source_entity_id": bound["source_entity_id"], "status": "TRUE"}
        )
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    output = atomic_output(context)
    nli = ControlledNLI("entailment")
    assert run(context, packet, output, nli)["response"]["status"] == "ANSWERED"
    for call in nli.calls:
        assert not ("secret-A" in call["context"] and "secret-B" in call["context"])
        assert "secret-A" not in call["premise"] and "secret-B" not in call["premise"]
    application_b = next(
        c
        for c in output["claims"]
        if c["claim_type"] == "APPLICATION" and c["issue_ids"] == ["issue-2"]
    )
    application_b["case_fact_ids"] = ["fact-A"]
    spy = ControlledNLI("entailment")
    assert run(context, packet, output, spy)["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    assert spy.calls == []


def date_fixture(boundary="START"):
    context, packet, _ = fixture()
    question = (
        "Ngày có hiệu lực là khi nào?" if boundary == "START" else "Ngày hết hiệu lực là khi nào?"
    )
    context["question"] = packet["query_plan"]["question"] = question
    context["issues"][0]["text"] = packet["query_plan"]["issues"][0]["text"] = question
    context["evidence"][0]["text"] = "SOURCE_1 verified date: 2023-07-01."
    node = packet["selected_evidence"][0]
    node["text_raw"] = context["evidence"][0]["text"]
    node["retrieval_text"] = "[TEXT] " + node["text_raw"]
    node["content_hash"] = hashlib.sha256(node["retrieval_text"].encode()).hexdigest()
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    record = {
        "temporal_source_id": "t-1",
        "evidence_id": "E1",
        "target_version_id": "version-1",
        "target_document_number": "synthetic-document",
        "target_provision_path": ["ARTICLE:1"],
        "boundary": boundary,
        "date": "2023-07-01",
        "source_span": {"start": 0, "end": len(node["text_raw"]), "text": node["text_raw"]},
    }
    context["temporal_sources"] = [record]
    packet["generator_context"] = context
    packet["temporal_source_receipts"] = [
        {
            "record": copy.deepcopy(record),
            "record_sha256": digest(record),
            "content_hash": node["content_hash"],
            "provenance": copy.deepcopy(node["provenance"]),
            "verification_basis": "REVIEWED_SOURCE_SPAN",
            "target_binding": "VERIFIED",
        }
    ]
    output = atomic_output(context)
    output["claims"][0]["temporal_assertion"] = {
        k: record[k] for k in ("temporal_source_id", "target_version_id", "boundary", "date")
    }
    return context, packet, output


@pytest.mark.parametrize("boundary", ["START", "END"])
def test_verified_boundary_date_roundtrip_and_omitted_date_requirement(boundary):
    context, packet, output = date_fixture(boundary)
    assert run(context, packet, output)["response"]["status"] == "ANSWERED"
    output["claims"][0]["temporal_assertion"] = None
    output["claims"][0]["text"] = "Workers receive paid leave."
    value = run(context, packet, output)
    assert value["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    assert value["trace"]["verification"]["missing_requirement_ids"]


@pytest.mark.parametrize(
    "question",
    ["Điều 1 có hiệu lực ngày nào?", "Điều 1 có hiệu lực vào ngày nào?"],
)
def test_compiled_date_question_requires_date_instead_of_content(question):
    context, packet, _ = date_fixture()
    plan = compile_query(question, legal_as_of="2024-01-01")
    assert len(plan["issues"]) == 1
    context["question"] = question
    context["issues"][0] = {k: plan["issues"][0][k] for k in context["issues"][0]}
    packet["query_plan"] = plan
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(plan)
    sources, receipts = context["temporal_sources"], packet["temporal_source_receipts"]
    context = bind_v2(context, packet)
    context["temporal_sources"] = sources
    packet["temporal_source_receipts"] = receipts
    output = atomic_output(context)
    claim = output["claims"][0]
    claim["temporal_assertion"] = {
        k: sources[0][k] for k in ("temporal_source_id", "target_version_id", "boundary", "date")
    }
    assert {r["kind"] for r in plan["answer_requirements"]} == {"EFFECTIVE_START"}
    assert run(context, packet, output)["response"]["status"] == "ANSWERED"
    claim.update(text="Workers receive paid leave.", temporal_assertion=None)
    result = run(context, packet, output)
    assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    ledger = result["trace"]["verification"]
    assert all(c["verdict"] == "SUPPORTED" for c in ledger["claims"])
    assert ledger["missing_requirement_ids"] == claim["answer_requirement_ids"]


@pytest.mark.parametrize(
    "mutation", ["as-of", "wrong-text", "target", "span", "receipt", "content", "unknown-end"]
)
def test_unverified_or_wrong_dates_fail_closed(mutation):
    context, packet, output = date_fixture("END" if mutation == "unknown-end" else "START")
    if mutation == "as-of":
        output["claims"][0]["temporal_assertion"]["date"] = context["legal_as_of"]
    elif mutation == "wrong-text":
        output["claims"][0]["text"] = "SOURCE_1 date: 2024-01-01."
    elif mutation == "target":
        context["temporal_sources"][0]["target_document_number"] = "wrong-document"
    elif mutation == "span":
        context["temporal_sources"][0]["source_span"]["start"] = 1
    elif mutation == "receipt":
        packet["temporal_source_receipts"][0]["target_binding"] = "CONFLICT"
    elif mutation == "content":
        packet["temporal_source_receipts"][0]["content_hash"] = "a" * 64
    else:
        context["temporal_sources"] = []
        packet["temporal_source_receipts"] = []
        output["claims"][0]["temporal_assertion"] = None
        output["claims"][0]["text"] = "The source is valid forever."
    nli = ControlledNLI("entailment")
    value = run(context, packet, output, nli)
    assert value["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    if mutation != "unknown-end":
        assert nli.calls == []


def test_compiler_requirements_are_hashed_and_point_date_does_not_ask_effective_start():
    plan = compile_query("Điều 10 quy định gì?", legal_as_of="2024-01-01")
    assert plan["answer_requirement_policy"] == "c1-answer-requirements-v1"
    assert all(r["kind"] != "EFFECTIVE_START" for r in plan["answer_requirements"])
    changed = copy.deepcopy(plan)
    changed["answer_requirements"].clear()
    assert query_plan_sha256(changed) != query_plan_sha256(plan)
    context, packet, output = fixture()
    packet["query_plan"].update(
        answer_requirement_policy="c1-answer-requirements-v1", answer_requirements=[]
    )
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    assert run(context, packet, output)["response"]["reason_code"] == "INVALID_EVIDENCE_PACKET"


def test_design_fixture_positive_is_accepted_by_real_v2_parser_and_verifier():
    value = json.loads(
        Path("tests/fixtures/c1_support_v2_examples.json").read_text(encoding="utf-8")
    )["positive"]
    context, output = value["generator_context"], value["generator_output"]
    validate_generator_context(context)
    parsed = _parse_output(json.dumps(output))
    result = verification(context, parsed)
    assert result["verdict"] == "PASS"
    assert set(result["resolved_obligation_ids"]) == {"o-rule", "o-exception"}


@pytest.mark.parametrize("case_index", range(9))
def test_every_design_fixture_negative_mutation(case_index):
    data = json.loads(
        Path("tests/fixtures/c1_support_v2_examples.json").read_text(encoding="utf-8")
    )
    value = copy.deepcopy(data["positive"])
    mutation = data["negative_mutations"][case_index]
    for operation in mutation["patch"]:
        parts = operation["path"].strip("/").split("/")
        parent = value
        for part in parts[:-1]:
            parent = parent[int(part)] if isinstance(parent, list) else parent[part]
        key = int(parts[-1]) if isinstance(parent, list) else parts[-1]
        if operation["op"] == "remove":
            del parent[key]
        else:
            parent[key] = operation["value"]
    context, output = value["generator_context"], value["generator_output"]
    case_id = mutation["case_id"]
    if case_id == "N-neutral-exception":

        class ScoresNLI(ControlledNLI):
            def score(self, premise, hypothesis, *, context=""):
                label = "neutral" if "exception" in premise else "entailment"
                scores = {
                    name: 0.99 if name == label else 0.005
                    for name in ("entailment", "neutral", "contradiction")
                }
                return NLIVerdict(
                    label,
                    scores,
                    [{"token_start": 0, "token_end": 1, "scores": scores}],
                    {"token_count": 1, "window_count": 1, "all_tokens_covered": True},
                )

        result = verification(context, output, ScoresNLI("neutral"))
        assert result["verdict"] == "FAIL"
        assert result["missing_obligation_ids"] == mutation["missing_obligation_ids"]
    elif case_id == "N-omit-exception":
        result = verification(context, output)
        assert result["verdict"] == "FAIL"
        assert result["missing_obligation_ids"] == mutation["missing_obligation_ids"]
        assert result["missing_requirement_ids"] == mutation["missing_requirement_ids"]
    elif case_id == "N-edit-obligation":
        # Coediting IDs/role on the model-facing projection cannot override derivation.
        from labor_law_rag.generation.support import build_obligations

        derived = build_obligations(context)
        assert [o["required_role"] for o in derived] != [
            o["required_role"] for o in context["support_obligations"]
        ]
    else:
        with pytest.raises(ValueError) as caught:
            validate_output(output, context)
        assert caught.value.stage == mutation["expected_stage"]


def test_contradiction_in_alternative_group_cannot_be_hidden_by_supported_group():
    context, packet, output = joint_fixture()
    claim = output["claims"][0]
    claim["support_group_ids"] = ["g-first", "g-second"]
    template = output["support_groups"][0]
    output["support_groups"] = [
        dict(template, group_id="g-first", mode="ATOMIC", evidence_ids=["E1"]),
        dict(template, group_id="g-second", mode="ATOMIC", evidence_ids=["E2"]),
    ]
    value = run(context, packet, output, ControlledNLI("contradiction"))
    assert value["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    groups = value["trace"]["verification"]["support_groups"]
    assert groups[0]["verdict"] == "SUPPORTED"
    assert groups[1]["diagnostic"] == "CONTRADICTED_SUPPORT"
    assert value["trace"]["verification"]["claims"][0]["verdict"] == "UNSUPPORTED"


def test_neutral_alternative_cannot_resolve_another_target_requirement():
    context, packet, output = joint_fixture()
    packet["query_plan"]["issues"][0]["explicit_provision_refs"] = [
        {"document_number": "synthetic-document", "path": ["ARTICLE:1"]},
        {"document_number": "synthetic-document", "path": ["ARTICLE:2"]},
    ]
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    output = atomic_output(context)
    claim = output["claims"][0]
    claim.update(
        evidence_ids=["E1", "E2"],
        support_group_ids=["g-first", "g-second"],
        answer_requirement_ids=[r["requirement_id"] for r in context["answer_requirements"]],
    )
    template = output["support_groups"][0]
    output["support_groups"] = [
        dict(template, group_id="g-first", evidence_ids=["E1"]),
        dict(template, group_id="g-second", evidence_ids=["E2"]),
    ]
    value = run(context, packet, output, ControlledNLI("neutral"))
    ledger = value["trace"]["verification"]
    assert ledger["claims"][0]["verdict"] == "SUPPORTED"
    assert ledger["missing_obligation_ids"] == []
    assert ledger["missing_requirement_ids"] == [
        context["answer_requirements"][1]["requirement_id"]
    ]
    assert value["trace"]["stage"] == "ANSWER_COMPLETENESS"
    assert value["response"]["status"] == "INSUFFICIENT_EVIDENCE"


def test_history_gap_is_preserved_as_empty_obligation_and_cannot_pass():
    context, packet, _ = _fixture(True)
    context["evidence"][1]["applicable_segments"][0]["start_inclusive"] = "2024-01-07"
    packet["selected_evidence"][1]["applicable_segments"] = copy.deepcopy(
        context["evidence"][1]["applicable_segments"]
    )
    context = bind_v2(context, packet)
    gap = next(
        o
        for o in context["support_obligations"]
        if o["temporal_scope"]["start_inclusive"] == "2024-01-06"
    )
    assert gap["eligible_evidence_ids"] == []
    assert verification(context, atomic_output(context))["verdict"] == "FAIL"
    assert (
        run(context, packet, atomic_output(context))["response"]["reason_code"]
        == "INVALID_EVIDENCE_PACKET"
    )


def test_history_change_requires_supported_adjacent_segment_predecessors():
    context, packet, _ = _fixture(True)
    question = "Synthetic history change?"
    context["question"] = packet["query_plan"]["question"] = question
    context["issues"][0]["text"] = packet["query_plan"]["issues"][0]["text"] = question
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    output = atomic_output(context)
    req = next(r for r in context["answer_requirements"] if r["kind"] == "HISTORY_CHANGE")
    assert sum(r["kind"] == "HISTORY_CHANGE" for r in context["answer_requirements"]) == 1
    for claim in output["claims"]:
        claim["answer_requirement_ids"] = [
            r for r in claim["answer_requirement_ids"] if r != req["requirement_id"]
        ]
    conclusion = copy.deepcopy(output["claims"][1])
    conclusion.update(
        claim_id="change",
        claim_type="CONCLUSION",
        text="Synthetic change between adjacent segments.",
        depends_on=[c["claim_id"] for c in output["claims"]],
        support_group_ids=["g-change"],
        answer_requirement_ids=[req["requirement_id"]],
    )
    group = copy.deepcopy(output["support_groups"][1])
    group.update(
        group_id="g-change",
        claim_id="change",
        mode="JOINT",
        dependency_claim_ids=conclusion["depends_on"],
    )
    output["claims"].insert(0, conclusion)
    output["support_groups"].append(group)
    assert run(context, packet, output, WindowNLI())["response"]["status"] == "ANSWERED"
    # A supported list of versions alone does not resolve the comparison.
    output["claims"].pop(0)
    output["support_groups"].pop()
    value = run(context, packet, output, WindowNLI())
    assert value["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
    assert value["trace"]["stage"] == "ANSWER_COMPLETENESS"
    assert req["requirement_id"] in value["trace"]["verification"]["missing_requirement_ids"]


@pytest.mark.parametrize(
    "locator", ["Article 1", "CHAPTER:1 > ARTICLE:1", "ARTICLE:1 > CLAUSE:2 > POINT:a"]
)
def test_explicit_provision_target_uses_bound_locator_not_first_unrelated_source(locator):
    context, packet, _ = _fixture(False)
    path = ["ARTICLE:1", "CLAUSE:2", "POINT:a"] if "POINT:a" in locator else ["ARTICLE:1"]
    packet["query_plan"]["issues"][0]["explicit_provision_refs"] = [
        {"document_number": "synthetic-document", "path": path}
    ]
    context["evidence"][0]["citation"]["locator"] = locator
    packet["selected_evidence"][0]["citation"] = copy.deepcopy(context["evidence"][0]["citation"])
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    assert context["answer_requirements"][0]["target"]["provision_path"] == path
    assert run(context, packet, atomic_output(context))["response"]["status"] == "ANSWERED"
    packet["query_plan"]["issues"][0]["explicit_provision_refs"][0]["document_number"] = (
        "different-document"
    )
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    assert context["answer_requirements"][0]["target"]["version_id"] is None
    value = run(context, packet, atomic_output(context))
    assert value["response"]["status"] == "INSUFFICIENT_EVIDENCE"


@pytest.mark.parametrize("number", ["45/2019/qh14", "45/2019/Qh14", "45/2019/QH14"])
def test_explicit_document_reference_normalization_preserves_canonical_target(number):
    context, packet, _ = _fixture(False)
    compiled = compile_query(f"Điều 1 của {number} quy định gì?", legal_as_of="2024-01-01")
    refs = compiled["issues"][0]["explicit_provision_refs"]
    assert refs[0]["document_number"] == number
    packet["query_plan"]["issues"][0]["explicit_provision_refs"] = refs
    context["evidence"][0]["citation"]["document_number"] = "45/2019/QH14"
    packet["selected_evidence"][0]["citation"] = copy.deepcopy(context["evidence"][0]["citation"])
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    assert context["answer_requirements"][0]["target"] == {
        "document_number": "45/2019/QH14",
        "provision_path": ["ARTICLE:1"],
        "version_id": "version-1",
    }
    assert run(context, packet, atomic_output(context))["response"]["status"] == "ANSWERED"


@pytest.mark.parametrize("path", [["ARTICLE:1"], ["ARTICLE:1", "CLAUSE:2"]])
def test_explicit_reference_accepts_descendant_source_but_rejects_other_branch(path):
    context, packet, _ = _fixture(False)
    packet["query_plan"]["issues"][0]["explicit_provision_refs"] = [
        {"document_number": "synthetic-document", "path": path}
    ]
    context["evidence"][0]["citation"]["locator"] = "ARTICLE:1 > CLAUSE:2 > POINT:a"
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    assert context["answer_requirements"][0]["target"]["version_id"] == "version-1"
    assert run(context, packet, atomic_output(context))["response"]["status"] == "ANSWERED"

    packet["query_plan"]["issues"][0]["explicit_provision_refs"][0]["path"] = [
        "ARTICLE:1",
        "CLAUSE:3",
    ]
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    assert context["answer_requirements"][0]["target"]["version_id"] is None
    assert (
        run(context, packet, atomic_output(context))["response"]["status"]
        == "INSUFFICIENT_EVIDENCE"
    )


@pytest.mark.parametrize("exact_source", [False, True])
def test_reference_keeps_exact_target_and_leaves_ambiguous_descendants_unresolved(exact_source):
    context, packet, _ = joint_fixture()
    packet["query_plan"]["issues"][0]["explicit_provision_refs"] = [
        {"document_number": "synthetic-document", "path": ["ARTICLE:1"]}
    ]
    context["evidence"][0]["citation"]["locator"] = (
        "ARTICLE:1" if exact_source else "ARTICLE:1 > CLAUSE:1"
    )
    context["evidence"][1]["citation"]["locator"] = "ARTICLE:1 > CLAUSE:2"
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    assert context["answer_requirements"][0]["target"]["version_id"] == (
        "version-1" if exact_source else None
    )


@pytest.mark.parametrize("boundary", ["START", "END"])
@pytest.mark.parametrize(
    "content_ask",
    ["quy định gì", "quy định những gì", "quy định các quyền nào", "bảo vệ những ai"],
)
@pytest.mark.parametrize("date_first", [False, True])
def test_combined_content_and_boundary_ask_requires_both(boundary, content_ask, date_first):
    context, packet, _ = date_fixture(boundary)
    # Keep the reviewed date span, but provide actual rule content outside it.
    context["evidence"][0]["text"] += " SOURCE_1 workers receive paid leave."
    node = packet["selected_evidence"][0]
    node["text_raw"] = context["evidence"][0]["text"]
    node["retrieval_text"] = "[TEXT] " + node["text_raw"]
    node["content_hash"] = hashlib.sha256(node["retrieval_text"].encode()).hexdigest()
    packet["temporal_source_receipts"][0]["content_hash"] = node["content_hash"]
    boundary_ask = "có hiệu lực vào ngày nào" if boundary == "START" else "có hiệu lực đến ngày nào"
    asks = [boundary_ask, content_ask] if date_first else [content_ask, boundary_ask]
    question = "Điều 1 " + " và ".join(asks) + "?"
    context["question"] = packet["query_plan"]["question"] = question
    context["issues"][0]["text"] = packet["query_plan"]["issues"][0]["text"] = question
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    sources = context["temporal_sources"]
    receipts = packet["temporal_source_receipts"]
    context = bind_v2(context, packet)
    context["temporal_sources"] = sources
    packet["temporal_source_receipts"] = receipts
    assert {s["kind"] for s in requirement_specs(packet["query_plan"])} == {
        "RULE_CONTENT",
        "EFFECTIVE_" + boundary,
    }
    output = atomic_output(context)
    content = copy.deepcopy(output["claims"][0])
    content["text"] = "SOURCE_1 workers receive paid leave."
    content["answer_requirement_ids"] = [
        r["requirement_id"]
        for r in context["answer_requirements"]
        if r["kind"] == "RULE_CONTENT" and r["target"]["version_id"] == "version-1"
    ]
    date_claim = output["claims"][0]
    date_claim["text"] = sources[0]["source_span"]["text"]
    date_claim["claim_type"] = "CONCLUSION"
    date_claim["answer_requirement_ids"] = [
        r["requirement_id"]
        for r in context["answer_requirements"]
        if r["kind"] == "EFFECTIVE_" + boundary
    ]
    date_claim["temporal_assertion"] = {
        k: sources[0][k] for k in ("temporal_source_id", "target_version_id", "boundary", "date")
    }
    result = run(context, packet, output)
    assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert (
        result["trace"]["verification"]["missing_requirement_ids"]
        == content["answer_requirement_ids"]
    )
    # A generator must not satisfy content merely by relabeling the date and
    # attaching the content requirement IDs, or by copying it to a second claim.
    date_claim["answer_requirement_ids"] += content["answer_requirement_ids"]
    for claim_type in ("RULE", "LIMITATION"):
        date_claim["claim_type"] = claim_type
        result = run(context, packet, output)
        assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
        assert (
            result["trace"]["verification"]["missing_requirement_ids"]
            == content["answer_requirement_ids"]
        )
    content.update(claim_id="content", support_group_ids=["g-content"])
    group = copy.deepcopy(output["support_groups"][0])
    group.update(group_id="g-content", claim_id="content")
    output["claims"].append(content)
    output["support_groups"].append(group)
    for date_text in (
        sources[0]["source_span"]["text"],
        "Điều 1 có hiệu lực từ 2023-07-01.",
        "Article 1 takes effect on 2023-07-01.",
        "Effective start: 2023-07-01.",
        "Article 1: 2023-07-01.",
        "2023-07-01",
    ):
        content["text"] = date_text
        content["temporal_assertion"] = copy.deepcopy(date_claim["temporal_assertion"])
        result = run(context, packet, output)
        assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
        assert (
            result["trace"]["verification"]["missing_requirement_ids"]
            == content["answer_requirement_ids"]
        )
    for content_text in (
        "SOURCE_1 workers receive paid leave.",
        "SOURCE_1 workers receive paid leave. Article 1 takes effect on 2023-07-01.",
        "SOURCE_1 workers receive paid leave and Article 1 takes effect on 2023-07-01.",
    ):
        content["text"] = content_text
        content["temporal_assertion"] = (
            copy.deepcopy(date_claim["temporal_assertion"])
            if "2023-07-01" in content_text
            else None
        )
        assert run(context, packet, output)["response"]["status"] == "ANSWERED"


@pytest.mark.parametrize("separator", [" và ", ", "])
@pytest.mark.parametrize("date_first", [False, True])
def test_each_coordinated_request_binds_only_its_own_provision(date_first, separator):
    context, packet, _ = date_fixture()
    asks = ["Điều 2 quy định gì", "Điều 1 có hiệu lực từ khi nào"]
    if date_first:
        asks.reverse()
    question = separator.join(asks) + "?"
    compiled = compile_query(question, legal_as_of="2024-01-01")
    assert len(compiled["issues"]) == 1
    context["question"] = packet["query_plan"]["question"] = question
    for issue in (context["issues"][0], packet["query_plan"]["issues"][0]):
        issue.update(text=question, required_evidence_roles=["DIRECT_RULE"])
    packet["query_plan"]["issues"][0]["explicit_provision_refs"] = compiled["issues"][0][
        "explicit_provision_refs"
    ]
    context["evidence"][1]["roles"] = ["DIRECT_RULE"]
    packet["selected_evidence"][1]["roles"] = ["DIRECT_RULE"]
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    sources, receipts = context["temporal_sources"], packet["temporal_source_receipts"]
    context = bind_v2(context, packet)
    context["temporal_sources"] = sources
    packet["temporal_source_receipts"] = receipts
    assert {
        (r["kind"], tuple(r["target"]["provision_path"])) for r in context["answer_requirements"]
    } == {("RULE_CONTENT", ("ARTICLE:2",)), ("EFFECTIVE_START", ("ARTICLE:1",))}
    output = atomic_output(context)
    date_claim = output["claims"][0]
    date_claim["temporal_assertion"] = {
        k: sources[0][k] for k in ("temporal_source_id", "target_version_id", "boundary", "date")
    }
    content = copy.deepcopy(date_claim)
    content.update(
        claim_id="content",
        text=context["evidence"][1]["text"],
        evidence_ids=["E2"],
        support_group_ids=["g-content"],
        temporal_assertion=None,
        answer_requirement_ids=[
            r["requirement_id"]
            for r in context["answer_requirements"]
            if r["kind"] == "RULE_CONTENT"
        ],
    )
    group = copy.deepcopy(output["support_groups"][0])
    group.update(group_id="g-content", claim_id="content", evidence_ids=["E2"])
    result = run(context, packet, output)
    assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert (
        result["trace"]["verification"]["missing_requirement_ids"]
        == content["answer_requirement_ids"]
    )
    output["claims"].append(content)
    output["support_groups"].append(group)
    assert run(context, packet, output)["response"]["status"] == "ANSWERED"
    output["claims"].pop(0)
    output["support_groups"].pop(0)
    result = run(context, packet, output)
    assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert (
        result["trace"]["verification"]["missing_requirement_ids"]
        == date_claim["answer_requirement_ids"]
    )


@pytest.mark.parametrize("claim_type", ["RULE", "LIMITATION"])
@pytest.mark.parametrize(
    "text,answered",
    [
        ("Article 1 takes effect on 2023-07-01.", False),
        ("Điều 1 có hiệu lực từ 2023-07-01.", False),
        ("2023-07-01", False),
        ("Workers receive paid leave.", True),
        ("Hợp đồng lao động có hiệu lực từ ngày hai bên giao kết.", True),
        ("Giấy phép lao động có hiệu lực tối đa hai năm.", True),
        ("Theo Điều 1, giấy phép lao động có hiệu lực từ ngày được cấp.", True),
        ("Quy định này có hiệu lực đối với người lao động nước ngoài.", True),
        ("Điều 1 quy định giấy chứng nhận có hiệu lực trong hai năm.", True),
        ("Điều 1 có hiệu lực ngày 2023-07-01.", False),
    ],
)
def test_content_only_request_requires_substantive_content(claim_type, text, answered):
    context, packet, _ = fixture()
    question = "Điều 1 quy định gì?"
    context["question"] = packet["query_plan"]["question"] = question
    context["issues"][0]["text"] = packet["query_plan"]["issues"][0]["text"] = question
    context["evidence"][0]["text"] = text
    node = packet["selected_evidence"][0]
    node["text_raw"] = text
    node["retrieval_text"] = "[TEXT] " + text
    node["content_hash"] = hashlib.sha256(node["retrieval_text"].encode()).hexdigest()
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    assert {r["kind"] for r in context["answer_requirements"]} == {"RULE_CONTENT"}
    output = atomic_output(context)
    output["claims"][0]["claim_type"] = claim_type
    result = run(context, packet, output)
    assert result["response"]["status"] == ("ANSWERED" if answered else "INSUFFICIENT_EVIDENCE")
    ledger = result["trace"]["verification"]
    if not answered and ("hiệu lực" in text or "takes effect" in text):
        assert result["trace"]["stage"] == "CLAIM_BINDING"
        assert ledger is None
        return
    assert all(c["verdict"] == "SUPPORTED" for c in ledger["claims"])
    assert ledger["missing_requirement_ids"] == (
        [] if answered else output["claims"][0]["answer_requirement_ids"]
    )


@pytest.mark.parametrize(
    "question,expected",
    [
        (
            "Điều 1 và Điều 2 quy định các quyền nào và có hiệu lực từ khi nào?",
            {
                ("RULE_CONTENT", 1),
                ("RULE_CONTENT", 2),
                ("EFFECTIVE_START", 1),
                ("EFFECTIVE_START", 2),
            },
        ),
        (
            "Điều 1 và Điều 2 có hiệu lực từ khi nào?",
            {("EFFECTIVE_START", 1), ("EFFECTIVE_START", 2)},
        ),
        (
            "Điều 1 quy định gì và có hiệu lực từ khi nào?",
            {("RULE_CONTENT", 1), ("EFFECTIVE_START", 1)},
        ),
        (
            "Điều 1 có hiệu lực từ khi nào và quy định các quyền nào?",
            {("RULE_CONTENT", 1), ("EFFECTIVE_START", 1)},
        ),
        (
            "Điều 1 có hiệu lực từ khi nào và hết hiệu lực khi nào?",
            {("EFFECTIVE_START", 1), ("EFFECTIVE_END", 1)},
        ),
        (
            "Điều 1, Điều 2 quy định gì?",
            {("RULE_CONTENT", 1), ("RULE_CONTENT", 2)},
        ),
        (
            "Tóm tắt nội dung Điều 1, Điều 2",
            {("RULE_CONTENT", 1), ("RULE_CONTENT", 2)},
        ),
        (
            "Liệt kê ngày có hiệu lực của Điều 1, Điều 2",
            {("EFFECTIVE_START", 1), ("EFFECTIVE_START", 2)},
        ),
        (
            "Điều 1, Điều 2 có hiệu lực ngày nào?",
            {("EFFECTIVE_START", 1), ("EFFECTIVE_START", 2)},
        ),
        (
            "Điều 1 quy định gì, có hiệu lực từ khi nào?",
            {("RULE_CONTENT", 1), ("EFFECTIVE_START", 1)},
        ),
        (
            "Điều 1 quy định gì, Điều 2 có hiệu lực từ khi nào?",
            {("RULE_CONTENT", 1), ("EFFECTIVE_START", 2)},
        ),
    ],
)
def test_request_binding_preserves_shared_lists_and_omitted_subjects(question, expected):
    context, packet, _ = joint_fixture()
    plan = compile_query(question, legal_as_of="2024-01-01")
    assert len(plan["issues"]) == 1
    context["question"] = question
    context["issues"][0]["text"] = question
    packet["query_plan"] = plan
    context = bind_v2(context, packet)
    assert {
        (r["kind"], int(r["target"]["provision_path"][0].split(":")[1]))
        for r in context["answer_requirements"]
    } == expected
    assert all(r["target"]["version_id"] is not None for r in context["answer_requirements"])


@pytest.mark.parametrize(
    "question,kind",
    [
        ("Hợp đồng lao động có hiệu lực từ ngày nào?", "RULE_CONTENT"),
        ("Từ ngày nào hợp đồng lao động có hiệu lực?", "RULE_CONTENT"),
        ("Theo Điều 23, hợp đồng lao động có hiệu lực từ ngày nào?", "RULE_CONTENT"),
        ("Ngày có hiệu lực của hợp đồng lao động là khi nào?", "RULE_CONTENT"),
        ("Hợp đồng lao động hết hiệu lực khi nào?", "RULE_CONTENT"),
        ("Điều 23 về hợp đồng lao động có hiệu lực từ ngày nào?", "EFFECTIVE_START"),
        ("Bộ luật Lao động có hiệu lực từ ngày nào?", "EFFECTIVE_START"),
        ("Giấy phép lao động có hiệu lực từ ngày nào?", "RULE_CONTENT"),
        ("Điều 1 về giấy phép lao động có hiệu lực ngày nào?", "EFFECTIVE_START"),
    ],
)
def test_effective_date_requirement_tracks_the_subject(question, kind):
    context, packet, _ = _fixture(False)
    context["question"] = packet["query_plan"]["question"] = question
    context["issues"][0]["text"] = packet["query_plan"]["issues"][0]["text"] = question
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    assert {r["kind"] for r in requirement_specs(packet["query_plan"])} == {kind}
    if kind == "RULE_CONTENT":
        context = bind_v2(context, packet)
        assert run(context, packet, atomic_output(context))["response"]["status"] == "ANSWERED"


@pytest.mark.parametrize(
    "no_change",
    [
        "Synthetic rule remains unchanged throughout the requested interval.",
        "Quy định không thay đổi trong toàn bộ khoảng thời gian được hỏi.",
    ],
)
def test_single_history_segment_allows_supported_no_change_conclusion(no_change):
    context, packet, _ = _fixture(True)
    question = "Synthetic history change?"
    context["question"] = packet["query_plan"]["question"] = question
    context["issues"][0]["text"] = packet["query_plan"]["issues"][0]["text"] = question
    context["evidence"].pop()
    packet["selected_evidence"].pop()
    text = "SOURCE_2 " + no_change
    context["evidence"][0]["text"] = packet["selected_evidence"][0]["text_raw"] = text
    retrieval_text = "[UNIT] unit-1\n[TEXT] " + text
    packet["selected_evidence"][0].update(
        retrieval_text=retrieval_text,
        content_hash=hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest(),
    )
    context["evidence"][0]["applicable_segments"][0]["end_exclusive"] = "2024-01-11"
    packet["selected_evidence"][0]["applicable_segments"] = copy.deepcopy(
        context["evidence"][0]["applicable_segments"]
    )
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    output = atomic_output(context)
    req = next(r for r in context["answer_requirements"] if r["kind"] == "HISTORY_CHANGE")
    segment = output["claims"][0]
    segment["answer_requirement_ids"].remove(req["requirement_id"])
    missing = run(context, packet, output, WindowNLI())
    assert req["requirement_id"] in missing["trace"]["verification"]["missing_requirement_ids"]
    conclusion = copy.deepcopy(segment)
    conclusion.update(
        claim_id="no-change",
        claim_type="CONCLUSION",
        text=no_change,
        depends_on=[segment["claim_id"]],
        support_group_ids=["g-no-change"],
        answer_requirement_ids=[req["requirement_id"]],
    )
    group = copy.deepcopy(output["support_groups"][0])
    group.update(
        group_id="g-no-change",
        claim_id="no-change",
        mode="JOINT",
        dependency_claim_ids=conclusion["depends_on"],
    )
    output["claims"].insert(0, conclusion)
    output["support_groups"].append(group)
    assert run(context, packet, output, WindowNLI())["response"]["status"] == "ANSWERED"
    neutral = ControlledNLI("neutral")
    unsupported = run(context, packet, output, neutral)
    assert unsupported["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert len(neutral.calls) == 1
    assert (
        unsupported["trace"]["verification"]["support_groups"][-1]["diagnostic"]
        == "DEPENDENCY_UNSUPPORTED"
    )
    conclusion["text"] = "Synthetic rule changed during the requested interval."
    rejected = run(context, packet, output, WindowNLI())
    assert rejected["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert rejected["trace"]["stage"] == "DEPENDENCY_BINDING"


@pytest.mark.parametrize("claim_type", ["RULE", "LIMITATION"])
@pytest.mark.parametrize("uses_facts", [False, True])
def test_legal_proof_checks_transitive_caller_fact_dependence(claim_type, uses_facts):
    context, packet, _ = joint_fixture()
    context["issues"][0]["case_fact_ids"] = ["fact-A"]
    context["case_facts"] = [{"fact_id": "fact-A", "text": "EVENT: caller event"}]
    packet["query_plan"]["issues"][0]["case_fact_ids"] = ["fact-A"]
    packet["query_plan"]["case_facts"] = [
        {"case_fact_id": "fact-A", "type": "EVENT", "value": "caller event"}
    ]
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    output = atomic_output(context)
    rule, application = output["claims"]
    base = copy.deepcopy(rule)
    base.update(claim_id="base", support_group_ids=["g-base"], answer_requirement_ids=[])
    base_group = copy.deepcopy(output["support_groups"][0])
    base_group.update(group_id="g-base", claim_id="base")
    predecessor = application if uses_facts else base
    conclusion = copy.deepcopy(base)
    conclusion.update(
        claim_id="conclusion",
        claim_type="CONCLUSION",
        support_group_ids=["g-conclusion"],
        depends_on=[predecessor["claim_id"]],
    )
    conclusion_group = copy.deepcopy(base_group)
    conclusion_group.update(
        group_id="g-conclusion",
        claim_id="conclusion",
        mode="JOINT",
        dependency_claim_ids=conclusion["depends_on"],
    )
    rule.update(claim_type=claim_type, depends_on=["conclusion"])
    output["support_groups"][0].update(mode="JOINT", dependency_claim_ids=["conclusion"])
    output["claims"] = [rule, conclusion, base, application]  # Reverse dependency order.
    output["support_groups"].extend([base_group, conclusion_group])
    if uses_facts:
        assert (
            run(context, packet, output, WindowNLI())["response"]["status"]
            == "INSUFFICIENT_EVIDENCE"
        )
        spy = ControlledNLI("entailment")
        result = run(context, packet, output, spy)
        assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
        assert result["trace"]["stage"] == "DEPENDENCY_BINDING"
        assert spy.calls == []
    else:
        assert run(context, packet, output, WindowNLI())["response"]["status"] == "ANSWERED"


@pytest.mark.parametrize("with_source", [False, True])
@pytest.mark.parametrize("claim_type", ["RULE", "LIMITATION"])
@pytest.mark.parametrize(
    "boundary_text",
    [
        "Article 1 takes effect on 2023-07-01.",
        "Điều 1 có hiệu lực từ 2023-07-01.",
        "Article 1 expires on 2023-07-01.",
    ],
)
def test_content_request_cannot_opt_out_of_temporal_binding(with_source, claim_type, boundary_text):
    context, packet, _ = date_fixture("END" if "expires" in boundary_text else "START")
    question = "Điều 1 quy định gì?"
    context["question"] = packet["query_plan"]["question"] = question
    context["issues"][0]["text"] = packet["query_plan"]["issues"][0]["text"] = question
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    sources, receipts = context["temporal_sources"], packet["temporal_source_receipts"]
    context = bind_v2(context, packet)
    if with_source:
        context["temporal_sources"] = sources
        packet["temporal_source_receipts"] = receipts
    output = atomic_output(context)
    claim = output["claims"][0]
    claim.update(claim_type=claim_type, text="Workers receive paid leave. " + boundary_text)
    # Supplementary claims must bind dates too, even without requirement IDs.
    for requirement_ids in (claim["answer_requirement_ids"], []):
        claim["answer_requirement_ids"] = requirement_ids
        nli = ControlledNLI("entailment")
        result = run(context, packet, output, nli)
        assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
        assert result["trace"]["stage"] == "CLAIM_BINDING"
        assert nli.calls == []
    if with_source:
        claim["answer_requirement_ids"] = [context["answer_requirements"][0]["requirement_id"]]
        claim["temporal_assertion"] = {
            k: sources[0][k]
            for k in ("temporal_source_id", "target_version_id", "boundary", "date")
        }
        assert run(context, packet, output)["response"]["status"] == "ANSWERED"


@pytest.mark.parametrize("claim_type", ["RULE", "LIMITATION"])
def test_history_segment_requires_content_even_with_verified_dates(claim_type):
    context, packet, _ = fixture(True)
    question = "Trong khoảng thời gian này các quy định là gì?"
    context["question"] = packet["query_plan"]["question"] = question
    context["issues"][0]["text"] = packet["query_plan"]["issues"][0]["text"] = question
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])
    context = bind_v2(context, packet)
    for index, (row, node) in enumerate(zip(context["evidence"], packet["selected_evidence"]), 1):
        text = f"Article {index} takes effect on 2023-07-0{index}."
        row["text"] = node["text_raw"] = text
        node["retrieval_text"] = "[TEXT] " + text
        node["content_hash"] = hashlib.sha256(node["retrieval_text"].encode()).hexdigest()
        record = {
            "temporal_source_id": f"t-{index}",
            "evidence_id": row["evidence_id"],
            "target_version_id": row["citation"]["version_id"],
            "target_document_number": row["citation"]["document_number"],
            "target_provision_path": [f"ARTICLE:{index}"],
            "boundary": "START",
            "date": f"2023-07-0{index}",
            "source_span": {"start": 0, "end": len(text), "text": text},
        }
        context["temporal_sources"].append(record)
        packet["temporal_source_receipts"].append(
            {
                "record": copy.deepcopy(record),
                "record_sha256": digest(record),
                "content_hash": node["content_hash"],
                "provenance": copy.deepcopy(node["provenance"]),
                "verification_basis": "REVIEWED_SOURCE_SPAN",
                "target_binding": "VERIFIED",
            }
        )
    output = atomic_output(context)
    for claim, source in zip(output["claims"], context["temporal_sources"]):
        claim["claim_type"] = claim_type
        claim["temporal_assertion"] = {
            k: source[k] for k in ("temporal_source_id", "target_version_id", "boundary", "date")
        }
    validate_generator_context(context)
    validate_bound_context(context, packet)
    result = run(context, packet, output)
    ledger = result["trace"]["verification"]
    assert all(c["verdict"] == "SUPPORTED" for c in ledger["claims"])
    assert ledger["missing_obligation_ids"] == []
    assert ledger["missing_requirement_ids"] == [
        r["requirement_id"] for r in context["answer_requirements"]
    ]
    assert result["response"]["status"] == "INSUFFICIENT_EVIDENCE"
    for claim in output["claims"]:
        claim["text"] = "Workers receive paid leave."
        claim["temporal_assertion"] = None
    assert run(context, packet, output)["response"]["status"] == "ANSWERED"


@pytest.mark.parametrize("outer_whitespace", ["leading", "trailing", "both"])
@pytest.mark.parametrize("omit_content", [None, "first", "last"])
def test_joint_token_offsets_allow_only_uncovered_outer_whitespace(outer_whitespace, omit_content):
    context, packet, output = joint_fixture()
    for index, (row, node) in enumerate(zip(context["evidence"], packet["selected_evidence"])):
        text = row["text"]
        if index == 0 and outer_whitespace in {"leading", "both"}:
            text = " \n\t" + text
        if index == 1 and outer_whitespace in {"trailing", "both"}:
            text += " \n\t"
        row["text"] = node["text_raw"] = text
        node["retrieval_text"] = "[TEXT] " + text
        node["content_hash"] = hashlib.sha256(node["retrieval_text"].encode()).hexdigest()

    class OffsetNLI(WindowNLI):
        def score(self, premise, hypothesis, *, context=""):
            verdict = super().score(premise, hypothesis, context=context)
            window = verdict.windows[0]
            window["char_start"] = len(premise) - len(premise.lstrip())
            window["char_end"] = len(premise.rstrip())
            if omit_content == "first":
                window["char_start"] += 1
            if omit_content == "last":
                window["char_end"] -= 1
            return verdict

    result = run(context, packet, output, OffsetNLI())
    assert result["response"]["status"] == (
        "ANSWERED" if omit_content is None else "INSUFFICIENT_EVIDENCE"
    )
    group = result["trace"]["verification"]["support_groups"][0]
    assert group["diagnostic"] == (None if omit_content is None else "JOINT_SUPPORT_UNVERIFIED")
