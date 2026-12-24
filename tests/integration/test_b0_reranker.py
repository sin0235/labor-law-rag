from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any, cast

import pytest
import torch

from labor_law_rag.retrieval import reranker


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


def test_reranker_supports_custom_source_budget_up_to_200(monkeypatch):
    instance, _, _ = _make_reranker(monkeypatch)
    within_budget = [
        {"unit_id": f"u{i}", "source_entity_id": f"s{i}", "text": "body"} for i in range(150)
    ]

    result = instance.rerank("q", within_budget, source_budget=200)
    assert len(result) == 150

    over_budget = [
        {"unit_id": f"u{i}", "source_entity_id": f"s{i}", "text": "body"} for i in range(201)
    ]
    with pytest.raises(reranker.B0RerankerError, match="tối đa 200"):
        instance.rerank("q", over_budget, source_budget=200)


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


def test_context_uses_window_rank_exact_full_budget_and_skips_to_smaller():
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
        ("a2", "OVER_BUDGET"),
    ]
    assert all("text" not in row for row in result["selected_windows"])
    assert all("metadata" not in row for row in result["generator_context"]["evidence"])
    assert rows[0]["text"] == "lower"


def test_context_tie_for_same_source_keeps_stable_window_order_after_shuffle():
    rows = [
        {"unit_id": "z-unit", "source_entity_id": "s", "text": "same", "reranker_score": 1.0},
        {"unit_id": "a-unit", "source_entity_id": "s", "text": "same", "reranker_score": 1.0},
    ]

    forward = reranker.select_b0_context(rows, _BudgetTokenizer(), token_budget=100)
    reverse = reranker.select_b0_context(list(reversed(rows)), _BudgetTokenizer(), token_budget=100)

    assert forward["selected_windows"] == reverse["selected_windows"]
    assert forward["selected_windows"][0]["unit_id"] == "a-unit"
    assert forward["omitted_windows"][0]["reason"] == "DUPLICATE_SPAN"


def test_context_preserves_dense_article_and_tail_when_reranker_prefers_distractors():
    tokenizer = SimpleNamespace(encode=lambda text, **_kwargs: text.split())
    rows = [
        {
            "unit_id": "distractor",
            "source_entity_id": "other",
            "text": "noise " * 9,
            "reranker_score": 10.0,
        },
        {
            "unit_id": "grounds",
            "source_entity_id": "direct",
            "text": "grounds conditions",
            "reranker_score": 1.0,
            "word_start": 0,
            "word_end": 2,
            "total_words": 4,
        },
        {
            "unit_id": "notice",
            "source_entity_id": "direct",
            "text": "notice exceptions",
            "reranker_score": 0.5,
            "word_start": 2,
            "word_end": 4,
            "total_words": 4,
        },
    ]
    old = reranker.select_b0_context(rows, tokenizer, token_budget=12)
    assert [row["unit_id"] for row in old["selected_windows"]] == ["distractor"]
    result = reranker.select_b0_context(
        rows, tokenizer, token_budget=12, priority_source_ids=["direct"]
    )
    assert [row["unit_id"] for row in result["selected_windows"]] == ["grounds", "notice"]
    assert result["token_count"] <= 12
    assert result["omitted_windows"][0]["reason"] == "OVER_BUDGET"


@pytest.mark.parametrize("priority", [["missing"], ["s", "s"], "s", [True]])
def test_context_rejects_priority_outside_scored_pool(priority):
    rows = [{"unit_id": "u", "source_entity_id": "s", "text": "rule", "reranker_score": 0.0}]
    with pytest.raises(reranker.B0RerankerError, match="nguồn ưu tiên"):
        reranker.select_b0_context(
            rows, _BudgetTokenizer(), token_budget=100, priority_source_ids=priority
        )


