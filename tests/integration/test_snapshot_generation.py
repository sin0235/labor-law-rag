from __future__ import annotations

import json

import pytest

from labor_law_rag.generation.context import (
    GeneratorContextError,
    generator_output_schema,
    prompt_messages,
    validate_generator_context,
)
from labor_law_rag.generation.snapshot import SnapshotGenerationError, decode_snapshot_output


def _snapshot_context() -> dict:
    return {
        "schema_version": 1,
        "system": "C1",
        "task_mode": "SNAPSHOT_QA",
        "question": "Điều khoản này quy định mức trợ cấp nào?",
        "evidence": [
            {"evidence_id": "law::article:1", "text": "Người lao động được trợ cấp."},
            {"evidence_id": "law::article:2", "text": "Mức trợ cấp được tính theo tháng."},
        ],
    }


def test_snapshot_qa_routes_to_short_answer_schema_and_prompt():
    context = _snapshot_context()

    validated = validate_generator_context(context)
    schema = generator_output_schema(validated)
    messages = prompt_messages(validated)
    payload_text, _, evidence = messages[1]["content"].partition("\n\nEvidence:\n")
    payload = json.loads(payload_text)

    assert schema["type"] == "object"
    assert schema["required"] == ["answer", "explanation", "evidence_ids", "abstained"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["answer"] == {"type": "string"}
    assert schema["properties"]["explanation"] == {"type": "string"}
    assert schema["properties"]["abstained"] == {"type": "boolean"}
    assert schema["properties"]["evidence_ids"]["items"]["enum"] == [
        "law::article:1",
        "law::article:2",
    ]
    assert set(payload) == {"task_mode", "question"}
    assert "[law::article:1]" in evidence
    assert "answer" not in evidence
    assert "trích nguyên văn" not in messages[0]["content"]
    assert "SNAPSHOT_QA" in messages[0]["content"]


def test_snapshot_prompt_and_schema_are_identical_for_b0_and_c1():
    context = _snapshot_context()
    before = prompt_messages(context), generator_output_schema(context)
    context["system"] = "B0"
    assert before == (prompt_messages(context), generator_output_schema(context))


def test_snapshot_schema_compiles_in_structured_decoder():
    llguidance = pytest.importorskip("llguidance")
    schema = generator_output_schema(_snapshot_context())
    grammar = llguidance.LLMatcher.grammar_from_json_schema(
        schema, defaults={"whitespace_flexible": True}
    )
    assert llguidance.LLMatcher.validate_grammar(grammar) == ""


@pytest.mark.parametrize(
    "change",
    [
        lambda value: value.update(legal_as_of="2026-10-16"),
        lambda value: value["evidence"].append(value["evidence"][0]),
        lambda value: value["evidence"].append({"evidence_id": "", "text": "x"}),
    ],
)
def test_snapshot_context_rejects_normative_fields_and_invalid_evidence(change):
    context = _snapshot_context()
    change(context)

    with pytest.raises(GeneratorContextError):
        validate_generator_context(context)


@pytest.mark.parametrize(
    "raw_output",
    [
        '{"answer":"x","answer":"y","explanation":"","evidence_ids":[],"abstained":true}',
        '{"answer":NaN,"explanation":"","evidence_ids":[],"abstained":true}',
        '{"answer":"x","explanation":"","evidence_ids":["not-in-corpus"],"abstained":false}',
        '{"answer":"x","explanation":"","evidence_ids":["law::article:1","law::article:1"],"abstained":false}',
    ],
)
def test_snapshot_output_reuses_strict_json_decoder_and_rejects_unmapped_ids(raw_output):
    with pytest.raises(SnapshotGenerationError):
        decode_snapshot_output(raw_output, ["law::article:1"])
