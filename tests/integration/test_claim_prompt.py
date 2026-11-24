"""Chế độ grounded_claims: schema claim, prompt, generator và parser của pipeline nhận claim tự viết."""

import json

import httpx
import pytest

from labor_law_rag.generation.claim_prompt import (
    CLAIM_OUTPUT_FORMAT,
    claim_output_schema,
    claim_prompt_messages,
)
from labor_law_rag.generation.context import GeneratorContextError, prompt_messages
from labor_law_rag.generation.qa import _parse_generator_output
from labor_law_rag.generation.verifier import validate_claims


def _context(system, *, facts=False):
    issue_ids = [] if system == "B0" else ["issue-1"]
    return {
        "schema_version": 1,
        "system": system,
        "question": "Công ty có được cho tôi nghỉ việc không báo trước không?",
        "legal_as_of": "2026-09-04",
        "case_facts": [{"fact_id": "F1", "text": "Công ty không báo trước."}] if facts else [],
        "issues": [
            {
                "issue_id": issue_id,
                "text": "Báo trước khi chấm dứt",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "EXPLICIT_QUERY_DATE",
                "case_fact_ids": ["F1"] if facts else [],
            }
            for issue_id in issue_ids
        ],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": evidence_id,
                "text": text,
                **({} if system == "B0" else {"roles": ["DIRECT_RULE"], "issue_ids": issue_ids}),
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Nguồn fixture",
                    "locator": locator,
                    "version_id": f"v-{evidence_id}",
                    "url": "https://vbpl.example.test/1",
                },
            }
            for evidence_id, text, locator in (
                ("E1", "Người sử dụng lao động phải báo trước ít nhất 30 ngày.", "Điều 1"),
                ("E2", "Trường hợp khác không phải báo trước.", "Điều 2"),
            )
        ],
    }


def _claim(claim_id, claim_type, text, issue_ids, evidence_ids=("E1",)):
    return {
        "claim_id": claim_id,
        "claim_type": claim_type,
        "text": text,
        "evidence_ids": list(evidence_ids),
        "case_fact_ids": [],
        "issue_ids": issue_ids,
        "depends_on": [],
    }


def test_schema_binds_real_ids_and_separates_abstention():
    schema = claim_output_schema(_context("C1"))
    answered, abstained = schema["oneOf"]
    claim = answered["properties"]["claims"]["items"]["properties"]
    assert claim["evidence_ids"]["items"]["enum"] == ["E1", "E2"]
    assert claim["evidence_ids"]["maxItems"] == 3
    assert (
        claim["issue_ids"]["items"]["enum"] == ["issue-1"] and claim["issue_ids"]["minItems"] == 1
    )
    assert claim["case_fact_ids"] == {"type": "array", "maxItems": 0}
    assert "APPLICATION" not in claim["claim_type"]["enum"]
    assert "QUOTE" not in claim["claim_type"]["enum"]
    assert abstained["properties"]["coverage"] == {"const": "INSUFFICIENT"}
    b0 = claim_output_schema(_context("B0"))["oneOf"][0]["properties"]["claims"]["items"]
    assert b0["properties"]["issue_ids"] == {"type": "array", "maxItems": 0}
    with_facts = claim_output_schema(_context("C1", facts=True))["oneOf"][0]
    assert (
        "APPLICATION"
        in with_facts["properties"]["claims"]["items"]["properties"]["claim_type"]["enum"]
    )


def test_prompt_reuses_evidence_payload_and_adds_system_rules():
    for system, marker in (("C1", "required_evidence_roles"), ("B0", "issue_ids của mọi claim")):
        context = _context(system)
        messages = claim_prompt_messages(context, output_token_budget=512)
        assert messages[1] == prompt_messages(context, output_token_budget=512)[1]
        assert marker in messages[0]["content"]
        assert "Claim đầu tiên trả lời thẳng" in messages[0]["content"]
        assert "512 token" in messages[0]["content"]