def test_context_keeps_distinct_windows_and_falls_back_when_best_is_over_budget():
    tokenizer = SimpleNamespace(encode=lambda text, **_kwargs: text.split())
    rows = [
        {
            "unit_id": "first",
            "source_entity_id": "s",
            "text": "first part",
            "reranker_score": 2.0,
            "word_start": 0,
            "word_end": 2,
        },
        {
            "unit_id": "tail",
            "source_entity_id": "s",
            "text": "independent tail",
            "reranker_score": 1.0,
            "word_start": 2,
            "word_end": 4,
        },
        {
            "unit_id": "duplicate",
            "source_entity_id": "s",
            "text": "part",
            "reranker_score": 0.0,
            "word_start": 1,
            "word_end": 2,
        },
    ]
    result = reranker.select_b0_context(rows, tokenizer, token_budget=100)
    assert [row["unit_id"] for row in result["selected_windows"]] == ["first", "tail"]
    assert result["omitted_windows"][0]["reason"] == "DUPLICATE_SPAN"
    rows[0]["text"] = "long " * 100
    result = reranker.select_b0_context(rows[:2], tokenizer, token_budget=10)
    assert result["status"] == "READY"
    assert [row["unit_id"] for row in result["selected_windows"]] == ["tail"]


def test_context_keeps_partial_overlap_but_skips_span_covered_by_union():
    tokenizer = SimpleNamespace(encode=lambda text, **_kwargs: text.split())
    rows = [
        {
            "unit_id": "a",
            "source_entity_id": "s",
            "text": "a b c",
            "reranker_score": 3.0,
            "word_start": 0,
            "word_end": 3,
        },
        {
            "unit_id": "b",
            "source_entity_id": "s",
            "text": "c d e",
            "reranker_score": 2.0,
            "word_start": 2,
            "word_end": 5,
        },
        {
            "unit_id": "c",
            "source_entity_id": "s",
            "text": "b c d",
            "reranker_score": 1.0,
            "word_start": 1,
            "word_end": 4,
        },
    ]
    result = reranker.select_b0_context(rows, tokenizer, token_budget=100)
    assert [row["unit_id"] for row in result["selected_windows"]] == ["a", "b"]
    assert result["omitted_windows"][0]["unit_id"] == "c"


@pytest.mark.parametrize(
    "coordinates",
    [{"word_start": 0}, {"word_start": True, "word_end": 2}, {"word_start": 2, "word_end": 1}],
)
def test_context_rejects_invalid_span_coordinates(coordinates):
    row = {
        "unit_id": "u",
        "source_entity_id": "s",
        "text": "x",
        "reranker_score": 1.0,
        **coordinates,
    }
    with pytest.raises(reranker.B0RerankerError, match="tọa độ"):
        reranker.select_b0_context([row], _BudgetTokenizer(), token_budget=100)


def test_context_empty_budget_exhausted_and_invalid_budget():
    tokenizer = _BudgetTokenizer()
    assert reranker.select_b0_context([], tokenizer, token_budget=1)["status"] == "EMPTY"
    too_large = [{"unit_id": "u", "source_entity_id": "s", "text": "unfit", "reranker_score": 1.0}]
    result = reranker.select_b0_context(too_large, tokenizer, token_budget=2)
    assert result["status"] == "BUDGET_EXHAUSTED"
    assert result["generator_context"] == {"evidence": [], "text": ""}
    for invalid in (0, -1, True, 1.5):
        with pytest.raises(reranker.B0RerankerError, match="token_budget"):
            # Cố tình truyền sai kiểu để kiểm tra xác thực runtime.
            reranker.select_b0_context([], tokenizer, token_budget=cast(Any, invalid))


def test_context_rejects_extra_metadata_and_nonfinite_scores():
    row = {"unit_id": "u", "source_entity_id": "s", "text": "x", "reranker_score": 1.0}
    with pytest.raises(reranker.B0RerankerError, match="schema"):
        reranker.select_b0_context([{**row, "domain": "BHTN"}], _BudgetTokenizer(), token_budget=5)
    with pytest.raises(reranker.B0RerankerError, match="hữu hạn"):
        reranker.select_b0_context(
            [{**row, "reranker_score": float("inf")}], _BudgetTokenizer(), token_budget=5
        )


