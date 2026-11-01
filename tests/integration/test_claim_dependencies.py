"""Chặn câu áp dụng mất tiền đề và lan truyền lỗi trong chuỗi suy luận."""

import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from labor_law_rag.generation.context import (
    GeneratorContextError,
    prompt_messages,
    source_quote_text,
    validate_generator_context,
)
from labor_law_rag.generation.verifier import (
    NLIVerdict,
    TransformersNLI,
    VerificationError,
    validate_bound_context,
    validate_claims,
    verify_claim_support,
)
from labor_law_rag.temporal.eligibility import query_plan_sha256


def _context(system):
    issue_ids = [] if system == "B0" else ["issue-1"]
    return {
        "schema_version": 1,
        "system": system,
        "question": "Tình tiết này có đủ điều kiện áp dụng quy tắc không?",
        "legal_as_of": "2026-09-04",
        "case_facts": [{"fact_id": "F1", "text": "Người hỏi cho rằng điều kiện đã đủ."}],
        "issues": [
            {
                "issue_id": issue_id,
                "text": "Điều kiện áp dụng",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "EXPLICIT_QUERY_DATE",
                "case_fact_ids": ["F1"],
            }
            for issue_id in issue_ids
        ],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": "Quy tắc fixture có điều kiện cần xác minh.",
                "roles": ["DIRECT_RULE"],
                "issue_ids": issue_ids,
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Nguồn fixture",
                    "locator": "Điều 1",
                    "version_id": "v1",
                    "url": "https://vbpl.example.test/1",
                },
            }
        ],
    }


def _bound_context(system):
    context = _context(system)
    context["case_facts"][0]["text"] = "USER_CONTEXT: Người hỏi cho rằng điều kiện đã đủ."
    return context


def _bound_packet(context):
    evidence = context["evidence"][0]
    node = {
        "generator_evidence_id": evidence["evidence_id"],
        "unit_id": "unit-1",
        "source_entity_id": evidence["citation"]["version_id"],
        "text_raw": evidence["text"],
        "retrieval_text": evidence["text"],
        "content_hash": hashlib.sha256(evidence["text"].encode("utf-8")).hexdigest(),
        "provenance": {
            "official_source_url": evidence["citation"]["url"],
            "artifact_id": "fixture-artifact",
            "artifact_sha256": "a" * 64,
            "source_locator": "fixture-source",
        },
        "citation": deepcopy(evidence["citation"]),
        "source_window": evidence.get("source_window"),
    }
    packet = {
        "system": context["system"],
        "status": "READY",
        "generator_context": context,
        "evidence_nodes": [node],
    }
    if context["system"] == "B0":
        return packet

    node.update(
        issue_id=evidence["issue_ids"][0],
        roles=deepcopy(evidence["roles"]),
        applicable_segments=deepcopy(evidence.get("applicable_segments", [])),
    )
    # QueryPlan lưu facts có cấu trúc; projection giữ nguyên nội dung đã chuẩn hóa.
    plan = {
        "question": context["question"],
        "legal_as_of": context["legal_as_of"],
        "case_facts": [
            {
                "case_fact_id": "F1",
                "type": "USER_CONTEXT",
                "value": "Người hỏi cho rằng điều kiện đã đủ.",
            }
        ],
        "issues": [deepcopy(issue) for issue in context["issues"]],
    }
    packet.update(
        query_plan=plan,
        eligibility_receipt={
            "query_plan_sha256": query_plan_sha256(plan),
            "logical_units_sha256": "b" * 64,
            "decisions": [
                {
                    "issue_id": issue["issue_id"],
                    "source_entity_id": evidence["citation"]["version_id"],
                    "status": "TRUE",
                }
                for issue in context["issues"]
            ],
        },
    )
    return packet


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_bound_context_accepts_matching_c1_and_p1_packet(system):
    context = _bound_context(system)

    validate_bound_context(context, _bound_packet(context))


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_bound_context_accepts_the_pinned_frame_but_quotes_only_its_source_body(system):
    from labor_law_rag.generation.context import source_quote_text

    context = _bound_context(system)
    body = context["evidence"][0]["text"]
    frame = (
        "[DOCUMENT] 01/TEST — Nguồn\n[STRUCTURE] ARTICLE:1 > CLAUSE:1\n"
        "[STRUCTURAL_CONTEXT]\nChỉ áp dụng cho nhóm A:\n[TEXT] " + body
    )
    context["evidence"][0]["text"] = frame
    packet = _bound_packet(context)
    node = packet["evidence_nodes"][0]
    node["text_raw"] = body
    node["provenance"]["source_content_hash"] = "b" * 64
    node["structural_context_sources"] = [
        {
            "kind": "DIRECT_CONTENT",
            "text": "Chỉ áp dụng cho nhóm A:",
            "artifact_id": node["provenance"]["artifact_id"],
            "artifact_sha256": "a" * 64,
            "source_content_sha256": "b" * 64,
            "verification_basis": "SOURCE_BOUND_STRUCTURE",
        }
    ]
    validate_bound_context(context, packet)
    assert source_quote_text(context["evidence"][0], system) == body
    context["evidence"][0]["text"] = frame.replace("nhóm A", "nhóm khác")
    with pytest.raises(VerificationError, match="source binding"):
        validate_bound_context(context, packet)


