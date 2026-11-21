"""Kiểm hợp đồng `rerank` của reranker LLM bằng tokenizer/model giả (không tải trọng số)."""

import pytest

from labor_law_rag.retrieval.llm_reranker import (
    ENSEMBLE_ZR2_QWEN3_8B,
    QWEN3_PREFIX,
    QWEN3_RERANKER_8B,
    QWEN3_SUFFIX,
    ZERANK2,
    EnsembleReranker,
    LlmYesReranker,
    _prompt,
    zscore_fuse,
)
from labor_law_rag.retrieval.reranker import B0RerankerError


class _CharTokenizer:
    """Mỗi ký tự là một token, đủ để kiểm cửa sổ theo offset."""

    def __call__(self, text, add_special_tokens=False, return_offsets_mapping=False):
        out = {"input_ids": [ord(ch) for ch in text]}
        if return_offsets_mapping:
            out["offset_mapping"] = [(i, i + 1) for i in range(len(text))]
        return out


def _reranker(max_length=200, tokens_per_batch=1000, kind="zerank"):
    reranker = object.__new__(LlmYesReranker)
    reranker.kind = kind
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


def test_qwen3_prompt_concatenates_prefix_body_suffix():
    reranker = _reranker(kind="qwen3")
    ids = reranker._build("q", "p")
    text = "".join(chr(token) for token in ids)
    assert text.startswith(QWEN3_PREFIX) and text.endswith(QWEN3_SUFFIX)
    assert "<Query>: q\n<Document>: p" in text
    # Phần cố định của cửa sổ tính theo template Qwen3, dài hơn template zerank-2.
    assert len(reranker._build("q", "")) > len(_prompt("q", ""))


def test_zscore_fuse_equal_weight():
    fused = zscore_fuse([[1.0, 2.0, 3.0], [30.0, 10.0, 20.0]])
    assert fused[1] == pytest.approx(0.0 + -1.224744871391589)
    assert sum(fused) == pytest.approx(0.0)
    # Thành viên có điểm hằng chỉ bị trừ trung bình, không chia cho 0.
    assert zscore_fuse([[5.0, 5.0], [1.0, 3.0]]) == pytest.approx([-1.0, 1.0])
    with pytest.raises(B0RerankerError):
        zscore_fuse([[1.0], [1.0, 2.0]])


class _FakeMember:
    def __init__(self, name, scores):
        self.model_info = {"name": name, "device": "cpu"}
        self.scores = scores

    def rerank(self, question, windows, *, source_budget=100):
        rows = [{**row, "reranker_score": self.scores[row["unit_id"]]} for row in windows]
        return sorted(rows, key=lambda row: -row["reranker_score"])


def test_ensemble_sums_member_zscores():
    rows = _rows("a", "b", "c")
    members = [
        _FakeMember(ZERANK2["name"], {"u0": 3.0, "u1": 2.0, "u2": 1.0}),
        _FakeMember(QWEN3_RERANKER_8B["name"], {"u0": -1.0, "u1": 9.0, "u2": 4.0}),
    ]
    ensemble = EnsembleReranker(ENSEMBLE_ZR2_QWEN3_8B["name"], members=members)
    ranked = ensemble.rerank("q", rows)
    expected = zscore_fuse([[3.0, 2.0, 1.0], [-1.0, 9.0, 4.0]])
    assert [row["unit_id"] for row in ranked] == ["u1", "u0", "u2"]
    assert {row["unit_id"]: row["reranker_score"] for row in ranked} == pytest.approx(
        dict(zip(["u0", "u1", "u2"], expected, strict=True))
    )
    assert set(ranked[0]) == {"unit_id", "source_entity_id", "text", "reranker_score"}
    assert ensemble.last_member_scores[ZERANK2["name"]]["u0"] == 3.0
    assert ensemble.model_info["revision"] == (
        ZERANK2["revision"] + "+" + QWEN3_RERANKER_8B["revision"]
    )


def test_ensemble_rejects_wrong_members():
    with pytest.raises(B0RerankerError):
        EnsembleReranker(
            ENSEMBLE_ZR2_QWEN3_8B["name"],
            members=[_FakeMember(QWEN3_RERANKER_8B["name"], {}), _FakeMember(ZERANK2["name"], {})],
        )
    with pytest.raises(B0RerankerError):
        EnsembleReranker("ensemble/khong-co")


def test_c1_pipeline_accepts_ensemble_name(tmp_path):
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline, C1PipelineError

    # Tên reranker gộp qua được bước kiểm reranker_model; lỗi sau đó chỉ do thư mục index rỗng.
    with pytest.raises(C1PipelineError) as error:
        C1Pipeline(tmp_path, reranker_model=ENSEMBLE_ZR2_QWEN3_8B["name"])
    assert "reranker" not in str(error.value)
    with pytest.raises(C1PipelineError, match="reranker_placement"):
        C1Pipeline(tmp_path, reranker_model=ENSEMBLE_ZR2_QWEN3_8B["name"], reranker_placement=["x"])
