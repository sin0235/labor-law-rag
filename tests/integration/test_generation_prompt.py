"""Giữ generator nhận đúng hệ thống và phạm vi issue IDs được phép."""

import copy
import json
import logging
import sys
from types import SimpleNamespace

import pytest

from labor_law_rag.generation.context import (
    GeneratorContextError,
    count_evidence_body_tokens,
    generator_output_schema,
    prompt_messages,
    render_evidence_body,
    validate_generator_context,
)
from labor_law_rag.generation.qa import (
    _DEBUG_REQUEST,
    GenerationError,
    InvalidGeneratorJSON,
    OutputTruncatedError,
    Qwen3AWQGenerator,
    _parse_claims,
)
from labor_law_rag.generation.verifier import VerificationError, validate_claims


def test_common_generator_uses_the_pinned_32b_model():
    model = Qwen3AWQGenerator().model_info
    assert model["name"] == "Qwen/Qwen3-32B-AWQ"
    assert model["revision"] == "0499c3ac83fdef8810b907a23894ba91e95eddd8"


@pytest.mark.parametrize(
    "devices,ready",
    [
        ({"layer": "cpu"}, False),
        ({"layer": "disk"}, False),
        ({"layer": "cuda:0"}, True),
        ({"layer0": 0, "layer1": 1}, True),
    ],
)
def test_generator_requires_weights_to_fit_on_gpu(monkeypatch, devices, ready):
    from labor_law_rag.generation import qa

    model = SimpleNamespace(
        config=SimpleNamespace(_commit_hash=qa._QWEN_REVISION),
        hf_device_map=devices,
        eval=lambda: None,
    )
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(
            cuda=SimpleNamespace(is_available=lambda: False),
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(
            AutoModelForCausalLM=SimpleNamespace(from_pretrained=lambda *_args, **_kwargs: model),
        ),
    )
    generator = Qwen3AWQGenerator()
    generator._tokenizer = object()
    if ready:
        generator._load_model()
        assert generator._model is model
    else:
        with pytest.raises(GenerationError):
            generator._load_model()
        assert generator._model is None


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
@pytest.mark.parametrize("has_facts", [False, True])
def test_source_selector_keeps_facts_without_writing_legal_applications(system, has_facts):
    context = {
        "schema_version": 1,
        "system": system,
        "question": "Câu hỏi fixture",
        "case_facts": [{"fact_id": "F1", "text": "Tình tiết fixture"}] if has_facts else [],
        "issues": [],
        "evidence": [],
        "evidence_path": [],
    }
    before = copy.deepcopy(context)
    messages = prompt_messages(context)
    assert "không viết lại" in messages[0]["content"]
    assert "sources là object" in messages[0]["content"]
    assert "QUOTE" in messages[0]["content"]
    assert json.loads(messages[1]["content"])["case_facts"] == context["case_facts"]
    assert context == before


@pytest.mark.parametrize("coverage", ["SUFFICIENT", "PARTIAL"])
def test_coverage_metadata_keeps_supported_claims(coverage):
    claims = [{"text": "Quy định có căn cứ"}]
    assert _parse_claims(json.dumps({"coverage": coverage, "claims": claims})) == claims


@pytest.mark.parametrize(
    "coverage,claims",
    [
        (None, [{}]),
        (True, [{}]),
        ({}, [{}]),
        ([], [{}]),
        ("UNKNOWN", [{}]),
        ("INSUFFICIENT", [{}]),
        ("SUFFICIENT", []),
        ("PARTIAL", []),
    ],
)
def test_coverage_metadata_rejects_malformed_or_contradictory_values(coverage, claims):
    with pytest.raises(VerificationError):
        _parse_claims(json.dumps({"coverage": coverage, "claims": claims}))


def test_insufficient_coverage_keeps_explicit_empty_abstention():
    assert (
        _parse_claims(
            json.dumps(
                {
                    "coverage": "INSUFFICIENT",
                    "claims": [],
                    "abstain_reason_code": "INSUFFICIENT_EVIDENCE",
                }
            )
        )
        == []
    )


