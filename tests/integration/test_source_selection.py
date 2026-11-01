"""Kiểm decoder chỉ chọn nguồn và renderer không viết lại nội dung pháp luật."""

import copy
import hashlib
import json
from types import SimpleNamespace

import pytest

from labor_law_rag.generation.context import (
    GeneratorContextError,
    generator_output_schema,
    source_quote_text,
    validate_generator_context,
)
from labor_law_rag.generation.excerpts import expand_source_selection, render_quote_answer
from labor_law_rag.generation.qa import QAPipeline, _parse_generator_output
from labor_law_rag.generation.verifier import VerificationError, validate_claims
from labor_law_rag.temporal.eligibility import query_plan_sha256


@pytest.fixture(params=["B0", "C1", "P1"])
def context(request):
    system = request.param
    issues = (
        []
        if system == "B0"
        else [
            {
                "issue_id": "I1",
                "text": "Điều kiện nào?",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE", "EXCEPTION"],
                "time_basis": "EXPLICIT_QUERY_DATE",
                "case_fact_ids": ["F1"],
            }
        ]
    )
    return {
        "schema_version": 1,
        "system": system,
        "question": "Theo Điều 1, điều kiện nào?",
        "case_facts": [{"fact_id": "F1", "text": "Người hỏi mới nêu điều kiện A."}],
        "issues": issues,
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": "Nếu A và B thì C. Ngoại lệ là D.",
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Nguồn fixture",
                    "locator": "Điều 1",
                    "version_id": "v1",
                    "url": "https://vbpl.example.test/1",
                },
                **({} if system == "B0" else {"issue_ids": ["I1"], "roles": ["DIRECT_RULE"]}),
            }
        ],
    }


def _accepted(schema, raw):
    import llguidance as llg
    from llguidance._tokenizer import TokenizerWrapper

    class Bytes:
        eos_token_id = 256
        bos_token_id = None
        special_token_ids = (256,)
        tokens = [bytes([i]) for i in range(256)] + [b"<eos>"]

        def __call__(self, value):
            return list(value.encode() if isinstance(value, str) else value)

    matcher = llg.LLMatcher(
        llg.LLTokenizer(TokenizerWrapper(Bytes())),
        llg.LLMatcher.grammar_from_json_schema(schema, defaults={"whitespace_flexible": True}),
    )
    return matcher.consume_tokens(list(raw.encode())) and matcher.is_accepting()


def _b0_window_context(windows):
    evidence = []
    for row in windows:
        evidence.append(
            {
                "evidence_id": row["evidence_id"],
                "text": (
                    "[DOCUMENT] 01/TEST — Bộ luật fixture\n"
                    "[STRUCTURE] ARTICLE: Điều 36\n[TEXT] " + row["text"]
                ),
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Quy định lao động tại doanh nghiệp nước ngoài",
                    "locator": "Điều 36",
                    "version_id": row.get("version_id", "v1"),
                    "url": "https://vbpl.example.test/1",
                },
                "source_window": {
                    "word_start": row["word_start"],
                    "word_end": row["word_end"],
                    "total_words": row["total_words"],
                },
            }
        )
    return {
        "schema_version": 1,
        "system": "B0",
        "question": "Điều kiện tại doanh nghiệp nước ngoài là gì?",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": evidence,
    }


def _b0_claims(context):
    selection = {
        "coverage": "PARTIAL",
        "sources": {row["evidence_id"]: True for row in context["evidence"]},
    }
    return expand_source_selection(selection, context)["claims"]


def _quoted_bodies(rendered):
    return [piece.split("“", 1)[1].split("”", 1)[0] for piece in rendered.split("\n\n")]