@pytest.mark.parametrize("system", ["C1", "P1"])
@pytest.mark.parametrize("binding", ["issue", "role"])
def test_bound_context_rejects_issue_or_role_mismatch_for_c1_and_p1(system, binding):
    context = _bound_context(system)
    packet = _bound_packet(context)
    node = packet["evidence_nodes"][0]
    if binding == "issue":
        node["issue_id"] = "invented-issue"
    else:
        node["roles"] = ["invented-role"]

    with pytest.raises(VerificationError, match="issue/role binding sai evidence"):
        validate_bound_context(context, packet)


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_bound_context_rejects_query_plan_issue_projection_mismatch(system):
    context = _bound_context(system)
    packet = _bound_packet(context)
    packet["query_plan"]["issues"][0]["text"] = "issue projection khác"
    packet["eligibility_receipt"]["query_plan_sha256"] = query_plan_sha256(packet["query_plan"])

    with pytest.raises(VerificationError, match="issue projection issue-1 khác QueryPlan gốc"):
        validate_bound_context(context, packet)


@pytest.mark.parametrize("system", ["C1", "P1"])
@pytest.mark.parametrize("status", ["UNKNOWN", "FALSE"])
def test_bound_context_never_promotes_non_true_eligibility(system, status):
    context = _bound_context(system)
    packet = _bound_packet(context)
    packet["eligibility_receipt"]["decisions"][0]["status"] = status

    with pytest.raises(VerificationError, match="không qua eligibility"):
        validate_bound_context(context, packet)


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_bound_context_rejects_applicable_segment_projection_mismatch(system):
    context = _bound_context(system)
    context["issues"][0].update(
        time_basis="HISTORY",
        legal_interval={"start": "2020-01-01", "end": "2020-12-31"},
    )
    context["evidence"][0]["applicable_segments"] = [
        {
            "issue_id": "issue-1",
            "start_inclusive": "2020-01-01",
            "end_exclusive": "2021-01-01",
        }
    ]
    packet = _bound_packet(context)
    packet["evidence_nodes"][0]["applicable_segments"][0]["end_exclusive"] = "2020-06-01"

    with pytest.raises(VerificationError, match="applicable_segments projection khác"):
        validate_bound_context(context, packet)


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_bound_context_requires_complete_history_coverage(system):
    context = _bound_context(system)
    context["issues"][0].update(
        time_basis="HISTORY",
        legal_interval={"start": "2020-01-01", "end": "2020-12-31"},
    )
    context["evidence"][0]["applicable_segments"] = [
        {
            "issue_id": "issue-1",
            "start_inclusive": "2020-01-01",
            "end_exclusive": "2020-06-01",
        }
    ]

    with pytest.raises(
        VerificationError, match="HISTORY evidence không phủ hết khoảng issue-1/DIRECT_RULE"
    ):
        validate_bound_context(context, _bound_packet(context))


def test_b0_bound_context_does_not_require_c1_query_plan_or_eligibility():
    context = _bound_context("B0")

    validate_bound_context(context, _bound_packet(context))


def test_partial_quote_does_not_bypass_p1_eligibility_binding():
    context = _bound_context("P1")
    claim = _quote_claim(context)
    assert validate_claims([claim], context, coverage="PARTIAL") == [claim]
    packet = _bound_packet(context)
    packet["eligibility_receipt"]["decisions"][0]["status"] = "UNKNOWN"

    with pytest.raises(VerificationError, match="không qua eligibility"):
        validate_bound_context(context, packet)


