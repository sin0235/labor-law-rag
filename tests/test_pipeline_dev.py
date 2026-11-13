"""Proxy dev pipeline phải gộp và chấm đúng như C1 (`retrieval/_ranking`) và scorer panel (`score_replay`)."""

import json
import random

import numpy as np
import pytest

from labor_law_rag.evaluation.source_runtime import _retrieval_keys
from labor_law_rag.retrieval._ranking import _fuse_ranked_channels, rank_channel_hits
from labor_law_rag.training import pipeline_dev as pd


def _hits(channel, sources):
    return [
        {"channel": channel, "rank": r, "source_entity_id": s} for r, s in enumerate(sources, 1)
    ]


@pytest.mark.parametrize("seed", range(20))
def test_fuse_matches_c1_weighted_rrf(seed):
    rng = random.Random(seed)
    pool = [f"se-{i:03d}" for i in range(250)]
    channels = [rng.sample(pool, rng.randint(0, 100)) for _ in range(3)]
    expected = [
        c["source_entity_id"]
        for c in _fuse_ranked_channels(
            [_hits(name, srcs) for name, srcs in zip(pd.WEIGHTS, channels, strict=True)]
        )
    ][: pd.FUSED_LIMIT]
    ranked = [[(s, r) for r, s in enumerate(srcs, 1)] for srcs in channels]
    assert pd.fuse(*ranked) == expected


def test_recall_keeps_slot_for_unit_without_article_and_drops_repeats():
    keys = ["a", "a", None, "b"] + [f"x{i}" for i in range(10)] + ["c"]
    # Vị trí: a, None, b, x0..x6 là 10 ô đầu; c ở ngoài top 10.
    assert pd.recall_at_10(keys, frozenset({"a", "b", "c"})) == pytest.approx(2 / 3)
    assert pd.recall_at_10([None] * 10 + ["a"], frozenset({"a"})) == 0.0


def test_dense_channel_matches_c1_rank_channel_hits_on_eligible_rows():
    rng = np.random.default_rng(3)
    n = 400
    metadata = [
        {"row_id": i, "unit_id": f"u{i}", "source_entity_id": f"se-{(i * 37) % n:04d}"}
        for i in range(n)
    ]
    scores = rng.normal(size=n).astype(np.float32)
    scores[10:20] = 0.5  # hòa điểm: C1 xếp theo source_entity_id
    eligible = np.array(sorted(rng.choice(n, size=250, replace=False)), dtype=np.int64)
    unit_source = tuple(m["source_entity_id"] for m in metadata)
    rank = {s: i for i, s in enumerate(sorted(unit_source))}
    order = np.array([rank[s] for s in unit_source])
    expected = rank_channel_hits(
        "dense", {int(i): float(scores[i]) for i in eligible}, metadata, 100
    )
    got = pd.dense_channel(scores, eligible, unit_source, order)
    assert got == [(h["source_entity_id"], h["rank"]) for h in expected]


def _write(tmp_path, metadata, queries, keys):
    path = tmp_path / "dev_pipeline.json"
    path.write_text(
        json.dumps({"schema": 1, "unit_article_key": keys, "queries": queries}), "utf-8"
    )
    return path


def test_evaluate_reproduces_c1_keys_with_its_own_dense_list(tmp_path):
    """Nạp file, thay dense bằng điểm cho trước: khóa trước rerank phải trùng _retrieval_keys của C1."""
    metadata = []
    for i in range(30):
        path = ["APPENDIX:1"] if i % 10 == 9 else [f"ARTICLE:{i // 3}"]
        metadata.append(
            {
                "row_id": i,
                "unit_id": f"u{i:02d}",
                "source_entity_id": f"se-{i:02d}",
                "document": {"number": "45/2019/QH14"},
                "structure": {"path": path},
                "unit_type": "PROVISION_VERSION",
            }
        )
    unit_ids = [m["unit_id"] for m in metadata]
    meta = {m["unit_id"]: m for m in metadata}
    c1_keys = _retrieval_keys(
        [
            {
                "stage": "RRF",
                "candidates": [
                    {"unit_id": u, "source_entity_id": meta[u]["source_entity_id"]}
                    for u in unit_ids
                ],
            }
        ],
        metadata,
    )["pre_rerank"]
    keys = dict(zip(unit_ids, c1_keys, strict=True))
    question = "người lao động nghỉ việc"
    eligible = [i for i in range(30) if i % 4 != 0]
    exact = [["se-05", 1]]
    bm25 = [[f"se-{i:02d}", r] for r, i in enumerate([7, 3, 11, 9, 1], 1)]
    gold = sorted({keys["u03"], keys["u07"]} - {None})
    file = _write(
        tmp_path,
        metadata,
        [
            {
                "query_id": "q1",
                "text_sha256": pd.text_sha256(question),
                "legal_as_of": "2022-01-01",
                "eligible_row_ids": eligible,
                "exact": exact,
                "bm25": bm25,
                "gold": gold,
                "base_dense": [],
                "base_pre_rerank_keys": [],
            }
        ],
        keys,
    )
    pipeline = pd.load_dev_pipeline(file, unit_ids, meta, {"q1": question})
    scores = np.linspace(1.0, 0.0, 30, dtype=np.float32)[None, :]
    got = pd.evaluate(pipeline, scores)
    # Tự dựng như C1: dense trong eligible theo điểm giảm dần, RRF, rồi _retrieval_keys.
    dense = [f"se-{i:02d}" for i in sorted(eligible, key=lambda i: -scores[0, i])]
    fused = _fuse_ranked_channels(
        [
            _hits("exact_reference", [s for s, _ in exact]),
            _hits("dense", dense),
            _hits("bm25", [s for s, _ in bm25]),
        ]
    )[:100]
    expected_keys = _retrieval_keys(
        [
            {
                "stage": "RRF",
                "candidates": [
                    {
                        "source_entity_id": c["source_entity_id"],
                        "unit_id": "u" + c["source_entity_id"][3:],
                    }
                    for c in fused
                ],
            }
        ],
        metadata,
    )["pre_rerank"]
    assert got["pipeline_recall@10"] == pytest.approx(
        pd.recall_at_10(expected_keys, frozenset(gold))
    )
    assert got["n"] == 1.0 and pipeline.min_gain == 1.0


def test_load_refuses_changed_question_or_corpus(tmp_path):
    metadata = [{"row_id": 0, "unit_id": "u0", "source_entity_id": "se-0"}]
    row = {
        "query_id": "q1",
        "text_sha256": pd.text_sha256("câu gốc"),
        "legal_as_of": "2022-01-01",
        "eligible_row_ids": [0],
        "exact": [],
        "bm25": [],
        "gold": ["a"],
        "base_dense": [],
        "base_pre_rerank_keys": [],
    }
    file = _write(tmp_path, metadata, [row], {"u0": "a"})
    meta = {"u0": metadata[0]}
    with pytest.raises(pd.DevPipelineError, match="khác lúc tiền tính"):
        pd.load_dev_pipeline(file, ["u0"], meta, {"q1": "câu khác"})
    with pytest.raises(pd.DevPipelineError, match="không có trong dev"):
        pd.load_dev_pipeline(file, ["u0"], meta, {})
    other = _write(tmp_path, metadata, [row], {"u9": "a"})
    with pytest.raises(pd.DevPipelineError, match="cùng tập unit"):
        pd.load_dev_pipeline(other, ["u0"], meta, {"q1": "câu gốc"})