def _c1_case_excerpt_pipeline(*, case_application=True, requires_case_application=False):
    text = "Điều kiện áp dụng gồm A và B."
    question = (
        "Người hỏi mới nêu A, có đủ điều kiện không?"
        if case_application
        else "Tôi có được hưởng trợ cấp thôi việc không?"
        if requires_case_application
        else "Điều kiện theo Điều 1 là gì?"
    )
    citation = {
        "document_number": "01/TEST",
        "title": "Nguồn fixture",
        "locator": "Điều 1",
        "version_id": "v1",
        "url": "https://vbpl.example.test/1",
    }
    issue = {
        "issue_id": "I1",
        "text": "Người hỏi có đủ điều kiện không?",
        "evidence_role": "DIRECT_RULE",
        "required_evidence_roles": ["DIRECT_RULE"],
        "time_basis": "EXPLICIT_QUERY_DATE",
        "case_fact_ids": ["F1"] if case_application else [],
    }
    context = {
        "schema_version": 1,
        "system": "C1",
        "question": question,
        "legal_as_of": None,
        "case_facts": (
            [{"fact_id": "F1", "text": "USER_CONTEXT: Người hỏi mới nêu A."}]
            if case_application
            else []
        ),
        "issues": [issue],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": text,
                "citation": citation,
                "issue_ids": ["I1"],
                "roles": ["DIRECT_RULE"],
            }
        ],
    }
    plan = {
        "question": question,
        "legal_as_of": None,
        "issues": [issue],
        "requires_case_application": requires_case_application,
        "case_facts": (
            [
                {
                    "case_fact_id": "F1",
                    "type": "USER_CONTEXT",
                    "value": "Người hỏi mới nêu A.",
                }
            ]
            if case_application
            else []
        ),
    }
    packet = {
        "system": "C1",
        "status": "READY",
        "generator_context": context,
        "query_plan": plan,
        "evidence_nodes": [
            {
                "generator_evidence_id": "E1",
                "unit_id": "u1",
                "source_entity_id": "v1",
                "text_raw": text,
                "retrieval_text": text,
                "content_hash": hashlib.sha256(text.encode()).hexdigest(),
                "provenance": {
                    "official_source_url": citation["url"],
                    "artifact_id": "fixture-source",
                    "artifact_sha256": "a" * 64,
                    "artifact_locator": "$.text",
                },
                "citation": citation,
                "issue_id": "I1",
                "roles": ["DIRECT_RULE"],
            }
        ],
        "eligibility_receipt": {
            "query_plan_sha256": query_plan_sha256(plan),
            "logical_units_sha256": "a" * 64,
            "decisions": [{"issue_id": "I1", "source_entity_id": "v1", "status": "TRUE"}],
        },
    }
    retrieval = {
        "system": "C1",
        "status": "RETRIEVAL_COMPLETE",
        "query_plan": plan,
        "generator_context": context,
        "evidence_packet": packet,
    }
    retriever = SimpleNamespace(retrieve=lambda *_args, **_kwargs: retrieval)
    generator = SimpleNamespace(
        generate=lambda *_args, **_kwargs: '{"sources":{"E1":true},"coverage":"SUFFICIENT"}',
        count_evidence_tokens=lambda _context: 8,
        model_info={"output_format": "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1"},
    )
    semantic_verifier = SimpleNamespace(
        score=lambda *_args, **_kwargs: pytest.fail("QUOTE không được gọi NLI"),
        model_info={},
    )
    return QAPipeline(
        retriever,
        system="C1",
        generator=generator,
        semantic_verifier=semantic_verifier,
    )


def test_native_schema_only_selects_real_unique_sources(context):
    schema = generator_output_schema(context)
    assert _accepted(schema, '{"sources":{"E1":true},"coverage":"PARTIAL"}')
    assert _accepted(schema, '{"sources":{},"coverage":"INSUFFICIENT"}')
    for raw in [
        '{"sources":{},"coverage":"SUFFICIENT"}',
        '{"sources":{"E1":true},"coverage":"INSUFFICIENT"}',
        '{"sources":{"E1":true,"E1":true},"coverage":"PARTIAL"}',
        '{"sources":{"E99":true},"coverage":"PARTIAL"}',
        '{"sources":{"E1":1},"coverage":"PARTIAL"}',
        '{"sources":{"E1":false},"coverage":"PARTIAL"}',
        '{"sources":{"E1":true},"coverage":"PARTIAL","text":"Chỉ cần A"}',
    ]:
        assert not _accepted(schema, raw)