def _claim(context, claim_id, claim_type, dependencies=()):
    return {
        "claim_id": claim_id,
        "claim_type": claim_type,
        "text": claim_id,
        "evidence_ids": ["E1"],
        "case_fact_ids": ["F1"],
        "issue_ids": [row["issue_id"] for row in context["issues"]],
        "depends_on": list(dependencies),
    }


def _quote_claim(context, claim_id="quote"):
    evidence = context["evidence"][0]
    body = " \nKhoản 1: nội dung trích nguyên văn.\n "
    if context["system"] == "B0":
        evidence["text"] = (
            "[DOCUMENT] 01/TEST - Bộ luật fixture\n[STRUCTURE] ARTICLE: Điều 1\n[TEXT] " + body
        )
    else:
        evidence["text"] = body
    return {
        "claim_id": claim_id,
        "claim_type": "QUOTE",
        "text": source_quote_text(evidence, context["system"]),
        "evidence_ids": ["E1"],
        "case_fact_ids": [],
        "issue_ids": [context["issues"][0]["issue_id"]] if context["issues"] else [],
        "depends_on": [],
    }


def _make_partial_history_incomplete(context):
    if context["system"] == "B0":
        return
    issue = context["issues"][0]
    issue.update(
        {
            "time_basis": "HISTORY",
            "legal_interval": {"start": "2020-01-01", "end": "2020-12-31"},
            "required_evidence_roles": ["UNAVAILABLE_ROLE"],
        }
    )
    context["issues"].append(
        {
            **issue,
            "issue_id": "issue-2",
            "case_fact_ids": ["F2"],
        }
    )
    context["case_facts"].append({"fact_id": "F2", "text": "Tình tiết thứ hai."})


@pytest.mark.parametrize("invalid", [None, "duplicate_edge", "empty_relation", "missing_relation"])
def test_path_can_repeat_relation_type_but_must_preserve_distinct_edges(invalid):
    context = _context("C1")
    for index in (2, 3):
        row = deepcopy(context["evidence"][0])
        row["evidence_id"] = f"E{index}"
        row["citation"]["version_id"] = f"v{index}"
        context["evidence"].append(row)
    path = {
        "path_id": "reference-chain",
        "issue_ids": ["issue-1"],
        "evidence_ids": ["E1", "E2", "E3"],
        "edge_ids": ["edge-1", "edge-2"],
        "relation_types": ["REFERENCES", "REFERENCES"],
    }
    context["evidence_path"] = [path]
    if invalid == "duplicate_edge":
        path["edge_ids"][1] = "edge-1"
    elif invalid == "empty_relation":
        path["relation_types"][1] = " "
    elif invalid == "missing_relation":
        path["relation_types"].pop()
    if invalid is None:
        assert validate_generator_context(context) == context
    else:
        with pytest.raises(GeneratorContextError):
            validate_generator_context(context)


@pytest.mark.parametrize("system", ["C1", "P1"])
@pytest.mark.parametrize("premise_type", [None, "CONCLUSION", "LIMITATION"])
def test_application_cannot_survive_without_a_rule_premise(system, premise_type):
    context = _context(system)
    claims = [_claim(context, "apply", "APPLICATION", ["parent"] if premise_type else [])]
    if premise_type:
        claims.append(_claim(context, "parent", premise_type))
    with pytest.raises(VerificationError, match="thiếu RULE"):
        validate_claims(claims, context)


@pytest.mark.parametrize("with_facts", [False, True])
def test_b0_label_does_not_block_source_bound_answer(with_facts):
    context = _context("B0")
    claim = _claim(context, "notice", "APPLICATION")
    claim["text"] = "Thời hạn báo trước đối với hợp đồng không xác định thời hạn là 45 ngày."
    if not with_facts:
        context["case_facts"] = []
        claim["case_fact_ids"] = []
    assert validate_claims([claim], context) == [claim]


@pytest.mark.parametrize("field", ["evidence_ids", "case_fact_ids", "depends_on"])
def test_b0_advisory_labels_still_reject_unknown_references(field):
    context = _context("B0")
    claim = _claim(context, "notice", "APPLICATION")
    claim[field] = ["invented"]
    with pytest.raises(VerificationError):
        validate_claims([claim], context)