def test_repair_sends_previous_output_and_feedback():
    messages = claim_prompt_messages(
        _context("C1"),
        repair_feedback={"previous_output": '{"claims":[]}', "unsupported_claim_ids": ["c1"]},
    )
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[2]["content"] == '{"claims":[]}'
    assert '"unsupported_claim_ids":["c1"]' in messages[3]["content"]


def test_snapshot_task_is_rejected():
    context = {**_context("C1"), "task_mode": "SNAPSHOT_QA"}
    with pytest.raises(GeneratorContextError):
        claim_output_schema(context)


def test_pipeline_parser_accepts_claims_in_grounded_mode():
    context = _context("C1")
    raw = json.dumps(
        {
            "coverage": "SUFFICIENT",
            "claims": [
                _claim("c1", "CONCLUSION", "Công ty phải báo trước ít nhất 30 ngày.", ["issue-1"]),
                _claim(
                    "c2", "LIMITATION", "Có trường hợp không phải báo trước.", ["issue-1"], ["E2"]
                ),
            ],
        },
        ensure_ascii=False,
    )
    parsed = _parse_generator_output(raw, context=context, expected_format=CLAIM_OUTPUT_FORMAT)
    cleaned = validate_claims(parsed["claims"], context, coverage=parsed["coverage"])
    assert [c["claim_type"] for c in cleaned] == ["CONCLUSION", "LIMITATION"]
    with pytest.raises(Exception, match="claim tự viết"):
        _parse_generator_output(
            raw, context=context, expected_format="SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1"
        )


def _generator(monkeypatch, handler, **options):
    from labor_law_rag.generation.openai_compat import OpenAICompatGenerator

    monkeypatch.setenv("TEST_LLM_KEY", "secret-test-key")
    return OpenAICompatGenerator(
        base_url="http://router.test/v1",
        model="cx/gpt-6-luna",
        api_key_env="TEST_LLM_KEY",
        transport=httpx.MockTransport(handler),
        **options,
    )


def test_generator_grounded_mode_sends_claim_schema(monkeypatch):
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]},
        )

    generator = _generator(monkeypatch, handler, answer_mode="grounded_claims")
    generator.generate(_context("C1"))
    schema = seen["body"]["response_format"]["json_schema"]["schema"]
    assert schema == claim_output_schema(_context("C1"))
    assert "Claim đầu tiên trả lời thẳng" in seen["body"]["messages"][0]["content"]
    info = generator.model_info
    assert info["output_format"] == CLAIM_OUTPUT_FORMAT and info["answer_mode"] == "grounded_claims"
    default = _generator(monkeypatch, handler)
    assert default.model_info["output_format"] == "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1"
    assert "sources" in json.dumps(default._schema(_context("C1")))


def test_generator_rejects_unknown_answer_mode(monkeypatch):
    with pytest.raises(ValueError, match="answer_mode"):
        _generator(monkeypatch, lambda _r: httpx.Response(200), answer_mode="free_text")


def test_service_config_passes_answer_mode(monkeypatch):
    from labor_law_rag.api.service import _remote_generator

    monkeypatch.setenv("TEST_LLM_KEY", "secret-test-key")
    generator = _remote_generator(
        {
            "backend": "openai_compat",
            "base_url": "http://router.test/v1",
            "model": "cx/gpt-6-luna",
            "api_key_env": "TEST_LLM_KEY",
            "answer_mode": "grounded_claims",
        },
        max_new_tokens=128,
    )
    assert generator.answer_mode == "grounded_claims"


def test_service_config_defaults_to_extract_then_answer(monkeypatch):
    from labor_law_rag.api.service import _remote_generator

    monkeypatch.setenv("TEST_LLM_KEY", "secret-test-key")
    generator = _remote_generator(
        {
            "backend": "openai_compat",
            "base_url": "http://router.test/v1",
            "model": "cx/gpt-6-luna",
            "api_key_env": "TEST_LLM_KEY",
        },
        max_new_tokens=128,
    )
    assert generator.answer_mode == "extract_then_answer"
