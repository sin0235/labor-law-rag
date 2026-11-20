"""Test cho phần khôi phục ngày 18-19/11/2026: lọc N_DENSE bằng reranker, mask_units, near_duplicates, freeze_layers.

Test gốc của Toàn cho các tính năng này mất cùng máy (chưa push); đây là bản viết lại theo hành vi đọc từ code.
Reranker thật (Yuanbao) không được nạp: thay `yuanbao_scorer` bằng hàm chấm giả.
"""

import threading

import pytest

torch = pytest.importorskip("torch")

from labor_law_rag.evaluation.train_mining import CorpusView
from labor_law_rag.training import dense, mine_rerank
from labor_law_rag.training.losses import NEG_INBATCH, NEG_LEX, build_neg_type


def _fake_score(high: set[str]):
    """Hàm chấm giả: 0,99 nếu văn bản unit thuộc `high`, 0,01 nếu không; ghi lại các cặp được chấm."""
    calls: list[list[tuple[str, str]]] = []

    def score(pairs):
        calls.append(list(pairs))
        return [0.99 if doc in high else 0.01 for _, doc in pairs]

    return score, calls


# ---------------------------------------------------------------------------------------------
# MineReranker, AsyncFilter


def _reranker(high_units: set[str], cache=None, threshold=0.95):
    unit_text = {f"u{i}": f"text-{i}" for i in range(6)}
    score, calls = _fake_score({unit_text[u] for u in high_units})
    reranker = mine_rerank.MineReranker(
        score, {"q1": "câu 1", "q2": "câu 2"}, unit_text, threshold, cache
    )
    return reranker, calls


def _pool(*uids):
    return [{"unit_id": u, "type": "N_DENSE"} for u in uids]


def test_filter_drops_high_scores_keeps_mining_order_and_cuts_at_keep():
    reranker, _ = _reranker({"u1", "u3"})
    kept, stats = reranker.filter({"q1": _pool("u0", "u1", "u2", "u3", "u4")}, keep=2)
    assert [x["unit_id"] for x in kept["q1"]] == ["u0", "u2"]
    assert stats["rerank/dropped_per_query"] == 1.0  # dừng ở keep: u3, u4 không được xét
    assert stats["rerank/short_frac"] == 0.0


def test_filter_reports_short_queries_and_keep_none_keeps_all_below_threshold():
    reranker, _ = _reranker({"u1", "u2"})
    kept, stats = reranker.filter({"q1": _pool("u1", "u2", "u3")}, keep=2)
    assert [x["unit_id"] for x in kept["q1"]] == ["u3"] and stats["rerank/short_frac"] == 1.0
    kept, _ = reranker.filter({"q2": _pool("u0", "u1", "u4")}, keep=None)
    assert [x["unit_id"] for x in kept["q2"]] == ["u0", "u4"]


def test_filter_scores_only_pairs_missing_from_cache():
    reranker, calls = _reranker(set(), cache={("q1", "u0"): 0.99})
    kept, stats = reranker.filter({"q1": _pool("u0", "u1")}, keep=None)
    assert [x["unit_id"] for x in kept["q1"]] == ["u1"]  # điểm cache 0,99 vẫn bị bỏ
    assert calls == [[("câu 1", "text-1")]] and stats["rerank/scored_new"] == 1.0
    reranker.filter({"q1": _pool("u0", "u1")}, keep=None)
    assert len(calls) == 1  # lần hai không chấm lại


def test_async_filter_returns_latest_result_and_reraises_errors():
    reranker, _ = _reranker({"u1"})
    runner = mine_rerank.AsyncFilter(reranker)
    runner.submit(5, {"q1": _pool("u0", "u1", "u2")}, 2)
    step, kept, _ = runner.wait()
    assert step == 5 and [x["unit_id"] for x in kept["q1"]] == ["u0", "u2"]
    assert runner.poll() is None  # kết quả chỉ lấy một lần

    def boom(pairs):
        raise ValueError("hỏng")

    broken = mine_rerank.AsyncFilter(mine_rerank.MineReranker(boom, {"q1": "x"}, {"u0": "y"}, 0.95))
    broken.submit(1, {"q1": _pool("u0")}, 1)
    with pytest.raises(RuntimeError, match="lọc N_DENSE"):
        broken.wait()


def test_async_static_filter_keeps_every_negative_below_threshold():
    reranker, _ = _reranker({"u2"})
    runner = mine_rerank.AsyncFilter(reranker)
    runner.submit_static({"q1": [{"unit_id": u, "type": "N_LEX"} for u in ("u1", "u2", "u3")]})
    runner._static_thread.join()
    kept, _ = runner.poll_static()
    assert [x["unit_id"] for x in kept["q1"]] == ["u1", "u3"]
    assert runner.poll_static() is None