@pytest.fixture
def source_window_context():
    return {
        "schema_version": 1,
        "system": "B0",
        "question": "Nguồn nói gì?",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": "nguồn fixture",
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Nguồn fixture",
                    "locator": "Điều 1",
                    "version_id": "v1",
                    "url": "https://vbpl.example.test/1",
                },
                "source_window": {"word_start": 3, "word_end": 5, "total_words": 20},
            }
        ],
    }


def test_source_window_reaches_prompt_and_evidence_budget(source_window_context):
    context = source_window_context
    before = copy.deepcopy(context)
    value = validate_generator_context(context)
    payload = json.loads(prompt_messages(value)[1]["content"])
    assert payload["evidence"][0]["source_window"] == context["evidence"][0]["source_window"]
    rendered = render_evidence_body(value["evidence"])
    assert "[SOURCE_WINDOW]" in rendered and '"word_start":3' in rendered
    tokenizer = SimpleNamespace(encode=lambda text, **_kwargs: list(text.encode()))
    assert count_evidence_body_tokens(value["evidence"], tokenizer) == len(rendered.encode())
    without_window = copy.deepcopy(value["evidence"])
    without_window[0].pop("source_window")
    assert len(rendered) > len(render_evidence_body(without_window))
    assert context == before


@pytest.mark.parametrize(
    "window",
    [
        {},
        {"word_start": 0, "word_end": 2},
        {"word_start": True, "word_end": 2, "total_words": 3},
        {"word_start": -1, "word_end": 2, "total_words": 3},
        {"word_start": 2, "word_end": 2, "total_words": 3},
        {"word_start": 0, "word_end": 4, "total_words": 3},
        {"word_start": 0, "word_end": 2, "total_words": 3, "status": "VERIFIED"},
    ],
)
def test_source_window_cannot_forge_extent_or_certification(source_window_context, window):
    source_window_context["evidence"][0]["source_window"] = window
    with pytest.raises(GeneratorContextError):
        validate_generator_context(source_window_context)


@pytest.mark.parametrize(
    "raw",
    [
        '{"claims":[],"claims":[],"abstain_reason_code":"INSUFFICIENT_EVIDENCE"}',
        '{"claims":[{"claim_id":"fake","claim_id":"C1","text":"Đúng"}]}',
        '{"claims":[{"text":NaN}]}',
        '{"claims":[{"text":Infinity}]}',
        '{"claims":[{"text":-Infinity}]}',
    ],
)
def test_generator_json_rejects_duplicate_keys_and_nonfinite_values(raw):
    with pytest.raises(InvalidGeneratorJSON):
        _parse_claims(raw)


@pytest.mark.parametrize("suffix", ["}", '"', '}"'])
def test_complete_claim_json_accepts_only_redundant_closing_suffix(suffix):
    claims = [{"claim_id": "CLAIM-1", "text": "Nội dung có dấu } trong chuỗi."}]
    raw = json.dumps({"claims": claims}, ensure_ascii=False)
    assert _parse_claims(" \n" + raw + suffix + "\n") == claims
    for invalid_suffix in ('{"claims":[]}', "ghi chú", "]", ",", '""'):
        with pytest.raises(InvalidGeneratorJSON):
            _parse_claims(raw + invalid_suffix)
    with pytest.raises(InvalidGeneratorJSON):
        _parse_claims(raw[:-1])
    with pytest.raises(VerificationError):
        _parse_claims('{"claims":[]}}')


@pytest.mark.parametrize("reason", [None, "", "INSUFFICIENT_EVIDENCE"])
def test_nonempty_claims_reject_any_abstention_field(reason):
    raw = json.dumps({"claims": [{"text": "Quy định nguồn"}], "abstain_reason_code": reason})
    with pytest.raises(VerificationError):
        _parse_claims(raw)