def test_source_selection_keeps_conditions_without_inventing_application(context):
    before = copy.deepcopy(context)
    output = _parse_generator_output(
        '{"coverage":"PARTIAL","sources":{"E1":true}}', context=context
    )
    claims = validate_claims(output["claims"], context, coverage=output["coverage"])
    assert len(claims) == 1 and claims[0]["claim_type"] == "QUOTE"
    assert claims[0]["text"] == source_quote_text(context["evidence"][0], context["system"])
    assert claims[0]["case_fact_ids"] == [] and claims[0]["depends_on"] == []
    assert context == before
    empty = _parse_generator_output('{"coverage":"INSUFFICIENT","sources":{}}', context=context)
    assert empty == {
        "coverage": "INSUFFICIENT",
        "claims": [],
        "abstain_reason_code": "INSUFFICIENT_EVIDENCE",
    }


def test_issue_roles_cannot_cross_fulfil_another_issue(context):
    if context["system"] == "B0":
        pytest.skip("issue-role binding chỉ áp dụng cho C1/P1")
    context["case_facts"] = []
    context["issues"] = [
        {
            **context["issues"][0],
            "issue_id": "I1",
            "text": "Ngoại lệ có áp dụng không?",
            "evidence_role": "EXCEPTION",
            "required_evidence_roles": ["EXCEPTION"],
            "case_fact_ids": [],
        },
        {
            **context["issues"][0],
            "issue_id": "I2",
            "text": "Quy tắc nào áp dụng?",
            "evidence_role": "DIRECT_RULE",
            "required_evidence_roles": ["DIRECT_RULE"],
            "case_fact_ids": [],
        },
    ]
    context["evidence"][0].update(
        issue_ids=["I1", "I2"],
        roles=["DIRECT_RULE", "EXCEPTION"],
    )
    claims = _parse_generator_output(
        '{"coverage":"SUFFICIENT","sources":{"E1":true}}',
        context=context,
    )["claims"]
    evidence_nodes = [
        {"generator_evidence_id": "E1", "issue_id": "I1", "roles": ["DIRECT_RULE"]},
        {"generator_evidence_id": "E1", "issue_id": "I2", "roles": ["EXCEPTION"]},
    ]

    with pytest.raises(VerificationError, match="cần evidence_nodes"):
        validate_claims(claims, context, coverage="SUFFICIENT")
    with pytest.raises(VerificationError, match="evidence roles"):
        validate_claims(
            claims,
            context,
            coverage="SUFFICIENT",
            evidence_nodes=evidence_nodes,
        )


def test_partial_quote_still_needs_a_role_bound_to_its_issue(context):
    if context["system"] == "B0":
        pytest.skip("issue-role binding chỉ áp dụng cho C1/P1")
    context["issues"].append(
        {
            **context["issues"][0],
            "issue_id": "I2",
            "text": "Quy tắc khác áp dụng?",
            "case_fact_ids": [],
        }
    )
    context["evidence"][0].update(issue_ids=["I1", "I2"], roles=["DIRECT_RULE"])
    claims = _parse_generator_output(
        '{"coverage":"PARTIAL","sources":{"E1":true}}',
        context=context,
    )["claims"]
    claims[0]["issue_ids"] = ["I1"]
    evidence_nodes = [
        {
            "generator_evidence_id": "E1",
            "issue_id": "I1",
            "roles": [],
        },
        {
            "generator_evidence_id": "E1",
            "issue_id": "I2",
            "roles": ["DIRECT_RULE"],
        },
    ]

    with pytest.raises(VerificationError, match="role được cấp.*issue I1"):
        validate_claims(claims, context, coverage="PARTIAL", evidence_nodes=evidence_nodes)


def test_sufficient_source_excerpts_do_not_answer_or_certify_case_application():
    result = _c1_case_excerpt_pipeline().run(
        "Người hỏi mới nêu A, có đủ điều kiện không?",
    )

    response = result["response"]
    assert response["answer_kind"] == "SOURCE_EXCERPTS"
    assert response["status"] == "PARTIAL"
    assert response["coverage"] == "PARTIAL"
    assert response["reason_code"] == "PARTIAL_EVIDENCE"
    assert "Điều kiện áp dụng gồm A và B." in response["answer"]
    assert response["citations"]
    assert "evidence_certification" not in response
    assert "evidence_certification" not in result["trace"]
    assert result["trace"]["generation_attempts"][0]["coverage"] == "SUFFICIENT"
    assert result["trace"]["verification"]["nli_pair_count"] == 0