def test_filter_is_serialized_between_threads():
    active, peak = [0], [0]
    lock = threading.Lock()

    def slow(pairs):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        threading.Event().wait(0.05)
        with lock:
            active[0] -= 1
        return [0.0] * len(pairs)

    reranker = mine_rerank.MineReranker(slow, {"q1": "a", "q2": "b"}, {"u0": "x", "u1": "y"}, 0.95)
    threads = [
        threading.Thread(target=reranker.filter, args=({q: _pool(u)}, None))
        for q, u in (("q1", "u0"), ("q2", "u1"))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak[0] == 1


# ---------------------------------------------------------------------------------------------
# mask_units, credit_units, near_duplicates, extra_masks


def _row(**changes):
    row = {
        "query_id": "q",
        "query": "câu",
        "split": "train",
        "origin": "OFFICIAL_QA",
        "positives": ["a"],
        "negatives": [{"unit_id": "b", "type": "N_LEX"}],
    }
    row.update(changes)
    return row


def test_parse_queries_reads_mask_and_credit_units():
    (query,) = dense.parse_queries(
        [_row(mask_units=["c"], credit_units={"d": "a"})], {"a", "b", "c", "d"}
    )
    assert query.mask == ("c",)
    assert query.credit == (("d", "a"),)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"mask_units": ["a"]}, "mask_units trùng positive"),
        ({"mask_units": ["b"]}, "mask_units trùng hard negative"),
        ({"mask_units": ["zz"]}, "unit_id lạ"),
        ({"credit_units": {"d": "b"}}, "credit_units sai"),
        ({"credit_units": {"a": "a"}}, "credit_units sai"),
    ],
)
def test_parse_queries_rejects_bad_mask_or_credit(changes, message):
    with pytest.raises(dense.DenseTrainingError, match=message):
        dense.parse_queries([_row(**changes)], {"a", "b", "c", "d"})


def test_near_duplicates_join_text_equivalence_and_skip_unknown_units():
    view = CorpusView(units={"a": {}, "b": {}, "c": {}}, meta={})
    rows = [
        {"unit_id": "a", "group": 1},
        {"unit_id": "b", "group": 1},
        {"unit_id": "x", "group": 1},  # không có trong corpus
        {"unit_id": "c", "group": 2},
    ]
    assert dense.add_near_duplicates(view, rows) == 2
    assert view.text_equiv["a"] == {"b"} and view.text_equiv["b"] == {"a"}
    assert not view.text_equiv["c"]
    assert dense.add_near_duplicates(view, rows) == 0  # gộp lại không thêm gì


def test_extra_masks_remove_in_batch_negative_and_forbid_masked_hard_negative():
    unit_ids = ["p0", "p1", "n0", "m0"]
    positives = [["p0"], ["p1"]]
    hard = [[{"unit_id": "n0", "type": "N_LEX"}], []]

    def never(pos, uid):
        return False

    neg_type, stats = build_neg_type(unit_ids, positives, hard, never, [{"m0", "p1"}, set()])
    assert neg_type[0].tolist() == [0, 0, NEG_LEX, 0]
    assert neg_type[1].tolist() == [NEG_INBATCH, 0, NEG_INBATCH, NEG_INBATCH]
    assert stats["inbatch_masked_frac"] == pytest.approx(2 / 5)
    with pytest.raises(ValueError, match="mask_units"):
        build_neg_type(unit_ids, positives, hard, never, [{"n0"}, set()])
    with pytest.raises(ValueError, match="một tập cho mỗi câu"):
        build_neg_type(unit_ids, positives, hard, never, [set()])


# ---------------------------------------------------------------------------------------------
# freeze_layers


def _tiny_bert():
    from transformers import BertConfig, BertModel

    config = BertConfig(
        vocab_size=50,
        hidden_size=8,
        num_hidden_layers=3,
        num_attention_heads=2,
        intermediate_size=16,
    )
    return BertModel(config)


def test_freeze_bottom_freezes_embeddings_and_lower_layers_only():
    model = _tiny_bert()
    frozen = dense.freeze_bottom(model, 2)
    expected = sum(p.numel() for p in model.embeddings.parameters()) + sum(
        p.numel() for layer in model.encoder.layer[:2] for p in layer.parameters()
    )
    assert frozen == expected
    assert not any(p.requires_grad for p in model.encoder.layer[1].parameters())
    assert all(p.requires_grad for p in model.encoder.layer[2].parameters())


def test_freeze_bottom_refuses_all_layers():
    with pytest.raises(dense.DenseTrainingError, match="không nhỏ hơn số lớp"):
        dense.freeze_bottom(_tiny_bert(), 3)
