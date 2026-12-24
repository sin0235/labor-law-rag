import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "official_v2" / "rerank"))
import rerank_pairs as rp


def _pairs(n_queries=5, per=4):
    return [
        {"query_id": f"q{q}", "article": f"a{q}:{i}", "unit_id": f"u{q}:{i}"}
        for q in range(n_queries)
        for i in range(per)
    ]


def test_shards_partition_by_query_without_overlap():
    pairs = _pairs()
    parts = [rp.select_shard(pairs, k, 2) for k in range(2)]
    assert sum(len(p) for p in parts) == len(pairs)
    assert not {p["query_id"] for p in parts[0]} & {p["query_id"] for p in parts[1]}
    with pytest.raises(ValueError):
        rp.select_shard(pairs, 2, 2)


def test_worker_slices_are_interleaved_and_complete():
    pairs = _pairs()
    slices = [rp.worker_slice(pairs, i, 2) for i in range(2)]
    assert sorted(p["unit_id"] for s in slices for p in s) == sorted(p["unit_id"] for p in pairs)


def test_score_pairs_resumes_and_rejects_nan(tmp_path):
    pairs = _pairs(2, 3)
    queries = {f"q{q}": f"câu {q}" for q in range(2)}
    units = {p["unit_id"]: f"văn bản {p['unit_id']}" for p in pairs}
    out = tmp_path / "s.jsonl"
    calls = []

    def fake(batch):
        calls.append(len(batch))
        return [0.5] * len(batch)

    assert rp.score_pairs(pairs[:4], fake, queries, units, out, chunk=3) == 4
    assert rp.score_pairs(pairs, fake, queries, units, out, chunk=3) == 2  # chỉ phần còn thiếu
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert len(rows) == 6 and all(r["score"] == 0.5 for r in rows)
    with pytest.raises(RuntimeError):
        rp.score_pairs(
            _pairs(1, 1), lambda b: [float("nan")] * len(b), queries, units, tmp_path / "n.jsonl", 1
        )


def test_score_pairs_keys_by_unit_so_one_article_can_have_several_units(tmp_path):
    pairs = [
        {"query_id": "q0", "article": "a", "unit_id": "u1"},
        {"query_id": "q0", "article": "a", "unit_id": "u2"},
    ]
    queries = {"q0": "câu"}
    units = {"u1": "một", "u2": "hai"}
    out = tmp_path / "s.jsonl"
    assert rp.score_pairs(pairs, lambda b: [0.1] * len(b), queries, units, out, chunk=1) == 2
    assert rp.score_pairs(pairs, lambda b: [0.1] * len(b), queries, units, out, chunk=1) == 0
