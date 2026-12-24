"""Ghép điểm max-pool theo Điều (`scripts/official_v2/rerank/assemble_maxpool_scores.py`)."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "official_v2"
    / "rerank"
    / "assemble_maxpool_scores.py"
)
spec = importlib.util.spec_from_file_location("assemble_maxpool", SCRIPT)
assert spec is not None and spec.loader is not None
maxpool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(maxpool)


def _jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")


def _fixture(tmp_path, scores):
    root = tmp_path / "corpus"
    _jsonl(root / "datasets" / "dev_b.jsonl", [{"query_id": "q", "query_time": "2020-01-01"}])
    _jsonl(
        root / "units.jsonl",
        [
            {
                "unit_id": uid,
                "doc_id": "d",
                "provision_id": f"d:article:{label}",
                "valid_from": "2000-01-01",
                "valid_to": end,
                "end_known": end is not None,
            }
            for uid, label, end in [
                ("a0", "1", None),
                ("a1", "1", None),
                ("a2", "1", "2001-01-01"),
                ("b0", "2", None),
            ]
        ],
    )
    pools = tmp_path / "pools.json"
    pools.write_text(json.dumps({"q": {"s": ["d:1", "d:2"]}}), "utf-8")
    _jsonl(tmp_path / "s.jsonl", [{"query_id": "q", "unit_id": u, "score": s} for u, s in scores])
    return [
        "--root",
        str(root),
        "--pools",
        str(pools),
        "--scores",
        str(tmp_path / "s.jsonl"),
        "--set",
        "dev_b",
        "--out",
        str(tmp_path / "out"),
    ]


def test_takes_best_live_unit_per_article(tmp_path):
    maxpool.main(_fixture(tmp_path, [("a0", 0.2), ("a1", 0.7), ("a2", 0.9), ("b0", 0.1)]))
    rows = [json.loads(x) for x in (tmp_path / "out" / "scores.jsonl").read_text().splitlines()]
    assert rows == [
        {"query_id": "q", "article": "d:1", "unit_id": "a1", "score": 0.7},
        {"query_id": "q", "article": "d:2", "unit_id": "b0", "score": 0.1},
    ]


def test_missing_unit_score_stops(tmp_path):
    with pytest.raises(SystemExit, match="thiếu"):
        maxpool.main(_fixture(tmp_path, [("a0", 0.2), ("b0", 0.1)]))
    assert not (tmp_path / "out" / "scores.jsonl").exists()