@pytest.mark.parametrize("claim_type", [{}, [], True])
def test_malformed_claim_type_is_a_validation_failure(claim_type):
    rows = [
        {
            "claim_id": "claim-1",
            "claim_type": claim_type,
            "text": "Nội dung.",
            "evidence_ids": ["E1"],
            "case_fact_ids": [],
            "issue_ids": [],
            "depends_on": [],
        }
    ]
    context = {"system": "B0", "evidence": [{"evidence_id": "E1"}], "case_facts": [], "issues": []}
    with pytest.raises(VerificationError):
        validate_claims(_parse_claims(json.dumps({"claims": rows})), context)


def test_prompt_identifies_system_without_adding_issue_structure_to_b0():
    context = {
        "schema_version": 1,
        "system": "B0",
        "question": "Điều 36 quy định gì?",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [],
    }
    messages = prompt_messages(context)
    payload = json.loads(messages[1]["content"])
    assert payload["question"] == context["question"]
    assert payload["system"] == "B0"
    assert "issues" not in payload
    assert "legal_as_of" not in payload
    assert "evidence_path" not in payload
    assert "B0 chưa kiểm hiệu lực theo thời gian" in messages[0]["content"]
    assert "Hệ thống hiện tại là C1" not in messages[0]["content"]

    context.update(
        system="C1",
        legal_as_of="2026-09-04",
        issues=[
            {
                "issue_id": "issue-1",
                "text": "Điều 36 quy định gì?",
                "evidence_role": "OPERATIVE_RULE",
                "required_evidence_roles": ["OPERATIVE_RULE"],
                "time_basis": "EXPLICIT_QUERY_DATE",
                "legal_as_of": "2026-09-04",
                "case_fact_ids": [],
            }
        ],
    )
    messages = prompt_messages(context)
    payload = json.loads(messages[1]["content"])
    assert payload["system"] == "C1"
    assert payload["issues"][0]["issue_id"] == "issue-1"
    assert "nguồn đã bind vào issue" in messages[0]["content"]
    assert "Hệ thống hiện tại là B0" not in messages[0]["content"]

    before = copy.deepcopy(context)
    repaired = prompt_messages(context, repair_feedback={"unsupported_claim_ids": ["claim-1"]})
    assert context == before
    assert repaired[:2] == messages
    assert "CÙNG evidence" in repaired[2]["content"]


@pytest.mark.parametrize("system", ["B0", "C1"])
def test_debug_records_the_exact_messages_passed_to_chat_template(system, caplog):
    context = {
        "schema_version": 1,
        "system": system,
        "question": "Câu hỏi fixture",
        "case_facts": [],
        "issues": [],
        "evidence": [],
        "evidence_path": [],
    }
    calls = []

    def apply_template(messages, **options):
        calls.append((messages, options))
        return {"input_ids": SimpleNamespace(shape=(1, 50))}

    generator = Qwen3AWQGenerator(max_new_tokens=16)
    generator._load_tokenizer_and_config = lambda: None
    generator._tokenizer = SimpleNamespace(apply_chat_template=apply_template)
    generator._config = SimpleNamespace(max_position_embeddings=1024)
    token = _DEBUG_REQUEST.set({"request_id": "fixture", "system": system})
    try:
        with caplog.at_level(logging.DEBUG, logger="labor_law_rag.qa_debug"):
            generator._encode_prompt(context, {"unsupported_claim_ids": ["C1"]})
    finally:
        _DEBUG_REQUEST.reset(token)
    event = json.loads(caplog.records[-1].message)
    assert event["stage"] == "MODEL_INPUT"
    assert event["messages"] == calls[0][0]
    assert event["prompt_tokens"] == 50 and event["max_new_tokens"] == 16
    assert event["repair"] is True and calls[0][1]["enable_thinking"] is False
    payload = json.loads(event["messages"][1]["content"])
    assert ("issues" in payload) == (system == "C1")
    assert "citations" not in payload


