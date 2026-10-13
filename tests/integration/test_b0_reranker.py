from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from labor_law_rag.retrieval import reranker

torch = pytest.importorskip("torch", reason="reranker tests require the optional model backend")


class _Tokenizer:
    model_max_length = 64

    def __init__(self):
        self.ids = {}
        self.pair_lengths = []
        self.passage_texts = []
        self.truncation_values = []
        self.is_fast = True

    def encode(self, text, *, add_special_tokens=False, truncation=False):
        return self(
            text,
            add_special_tokens=add_special_tokens,
            truncation=truncation,
        )["input_ids"]

    def __call__(
        self,
        text,
        text_pair=None,
        *,
        add_special_tokens=True,
        truncation=False,
        return_offsets_mapping=False,
        return_attention_mask=True,
    ):
        self.truncation_values.append(truncation)
        assert truncation is False
        pieces = list(re.finditer(r"\S+", text))
        ids = [self.ids.setdefault(match.group(), len(self.ids) + 1) for match in pieces]
        offsets = [(match.start(), match.end()) for match in pieces]
        if text_pair is None:
            result = {"input_ids": ids}
            if return_offsets_mapping:
                result["offset_mapping"] = offsets
            return result
        pair_pieces = list(re.finditer(r"\S+", text_pair))
        pair_ids = [self.ids.setdefault(match.group(), len(self.ids) + 1) for match in pair_pieces]
        self.passage_texts.append(text_pair)
        input_ids = [101, *ids, 102, *pair_ids, 102] if add_special_tokens else [*ids, *pair_ids]
        self.pair_lengths.append(len(input_ids))
        return {"input_ids": input_ids, "attention_mask": [1] * len(input_ids)}

    def num_special_tokens_to_add(self, *, pair):
        assert pair is True
        return 3

    def pad(self, features, *, padding, return_tensors):
        assert padding is True
        assert return_tensors == "pt"
        max_length = max(len(feature["input_ids"]) for feature in features)
        return {
            "input_ids": torch.tensor(
                [
                    feature["input_ids"] + [0] * (max_length - len(feature["input_ids"]))
                    for feature in features
                ]
            ),
            "attention_mask": torch.tensor(
                [
                    feature["attention_mask"] + [0] * (max_length - len(feature["attention_mask"]))
                    for feature in features
                ]
            ),
        }


class _BoundaryExpansionTokenizer(_Tokenizer):
    """Giả lập slice bị re-tokenize dài hơn, buộc cửa sổ co xuống dưới overlap."""

    def encode(self, text, *, add_special_tokens=False, truncation=False):
        assert add_special_tokens is False
        assert truncation is False
        if len(text) > 2:
            return [1] * 9
        return [ord(character) for character in text]

    def __call__(
        self,
        text,
        text_pair=None,
        *,
        add_special_tokens=True,
        truncation=False,
        return_offsets_mapping=False,
        return_attention_mask=True,
    ):
        assert truncation is False
        if return_offsets_mapping:
            self.truncation_values.append(truncation)
            return {
                "input_ids": [ord(character) for character in text],
                "offset_mapping": [(index, index + 1) for index in range(len(text))],
            }
        if text_pair is None:
            return {"input_ids": [ord(character) for character in text]}
        self.truncation_values.append(truncation)
        query_ids = self.encode(text, truncation=truncation)
        passage_ids = self.encode(text_pair, truncation=truncation)
        self.passage_texts.append(text_pair)
        input_ids = [101, *query_ids, 102, *passage_ids, 102]
        self.pair_lengths.append(len(input_ids))
        return {"input_ids": input_ids, "attention_mask": [1] * len(input_ids)}


class _Model:
    config = SimpleNamespace(max_position_embeddings=64)

    def __init__(self, *, bad_shape=False, nan=False):
        self.bad_shape = bad_shape
        self.nan = nan
        self.eval_called = False
        self.batch_sizes = []
        self.sequence_lengths = []

    def to(self, device):
        self.device = device
        return self

    def eval(self):
        self.eval_called = True
        return self

    def __call__(self, *, input_ids, attention_mask):
        self.batch_sizes.append(input_ids.shape[0])
        self.sequence_lengths.append(input_ids.shape[1])
        scores = []
        for row in input_ids.tolist():
            passage_tokens = [token for token in row if token not in (0, 101, 102)]
            scores.append(float(max(passage_tokens)))
        logits = torch.tensor(scores, dtype=torch.float32).reshape(-1, 1)
        if self.bad_shape:
            logits = logits.repeat(1, 2)
        if self.nan:
            logits[0, 0] = float("nan")
        return SimpleNamespace(logits=logits)


def _make_reranker(monkeypatch, *, max_length=64, batch_size=4, model=None):
    tokenizer = _Tokenizer()
    model = model or _Model()
    monkeypatch.setattr(reranker, "_load_components", lambda: (torch, tokenizer, model))
    return (
        reranker.B0Reranker(device="cpu", max_length=max_length, batch_size=batch_size),
        tokenizer,
        model,
    )


