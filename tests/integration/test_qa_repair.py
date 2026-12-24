"""Kiểm tra repair có giới hạn mà không nạp model trong môi trường local."""

import copy
import hashlib
import json
import logging
from types import SimpleNamespace
from typing import Any

import pytest

from labor_law_rag.generation.citations import build_b0_context
from labor_law_rag.generation.qa import (
    _DEBUG_REQUEST,
    GenerationError,
    OutputTruncatedError,
    QAPipeline,
    _empty_response,
    _parse_claims,
)
from labor_law_rag.generation.verifier import NLIVerdict, VerificationError
from labor_law_rag.temporal.eligibility import query_plan_sha256


@pytest.mark.parametrize(
    "reason",
    [
        "TOKENIZER_UNAVAILABLE",
        "INVALID_EVIDENCE_PACKET",
        "GENERATOR_UNAVAILABLE",
        "SEMANTIC_VERIFICATION_UNAVAILABLE",
        "PROMPT_BUDGET_EXCEEDED",
        "EVIDENCE_CONTEXT_BUDGET_EXCEEDED",
        "INVALID_GENERATOR_JSON",
        "INVALID_GENERATOR_CLAIMS",
        "GENERATOR_OUTPUT_TRUNCATED",
    ],
)
def test_execution_failure_has_no_legal_insufficiency_status(reason):
    response = _empty_response("INSUFFICIENT_EVIDENCE", None, reason)
    assert response["status"] == "RUN_FAILURE"
    assert response["reason_code"] == reason
    assert response["answer"] == "" and response["evidence"] == []


@pytest.mark.parametrize(
    "reason",
    [
        "UNKNOWN_EFFECTIVITY_BOUND",
        "UNSUPPORTED_CLAIM",
        "LOOKUP_BUDGET_EXHAUSTED",
        "CONTEXT_SELECTION_INCOMPLETE",
        "INSUFFICIENT_EVIDENCE",
    ],
)
def test_source_or_selection_limits_keep_legal_insufficiency_status(reason):
    response = _empty_response("INSUFFICIENT_EVIDENCE", None, reason)
    assert response["status"] == "INSUFFICIENT_EVIDENCE"
    assert response["reason_code"] == reason