def test_repair_puts_previous_answer_in_assistant_turn_and_keeps_budget():
    context = {
        "schema_version": 1,
        "system": "B0",
        "question": "Câu hỏi fixture",
        "case_facts": [],
        "issues": [],
        "evidence": [],
        "evidence_path": [],
    }
    previous = '{"claims":['
    feedback = {"previous_output": previous, "validation_error": "JSON bị cắt"}
    messages = prompt_messages(context, repair_feedback=feedback, output_token_budget=2048)
    assert messages[2] == {"role": "assistant", "content": previous}
    assert messages[3]["role"] == "user"
    assert "JSON bị cắt" in messages[3]["content"]
    assert "previous_output" not in messages[3]["content"]
    assert "2048 token" in messages[0]["content"]
    assert feedback["previous_output"] == previous


@pytest.mark.parametrize(
    ("output", "ended", "truncated"),
    [
        ('{"claims":[', False, True),
        ('{"claims":[', True, False),
        ('{"claims":[]}', False, False),
        ('{"claims":[]}}', False, False),
    ],
)
def test_generator_records_stop_reason_and_detects_truncated_json(
    output, ended, truncated, caplog, monkeypatch
):
    import numpy as np

    torch = pytest.importorskip("torch")
    monkeypatch.setattr(torch.cuda, "device_count", lambda: 0)
    rng_before = torch.get_rng_state().clone()

    input_ids = SimpleNamespace(shape=(1, 2))
    input_ids.to = lambda _device: input_ids
    generated = np.array([[10, 11, 12, 13, 14, 0 if ended else 15]])
    generator = Qwen3AWQGenerator(max_new_tokens=4)
    monkeypatch.setattr(generator, "_encode_prompt", lambda *_args: {"input_ids": input_ids})
    prefix_function = lambda _batch_id, _ids: [0, 12, 13, 14, 15]
    monkeypatch.setattr(generator, "_structured_prefix", lambda _context: prefix_function)
    generator._load_model = lambda: None
    generator._tokenizer = SimpleNamespace(
        pad_token_id=0, eos_token_id=0, decode=lambda *_args, **_kwargs: output
    )
    generation_options = []

    def generate(**options):
        generation_options.append(options)
        torch.rand(1)
        return generated

    generator._model = SimpleNamespace(
        generation_config=SimpleNamespace(eos_token_id=[0]),
        get_input_embeddings=lambda: SimpleNamespace(weight=SimpleNamespace(device="cpu")),
        generate=generate,
    )
    generator._torch = torch
    token = _DEBUG_REQUEST.set({"request_id": "fixture", "system": "B0"})
    try:
        with caplog.at_level(logging.DEBUG, logger="labor_law_rag.qa_debug"):
            if truncated:
                with pytest.raises(OutputTruncatedError) as caught:
                    generator.generate({})
                assert caught.value.output == output
            else:
                assert generator.generate({}) == output
    finally:
        _DEBUG_REQUEST.reset(token)
    event = json.loads(caplog.records[-1].message)
    assert generation_options[0]["do_sample"] is False
    assert {
        key: generation_options[0][key] for key in ["temperature", "top_p", "top_k", "min_p"]
    } == {"temperature": None, "top_p": None, "top_k": None, "min_p": None}
    assert torch.equal(torch.get_rng_state(), rng_before)
    assert generator.model_info["sampling"]["seed"] == 42
    assert "logits_processor" not in generation_options[0]
    assert generator.model_info["sampling"]["presence_penalty"] == 0.0
    assert generation_options[0]["repetition_penalty"] == 1.0
    assert generation_options[0]["prefix_allowed_tokens_fn"] is prefix_function
    assert generator.model_info["repetition_penalty"] == 1.0
    assert generator.model_info["output_format"] == "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1"
    assert event["stage"] == "GENERATION_FINISH"
    assert event["generated_tokens"] == 4
    assert event["finish_reason"] == ("EOS" if ended else "TOKEN_LIMIT")


