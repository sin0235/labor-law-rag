"""Kiểm schema và prefix decoder bằng matcher giả, không cần model."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

from labor_law_rag.evaluation.source_gold_author_format import (
    annotation_schema,
    review_schema,
    structured_prefix,
)


def _assert_closed_objects(schema):
    if schema.get("type") == "object":
        assert schema["additionalProperties"] is False
        for value in schema["properties"].values():
            _assert_closed_objects(value)
    for key in ("items", "anyOf"):
        value = schema.get(key)
        if isinstance(value, list):
            for child in value:
                _assert_closed_objects(child)
        elif isinstance(value, dict):
            _assert_closed_objects(value)


def test_annotation_schema_restricts_wire_values_and_omits_unreachable_dates():
    schema = annotation_schema("Luật nào áp dụng?", ["clause-a", "clause-b"])
    annotated, source_gap = schema["anyOf"]
    _assert_closed_objects(schema)
    assert annotated["properties"]["status"]["enum"] == ["ANNOTATED"]
    assert source_gap["properties"]["status"]["enum"] == ["SOURCE_GAP"]
    issue = annotated["properties"]["issues"]["items"]
    assert set(issue["properties"]) == {
        "issue_id",
        "question_text",
        "intent",
        "evidence_scope",
        "alternative_evidence_sets",
        "fact_requirements",
        "temporal_applicability_gold",
    }
    fact = issue["properties"]["alternative_evidence_sets"]["items"]["items"]
    assert fact["properties"]["clause_id"]["enum"] == ["clause-a", "clause-b"]
    temporal = issue["properties"]["temporal_applicability_gold"]
    assert temporal["maxItems"] == 0
    assert "items" not in temporal
    assert "enum" not in str(temporal)

    dated = annotation_schema("Ngày 12/03/2024, áp dụng tháng 3/2024?", ["clause-a"])
    dated_issue = dated["anyOf"][0]["properties"]["issues"]["items"]
    choices = dated_issue["properties"]["temporal_applicability_gold"]["items"]["anyOf"]
    assert choices[0]["properties"]["question_date_text"] == {"const": "12/03/2024"}
    assert choices[0]["properties"]["legal_date"] == {"const": "2024-03-12"}
    assert choices[1]["properties"]["question_date_text"] == {"const": "tháng 3/2024"}
    assert choices[1]["properties"]["legal_interval"] == {
        "const": {"start": "2024-03-01", "end": "2024-04-01"}
    }


def test_input_quotes_preserve_decimal_and_bind_repeated_date_to_exact_value():
    question = (
        "Không được trả 21,5% vào lương. Ngày 1/3/2022 nghỉ việc, hỏi ngày 1/3/2022 áp dụng gì?"
    )
    schema = annotation_schema(question, ["c"])
    issue = schema["anyOf"][0]["properties"]["issues"]["items"]
    spans = issue["properties"]["question_text"]["enum"]
    assert "Không được trả 21" not in spans
    assert "Không được trả 21,5% vào lương." in spans
    choices = issue["properties"]["temporal_applicability_gold"]["items"]["anyOf"]
    assert len(choices) == 2
    for item in choices:
        fields = item["properties"]
        assert question.count(fields["question_date_text"]["const"]) == 1
        assert fields["legal_date"] == {"const": "2022-03-01"}


def test_review_schema_bounds_actual_issue_and_missing_fact_rows():
    schema = review_schema(
        [
            {
                "issue_id": "i3",
                "fact_requirements": [{"field": "ngày công", "state": "MISSING"}],
            }
        ]
    )
    properties = schema["properties"]
    assert set(properties) == {"issues", "checks", "coverage_confirmed"}
    assert properties["issues"]["maxItems"] == 1
    assert properties["issues"]["items"]["properties"]["issue_id"]["enum"] == ["i3"]
    assert properties["checks"]["maxItems"] == 1
    assert properties["checks"]["items"]["properties"]["field"]["enum"] == ["ngày công"]
    assert (
        review_schema([{"issue_id": "i3", "fact_requirements": []}])["properties"]["checks"][
            "maxItems"
        ]
        == 0
    )


class _TokenIds(list):
    ndim = 1

    def __getitem__(self, key):
        value = super().__getitem__(key)
        return _TokenIds(value) if isinstance(key, slice) else value

    def tolist(self):
        return list(self)


def test_structured_prefix_isolates_batch_and_repeats_eos(monkeypatch):
    matchers = []

    class Matcher:
        @staticmethod
        def grammar_from_json_schema(schema, *, overrides):
            assert overrides == {"whitespace_flexible": False}
            return schema

        def __init__(self, _tokenizer_data, schema, *, limits):
            assert limits.verbose_errors is False
            self.schema = schema
            self.tokens = []
            matchers.append(self)

        def is_error(self):
            return False

        def consume_tokens(self, tokens):
            if -1 in tokens:
                return False
            self.tokens.extend(tokens)
            return True

        def is_accepting(self):
            return 42 in self.tokens

        def compute_logit_bias(self):
            return bytes([0, 1, 0, 1])

    class Indices(list):
        def tolist(self):
            return list(self)

    class FakeNumpy:
        uint8 = object()

        @staticmethod
        def frombuffer(value, *, dtype):
            assert value == bytes([0, 1, 0, 1])
            assert dtype is FakeNumpy.uint8
            return SimpleNamespace(nonzero=lambda: (Indices([1, 3]),))

    monkeypatch.setitem(
        sys.modules,
        "llguidance",
        SimpleNamespace(LLMatcher=Matcher, LLParserLimits=lambda **kw: SimpleNamespace(**kw)),
    )
    monkeypatch.setitem(sys.modules, "numpy", FakeNumpy)
    prefix = structured_prefix("tokens", [{"id": "a"}, {"id": "b"}], 3, 99)

    assert prefix(0, _TokenIds([7, 8, 9, 10])) == [1, 3]
    assert prefix(1, _TokenIds([7, 8, 9, 20])) == [1, 3]
    assert [matcher.tokens for matcher in matchers] == [[10], [20]]
    assert prefix(0, _TokenIds([7, 8, 9, 10, 42])) == [99]
    assert prefix(0, _TokenIds([7, 8, 9, 10, 42, 99])) == [99]
    assert matchers[0].tokens == [10, 42]
    assert prefix(1, _TokenIds([7, 8, 9, 20, 21])) == [1, 3]
    with pytest.raises(ValueError, match="độ dài"):
        prefix(1, _TokenIds([7, 8, 9, 20]))
    with pytest.raises(ValueError, match="không khớp"):
        prefix(1, _TokenIds([7, 8, 9, 20, 21, -1]))


def test_native_prefix_rejects_whitespace_loop_and_preserves_vietnamese_strings():
    import llguidance
    from llguidance._tokenizer import TokenizerWrapper

    class Bytes:
        eos_token_id = 256
        bos_token_id = None
        special_token_ids = (256,)
        tokens = [bytes([i]) for i in range(256)] + [b"<eos>"]

        def __call__(self, value):
            return list(value.encode() if isinstance(value, str) else value)

    tokenizer = llguidance.LLTokenizer(TokenizerWrapper(Bytes()))
    schema = review_schema([{"issue_id": "i1", "fact_requirements": []}])
    prefix = structured_prefix(tokenizer, [schema], 0, 256)
    allowed = prefix(0, _TokenIds([ord("{")]))
    assert not {9, 10, 13, 32}.intersection(allowed)
    value = {
        "issues": [
            {
                "issue_id": "i1",
                "supported": True,
                "rationale": "Đối chiếu nguyên văn có khoảng trắng.",
            }
        ],
        "checks": [],
        "coverage_confirmed": True,
    }
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    assert prefix(0, _TokenIds(raw)) == [256]
    repeated = structured_prefix(tokenizer, [schema], 0, 256)
    with pytest.raises(ValueError, match="không khớp"):
        repeated(0, _TokenIds(b"{" + b"\n " * 1024))
