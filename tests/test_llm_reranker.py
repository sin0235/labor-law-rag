"""Kiểm hợp đồng `rerank` của reranker LLM bằng tokenizer/model giả (không tải trọng số)."""

import pytest

from labor_law_rag.retrieval.llm_reranker import LlmYesReranker, _prompt
from labor_law_rag.retrieval.reranker import B0RerankerError


class _CharTokenizer:
    """Mỗi ký tự là một token, đủ để kiểm cửa sổ theo offset."""

    def __call__(self, text, add_special_tokens=False, return_offsets_mapping=False):
        out = {"input_ids": [ord(ch) for ch in text]}
        if return_offsets_mapping:
            out["offset_mapping"] = [(i, i + 1) for i in range(len(text))]
        return out


def _reranker(max_length=200, tokens_per_batch=1000):
    reranker = object.__new__(LlmYesReranker)
    reranker.max_length = max_length
    reranker.tokens_per_batch = tokens_per_batch
    reranker.tokenizer = _CharTokenizer()
    reranker.batches = []

    def score_batch(batch):
        reranker.batches.append([len(ids) for ids in batch])
        # Điểm = số chữ "x" trong cặp, để kiểm lấy max qua cửa sổ.
        return [float(sum(token == ord("x") for token in ids)) for ids in batch]

    reranker._score_batch = score_batch
    return reranker


def _rows(*texts):
    return [
        {"unit_id": f"u{i}", "source_entity_id": f"s{i}", "text": text}
        for i, text in enumerate(texts)
    ]


def test_rerank_sorts_by_score_and_keeps_rows():
    reranker = _reranker()
    ranked = reranker.rerank("hỏi", _rows("ab", "xxa", "xb"))
    assert [row["unit_id"] for row in ranked] == ["u1", "u2", "u0"]
    assert [row["reranker_score"] for row in ranked] == [2.0, 1.0, 0.0]
    assert ranked[0]["text"] == "xxa"


def test_long_passage_split_into_windows_and_max_taken():
    reranker = _reranker(max_length=120)
    fixed = len(_prompt("q", "")) + 8
    budget = 120 - fixed
    text = "a" * (budget * 2) + "xxxx"
    windows = reranker._windows("q", text)
    assert len(windows) > 1
    assert all(len(window) <= budget for window in windows)
    assert windows[-1].endswith("xxxx")
    ranked = reranker.rerank("q", _rows(text))
    assert ranked[0]["reranker_score"] == 4.0


def test_batches_respect_token_budget():
    reranker = _reranker(max_length=200, tokens_per_batch=300)
    reranker.rerank("q", _rows("a" * 50, "b" * 60, "c" * 70, "d" * 80))
    for widths in reranker.batches:
        assert len(widths) * max(widths) <= 300


def test_rejects_bad_windows_and_source_budget():
    reranker = _reranker()
    with pytest.raises(B0RerankerError):
        reranker.rerank("q", [{"unit_id": "u", "source_entity_id": "s"}])
    with pytest.raises(B0RerankerError):
        reranker.rerank("q", _rows("a", "b"), source_budget=1)
    with pytest.raises(B0RerankerError):
        reranker.rerank(" ", _rows("a"))
    assert reranker.rerank("q", []) == []


def test_unknown_model_rejected():
    with pytest.raises(B0RerankerError):
        LlmYesReranker("org/khong-co")


def test_c1_pipeline_rejects_unknown_reranker(tmp_path):
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline, C1PipelineError

    with pytest.raises(C1PipelineError):
        C1Pipeline(tmp_path, reranker_model="org/khong-co")
