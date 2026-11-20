"""Kiểm hợp đồng `rerank` của reranker LLM bằng tokenizer/model giả (không tải trọng số)."""

import pytest

from labor_law_rag.retrieval.llm_reranker import (
    LLM_RERANKERS,
    YUANBAO_4B,
    ZERANK2,
    LlmYesReranker,
    _combine,
    _prompt,
    _prompt_qwen3_yesno,
    _score_token_ids,
)
from labor_law_rag.retrieval.reranker import B0RerankerError


class _CharTokenizer:
    """Mỗi ký tự là một token, đủ để kiểm cửa sổ theo offset."""

    def __call__(self, text, add_special_tokens=False, return_offsets_mapping=False):
        out = {"input_ids": [ord(ch) for ch in text]}
        if return_offsets_mapping:
            out["offset_mapping"] = [(i, i + 1) for i in range(len(text))]
        return out


def _reranker(max_length=200, tokens_per_batch=1000, spec=ZERANK2):
    reranker = object.__new__(LlmYesReranker)
    reranker.spec = spec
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


def test_yuanbao_prompt_matches_toan_scorer_template():
    # Khuôn bộ chấm Yuanbao của Toàn (training/mine_rerank.py, nhánh sang/recover-toan-2026-11-19).
    expected = (
        "<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and "
        'the Instruct provided. Note that the answer can only be "yes" or "no".<|im_end|>\n'
        "<|im_start|>user\n<Instruct>: Given a Vietnamese legal question, retrieve the legal provision "
        "that answers the question\n\n<Query>: hỏi\n\n<Document>: văn bản"
        "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    assert _prompt_qwen3_yesno("hỏi", "văn bản") == expected


def test_yuanbao_window_budget_uses_its_own_template():
    budget = 600 - (len(_prompt_qwen3_yesno("q", "")) + 8)
    text = "a" * budget + "xyz"
    windows = _reranker(max_length=600, spec=YUANBAO_4B)._windows("q", text)
    assert len(windows) > 1 and all(len(w) <= budget for w in windows)
    assert windows[-1].endswith("xyz")
    # Khuôn zerank-2 ngắn hơn nên cùng văn bản vừa một cửa sổ.
    assert _reranker(max_length=600, spec=ZERANK2)._windows("q", text) == [text]
    ranked = _reranker(max_length=600, spec=YUANBAO_4B).rerank("q", _rows("xx", "x"))
    assert ranked[0]["unit_id"] == "u0"


def test_registry_pins_revisions_and_templates():
    assert set(LLM_RERANKERS) == {
        "zeroentropy/zerank-2-reranker",
        "Yuanbao-Search/Yuanbao-Reranker-4B",
        "Yuanbao-Search/Yuanbao-Reranker-0.6B",
    }
    for spec in LLM_RERANKERS.values():
        assert len(spec["revision"]) == 40 and spec["template"] in {"zerank", "qwen3_yesno"}


class _VocabTokenizer:
    def __init__(self, vocab):
        self.vocab = vocab
        self.inverse = {i: t for t, i in vocab.items()}

    def convert_tokens_to_ids(self, token):
        return self.vocab.get(token, 0)

    def convert_ids_to_tokens(self, i):
        return self.inverse.get(i, "<unk>")


def test_score_token_ids_resolve_and_check_tokens():
    tok = _VocabTokenizer({"yes": 5, "no": 7, "Yes": 9454})
    assert _score_token_ids(tok, YUANBAO_4B) == [5, 7]
    assert _score_token_ids(tok, ZERANK2) == [9454]
    with pytest.raises(B0RerankerError):
        _score_token_ids(_VocabTokenizer({"yes": 5}), YUANBAO_4B)
    with pytest.raises(B0RerankerError):
        _score_token_ids(_VocabTokenizer({"Yes": 1}), ZERANK2)


def test_combine_yes_minus_no_keeps_softmax_order():
    torch = pytest.importorskip("torch")
    logits = torch.tensor([[2.0, 1.0], [0.5, -3.0], [1.0, 1.0]])
    margin = _combine(logits)
    prob = torch.softmax(logits[:, [1, 0]], 1)[:, 1]  # P(yes) trên hai token như bộ chấm của Toàn
    assert margin.argsort().tolist() == prob.argsort().tolist()
    assert _combine(torch.tensor([[3.0], [1.0]])).tolist() == [3.0, 1.0]


def test_unknown_model_rejected():
    with pytest.raises(B0RerankerError):
        LlmYesReranker("org/khong-co")


def test_c1_pipeline_rejects_unknown_reranker(tmp_path):
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline, C1PipelineError

    with pytest.raises(C1PipelineError):
        C1Pipeline(tmp_path, reranker_model="org/khong-co")