def test_case_application_intent_without_facts_stays_partial_and_uncertified():
    result = _c1_case_excerpt_pipeline(
        case_application=False,
        requires_case_application=True,
    ).run("Tôi có được hưởng trợ cấp thôi việc không?")

    response = result["response"]
    assert response["answer_kind"] == "SOURCE_EXCERPTS"
    assert response["status"] == "PARTIAL"
    assert response["coverage"] == "PARTIAL"
    assert response["reason_code"] == "PARTIAL_EVIDENCE"
    assert response["answer"] and response["citations"]
    assert "evidence_certification" not in response
    assert "evidence_certification" not in result["trace"]
    assert result["trace"]["generation_attempts"][0]["coverage"] == "SUFFICIENT"


def test_quote_certification_limits_verified_scope_and_leaves_sufficiency_uncertified():
    result = _c1_case_excerpt_pipeline(case_application=False).run(
        "Điều kiện theo Điều 1 là gì?",
    )

    response = result["response"]
    certification = response["evidence_certification"]
    assert response["answer_kind"] == "SOURCE_EXCERPTS"
    assert certification["scope"] == "QUERY_EVIDENCE"
    assert certification["status"] == "VERIFIED"
    assert certification["checked_dimensions"] == [
        "source_citation_binding",
        "query_eligibility",
        "issue_role_binding",
        "claim_support",
    ]
    assert certification["answer_sufficiency"] == "NOT_CERTIFIED"
    assert result["trace"]["evidence_certification"] == certification


@pytest.mark.parametrize(
    "raw",
    [
        '{"coverage":"PARTIAL","sources":{"E99":true}}',
        '{"coverage":"PARTIAL","sources":{"E1":false}}',
        '{"coverage":"PARTIAL","sources":{"E1":1}}',
        '{"coverage":"PARTIAL","sources":[]}',
        '{"coverage":"PARTIAL","sources":{"E1":true},"claims":[]}',
        '{"coverage":"INSUFFICIENT","sources":{"E1":true}}',
        '{"coverage":"SUFFICIENT","sources":{}}',
    ],
)
def test_native_selection_rejects_forged_or_mixed_payload(raw, context):
    with pytest.raises(VerificationError):
        _parse_generator_output(raw, context=context)


def test_native_selection_requires_context_to_resolve_source_content():
    with pytest.raises(VerificationError):
        _parse_generator_output('{"coverage":"PARTIAL","sources":{"E1":true}}')


def test_declared_source_format_cannot_bypass_decoder_through_legacy_claims(context):
    legacy = json.dumps({"coverage": "PARTIAL", "claims": [{"text": "Kết luận do model viết."}]})
    assert _parse_generator_output(legacy)["claims"]
    output_format = "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1"
    with pytest.raises(VerificationError):
        _parse_generator_output(legacy, context=context, expected_format=output_format)
    native = '{"sources":{"E1":true},"coverage":"PARTIAL"}'
    result = _parse_generator_output(native, context=context, expected_format=output_format)
    assert result["claims"][0]["claim_type"] == "QUOTE"


@pytest.mark.parametrize("entity_type", ["LEGISLATIVE_ACTION", "RELATION"])
def test_structured_systems_share_support_citation_contract(context, entity_type):
    context["evidence"][0]["citation"].update(
        version_id=None,
        entity_type=entity_type,
        entity_id="support-1",
    )
    if context["system"] == "B0":
        with pytest.raises(GeneratorContextError):
            validate_generator_context(context)
    else:
        assert validate_generator_context(context) == context