def test_context_budget_includes_source_window_metadata():
    from labor_law_rag.generation.context import render_evidence_body

    tokenizer = SimpleNamespace(encode=lambda text, **_kwargs: list(text.encode()))
    window = {"word_start": 3, "word_end": 5, "total_words": 20}
    row = {
        "unit_id": "u1",
        "source_entity_id": "v1",
        "text": "nguồn fixture",
        "reranker_score": 1.0,
        **window,
    }
    plain = render_evidence_body([{"evidence_id": "E1", "text": row["text"]}])
    full = reranker.select_b0_context([row], tokenizer, token_budget=1000)
    evidence = full["generator_context"]["evidence"]
    assert evidence[0]["source_window"] == window
    assert full["token_count"] == len(render_evidence_body(evidence).encode())
    limited = reranker.select_b0_context([row], tokenizer, token_budget=len(plain.encode()))
    assert limited["status"] == "BUDGET_EXHAUSTED"


@pytest.mark.parametrize(
    "available,count,requested,expected",
    [
        (False, 0, None, "cpu"),
        (True, 1, None, "cuda"),
        (True, 2, None, "cuda:1"),
        (True, 2, "cuda:0", "cuda:0"),
    ],
)
def test_default_reranker_keeps_other_gpu_for_dense(
    monkeypatch, available, count, requested, expected
):
    model = _Model()
    monkeypatch.setattr(reranker, "_load_components", lambda: (torch, _Tokenizer(), model))
    monkeypatch.setattr(torch.cuda, "is_available", lambda: available)
    monkeypatch.setattr(torch.cuda, "device_count", lambda: count)
    instance = reranker.B0Reranker(device=requested, max_length=64)
    assert str(instance.device) == expected
    assert str(model.device) == expected


@pytest.mark.parametrize("bad_shape", [False, True])
def test_reranker_restores_gpu_then_offloads_on_success_or_error(monkeypatch, bad_shape):
    model, tokenizer = _Model(bad_shape=bad_shape), _Tokenizer()
    moves = []

    def move(device):
        moves.append(str(device))
        model.device = device
        return model

    class Input:
        def __init__(self, tensor):
            self.tensor = tensor
            self.shape = tensor.shape

        def to(self, _device):
            return self

        def tolist(self):
            return self.tensor.tolist()

    pad = tokenizer.pad
    tokenizer.pad = lambda *args, **kwargs: {
        key: Input(value) for key, value in pad(*args, **kwargs).items()
    }
    model.to = move
    monkeypatch.setattr(reranker, "_load_components", lambda: (torch, tokenizer, model))
    monkeypatch.setattr(torch.cuda, "empty_cache", lambda: moves.append("release_cache"))
    instance = reranker.B0Reranker(device="cuda:1", max_length=64)
    moves.clear()
    windows = [{"unit_id": "u1", "source_entity_id": "s1", "text": "a b"}]
    for _ in range(2):
        if bad_shape:
            with pytest.raises(reranker.B0RerankerError, match="score"):
                instance.rerank("q", windows)
        else:
            assert instance.rerank("q", windows) == [{**windows[0], "reranker_score": 3.0}]
    assert moves == ["cuda:1", "cpu", "release_cache"] * 2
    assert instance.model_info["device"] == "cuda:1"


def test_context_accepts_explicit_200_source_budget():
    rows = [
        {"unit_id": f"u{i}", "source_entity_id": f"s{i}", "text": "body", "reranker_score": 1.0}
        for i in range(200)
    ]
    result = reranker.select_b0_context(
        rows, _BudgetTokenizer(), token_budget=5000, source_budget=200
    )
    assert result
    with pytest.raises(reranker.B0RerankerError, match="tối đa 100"):
        reranker.select_b0_context(rows, _BudgetTokenizer(), token_budget=5000)
