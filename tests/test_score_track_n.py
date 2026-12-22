import gzip
import json

import pytest

from scripts.evaluation import score_track_n

META = [
    {
        "unit_id": f"u{i}",
        "source_entity_id": f"s{i}",
        "unit_type": "PROVISION_VERSION",
        "structure": {"path": [f"ARTICLE:{i}"]},
        "document": {"number": "45/2019/QH14"},
    }
    for i in (1, 2)
]
GOLD = "45/2019/QH14::article:1"


def candidates(order):
    return [{"unit_id": f"u{i}", "source_entity_id": f"s{i}"} for i in order]


def write_shard(folder, orders, failed=None):
    (folder / "normative").mkdir(parents=True)
    (folder / "completion_receipt.json").write_text(
        json.dumps({"systems": list(score_track_n.VARIANTS), "query_ids": ["q1"]})
    )
    with gzip.open(folder / "normative" / "retrieval_traces.jsonl.gz", "wt") as stream:
        for variant in score_track_n.VARIANTS:
            trace = {
                "system": variant,
                "query_id": "q1",
                "latency_seconds": 1.0,
                "run_status": "RUN_FAILURE" if variant == failed else "COMPLETED",
                "failure": {"error": "boom"} if variant == failed else None,
                "filter": None,
                "result": {
                    "status": "RETRIEVAL_COMPLETE",
                    "fused_candidates": candidates(orders[variant]),
                    "reranked_candidates": candidates(orders[variant]),
                },
            }
            stream.write(json.dumps(trace) + "\n")


def test_load_shard_scores_gold_rank(tmp_path):
    write_shard(tmp_path, {"C1": [1, 2], "B0": [2, 1], "B0_FILTER": [1]})
    rows = score_track_n.load_shard(tmp_path, ["q1"], META, META)
    mrr = {
        v: score_track_n.stage_scores(rows[(v, "q1")]["retrieval"], [GOLD])["post_rerank"][
            "mrr_at_10"
        ]
        for v in score_track_n.VARIANTS
    }
    assert mrr == {"C1": 1.0, "B0": 0.5, "B0_FILTER": 1.0}


def test_load_shard_raises_on_run_failure(tmp_path):
    write_shard(tmp_path, {v: [1] for v in score_track_n.VARIANTS}, failed="B0_FILTER")
    with pytest.raises(ValueError, match="RUN_FAILURE"):
        score_track_n.load_shard(tmp_path, ["q1"], META, META)


def test_load_shard_rejects_receipt_query_mismatch(tmp_path):
    write_shard(tmp_path, {v: [1] for v in score_track_n.VARIANTS})
    with pytest.raises(ValueError, match="không khớp"):
        score_track_n.load_shard(tmp_path, ["q2"], META, META)