def test_reranker_scores_exhaustive_overlapping_tail_and_keeps_original_text(monkeypatch):
    instance, tokenizer, model = _make_reranker(monkeypatch, max_length=8, batch_size=2)
    windows = [{"unit_id": "u1", "source_entity_id": "s1", "text": "a b c d e f g h i j"}]

    result = instance.rerank("q", windows)

    assert result == [{**windows[0], "reranker_score": 11.0}]
    assert max(tokenizer.pair_lengths) <= 8
    assert tokenizer.passage_texts == ["a b c d", "d e f g", "g h i j"]
    assert tokenizer.truncation_values and set(tokenizer.truncation_values) == {False}
    assert model.batch_sizes == [2, 1]
    assert model.eval_called
    assert instance.model_info == {
        "name": "BAAI/bge-reranker-v2-m3",
        "revision": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
        "max_length": 8,
        "batch_size": 2,
        "device": "cpu",
    }
    assert windows[0]["text"] == "a b c d e f g h i j"


def test_reranker_progresses_after_boundary_expansion_shrinks_below_overlap(monkeypatch):
    tokenizer = _BoundaryExpansionTokenizer()
    model = _Model()
    monkeypatch.setattr(reranker, "_load_components", lambda: (torch, tokenizer, model))
    instance = reranker.B0Reranker(device="cpu", max_length=12)
    text = "abcdefghijkl"

    result = instance.rerank("a", [{"unit_id": "u", "source_entity_id": "s", "text": text}])

    assert tokenizer.passage_texts == [text[index : index + 2] for index in range(len(text) - 1)]
    assert "l" in "".join(tokenizer.passage_texts)
    assert max(tokenizer.pair_lengths) <= 12
    assert set(tokenizer.truncation_values) == {False}
    assert result[0]["reranker_score"] == float(ord("l"))


def test_reranker_uses_single_scores_and_stable_tie_key(monkeypatch):
    instance, _, _ = _make_reranker(monkeypatch)
    rows = [
        {"unit_id": "z", "source_entity_id": "b", "text": "same"},
        {"unit_id": "b", "source_entity_id": "a", "text": "same"},
        {"unit_id": "a", "source_entity_id": "a", "text": "same"},
    ]

    result = instance.rerank("q", rows)

    assert [(row["source_entity_id"], row["unit_id"]) for row in result] == [
        ("a", "a"),
        ("a", "b"),
        ("b", "z"),
    ]
    assert all(row["reranker_score"] == 2.0 for row in result)
    assert all(
        set(row) == {"unit_id", "source_entity_id", "text", "reranker_score"} for row in result
    )


@pytest.mark.parametrize(
    "model, message",
    [
        (_Model(bad_shape=True), "một score"),
        (_Model(nan=True), "NaN"),
    ],
)
def test_reranker_rejects_bad_score_output(monkeypatch, model, message):
    instance, _, _ = _make_reranker(monkeypatch, model=model)
    rows = [{"unit_id": "u", "source_entity_id": "s", "text": "body"}]

    with pytest.raises(reranker.B0RerankerError, match=message):
        instance.rerank("q", rows)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_length": 0},
        {"max_length": True},
        {"batch_size": 0},
        {"batch_size": False},
        {"max_length": 65},
    ],
)
def test_reranker_validates_lengths_before_or_after_load(monkeypatch, kwargs):
    instance, _, _ = _make_reranker(monkeypatch)
    if kwargs.get("max_length", 1) in (0, True) or kwargs.get("batch_size", 1) in (0, False):
        with pytest.raises(reranker.B0RerankerError):
            reranker.B0Reranker(**kwargs)
    else:
        with pytest.raises(reranker.B0RerankerError, match="giới hạn vị trí"):
            reranker.B0Reranker(**kwargs)
    assert instance.max_length == 64


def test_reranker_rejects_long_query_empty_fields_and_duplicate_ids(monkeypatch):
    instance, _, _ = _make_reranker(monkeypatch, max_length=5)
    one = {"unit_id": "u", "source_entity_id": "s", "text": "body"}

    with pytest.raises(reranker.B0RerankerError, match="question không vừa"):
        instance.rerank("one two three", [one])
    with pytest.raises(reranker.B0RerankerError, match="không rỗng"):
        instance.rerank("q", [{**one, "text": "  "}])
    with pytest.raises(reranker.B0RerankerError, match="unit_id trùng"):
        instance.rerank("q", [one, {**one, "source_entity_id": "other"}])
    assert instance.rerank("q", []) == []


def test_reranker_rejects_more_than_100_source_candidates(monkeypatch):
    instance, _, _ = _make_reranker(monkeypatch)
    rows = [{"unit_id": f"u{i}", "source_entity_id": f"s{i}", "text": "body"} for i in range(101)]

    with pytest.raises(reranker.B0RerankerError, match="tối đa 100"):
        instance.rerank("q", rows)


def test_reranker_allows_more_than_100_windows_for_one_source(monkeypatch):
    instance, _, _ = _make_reranker(monkeypatch, batch_size=16)
    rows = [
        {"unit_id": f"u{i:03}", "source_entity_id": "same-source", "text": "body"}
        for i in range(101)
    ]

    result = instance.rerank("q", rows)

    assert len(result) == 101