def test_generator_does_not_penalize_tokens_copied_from_evidence():
    torch = pytest.importorskip("torch")
    processors = pytest.importorskip("transformers.generation.logits_process")
    generator = Qwen3AWQGenerator()
    scores = torch.tensor([[10.0, 9.5]])
    # Token 0 nằm trong prompt evidence; token 1 chưa xuất hiện và có điểm thấp hơn.
    processed = processors.RepetitionPenaltyLogitsProcessor(
        generator.model_info["repetition_penalty"]
    )(torch.tensor([[0]]), scores)
    assert torch.equal(processed, scores)
    assert processed.argmax().item() == 0


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
def test_structured_prefix_selects_21_sources_and_preserves_vietnamese_text(monkeypatch, system):
    import llguidance as llg
    import torch
    from llguidance._tokenizer import TokenizerWrapper

    from labor_law_rag.generation.qa import _parse_generator_output

    texts = [f'Quy tắc fixture {i}: đủ A và B, trừ C.\nDấu "trích" và \\.' for i in range(21)]
    context = {
        "schema_version": 1,
        "system": system,
        "question": "Điều kiện nào?",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": f"E{i}",
                "text": text,
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Nguồn fixture",
                    "locator": "Điều 1",
                    "version_id": f"v{i}",
                    "url": "https://vbpl.example.test/1",
                },
            }
            for i, text in enumerate(texts, start=1)
        ],
    }
    if system != "B0":
        context["issues"] = [
            {
                "issue_id": "I1",
                "text": context["question"],
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "EXPLICIT_QUERY_DATE",
                "case_fact_ids": [],
            }
        ]
        for row in context["evidence"]:
            row.update(roles=["DIRECT_RULE"], issue_ids=["I1"])
    raw = json.dumps(
        {"sources": {f"E{i}": True for i in range(1, 22)}, "coverage": "PARTIAL"},
        separators=(",", ":"),
    )
    expanded = _parse_generator_output(raw, context=context)
    claims = validate_claims(expanded["claims"], context, coverage="PARTIAL")
    assert [c["text"] for c in claims] == texts
    assert len(claims) == 21 and all(c["claim_type"] == "QUOTE" for c in claims)
    assert json.loads(json.dumps(expanded, ensure_ascii=False)) == expanded
    eos = 256

    class FixtureTokenizer:
        eos_token_id = eos
        bos_token_id = None
        special_token_ids = (eos,)
        tokens = [bytes([i]) for i in range(256)] + [b"<eos>", b'true,"']

        def __call__(self, value):
            value = value.encode() if isinstance(value, str) else value
            result = []
            while value:
                if value.startswith(b'true,"'):
                    result.append(257)
                    value = value[6:]
                else:
                    result.append(value[0])
                    value = value[1:]
            return result

    tokenizer = FixtureTokenizer()
    data = llg.LLTokenizer(TokenizerWrapper(tokenizer))
    monkeypatch.setattr("llguidance.hf.from_tokenizer", lambda *_args, **_kwargs: data)
    generator = Qwen3AWQGenerator()
    generator._config = SimpleNamespace(vocab_size=258)
    prefix = generator._structured_prefix(context)
    ids = [eos]
    with pytest.raises(GenerationError, match="một chuỗi"):
        prefix(1, torch.tensor(ids))
    allowed = prefix(0, torch.tensor(ids))
    for token in tokenizer(raw):
        assert eos not in allowed and token in allowed
        ids.append(token)
        allowed = prefix(0, torch.tensor(ids))
    assert eos in allowed
    with pytest.raises(GenerationError, match="không khớp grammar"):
        prefix(0, torch.tensor(ids[:-1]))


