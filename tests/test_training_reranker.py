"""Phần thuần của train reranker: khóa Điều, dựng nhóm, loss listwise, đo pool (không cần model)."""

import json
import random

import pytest

from labor_law_rag.training import reranker as rr


def test_article_of_collapses_parts():
    assert rr.article_of("10:article:5#2") == "10:5"
    assert rr.article_of("10:article:5#0") == "10:5"


def test_load_train_rows_drops_gold_article_negatives(tmp_path):
    path = tmp_path / "t.jsonl"
    row = {
        "query_id": "q1",
        "query": "hỏi",
        "positives": ["10:article:5#0", "10:article:5#1"],
        "negatives": [
            {"type": "N_LEX", "unit_id": "10:article:5#1"},
            {"type": "N_LEX", "unit_id": "11:article:1#0"},
        ],
    }
    path.write_text(
        json.dumps(row) + "\n" + json.dumps({**row, "query_id": "q2", "positives": []}) + "\n"
    )
    extra = tmp_path / "e.jsonl"
    extra.write_text(
        json.dumps({"query_id": "q1", "unit_ids": ["12:article:2#0", "11:article:1#0"]}) + "\n"
    )
    rows = rr.load_train_rows([path], extra)
    assert len(rows) == 1
    assert rows[0]["negatives"] == ["11:article:1#0", "12:article:2#0"]


def test_make_group_places_positive_and_pads_negatives():
    row = {
        "query": "q",
        "positives": ["1:article:1#0"],
        "negatives": ["2:article:1#0", "3:article:1#0"],
    }
    for seed in range(20):
        units, index = rr.make_group(row, random.Random(seed), 5)
        assert len(units) == 5 and units[index] == "1:article:1#0"
        assert units.count("1:article:1#0") == 1


def test_listwise_loss_prefers_positive_on_top():
    torch = pytest.importorskip("torch")
    good = rr.listwise_loss(torch.tensor([[5.0, 0.0, 0.0]]), torch.tensor([0]))
    bad = rr.listwise_loss(torch.tensor([[0.0, 5.0, 0.0]]), torch.tensor([0]))
    assert good < bad


def test_evaluate_pools_counts_ceiling_and_rank():
    pools = [
        {
            "query": "a",
            "positives": ["1:article:1#0"],
            "candidates": ["2:article:1#0", "1:article:1#0"],
        },
        {"query": "b", "positives": ["9:article:9#0"], "candidates": ["2:article:1#0"]},
    ]
    oracle = lambda q, c: [1.0 if u.startswith("1:") else 0.0 for u in c]
    flat = lambda q, c: [0.0] * len(c)
    best = rr.evaluate_pools(pools, oracle, k=1)
    assert best["recall@1"] == 0.5 and best["pool_ceiling"] == 0.5 and best["mrr"] == 0.5
    assert rr.evaluate_pools(pools, flat, k=1)["recall@1"] == 0.0