def test_source_quote_keeps_history_segments_visible_without_filling_gaps(context):
    if context["system"] == "B0":
        answer = render_quote_answer(_b0_claims(context), context)
        assert "Thời gian nguồn" not in answer
        return
    context["issues"][0]["legal_interval"] = {"start": "2020-01-01", "end": "2020-12-31"}
    context["evidence"][0]["applicable_segments"] = [
        {"issue_id": "I1", "start_inclusive": "2020-01-01", "end_exclusive": "2020-07-01"},
        {"issue_id": "I1", "start_inclusive": "2020-08-01", "end_exclusive": "2021-01-01"},
    ]
    answer = render_quote_answer(_b0_claims(context), context)
    assert "Thời gian nguồn: từ 2020-01-01 đến trước 2020-07-01" in answer
    assert "từ 2020-08-01 đến trước 2021-01-01" in answer
    assert "từ 2020-01-01 đến trước 2021-01-01" not in answer
    assert context["evidence"][0]["text"] in answer


def test_quote_presentation_preserves_source_identity_and_cut_extent(context):
    evidence = context["evidence"][0]
    evidence["source_window"] = {"word_start": 8, "word_end": 17, "total_words": 100}
    output = _parse_generator_output(
        '{"coverage":"PARTIAL","sources":{"E1":true}}', context=context
    )
    rendered = render_quote_answer(output["claims"], context)
    assert "Nguồn fixture" in rendered and "Điều 1" in rendered and "01/TEST" in rendered
    assert evidence["text"] in rendered
    assert "…" in rendered
    assert "đã đủ điều kiện" not in rendered
    json.loads(json.dumps(output, ensure_ascii=False))


def test_b0_overlapping_windows_merge_in_source_order_without_duplicate_words():
    context = _b0_window_context(
        [
            {
                "evidence_id": "E1",
                "word_start": 3,
                "word_end": 8,
                "total_words": 10,
                "text": "A và B thì C.",
            },
            {
                "evidence_id": "E2",
                "word_start": 1,
                "word_end": 5,
                "total_words": 10,
                "text": "điều kiện A và",
            },
        ]
    )
    claims = _b0_claims(context)
    claims_before = copy.deepcopy(claims)
    context_before = copy.deepcopy(context)

    rendered = render_quote_answer(claims, context)

    assert _quoted_bodies(rendered) == ["… điều kiện A và B thì C. …"]
    assert "Quy định lao động tại doanh nghiệp nước ngoài" in rendered
    assert claims == claims_before
    assert context == context_before


def test_b0_selecting_one_window_keeps_other_context_windows_of_same_article():
    context = _b0_window_context(
        [
            {
                "evidence_id": "E1",
                "word_start": 0,
                "word_end": 3,
                "total_words": 5,
                "text": "điều kiện A",
            },
            {
                "evidence_id": "E2",
                "word_start": 2,
                "word_end": 5,
                "total_words": 5,
                "text": "A trừ B",
            },
            {
                "evidence_id": "E3",
                "word_start": 0,
                "word_end": 2,
                "total_words": 2,
                "text": "nguồn khác",
                "version_id": "other",
            },
        ]
    )
    before = copy.deepcopy(context)
    output = expand_source_selection({"sources": {"E1": True}, "coverage": "PARTIAL"}, context)
    assert [claim["evidence_ids"] for claim in output["claims"]] == [["E1"], ["E2"]]
    assert output["coverage"] == "PARTIAL"
    assert _quoted_bodies(render_quote_answer(output["claims"], context)) == ["điều kiện A trừ B"]
    assert context == before


def test_source_closure_does_not_add_another_version_or_an_unselected_article(context):
    extra = copy.deepcopy(context["evidence"][0])
    extra["evidence_id"] = "E2"
    if context["system"] == "B0":
        extra["citation"]["version_id"] = "v2"
    context["evidence"].append(extra)
    output = expand_source_selection({"sources": {"E1": True}, "coverage": "PARTIAL"}, context)
    assert [claim["evidence_ids"] for claim in output["claims"]] == [["E1"]]
    empty = expand_source_selection({"sources": {}, "coverage": "INSUFFICIENT"}, context)
    assert empty["claims"] == []


def test_quote_header_keeps_document_title_when_document_number_is_unknown():
    context = _b0_window_context(
        [
            {
                "evidence_id": "E1",
                "word_start": 0,
                "word_end": 2,
                "total_words": 2,
                "text": "đủ điều kiện",
            },
        ]
    )
    context["evidence"][0]["citation"]["document_number"] = None

    rendered = render_quote_answer(_b0_claims(context), context)

    assert "Quy định lao động tại doanh nghiệp nước ngoài" in rendered
    assert "Điều 36" in rendered
    assert "None" not in rendered