def test_cached_bge_tokenizer_native_pair_api_without_loading_weights(monkeypatch):
    transformers = pytest.importorskip("transformers")
    try:
        tokenizer = transformers.AutoTokenizer.from_pretrained(
            "BAAI/bge-reranker-v2-m3",
            revision="953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
            local_files_only=True,
        )
    except (OSError, ValueError) as error:
        pytest.skip(f"tokenizer BGE cố định chưa có trong cache local: {error}")
    model = _Model()
    monkeypatch.setattr(reranker, "_load_components", lambda: (torch, tokenizer, model))
    instance = reranker.B0Reranker(device="cpu", max_length=16)

    text = "người lao động có quyền " * 8 + "ắ 𐍈 cuối"
    result = instance.rerank("quyền lợi", [{"unit_id": "u", "source_entity_id": "s", "text": text}])

    assert len(result) == 1
    assert result[0]["text"] == text
    assert len(model.sequence_lengths) > 1
    assert max(model.sequence_lengths) <= 16


class _BudgetTokenizer:
    def encode(self, text, *, add_special_tokens=False):
        assert add_special_tokens is False
        counts = {
            "[E1]\nfirst": 2,
            "[E1]\nfirst\n\n[E2]\nsecond": 10,
            "[E1]\nfirst\n\n[E2]\nthird": 3,
            "[E1]\nfirst\n\n[E2]\nlower": 4,
        }
        return list(range(counts.get(text, 100)))


def test_context_uses_best_per_source_exact_full_budget_and_skips_to_smaller():
    rows = [
        {"unit_id": "a2", "source_entity_id": "a", "text": "lower", "reranker_score": 5.0},
        {"unit_id": "a1", "source_entity_id": "a", "text": "first", "reranker_score": 9.0},
        {"unit_id": "b1", "source_entity_id": "b", "text": "second", "reranker_score": 8.0},
        {"unit_id": "c1", "source_entity_id": "c", "text": "third", "reranker_score": 7.0},
    ]

    result = reranker.select_b0_context(rows, _BudgetTokenizer(), token_budget=3)

    assert result["generator_context"] == {
        "evidence": [
            {"evidence_id": "E1", "text": "first"},
            {"evidence_id": "E2", "text": "third"},
        ],
        "text": "[E1]\nfirst\n\n[E2]\nthird",
    }
    assert result["token_count"] == 3
    assert result["status"] == "READY"
    assert [row["unit_id"] for row in result["selected_windows"]] == ["a1", "c1"]
    assert [(row["unit_id"], row["reason"]) for row in result["omitted_windows"]] == [
        ("b1", "OVER_BUDGET"),
        ("a2", "DUPLICATE_SOURCE_ENTITY"),
    ]
    assert all("text" not in row for row in result["selected_windows"])
    assert all("metadata" not in row for row in result["generator_context"]["evidence"])
    assert rows[0]["text"] == "lower"


def test_context_tie_for_same_source_chooses_same_lexical_unit_after_shuffle():
    rows = [
        {"unit_id": "z-unit", "source_entity_id": "s", "text": "z", "reranker_score": 1.0},
        {"unit_id": "a-unit", "source_entity_id": "s", "text": "a", "reranker_score": 1.0},
    ]

    forward = reranker.select_b0_context(rows, _BudgetTokenizer(), token_budget=100)
    reverse = reranker.select_b0_context(list(reversed(rows)), _BudgetTokenizer(), token_budget=100)

    assert forward["selected_windows"] == reverse["selected_windows"]
    assert forward["selected_windows"][0]["unit_id"] == "a-unit"


def test_context_empty_budget_exhausted_and_invalid_budget():
    tokenizer = _BudgetTokenizer()
    assert reranker.select_b0_context([], tokenizer, token_budget=1)["status"] == "EMPTY"
    too_large = [{"unit_id": "u", "source_entity_id": "s", "text": "unfit", "reranker_score": 1.0}]
    result = reranker.select_b0_context(too_large, tokenizer, token_budget=2)
    assert result["status"] == "BUDGET_EXHAUSTED"
    assert result["generator_context"] == {"evidence": [], "text": ""}
    for invalid in (0, -1, True, 1.5):
        with pytest.raises(reranker.B0RerankerError, match="token_budget"):
            reranker.select_b0_context([], tokenizer, token_budget=invalid)


def test_context_rejects_extra_metadata_and_nonfinite_scores():
    row = {"unit_id": "u", "source_entity_id": "s", "text": "x", "reranker_score": 1.0}
    with pytest.raises(reranker.B0RerankerError, match="schema"):
        reranker.select_b0_context([{**row, "domain": "BHTN"}], _BudgetTokenizer(), token_budget=5)
    with pytest.raises(reranker.B0RerankerError, match="hữu hạn"):
        reranker.select_b0_context(
            [{**row, "reranker_score": float("inf")}], _BudgetTokenizer(), token_budget=5
        )
