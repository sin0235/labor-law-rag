"""Lọc N_DENSE bằng reranker (training/mine_rerank.py): luật giữ/bỏ, cache điểm, chạy nền."""

import threading

import pytest

from labor_law_rag.training.mine_rerank import AsyncFilter, MineReranker


def _pool(*uids):
    return [{"unit_id": u, "type": "N_DENSE"} for u in uids]


def _reranker(scores, calls=None, cache=None):
    def score(pairs):
        if calls is not None:
            calls.append(list(pairs))
        return [scores[d] for _, d in pairs]

    units = {u: u for u in scores}
    return MineReranker(score, {"q1": "Q1", "q2": "Q2"}, units, threshold=0.95, cache=cache)


def test_filter_drops_high_scores_and_keeps_order_up_to_keep():
    rr = _reranker({"a": 0.99, "b": 0.2, "c": 0.96, "d": 0.5, "e": 0.1})
    kept, stats = rr.filter({"q1": _pool("a", "b", "c", "d", "e"), "q2": _pool("c")}, keep=2)
    assert [x["unit_id"] for x in kept["q1"]] == ["b", "d"]
    assert kept["q2"] == ()
    assert stats["rerank/short_frac"] == pytest.approx(0.5)
    assert stats["rerank/scored_new"] == 6


def test_filter_uses_cache_and_only_scores_missing_pairs():
    calls = []
    rr = _reranker({"a": 0.99, "b": 0.2}, calls, cache={("q1", "a"): 0.1})
    kept, _ = rr.filter({"q1": _pool("a", "b")}, keep=2)
    assert [x["unit_id"] for x in kept["q1"]] == ["a", "b"]  # điểm cache 0,1 thắng điểm model 0,99
    assert calls == [[("Q1", "b")]]
    rr.filter({"q1": _pool("a", "b")}, keep=2)
    assert len(calls) == 1  # lần sau toàn cache


def test_async_filter_returns_latest_job_and_propagates_errors():
    gate = threading.Event()

    def slow(pairs):
        gate.wait(5)
        return [0.1] * len(pairs)

    rr = MineReranker(slow, {"q1": "Q1"}, {"a": "a", "b": "b"}, threshold=0.95)
    job = AsyncFilter(rr)
    job.submit(10, {"q1": _pool("a")}, keep=1)
    job.submit(20, {"q1": _pool("b")}, keep=1)  # việc cũ đang chạy: chỉ giữ việc mới nhất
    assert job.poll() is None
    gate.set()
    result = job.wait()
    assert result is not None
    step, kept, _ = result
    if step == 10:  # luồng nền đã bắt đầu việc bước 10 trước khi việc bước 20 tới
        result = job.wait()
        assert result is not None
        step, kept, _ = result
    assert step == 20 and [x["unit_id"] for x in kept["q1"]] == ["b"]

    def boom(pairs):
        raise ValueError("hỏng")

    bad = AsyncFilter(MineReranker(boom, {"q1": "Q1"}, {"a": "a"}, threshold=0.95))
    bad.submit(1, {"q1": _pool("a")}, keep=1)
    with pytest.raises(RuntimeError, match="reranker lỗi"):
        bad.wait()


def test_static_and_dense_filters_serialize_scoring_and_keep_separate_results():
    static_scoring = threading.Event()
    release_static = threading.Event()
    dense_scoring = threading.Event()

    def score(pairs):
        if pairs[0][0] == "Q1":
            static_scoring.set()
            assert release_static.wait(5)
        else:
            dense_scoring.set()
        return [0.99 if unit == "a" else 0.1 for _, unit in pairs]

    rr = MineReranker(
        score, {"q1": "Q1", "q2": "Q2"}, {unit: unit for unit in ("a", "b", "c")}, threshold=0.95
    )
    job = AsyncFilter(rr)
    static = [{"unit_id": unit, "type": "N_LEX"} for unit in ("a", "b", "c")]
    job.submit_static({"q1": static})
    try:
        assert static_scoring.wait(5)
        job.submit(10, {"q2": _pool("b", "c")}, keep=1)
        assert not dense_scoring.wait(0.1)
    finally:
        release_static.set()
        job._static_thread.join(5)

    static_result = job.poll_static()
    assert static_result is not None
    kept_static, _ = static_result
    dense_result = job.wait()
    assert dense_result is not None
    step, kept_dense, _ = dense_result
    assert [row["unit_id"] for row in kept_static["q1"]] == ["b", "c"]
    assert step == 10 and [row["unit_id"] for row in kept_dense["q2"]] == ["b"]
    assert job.poll_static() is None