@pytest.mark.parametrize(
    "failure",
    [
        None,
        "duplicate",
        "redundant_closer",
        "redundant_closer_unsupported",
        "schema",
        "semantic",
        "dependency",
        "persistent",
        "partial",
        "source_selection",
        "source_selection_facts",
        "native_format_bypass",
        "json",
        "truncated",
        "claims",
        "json_repair",
        "truncated_repair",
        "abstain",
        "abstain_repair",
        "semantic_abstain",
        "empty_claims",
        "mixed_abstain",
        "invalid_abstain",
        "application_without_facts",
        "identity_dependency",
        "invalid_receipt",
        "generation_error",
    ],
)
@pytest.mark.parametrize("system", ["B0", "C1"])
def test_repair_uses_the_same_evidence_once_and_preserves_abstention(failure, caplog, system):
    if failure == "invalid_receipt" and system == "B0":
        pytest.skip("eligibility receipt chỉ áp dụng cho C1")
    text = "Nội dung fixture đã xác minh."
    unit = {
        "unit_id": "u1",
        "source_entity_id": "v1",
        "version_id": "v1",
        "text_raw": text,
        "retrieval_text": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "provenance": {
            "official_source_url": "https://vbpl.example.test/document/1",
            "artifact_id": "fixture-source",
            "artifact_sha256": "a" * 64,
            "artifact_locator": "$.text",
        },
    }
    retrieval = {
        "system": "B0",
        "status": "RETRIEVAL_COMPLETE",
        "query_plan": {
            "question": "Câu hỏi fixture",
            "case_facts": [
                {"case_fact_id": "F1", "type": "USER_CONTEXT", "value": "Tình tiết fixture."}
            ]
            if failure in {"dependency", "source_selection_facts"}
            else [],
        },
        "context": {
            "status": "READY",
            "selected_windows": [{"evidence_id": "E1", "unit_id": "u1"}],
            "generator_context": {
                "evidence": [{"evidence_id": "E1", "text": text}],
                "text": "[E1]\n" + text,
            },
        },
    }
    retriever = SimpleNamespace(
        retrieve=lambda *_args, **_kwargs: retrieval,
        units_by_id={"u1": unit},
        metadata_rows=[
            {
                "unit_id": "u1",
                "source_entity_id": "v1",
                "document": {"number": "01/TEST", "title": "Văn bản fixture"},
                "structure": {"path": ["ARTICLE:1"]},
            }
        ],
    )
    generation_calls = []
    nli_calls = []
    packet: dict[str, Any] | None = None
    if system == "C1":
        context, packet = build_b0_context(retrieval, retriever)
        issue = {
            "issue_id": "I1",
            "text": "Câu hỏi fixture",
            "evidence_role": "DIRECT_RULE",
            "required_evidence_roles": ["DIRECT_RULE"],
            "time_basis": "EXPLICIT_QUERY_DATE",
            "legal_as_of": "2026-09-04",
            "case_fact_ids": ["F1"] if failure in {"dependency", "source_selection_facts"} else [],
        }
        context.update(system="C1", legal_as_of="2026-09-04", issues=[issue])
        context["evidence"][0].update(roles=["DIRECT_RULE"], issue_ids=["I1"])
        plan = {**retrieval["query_plan"], "legal_as_of": "2026-09-04", "issues": [issue]}
        packet.update(system="C1", query_plan=plan, generator_context=context)
        packet["evidence_nodes"][0].update(issue_id="I1", roles=["DIRECT_RULE"])
        packet["eligibility_receipt"] = {
            "query_plan_sha256": query_plan_sha256(plan),
            "logical_units_sha256": "a" * 64,
            "decisions": [{"issue_id": "I1", "source_entity_id": "v1", "status": "TRUE"}],
        }
        if failure == "invalid_receipt":
            packet["eligibility_receipt"]["decisions"][0]["status"] = "UNKNOWN"
        retrieval.update(
            system="C1", query_plan=plan, generator_context=context, evidence_packet=packet
        )

    def generate(context, *, repair_feedback=None):
        generation_calls.append((copy.deepcopy(context), copy.deepcopy(repair_feedback)))
        if failure == "generation_error":
            raise GenerationError("sensitive-failure-fixture") from RuntimeError(
                "sensitive-cause-fixture"
            )
        if failure in {"source_selection", "source_selection_facts"}:
            return json.dumps({"coverage": "PARTIAL", "sources": {"E1": True}})
        if failure == "duplicate":
            return json.dumps(
                {
                    "claims": [
                        {
                            "claim_id": key,
                            "claim_type": "RULE",
                            "text": text,
                            "evidence_ids": ["E1"],
                            "case_fact_ids": [],
                            "issue_ids": ["I1"] if system == "C1" else [],
                            "depends_on": [],
                        }
                        for key in ("claim-1", "claim-2")
                    ]
                }
            )
        if failure == "abstain" or (
            failure in {"abstain_repair", "semantic_abstain"} and len(generation_calls) == 2
        ):
            return json.dumps({"claims": [], "abstain_reason_code": "INSUFFICIENT_EVIDENCE"})
        if failure == "empty_claims":
            return json.dumps({"claims": []})
        if failure == "invalid_abstain":
            return json.dumps({"claims": [], "abstain_reason_code": "UNKNOWN"})
        if failure == "abstain_repair":
            return '{"claims":['
        if failure == "json" or (failure == "json_repair" and len(generation_calls) == 1):
            return '{"claims":['
        if failure == "truncated" or (failure == "truncated_repair" and len(generation_calls) == 1):
            raise OutputTruncatedError('{"claims":[')
        claim = {
            "claim_id": "claim-1",
            "claim_type": "APPLICATION" if failure == "application_without_facts" else "RULE",
            "text": "Nội dung fixture sau sửa."
            if failure in {"semantic", "dependency"} and len(generation_calls) == 2
            else "Mệnh đề diễn đạt lại để kiểm tra NLI."
            if failure
            in {
                "semantic",
                "semantic_abstain",
                "dependency",
                "persistent",
                "redundant_closer_unsupported",
            }
            else text,
            "evidence_ids": ["E1"],
            "case_fact_ids": [],
            "issue_ids": ["invented-issue"]
            if failure == "claims" or (failure == "schema" and len(generation_calls) == 1)
            else ["I1"]
            if system == "C1"
            else [],
            "depends_on": [],
        }
        output: dict[str, Any] = {"claims": [claim]}
        if failure in {"partial", "persistent", "invalid_receipt"}:
            output["coverage"] = "PARTIAL"
        if failure == "identity_dependency":
            output["claims"] = [
                {
                    **claim,
                    "claim_id": "claim-1",
                    "claim_type": "RULE",
                    "text": text,
                    "depends_on": ["claim-2"],
                },
                {
                    **claim,
                    "claim_id": "claim-2",
                    "claim_type": "RULE",
                    "text": "Mệnh đề khác với nguyên văn nguồn.",
                    "depends_on": [],
                },
            ]
        if failure == "dependency":
            output["claims"].append(
                {
                    **claim,
                    "claim_id": "claim-2",
                    "claim_type": "APPLICATION",
                    "text": "Câu áp dụng fixture.",
                    "case_fact_ids": ["F1"],
                    "depends_on": ["claim-1"],
                }
            )
        if failure == "mixed_abstain":
            output["abstain_reason_code"] = "INSUFFICIENT_EVIDENCE"
        return json.dumps(output) + (
            "}" if failure in {"redundant_closer", "redundant_closer_unsupported"} else ""
        )

    def score(*_args, **_kwargs):
        nli_calls.append(True)
        failed = failure in {
            "persistent",
            "redundant_closer_unsupported",
            "identity_dependency",
        } or (failure in {"semantic", "semantic_abstain", "dependency"} and len(nli_calls) == 1)
        scores = {"entailment": 0.01 if failed else 0.99, "neutral": 0.99 if failed else 0.01}
        scores["contradiction"] = 0.0
        return NLIVerdict(
            label="neutral" if failed else "entailment",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    pipeline = QAPipeline(
        retriever,
        system=system,
        generator=SimpleNamespace(
            generate=generate,
            count_evidence_tokens=lambda _ctx: 10,
            model_info={"output_format": "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1"}
            if failure in {"source_selection", "source_selection_facts", "native_format_bypass"}
            else None,
        ),
        semantic_verifier=SimpleNamespace(score=score, model_info={}),
    )
    with caplog.at_level(logging.WARNING, logger="labor_law_rag.qa_debug"):
        baseline = pipeline.run("Câu hỏi fixture")
    generation_calls.clear()
    nli_calls.clear()
    stream_events = []

    def stream_generate(context, *, repair_feedback=None, on_text=None):
        output = generate(context, repair_feedback=repair_feedback)
        if on_text:
            for char in output:
                on_text(char)
        return output

    pipeline.generator.generate = stream_generate
    with caplog.at_level(logging.WARNING, logger="labor_law_rag.qa_debug"):
        streamed = pipeline.run("Câu hỏi fixture", on_event=stream_events.append)
    assert streamed == baseline
    assert stream_events[0].get("stage") == "RETRIEVAL"
    assert all(
        isinstance(event.get("stage"), str) or isinstance(event.get("draft"), str)
        for event in stream_events
    )
    stages = [
        event["stage"] for event in stream_events if "stage" in event and "substage" not in event
    ]
    assert stages[:2] == ["RETRIEVAL", "CONTEXT"]
    attempt_stages = [stage for stage in stages if stage in {"GENERATION", "REPAIR"}]
    assert attempt_stages == ["GENERATION", "REPAIR"][: len(generation_calls)]
    if failure is None:
        assert stream_events[-1].get("stage") == "VERIFICATION"
        assert [event["draft"] for event in stream_events if "draft" in event][-1] == text
    generation_calls.clear()
    nli_calls.clear()
    with caplog.at_level(logging.DEBUG, logger="labor_law_rag.qa_debug"):
        result = pipeline.run("Câu hỏi fixture")
    assert result == baseline
    events = [
        json.loads(row.message) for row in caplog.records if row.name == "labor_law_rag.qa_debug"
    ]
    assert events[0]["stage"] == "REQUEST"
    assert events[-1]["stage"] == "RESPONSE"
    assert events[-1]["response"] == result["response"]
    assert len({row["request_id"] for row in events}) == 1
    if failure == "invalid_receipt":
        assert events[-1]["stage"] == "RESPONSE"
        assert generation_calls == []
        assert result["trace"]["verification"] is None
        assert result["response"]["status"] == "RUN_FAILURE"
        assert result["response"]["reason_code"] == "INVALID_EVIDENCE_PACKET"
        assert "evidence_certification" not in result["response"]
        return
    context_event = next(row for row in events if row["stage"] == "GENERATOR_CONTEXT")
    assert context_event["context"] == generation_calls[0][0]
    if system == "B0":
        assert (
            next(row for row in events if row["stage"] == "ELIGIBILITY")["status"]
            == "NOT_EVALUATED_BY_B0"
        )
        assert (
            next(row for row in events if row["stage"] == "GRAPH_EXPANSION")["status"]
            == "NOT_USED_BY_B0"
        )
    outputs = [row for row in events if row["stage"] == "MODEL_OUTPUT"]
    if failure == "generation_error":
        error = next(row for row in events if row["stage"] == "GENERATION_ERROR")
        assert error["error_type"] == "GenerationError"
        assert error["cause_type"] == "RuntimeError"
        assert "sensitive-" not in caplog.text
        assert result["response"]["status"] == "RUN_FAILURE"
        assert result["response"]["reason_code"] == "GENERATOR_UNAVAILABLE"
        assert len(generation_calls) == 1 and nli_calls == [] and outputs == []
        return
    assert len(outputs) == len(generation_calls)
    if system == "B0":
        assert len(generation_calls) == 1
        assert nli_calls == []
        assert result["trace"]["verification"] is None
        invalid = {
            "native_format_bypass",
            "schema",
            "claims",
            "json",
            "json_repair",
            "truncated",
            "truncated_repair",
            "abstain",
            "abstain_repair",
            "empty_claims",
            "mixed_abstain",
            "invalid_abstain",
        }
        assert result["response"]["status"] == (
            "INSUFFICIENT_EVIDENCE"
            if failure == "abstain"
            else "RUN_FAILURE"
            if failure in invalid
            else "PARTIAL"
            if failure in {"partial", "persistent", "source_selection", "source_selection_facts"}
            else "ANSWERED"
        )
        assert generation_calls[0][1] is None
        if failure in {"partial", "persistent", "source_selection", "source_selection_facts"}:
            assert result["response"]["coverage"] == "PARTIAL"
            assert result["response"]["reason_code"] == "PARTIAL_EVIDENCE"
            assert result["response"]["answer"] and result["response"]["citations"]
        return

    assert len(generation_calls) == (
        1
        if failure
        in {
            None,
            "abstain",
            "duplicate",
            "redundant_closer",
            "partial",
            "source_selection",
            "source_selection_facts",
        }
        else 2
    )
    if failure not in {
        None,
        "abstain",
        "duplicate",
        "redundant_closer",
        "partial",
        "source_selection",
        "source_selection_facts",
    }:
        assert generation_calls[0][0] == generation_calls[1][0]
        assert generation_calls[0][1] is None
        assert generation_calls[1][1] is not None
    response = result["response"]
    if failure in {"partial", "persistent", "source_selection", "source_selection_facts"}:
        assert [row.get("coverage") for row in result["trace"]["generation_attempts"]] == (
            ["PARTIAL"] * len(generation_calls)
        )
    if failure is None:
        verification = result["trace"]["verification"]
        assert verification["nli_pair_count"] == 0
        assert verification["proof_method_counts"] == {"SOURCE_TEXT_IDENTITY": 1, "NLI": 0}
        assert packet is not None
        assert packet["eligibility_receipt"]["decisions"] == [
            {"issue_id": "I1", "source_entity_id": "v1", "status": "TRUE"}
        ]
        certification = response["evidence_certification"]
        assert result["trace"]["evidence_certification"] == certification
        assert certification["scope"] == "QUERY_EVIDENCE"
        assert certification["status"] == "VERIFIED"
        assert (
            certification["query_plan_sha256"] == packet["eligibility_receipt"]["query_plan_sha256"]
        )
        assert (
            certification["logical_units_sha256"]
            == packet["eligibility_receipt"]["logical_units_sha256"]
        )
        assert certification["evidence_ids"] == ["E1"]
        assert certification["verification_policy"] == verification["policy"]
        assert certification["nli_pair_count"] == 0
        assert certification["proof_method_counts"] == {
            "SOURCE_TEXT_IDENTITY": 1,
            "NLI": 0,
        }
    if failure == "duplicate":
        assert response["answer"] == text
        assert len(response["citations"]) == 1
        assert nli_calls == []
    reasons = {
        "native_format_bypass": "INVALID_GENERATOR_CLAIMS",
        "persistent": "UNSUPPORTED_CLAIM",
        "redundant_closer_unsupported": "UNSUPPORTED_CLAIM",
        "identity_dependency": "UNSUPPORTED_CLAIM",
        "json": "INVALID_GENERATOR_JSON",
        "truncated": "GENERATOR_OUTPUT_TRUNCATED",
        "claims": "INVALID_GENERATOR_CLAIMS",
        "abstain": "INSUFFICIENT_EVIDENCE",
        "abstain_repair": "INSUFFICIENT_EVIDENCE",
        "semantic_abstain": "INSUFFICIENT_EVIDENCE",
        "empty_claims": "INVALID_GENERATOR_CLAIMS",
        "mixed_abstain": "INVALID_GENERATOR_CLAIMS",
        "invalid_abstain": "INVALID_GENERATOR_CLAIMS",
        "application_without_facts": "INVALID_GENERATOR_CLAIMS",
    }
    execution_failures = {
        "json",
        "truncated",
        "claims",
        "empty_claims",
        "mixed_abstain",
        "invalid_abstain",
        "application_without_facts",
        "native_format_bypass",
    }
    assert response["status"] == (
        "RUN_FAILURE"
        if failure in execution_failures
        else "INSUFFICIENT_EVIDENCE"
        if failure in reasons
        else "PARTIAL"
        if failure in {"partial", "source_selection", "source_selection_facts"}
        else "ANSWERED"
    )
    if failure in {"source_selection", "source_selection_facts"}:
        assert response["answer_kind"] == "SOURCE_EXCERPTS"
        assert text in response["answer"]
        assert "Trích Văn bản fixture — 01/TEST — Điều 1:" in response["answer"]
        assert response["citations"] and response["status"] == "PARTIAL"
        assert result["trace"]["generation_attempts"][0]["claims"][0]["claim_type"] == "QUOTE"
        assert result["trace"]["verification"]["nli_pair_count"] == 0
        assert nli_calls == []
    if failure == "partial":
        assert response["coverage"] == "PARTIAL"
        assert response["reason_code"] == "PARTIAL_EVIDENCE"
        assert response["answer"] == text and response["citations"]
        assert result["trace"]["verification"]["verdict"] == "PASS"
    if failure in reasons:
        assert response["reason_code"] == reasons[failure]
        assert response["answer"] == ""
        assert response["evidence"] == []
        assert response["citations"] == []
    if failure in {"abstain", "abstain_repair", "semantic_abstain"}:
        assert result["trace"]["generation_attempts"][-1]["abstain_reason_code"] == (
            "INSUFFICIENT_EVIDENCE"
        )
        assert len(nli_calls) == (1 if failure == "semantic_abstain" else 0)
        assert events[-2]["stage"] == "GENERATOR_ABSTENTION"
    if failure in {"persistent", "redundant_closer_unsupported"}:
        assert len(nli_calls) == 1
        assert result["trace"]["generation_attempts"][-1]["repair_unchanged"] is True
    if failure in {"json", "truncated", "claims"}:
        assert nli_calls == []
    if failure in {"json_repair", "truncated_repair"}:
        assert nli_calls == []
        assert generation_calls[1][1]["previous_output"] == '{"claims":['
    if failure == "semantic":
        feedback = generation_calls[1][1]
        assert feedback["failed_claims"][0]["evidence"][0]["max_entailment"] == 0.01
        assert feedback["verification_policy"]["entailment_min"] == 0.7
    if failure == "dependency":
        feedback = generation_calls[1][1]
        child = next(row for row in feedback["failed_claims"] if row["claim_id"] == "claim-2")
        assert child["evidence"][0]["max_entailment"] == 0.99
        assert child["unsupported_dependency_ids"] == ["claim-1"]
        assert len(nli_calls) == 4
    if failure == "identity_dependency":
        feedback = generation_calls[1][1]
        identity = next(row for row in feedback["failed_claims"] if row["claim_id"] == "claim-1")
        assert identity["unsupported_dependency_ids"] == ["claim-2"]
        assert identity["evidence"] == [{"evidence_id": "E1", "proof_kind": "SOURCE_TEXT_IDENTITY"}]
        assert len(nli_calls) == 1


@pytest.mark.parametrize(
    "output",
    [
        {},
        {"claims": []},
        {"claims": [], "abstain_reason_code": None},
        {"claims": [], "abstain_reason_code": ""},
        {"claims": [], "abstain_reason_code": "UNKNOWN"},
        {"claims": [{}], "abstain_reason_code": "INSUFFICIENT_EVIDENCE"},
        {"claims": [], "abstain_reason_code": "INSUFFICIENT_EVIDENCE", "extra": True},
        {"claims": None, "abstain_reason_code": "INSUFFICIENT_EVIDENCE"},
    ],
)
def test_parser_rejects_malformed_abstention(output):
    with pytest.raises(VerificationError):
        _parse_claims(json.dumps(output))


@pytest.mark.parametrize("failure", ["bad_packet", "clarify", "error"])
def test_debug_preserves_early_returns_errors_and_clears_request_context(failure, caplog):
    def retrieve(*_args, **_options):
        if failure == "error":
            raise RuntimeError("fixture failure")
        return {
            "system": "C1",
            "status": "NEED_TIME_CLARIFICATION" if failure == "clarify" else "RETRIEVAL_COMPLETE",
            "query_plan": {"question": "Câu hỏi fixture", "issues": []},
            "evidence_packet": "invalid fixture",
        }

    pipeline = QAPipeline(SimpleNamespace(retrieve=retrieve), system="C1")
    with caplog.at_level(logging.DEBUG, logger="labor_law_rag.qa_debug"):
        if failure == "error":
            with pytest.raises(RuntimeError, match="fixture failure"):
                pipeline.run("Câu hỏi fixture")
        else:
            response = pipeline.run("Câu hỏi fixture")["response"]
            assert response["status"] == (
                "NEED_TIME_CLARIFICATION" if failure == "clarify" else "RUN_FAILURE"
            )
    assert _DEBUG_REQUEST.get() is None
    events = [
        json.loads(row.message) for row in caplog.records if row.name == "labor_law_rag.qa_debug"
    ]
    assert events[-1]["stage"] == ("ERROR" if failure == "error" else "RESPONSE")
    assert not any(row["stage"] == "GENERATION_START" for row in events)


def test_b0_qa_cli_requires_explicit_index(capsys):
    from labor_law_rag.generation.qa import main

    with pytest.raises(SystemExit) as error:
        main(["Câu hỏi", "--system", "B0"])
    assert error.value.code == 2
    assert "--index-dir" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "missing"),
    [
        ([], "--index-dir"),
        (["--index-dir", "selected-c1"], "--graph-dir"),
        (["--index-dir", "selected-c1", "--graph-dir", "selected-graph"], "--graph-config"),
    ],
)
def test_c1_qa_cli_requires_selected_artifacts(arguments, missing, capsys):
    from labor_law_rag.generation.qa import main

    with pytest.raises(SystemExit) as error:
        main(["Câu hỏi", "--system", "C1", *arguments])
    assert error.value.code == 2
    assert missing in capsys.readouterr().err.splitlines()[-1]


def test_c1_qa_cli_uses_selected_artifacts(tmp_path, monkeypatch, capsys):
    from labor_law_rag.generation import qa
    from labor_law_rag.retrieval import c1_pipeline

    config = tmp_path / "graph.json"
    config.write_text("{}")
    selected = {}

    def retriever(index_dir, **options):
        selected.update(index_dir=index_dir, graph_dir=options["graph_dir"])
        return SimpleNamespace()

    monkeypatch.setattr(c1_pipeline, "C1Pipeline", retriever)
    monkeypatch.setattr(
        qa,
        "QAPipeline",
        lambda *_args, **_options: SimpleNamespace(
            run=lambda *_args, **_options: {"response": {"status": "FIXTURE_OK"}}
        ),
    )
    qa.main(
        [
            "Câu hỏi",
            "--system",
            "C1",
            "--index-dir",
            str(tmp_path / "c1"),
            "--graph-dir",
            str(tmp_path / "graph"),
            "--graph-config",
            str(config),
        ]
    )
    assert selected == {"index_dir": tmp_path / "c1", "graph_dir": tmp_path / "graph"}
    assert json.loads(capsys.readouterr().out)["status"] == "FIXTURE_OK"