@pytest.mark.parametrize("system", ["B0", "C1", "P1"])
def test_schema_parser_rejects_unknown_ids_extra_claim_fields_and_trailing_objects(system):
    import llguidance as llg
    from llguidance._tokenizer import TokenizerWrapper

    class ByteTokenizer:
        eos_token_id = 256
        bos_token_id = None
        special_token_ids = (256,)
        tokens = [bytes([i]) for i in range(256)] + [b"<eos>"]

        def __call__(self, value):
            return list(value.encode() if isinstance(value, str) else value)

    tokenizer = llg.LLTokenizer(TokenizerWrapper(ByteTokenizer()))

    context = {
        "schema_version": 1,
        "system": system,
        "question": "Câu hỏi fixture",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": "Căn cứ fixture.",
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
    claim = {
        "claim_id": "C1",
        "claim_type": "RULE",
        "evidence_ids": ["E1"],
        "case_fact_ids": [],
        "issue_ids": [],
        "depends_on": [],
        "text": "Quy tắc fixture.",
    }
    context["case_facts"] = [{"fact_id": "F1", "text": "Tình tiết fixture."}]
    if system != "B0":
        context["issues"] = [
            {
                "issue_id": "I1",
                "text": "Vấn đề fixture",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "EXPLICIT_QUERY_DATE",
                "case_fact_ids": ["F1"],
            }
        ]
        context["evidence"][0].update(roles=["DIRECT_RULE"], issue_ids=["I1"])
        claim["issue_ids"] = ["I1"]
    schema = generator_output_schema(context)

    def accepted(raw):
        matcher = llg.LLMatcher(
            tokenizer,
            llg.LLMatcher.grammar_from_json_schema(
                schema,
                defaults={"whitespace_flexible": True},
            ),
        )
        return matcher.consume_tokens(list(raw.encode())) and matcher.is_accepting()

    native = json.dumps({"sources": {"E1": True}, "coverage": "PARTIAL"})
    assert accepted(native)
    example = '{"sources":{},"coverage":"INSUFFICIENT"}'
    assert example in prompt_messages(context)[0]["content"] and accepted(example)
    legacy = json.dumps({"claims": [claim]})
    assert _parse_claims(legacy) == [claim]
    assert not accepted(legacy)
    assert not accepted(native + "{}")
    assert not accepted(native[:-1])
    assert not accepted(native.replace("E1", "E99"))
    assert not accepted(native[:-1] + ',"text":"Chỉ cần một điều kiện"}')


@pytest.mark.parametrize(
    "time",
    [
        {"legal_as_of": "2020-01-01"},
        {"legal_interval": {"start": "2020-01-01", "end": "2020-12-31"}},
    ],
)
def test_b0_prompt_preserves_user_time_and_still_rejects_graph(time):
    from labor_law_rag.generation.context import GeneratorContextError

    context = {
        "schema_version": 1,
        "system": "B0",
        "question": "Quyền lợi của tôi?",
        "case_facts": [],
        "issues": [],
        "evidence": [],
        "evidence_path": [],
        **time,
    }
    payload = json.loads(prompt_messages(context)[1]["content"])
    for field, value in time.items():
        assert payload[field] == value
    assert "issues" not in payload and "evidence_path" not in payload
    context["evidence_path"] = [
        {"path_id": "P", "edge_types": [], "evidence_ids": [], "issue_ids": []}
    ]
    with pytest.raises(GeneratorContextError):
        prompt_messages(context)


@pytest.mark.parametrize(
    "time",
    [
        {"legal_as_of": "bad-date"},
        {"legal_interval": {"start": "2020-02-01", "end": "2020-01-01"}},
        {"legal_interval": {"start": "2020-01-01", "end": "2020-02-01", "eligible": True}},
        {
            "legal_as_of": "2020-01-01",
            "legal_interval": {"start": "2020-01-01", "end": "2020-02-01"},
        },
    ],
)
def test_b0_context_rejects_invalid_or_mixed_time(time):
    from labor_law_rag.generation.context import GeneratorContextError

    context = {"schema_version": 1, "system": "B0", "question": "Câu hỏi", **time}
    with pytest.raises(GeneratorContextError):
        prompt_messages(context)