def test_b0_advisory_labels_still_reject_dependency_cycle():
    context = _context("B0")
    claims = [
        _claim(context, "first", "APPLICATION", ["second"]),
        _claim(context, "second", "CONCLUSION", ["first"]),
    ]
    with pytest.raises(VerificationError, match="chu trình"):
        validate_claims(claims, context)


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
def test_application_can_use_a_transitive_rule_regardless_of_output_order(system):
    context = _context(system)
    claims = [
        _claim(context, "apply", "APPLICATION", ["middle"]),
        _claim(context, "middle", "CONCLUSION", ["rule"]),
        _claim(context, "rule", "RULE"),
    ]
    assert validate_claims(claims, context) == claims


def test_application_cannot_borrow_rule_from_another_issue():
    context = _context("C1")
    context["issues"].append({**context["issues"][0], "issue_id": "issue-2"})
    context["evidence"][0]["issue_ids"].append("issue-2")
    rule = _claim(context, "rule", "RULE")
    rule["issue_ids"] = ["issue-1"]
    application = _claim(context, "apply", "APPLICATION", ["rule"])
    with pytest.raises(VerificationError, match="thiếu RULE"):
        validate_claims([rule, application], context)


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
@pytest.mark.parametrize("rule_supported", [False, True])
def test_unsupported_rule_invalidates_all_dependents_and_is_excluded_from_fact_context(
    system, rule_supported
):
    context = _context(system)
    claims = validate_claims(
        [
            _claim(context, "conclude", "CONCLUSION", ["apply"]),
            _claim(context, "apply", "APPLICATION", ["rule"]),
            _claim(context, "rule", "RULE"),
        ],
        context,
    )
    calls = {}

    def score(_premise, hypothesis, *, context):
        calls[hypothesis] = context
        supported = rule_supported or hypothesis != "rule"
        scores = {"entailment": 0.9 if supported else 0.1, "neutral": 0.1 if supported else 0.9}
        scores["contradiction"] = 0.0
        return NLIVerdict(
            label="entailment" if supported else "neutral",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    result = verify_claim_support(claims, context, SimpleNamespace(score=score, model_info={}))
    assert result["verdict"] == ("PASS" if rule_supported else "FAIL")
    assert [row["claim_id"] for row in result["claims"]] == ["conclude", "apply", "rule"]
    expected = "SUPPORTED" if rule_supported else "UNSUPPORTED"
    assert all(row["verdict"] == expected for row in result["claims"])
    if not rule_supported:
        assert result["claims"][0]["unsupported_dependency_ids"] == ["apply"]
        assert result["claims"][1]["unsupported_dependency_ids"] == ["rule"]
        # NLI riêng câu áp dụng vẫn cho điểm cao như lỗi thực tế đã ghi nhận.
        assert result["claims"][1]["evidence_verdicts"][0]["scores"]["entailment"] == 0.9
    assert "F1:" not in calls["rule"]
    assert "F1:" in calls["apply"] and "F1:" in calls["conclude"]
    assert "document_number=01/TEST" in calls["rule"]


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_long_exact_rule_quote_uses_source_identity_without_loading_nli(system, monkeypatch):
    context = _context(system)
    context["issues"][0]["case_fact_ids"] = []
    source_text = "\n".join(
        f"Khoản {index} quy định người lao động đáp ứng điều kiện {index} theo thời hạn đã nêu."
        for index in range(1, 161)
    )
    context["evidence"][0]["text"] = source_text
    claim = _claim(context, "rule", "RULE")
    claim["text"] = source_text
    claim["case_fact_ids"] = []
    claims = validate_claims([claim], context)
    nli = TransformersNLI()
    loads = []

    def fail_if_loaded():
        loads.append(True)
        raise AssertionError("quote RULE nguyên văn không được nạp NLI")

    monkeypatch.setattr(nli, "_load", fail_if_loaded)
    result = verify_claim_support(claims, context, nli, original_claim_texts={"rule": source_text})

    assert result["verdict"] == "PASS"
    assert result["model"]["name"] == "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"
    assert result["policy"]["calibrated"] is False
    assert result["nli_pair_count"] == 0
    assert result["proof_method_counts"] == {"SOURCE_TEXT_IDENTITY": 1, "NLI": 0}
    assert loads == []
    assert nli._model is None
    assert result["claims"][0]["evidence_verdicts"] == [
        {
            "evidence_id": "E1",
            "issue_id": "issue-1",
            "proof_kind": "SOURCE_TEXT_IDENTITY",
            "source_text_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
            "char_span": {
                "start": 0,
                "end": len(source_text),
                "unit": "unicode_codepoints",
                "anchor": "GeneratorContext.evidence.text",
            },
        }
    ]


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_exact_rule_quote_with_case_fact_still_uses_nli(system):
    context = _context(system)
    source_text = context["evidence"][0]["text"]
    claim = _claim(context, "rule", "RULE")
    claim["text"] = source_text
    claims = validate_claims([claim], context)
    calls = []

    def score(premise, hypothesis, *, context):
        calls.append((premise, hypothesis))
        scores = {"entailment": 0.99, "neutral": 0.01, "contradiction": 0.0}
        return NLIVerdict(
            label="entailment",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    result = verify_claim_support(
        claims,
        context,
        SimpleNamespace(score=score, model_info={}),
        original_claim_texts={"rule": source_text},
    )

    assert result["verdict"] == "PASS"
    assert calls == [(source_text, source_text)]
    assert result["nli_pair_count"] == 1
    assert result["proof_method_counts"] == {"SOURCE_TEXT_IDENTITY": 0, "NLI": 1}
    assert "proof_kind" not in result["claims"][0]["evidence_verdicts"][0]


def test_exact_rule_identity_compares_original_untrimmed_claim_text():
    context = _context("C1")
    source_text = context["evidence"][0]["text"]
    claim = _claim(context, "rule", "RULE")
    claim["text"] = f"  {source_text}  "
    claims = validate_claims([claim], context)
    calls = []

    def score(premise, hypothesis, *, context):
        calls.append((premise, hypothesis))
        scores = {"entailment": 0.99, "neutral": 0.01, "contradiction": 0.0}
        return NLIVerdict(
            label="entailment",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    result = verify_claim_support(
        claims,
        context,
        SimpleNamespace(score=score, model_info={}),
        original_claim_texts={"rule": claim["text"]},
    )

    assert result["verdict"] == "PASS"
    assert calls == [(source_text, source_text)]
    assert "proof_kind" not in result["claims"][0]["evidence_verdicts"][0]


def test_exact_rule_identity_rejects_mismatched_canonical_claim_text():
    context = _context("C1")
    source_text = context["evidence"][0]["text"]
    claim = _claim(context, "rule", "RULE")
    claim["text"] = "Nội dung bịa không có trong nguồn."
    claims = validate_claims([claim], context)
    calls = []

    def score(premise, hypothesis, *, context):
        calls.append((premise, hypothesis))
        scores = {"entailment": 0.99, "neutral": 0.01, "contradiction": 0.0}
        return NLIVerdict(
            label="entailment",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    result = verify_claim_support(
        claims,
        context,
        SimpleNamespace(score=score, model_info={}),
        original_claim_texts={"rule": source_text},
    )

    assert result["verdict"] == "PASS"
    assert calls == [(source_text, claim["text"])]
    assert result["nli_pair_count"] == 1
    assert result["proof_method_counts"] == {"SOURCE_TEXT_IDENTITY": 0, "NLI": 1}
    assert "proof_kind" not in result["claims"][0]["evidence_verdicts"][0]


def test_exact_source_substring_with_dropped_header_still_uses_nli():
    context = _context("C1")
    source_text = "Tiêu đề nguồn\n" + context["evidence"][0]["text"]
    claim_text = source_text.split("\n", maxsplit=1)[1]
    context["evidence"][0]["text"] = source_text
    claim = _claim(context, "rule", "RULE")
    claim["text"] = claim_text
    claims = validate_claims([claim], context)
    calls = []

    def score(premise, hypothesis, *, context):
        calls.append((premise, hypothesis))
        scores = {"entailment": 0.99, "neutral": 0.01, "contradiction": 0.0}
        return NLIVerdict(
            label="entailment",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    result = verify_claim_support(
        claims,
        context,
        SimpleNamespace(score=score, model_info={}),
        original_claim_texts={"rule": claim_text},
    )

    assert result["verdict"] == "PASS"
    assert calls == [(source_text, claim_text)]
    assert result["nli_pair_count"] == 1
    assert result["proof_method_counts"] == {"SOURCE_TEXT_IDENTITY": 0, "NLI": 1}
    assert "proof_kind" not in result["claims"][0]["evidence_verdicts"][0]


def test_application_exactly_matching_source_still_uses_nli():
    context = _context("P1")
    source_text = context["evidence"][0]["text"]
    application = _claim(context, "application", "APPLICATION", ["rule"])
    application["text"] = source_text
    rule = _claim(context, "rule", "RULE")
    rule["text"] = source_text
    rule["case_fact_ids"] = []
    claims = validate_claims([application, rule], context)
    calls = []

    def score(premise, hypothesis, *, context):
        calls.append((premise, hypothesis))
        scores = {"entailment": 0.99, "neutral": 0.01, "contradiction": 0.0}
        return NLIVerdict(
            label="entailment",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    result = verify_claim_support(
        claims,
        context,
        SimpleNamespace(score=score, model_info={}),
        original_claim_texts={"application": source_text, "rule": source_text},
    )

    rows = {row["claim_id"]: row for row in result["claims"]}
    assert result["verdict"] == "PASS"
    assert calls == [(source_text, source_text)]
    assert result["nli_pair_count"] == 1
    assert result["proof_method_counts"] == {"SOURCE_TEXT_IDENTITY": 1, "NLI": 1}
    assert rows["rule"]["evidence_verdicts"][0]["proof_kind"] == "SOURCE_TEXT_IDENTITY"
    assert "proof_kind" not in rows["application"]["evidence_verdicts"][0]


def test_exact_rule_cannot_bypass_wrong_issue_binding():
    context = _context("C1")
    context["evidence"][0]["issue_ids"] = []
    claim = _claim(context, "rule", "RULE")
    claim["text"] = context["evidence"][0]["text"]

    with pytest.raises(VerificationError, match="gắn evidence ngoài issue"):
        validate_claims([claim], context)


def test_exact_rule_cannot_bypass_missing_history_segments():
    context = _context("C1")
    context["issues"][0]["time_basis"] = "HISTORY"
    context["issues"][0]["legal_interval"] = {"start": "2020-01-01", "end": "2020-12-31"}
    context["evidence"][0]["applicable_segments"] = []
    claim = _claim(context, "rule", "RULE")
    claim["text"] = context["evidence"][0]["text"]

    with pytest.raises(VerificationError, match="HISTORY cited evidence"):
        validate_claims([claim], context)
    with pytest.raises(VerificationError, match="HISTORY NLI thiếu applicable_segments"):
        verify_claim_support(
            [claim],
            context,
            SimpleNamespace(
                score=lambda *_args, **_kwargs: pytest.fail("không được gọi NLI"), model_info={}
            ),
        )


def test_identity_rule_proof_is_marked_unsupported_when_dependency_fails():
    context = _context("C1")
    identity = _claim(context, "identity-rule", "RULE", ["weak-rule"])
    identity["text"] = context["evidence"][0]["text"]
    identity["case_fact_ids"] = []
    weak = _claim(context, "weak-rule", "RULE")
    weak["text"] = "Một mệnh đề khác, không phải nguyên văn nguồn."
    claims = validate_claims([identity, weak], context)
    scored = []

    def score(_premise, hypothesis, *, context):
        scored.append(hypothesis)
        scores = {"entailment": 0.01, "neutral": 0.99, "contradiction": 0.0}
        return NLIVerdict(
            label="neutral",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    result = verify_claim_support(
        claims,
        context,
        SimpleNamespace(score=score, model_info={}),
        original_claim_texts={"identity-rule": identity["text"], "weak-rule": weak["text"]},
    )

    rows = {row["claim_id"]: row for row in result["claims"]}
    identity_proof = rows["identity-rule"]["evidence_verdicts"][0]
    assert scored == [weak["text"]]
    assert result["verdict"] == "FAIL"
    assert rows["identity-rule"]["verdict"] == "UNSUPPORTED"
    assert rows["identity-rule"]["unsupported_dependency_ids"] == ["weak-rule"]
    assert identity_proof["proof_kind"] == "SOURCE_TEXT_IDENTITY"
    assert "scores" not in identity_proof and "windows" not in identity_proof


def test_prompt_preserves_fact_and_history_segment_boundaries():
    context = _context("C1")
    context["issues"][0].update(
        time_basis="HISTORY",
        legal_interval={"start": "2020-01-01", "end": "2020-12-31"},
    )
    segment = {
        "issue_id": "issue-1",
        "start_inclusive": "2020-01-01",
        "end_exclusive": "2021-01-01",
    }
    context["evidence"][0]["applicable_segments"] = [segment]

    messages = prompt_messages(context)
    payload = json.loads(messages[1]["content"])

    assert "không tự điền dữ kiện" in messages[0]["content"]
    assert payload["case_facts"] == context["case_facts"]
    assert payload["evidence"][0]["applicable_segments"] == [segment]
    assert "version chỉ áp dụng trong các applicable_segments" in messages[0]["content"]


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
def test_partial_quote_preserves_source_and_skips_only_aggregate_coverage(system):
    context = _context(system)
    _make_partial_history_incomplete(context)
    claim = _quote_claim(context)

    claims = validate_claims([claim], context, coverage="PARTIAL")

    assert claims[0]["text"] == source_quote_text(context["evidence"][0], system)
    assert claims[0]["text"].startswith(" \n")
    assert claims[0]["text"].endswith("\n ")
    assert claims[0]["case_fact_ids"] == []
    assert claims[0]["depends_on"] == []


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_complete_quote_sources_do_not_require_fictitious_case_fact_claims(system):
    context = _context(system)
    claim = _quote_claim(context)
    assert context["issues"][0]["case_fact_ids"] == ["F1"]
    claims = validate_claims([claim], context, coverage="SUFFICIENT")
    assert claims[0]["case_fact_ids"] == []
    assert claims[0]["claim_type"] == "QUOTE"


@pytest.mark.parametrize("system", ["C1", "P1"])
@pytest.mark.parametrize("coverage", [None, "SUFFICIENT", "INSUFFICIENT"])
def test_full_quote_still_requires_complete_issue_role_and_history_coverage(system, coverage):
    context = _context(system)
    _make_partial_history_incomplete(context)
    claim = _quote_claim(context)

    with pytest.raises(VerificationError, match="claim plan"):
        validate_claims([claim], context, coverage=coverage)


@pytest.mark.parametrize("system", ["C1", "P1"])
def test_partial_mixed_quote_and_free_claims_do_not_skip_complete_gate(system):
    context = _context(system)
    _make_partial_history_incomplete(context)
    quote = _quote_claim(context)
    free_claim = _claim(context, "free-rule", "RULE")
    free_claim["text"] = "Một khẳng định pháp lý không phải trích nguyên văn."
    free_claim["issue_ids"] = ["issue-1"]

    with pytest.raises(VerificationError, match="claim plan"):
        validate_claims([quote, free_claim], context, coverage="PARTIAL")


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
@pytest.mark.parametrize("mutation", ["text", "facts", "dependencies", "multiple_evidence"])
def test_partial_quote_rejects_nonverbatim_or_nonexcerpt_shape(system, mutation):
    context = _context(system)
    claim = _quote_claim(context)
    if mutation == "text":
        claim["text"] += " đã bị sửa"
    elif mutation == "facts":
        claim["case_fact_ids"] = ["F1"]
    elif mutation == "dependencies":
        claim["depends_on"] = ["quote"]
    else:
        second = deepcopy(context["evidence"][0])
        second["evidence_id"] = "E2"
        second["citation"]["version_id"] = "v2"
        context["evidence"].append(second)
        claim["evidence_ids"] = ["E1", "E2"]

    with pytest.raises(VerificationError, match="QUOTE"):
        validate_claims([claim], context, coverage="PARTIAL")


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
def test_partial_quote_uses_exact_source_identity_without_nli(system):
    context = _context(system)
    _make_partial_history_incomplete(context)
    claim = _quote_claim(context)
    claims = validate_claims([claim], context, coverage="PARTIAL")
    nli = SimpleNamespace(
        score=lambda *_args, **_kwargs: pytest.fail("QUOTE nguyên văn không được gọi NLI"),
        model_info={},
    )

    result = verify_claim_support(claims, context, nli)

    quote_text = source_quote_text(context["evidence"][0], system)
    source_text = context["evidence"][0]["text"]
    quote_start = source_text.index(quote_text)
    proof = result["claims"][0]["evidence_verdicts"][0]
    assert result["verdict"] == "PASS"
    assert result["nli_pair_count"] == 0
    assert result["proof_method_counts"] == {"SOURCE_TEXT_IDENTITY": 1, "NLI": 0}
    assert proof == {
        "evidence_id": "E1",
        **({"issue_id": "issue-1"} if system != "B0" else {}),
        "proof_kind": "SOURCE_TEXT_IDENTITY",
        "source_text_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
        "char_span": {
            "start": quote_start,
            "end": quote_start + len(quote_text),
            "unit": "unicode_codepoints",
            "anchor": "GeneratorContext.evidence.text",
        },
    }