def test_b0_merged_windows_keep_ellipsis_for_internal_gaps():
    context = _b0_window_context(
        [
            {"evidence_id": "E1", "word_start": 0, "word_end": 2, "total_words": 6, "text": "a b"},
            {"evidence_id": "E2", "word_start": 4, "word_end": 6, "total_words": 6, "text": "e f"},
        ]
    )

    rendered = render_quote_answer(_b0_claims(context), context)

    assert _quoted_bodies(rendered) == ["a b … e f"]


def test_b0_windows_from_different_versions_are_not_merged():
    context = _b0_window_context(
        [
            {
                "evidence_id": "E1",
                "word_start": 0,
                "word_end": 3,
                "total_words": 5,
                "text": "a b c",
                "version_id": "v1",
            },
            {
                "evidence_id": "E2",
                "word_start": 2,
                "word_end": 5,
                "total_words": 5,
                "text": "c d e",
                "version_id": "v2",
            },
        ]
    )

    rendered = render_quote_answer(_b0_claims(context), context)

    assert _quoted_bodies(rendered) == ["a b c…", "…c d e"]


def test_b0_windows_with_different_source_extent_are_not_merged():
    context = _b0_window_context(
        [
            {
                "evidence_id": "E1",
                "word_start": 0,
                "word_end": 3,
                "total_words": 5,
                "text": "a b c",
            },
            {
                "evidence_id": "E2",
                "word_start": 2,
                "word_end": 5,
                "total_words": 6,
                "text": "c d e",
            },
        ]
    )

    rendered = render_quote_answer(_b0_claims(context), context)

    assert _quoted_bodies(rendered) == ["a b c…", "…c d e…"]


def test_b0_conflicting_overlap_preserves_original_quotes():
    context = _b0_window_context(
        [
            {
                "evidence_id": "E1",
                "word_start": 0,
                "word_end": 3,
                "total_words": 5,
                "text": "a b c",
            },
            {
                "evidence_id": "E2",
                "word_start": 2,
                "word_end": 5,
                "total_words": 5,
                "text": "x d e",
            },
        ]
    )

    rendered = render_quote_answer(_b0_claims(context), context)

    assert _quoted_bodies(rendered) == ["a b c…", "…x d e"]


@pytest.mark.parametrize("first_text", ["a  b c", "a b"])
def test_b0_non_normalized_or_wrong_length_windows_are_not_merged(first_text):
    context = _b0_window_context(
        [
            {
                "evidence_id": "E1",
                "word_start": 0,
                "word_end": 3,
                "total_words": 5,
                "text": first_text,
            },
            {
                "evidence_id": "E2",
                "word_start": 2,
                "word_end": 5,
                "total_words": 5,
                "text": "c d e",
            },
        ]
    )

    rendered = render_quote_answer(_b0_claims(context), context)

    assert len(_quoted_bodies(rendered)) == 2
    assert _quoted_bodies(rendered)[0] == first_text + "…"


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
def test_single_window_and_non_b0_quotes_preserve_source_whitespace(system):
    context = {
        "schema_version": 1,
        "system": system,
        "question": "Nguồn nói gì?",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": (
                    "[DOCUMENT] 01/TEST — Bộ luật fixture\n"
                    "[STRUCTURE] ARTICLE: Điều 1\n[TEXT]   Điều kiện nguồn.  "
                    if system == "B0"
                    else "  Điều kiện nguồn.  "
                ),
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
    if system == "B0":
        context["evidence"][0]["source_window"] = {
            "word_start": 0,
            "word_end": 3,
            "total_words": 5,
        }
    claims = expand_source_selection({"coverage": "PARTIAL", "sources": {"E1": True}}, context)[
        "claims"
    ]

    rendered = render_quote_answer(claims, context)

    suffix = "…" if system == "B0" else ""
    assert _quoted_bodies(rendered) == [f"  Điều kiện nguồn.  {suffix}"]
